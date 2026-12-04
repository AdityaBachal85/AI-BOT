// The chat screen. Plain JavaScript, no libraries: it talks to the JSON endpoints in
// web.py and reads answers and summaries as they stream, one JSON object per line.
"use strict";

const $ = (id) => document.getElementById(id);
const state = {
  info: null,
  documents: [],
  byId: new Map(),
  scope: null, // document id the questions are limited to
  panelDoc: null,
  busy: null, // AbortController of the running question
  libraryRuns: 0,
};

const SAMPLE_EXAMPLES = [
  "How much notice must the Tower A tenant give?",
  "What is the price of unit 1204 in Sunrise Heights Phase 1?",
  "How many paid leaves do employees get in a year?",
  "Summarize the Tower B lease",
];
const EXAMPLES = [
  "What is the rent and deposit in the latest lease?",
  "What is the MEP budget per sq ft?",
  "Which units are still available?",
];

// ---------------------------------------------------------------- helpers

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function extension(name) {
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : "";
}

function fileUrl(documentId, page, source) {
  if (documentId == null) return null;
  let url = `/api/documents/${documentId}/file`;
  if (page && extension(source || "") === "pdf") url += `#page=${page}`;
  return url;
}

// A small, safe Markdown: paragraphs, bullet and numbered lists, **bold**, and citations
// [1], [1][2], [1, 3] turned into links to the source. Everything is escaped first.
const CITATION = /\[\s*(?:excerpt\s*)?(\d+(?:\s*[,;]\s*(?:excerpt\s*)?\d+)*)\s*\]/gi;

function inline(text, passages) {
  let html = escapeHtml(text).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  if (passages) {
    html = html.replace(CITATION, (match, numbers) =>
      numbers.match(/\d+/g).map((n) => {
        const p = passages[Number(n) - 1];
        if (!p) return `<span class="cite">${n}</span>`;
        const url = fileUrl(p.document_id, p.page, p.source);
        const title = escapeHtml(p.location);
        return url
          ? `<a class="cite" href="${url}" target="_blank" rel="noopener" title="${title}">${n}</a>`
          : `<span class="cite" title="${title}">${n}</span>`;
      }).join(""));
  }
  return html;
}

function render(text, passages) {
  const out = [];
  let list = null;
  for (const raw of text.replace(/\r/g, "").split("\n")) {
    const line = raw.trim();
    const bullet = line.match(/^(?:[-*•]|\d+[.)])\s+(.*)$/);
    if (bullet) {
      const kind = /^\d/.test(line) ? "ol" : "ul";
      if (!list || list.kind !== kind) {
        if (list) out.push(`</${list.kind}>`);
        list = { kind };
        out.push(`<${kind}>`);
      }
      out.push(`<li>${inline(bullet[1], passages)}</li>`);
      continue;
    }
    if (list) { out.push(`</${list.kind}>`); list = null; }
    if (line) out.push(`<p>${inline(line.replace(/^#+\s*/, ""), passages)}</p>`);
  }
  if (list) out.push(`</${list.kind}>`);
  return out.join("");
}

// Reads a streamed response: one JSON object per line, handed to onEvent as it arrives.
async function stream(url, options, onEvent) {
  const response = await fetch(url, options);
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`;
    try { message = (await response.json()).detail || message; } catch { /* not JSON */ }
    throw new Error(message);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let cut;
    while ((cut = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, cut).trim();
      buffer = buffer.slice(cut + 1);
      if (line) onEvent(JSON.parse(line));
    }
  }
  if (buffer.trim()) onEvent(JSON.parse(buffer));
}

async function getJson(url, options) {
  const response = await fetch(url, options);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || `${response.status} ${response.statusText}`);
  return body;
}

function scrollToEnd() {
  const box = $("messages");
  if (box.scrollHeight - box.scrollTop - box.clientHeight < 160) box.scrollTop = box.scrollHeight;
}

// ---------------------------------------------------------------- status and library

async function loadInfo() {
  try {
    state.info = await getJson("/api/info");
  } catch {
    $("status-text").textContent = "The chatbot is not running";
    $("status").querySelector(".dot").className = "dot bad";
    return;
  }
  const info = state.info;
  $("sample-badge").hidden = !info.sample;
  const dot = $("status").querySelector(".dot");
  if (info.warm_up_error) {
    dot.className = "dot bad";
    $("status-text").textContent = info.warm_up_error;
  } else if (!info.ready) {
    dot.className = "dot";
    $("status-text").textContent = `Loading ${info.chat_model}…`;
    setTimeout(loadInfo, 2000);
  } else {
    dot.className = "dot ok";
    $("status-text").textContent = `Ready · ${info.chat_model}`;
  }
  if (!$("examples").childElementCount) showExamples(info.sample ? SAMPLE_EXAMPLES : EXAMPLES);
}

function showExamples(examples) {
  for (const text of examples) {
    const button = el("button", "", text);
    button.type = "button";
    button.addEventListener("click", () => ask(text));
    $("examples").append(button);
  }
}

async function loadDocuments() {
  try {
    state.documents = await getJson("/api/documents");
  } catch {
    return;
  }
  state.byId = new Map(state.documents.map((d) => [d.id, d]));
  const ok = state.documents.filter((d) => d.status === "ok").length;
  $("doc-count").textContent = String(ok);
  drawDocuments();
}

function drawDocuments() {
  const filter = $("doc-filter").value.trim().toLowerCase();
  const list = $("doc-list");
  list.replaceChildren();
  let folder = null;
  for (const doc of state.documents) {
    if (filter && !doc.path.toLowerCase().includes(filter) && !doc.title.toLowerCase().includes(filter)) continue;
    if (doc.folder !== folder) {
      folder = doc.folder;
      if (folder) list.append(el("li", "folder", folder));
    }
    const item = el("li", doc.status === "ok" ? "" : "failed");
    const button = el("button");
    button.type = "button";
    button.title = doc.status === "ok" ? doc.path : `Could not be read: ${doc.error || ""}`;
    if (state.panelDoc === doc.id) button.classList.add("active");
    button.append(el("span", `ext ${extension(doc.name)}`, extension(doc.name) || "file"), el("span", "name", doc.name));
    button.addEventListener("click", () => openPanel(doc.id));
    item.append(button);
    list.append(item);
  }
  if (!list.childElementCount) {
    list.append(el("li", "folder", filter ? "No document matches." : "No documents yet."));
  }
}

async function watchLibrary() {
  let library;
  try {
    library = await getJson("/api/library");
  } catch {
    return;
  }
  $("library-tools").hidden = !library.uploads;
  $("file-input").accept = library.accept;
  const progress = $("library-progress");
  if (library.running) {
    const last = library.lines[library.lines.length - 1] || "Checking the documents folder…";
    progress.hidden = false;
    progress.innerHTML = `<span class="spinner"></span><span></span>`;
    progress.lastChild.textContent = last.replace(/^\[\d+\/\d+\]\s*/, "");
    setTimeout(watchLibrary, 1500);
  } else {
    progress.hidden = true;
    if (library.runs !== state.libraryRuns) {
      state.libraryRuns = library.runs;
      const failed = library.lines.filter((l) => l.includes("FAILED"));
      if (failed.length) {
        progress.hidden = false;
        progress.textContent = failed[failed.length - 1].replace(/^\[\d+\/\d+\]\s*/, "");
      }
      loadDocuments();
      loadInfo();
    }
  }
}

async function upload(files) {
  const progress = $("library-progress");
  for (const file of files) {
    progress.hidden = false;
    progress.innerHTML = `<span class="spinner"></span><span></span>`;
    progress.lastChild.textContent = `Sending ${file.name}…`;
    try {
      await getJson(`/api/documents/upload?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
    } catch (error) {
      progress.textContent = `${file.name}: ${error.message}`;
      return;
    }
  }
  setTimeout(watchLibrary, 300);
}

// ---------------------------------------------------------------- asking

function setScope(documentId) {
  state.scope = documentId;
  const doc = documentId == null ? null : state.byId.get(documentId);
  $("scope").hidden = !doc;
  if (doc) $("scope-name").textContent = doc.name;
}

function setBusy(controller) {
  state.busy = controller;
  const send = $("send");
  send.textContent = controller ? "Stop" : "Ask";
  send.classList.toggle("stop", Boolean(controller));
}

async function ask(question) {
  question = question.trim();
  if (!question || state.busy) return;
  $("welcome")?.remove();
  $("question").value = "";
  growInput();

  const scoped = state.scope != null ? state.byId.get(state.scope) : null;
  const user = el("div", "msg user");
  user.append(el("div", "bubble", question));
  const bot = el("div", "msg bot");
  const bubble = el("div", "bubble");
  if (scoped) bubble.append(el("div", "scope-note", `In ${scoped.name}`));
  const content = el("div", "content");
  const working = el("div", "working");
  working.innerHTML = `<span class="spinner"></span><span>Searching the documents…</span>`;
  bubble.append(content, working);
  bot.append(bubble);
  $("messages").append(user, bot);
  $("messages").scrollTop = $("messages").scrollHeight;

  const controller = new AbortController();
  setBusy(controller);
  const started = performance.now();
  let passages = [];
  let text = "";
  let phase = "Searching the documents…";
  const ticker = setInterval(() => {
    const seconds = Math.round((performance.now() - started) / 1000);
    working.lastChild.textContent = `${phase} ${seconds} s`;
  }, 500);

  try {
    await stream("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, document_id: state.scope }),
      signal: controller.signal,
    }, (event) => {
      if (event.type === "passages") {
        passages = event.passages;
        phase = passages.length ? `Reading ${passages.length} passages…` : "Searching the documents…";
      } else if (event.type === "text") {
        text += event.text;
        working.hidden = true;
        content.innerHTML = render(text, passages);
        content.classList.add("cursor");
        scrollToEnd();
      } else if (event.type === "answer") {
        finishAnswer(bubble, content, working, event, passages, question);
      } else if (event.type === "error") {
        working.hidden = true;
        content.append(el("p", "error", event.message));
      }
    });
  } catch (error) {
    working.hidden = true;
    content.classList.remove("cursor");
    if (error.name === "AbortError") {
      content.append(el("p", "reason", "Stopped."));
    } else {
      content.append(el("p", "error", `Something went wrong: ${error.message}`));
    }
  } finally {
    clearInterval(ticker);
    setBusy(null);
    $("question").focus();
  }
}

function finishAnswer(bubble, content, working, event, passages, question) {
  working.remove();
  content.classList.remove("cursor");
  content.innerHTML = render(event.text, event.refused ? null : passages);
  if (event.refused) {
    content.classList.add("refused");
    const why = el("div", "reason", `Why: ${event.reason}.`);
    content.append(why);
  }

  if (!event.refused && event.cited.length) {
    const sources = el("div", "sources");
    sources.append(el("div", "sources-title", "Sources"));
    const list = el("ol");
    for (const n of event.cited) {
      const p = passages[n - 1];
      if (!p) continue;
      const item = el("li");
      item.append(el("span", "num", `[${n}]`));
      const url = fileUrl(p.document_id, p.page, p.source);
      const link = el(url ? "a" : "span", "", p.location);
      if (url) { link.href = url; link.target = "_blank"; link.rel = "noopener"; }
      item.append(link);
      if (p.section && !p.location.includes(p.section)) item.append(el("span", "muted", ` · ${p.section}`));
      list.append(item);
    }
    sources.append(list);
    bubble.append(sources);
  }

  if (passages.length) {
    const details = el("details", "passages");
    details.append(el("summary", "", `Passages read (${passages.length})`));
    for (const p of passages) {
      const block = el("div", `passage${event.cited.includes(p.n) ? " cited" : ""}`);
      const section = p.section && !p.location.includes(p.section) ? ` · ${p.section}` : "";
      block.append(el("div", "where", `[${p.n}] ${p.location}${section}`));
      block.append(el("div", "text", p.text));
      details.append(block);
    }
    bubble.append(details);
  }

  const meta = el("div", "meta");
  meta.append(el("span", "", `${Math.round(event.seconds)} s`));
  const up = el("button", "", "👍");
  const down = el("button", "", "👎");
  up.title = "Good answer";
  down.title = "Wrong or unhelpful answer";
  for (const [button, rating] of [[up, 1], [down, -1]]) {
    button.type = "button";
    button.addEventListener("click", async () => {
      try {
        await getJson("/api/feedback", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id: event.id, rating }),
        });
        up.classList.toggle("chosen", rating === 1);
        down.classList.toggle("chosen", rating === -1);
      } catch { /* not important enough to interrupt */ }
    });
  }
  const copy = el("button", "", "Copy");
  copy.type = "button";
  copy.addEventListener("click", () => {
    navigator.clipboard?.writeText(`${question}\n\n${event.text}`);
    copy.textContent = "Copied";
    setTimeout(() => { copy.textContent = "Copy"; }, 1500);
  });
  meta.append(up, down, copy);
  bubble.append(meta);
  scrollToEnd();
}

// ---------------------------------------------------------------- document panel

function openPanel(documentId) {
  const doc = state.byId.get(documentId);
  if (!doc) return;
  state.panelDoc = documentId;
  $("panel").hidden = false;
  $("panel-title").textContent = doc.title !== doc.name.replace(/\.[^.]+$/, "") ? doc.title : doc.name;
  $("panel-folder").textContent = [doc.folder, doc.name].filter(Boolean).join(" / ");
  $("act-open").href = `/api/documents/${doc.id}/file`;
  $("act-download").href = `/api/documents/${doc.id}/text?download=1`;
  for (const id of ["act-ask", "act-summary", "act-text", "act-download"]) $(id).disabled = doc.status !== "ok";
  closeSidebar();
  drawDocuments();
  if (doc.status !== "ok") {
    const body = $("panel-body");
    body.replaceChildren(el("p", "error", "This file could not be read, so it can't be searched or summarized."));
    body.append(el("p", "note", doc.error || ""));
    markAction(null);
    return;
  }
  showSummary(false, !doc.has_summary);
}

function closePanel() {
  $("panel").hidden = true;
  state.panelDoc = null;
  drawDocuments();
}

function markAction(id) {
  for (const button of ["act-summary", "act-text"]) $(button).classList.toggle("on", button === id);
}

async function showSummary(refresh, askFirst) {
  const doc = state.byId.get(state.panelDoc);
  if (!doc) return;
  markAction("act-summary");
  const body = $("panel-body");
  body.replaceChildren();
  if (askFirst && !refresh) {
    body.append(el("p", "note",
      "No summary yet. Making one reads the whole document; on a laptop that takes from under a minute " +
      "to several minutes for a long workbook. It is saved, so next time it opens at once."));
    const start = el("button", "", "Make the summary");
    start.type = "button";
    start.className = "send";
    start.addEventListener("click", () => showSummary(true, false));
    body.append(start);
    return;
  }
  const note = el("p", "note");
  const content = el("div", "content cursor");
  body.append(note, content);
  note.innerHTML = `<span class="spinner"></span> Reading the document…`;
  const started = performance.now();
  let text = "";
  const documentId = doc.id;
  try {
    await stream(`/api/documents/${documentId}/summary?refresh=${refresh ? "true" : "false"}`, { method: "POST" }, (event) => {
      if (state.panelDoc !== documentId) return;
      if (event.type === "progress") {
        note.textContent = `Reading part ${event.part} of ${event.parts}… ${Math.round((performance.now() - started) / 1000)} s`;
      } else if (event.type === "text") {
        if (!text) note.textContent = "Writing the summary…";
        text += event.text;
        content.innerHTML = render(text);
      } else if (event.type === "summary") {
        content.classList.remove("cursor");
        content.innerHTML = render(event.text);
        note.textContent = event.cached
          ? "Summary saved earlier. It covers the whole document."
          : `Summary made in ${Math.round(event.seconds)} s and saved.`;
        const again = el("div", "actions-line");
        const redo = el("button", "", "Make it again");
        redo.type = "button";
        redo.addEventListener("click", () => showSummary(true, false));
        const copy = el("button", "", "Copy");
        copy.type = "button";
        copy.addEventListener("click", () => navigator.clipboard?.writeText(event.text));
        again.append(redo, copy);
        body.append(again);
        doc.has_summary = true;
      } else if (event.type === "error") {
        content.classList.remove("cursor");
        note.replaceChildren(el("span", "error", event.message));
      }
    });
  } catch (error) {
    content.classList.remove("cursor");
    note.replaceChildren(el("span", "error", error.message));
  }
}

async function showText() {
  const doc = state.byId.get(state.panelDoc);
  if (!doc) return;
  markAction("act-text");
  const body = $("panel-body");
  body.replaceChildren(el("p", "note", "Loading…"));
  try {
    const response = await fetch(`/api/documents/${doc.id}/text`);
    if (!response.ok) throw new Error(`${response.status}`);
    const text = await response.text();
    body.replaceChildren(
      el("p", "note", "The text as the chatbot reads it: headings, paragraphs and table rows."),
      el("pre", "doctext", text),
    );
  } catch (error) {
    body.replaceChildren(el("p", "error", `Could not load the text (${error.message}).`));
  }
}

// ---------------------------------------------------------------- page wiring

function growInput() {
  const box = $("question");
  box.style.height = "auto";
  box.style.height = `${Math.min(box.scrollHeight, 200)}px`;
}

function closeSidebar() {
  $("sidebar").classList.remove("open");
}

function wire() {
  $("composer").addEventListener("submit", (e) => {
    e.preventDefault();
    if (state.busy) state.busy.abort();
    else ask($("question").value);
  });
  $("question").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      if (!state.busy) ask($("question").value);
    }
  });
  $("question").addEventListener("input", growInput);
  $("new-chat").addEventListener("click", () => {
    if (state.busy) state.busy.abort();
    location.reload();
  });
  $("doc-filter").addEventListener("input", drawDocuments);
  $("scope-clear").addEventListener("click", () => setScope(null));
  $("panel-close").addEventListener("click", closePanel);
  $("act-ask").addEventListener("click", () => {
    setScope(state.panelDoc);
    $("question").focus();
  });
  $("act-summary").addEventListener("click", () => {
    const doc = state.byId.get(state.panelDoc);
    showSummary(false, doc && !doc.has_summary);
  });
  $("act-text").addEventListener("click", showText);
  $("menu").addEventListener("click", () => $("sidebar").classList.toggle("open"));
  $("scrim").addEventListener("click", closeSidebar);
  $("add-docs").addEventListener("click", () => $("file-input").click());
  $("file-input").addEventListener("change", (e) => {
    upload([...e.target.files]);
    e.target.value = "";
  });
  $("update-library").addEventListener("click", async () => {
    try { await getJson("/api/library/update", { method: "POST" }); } catch { /* shown by watchLibrary */ }
    setTimeout(watchLibrary, 300);
  });

  // Drop files anywhere on the page to add them.
  const hint = el("div", "drop-hint", "Drop files to add them to the library");
  document.body.append(hint);
  let depth = 0;
  window.addEventListener("dragenter", (e) => {
    if (![...e.dataTransfer.types].includes("Files") || $("library-tools").hidden) return;
    depth += 1;
    hint.classList.add("on");
  });
  window.addEventListener("dragleave", () => {
    depth = Math.max(0, depth - 1);
    if (!depth) hint.classList.remove("on");
  });
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => {
    e.preventDefault();
    depth = 0;
    hint.classList.remove("on");
    if (e.dataTransfer.files.length && !$("library-tools").hidden) upload([...e.dataTransfer.files]);
  });
}

wire();
loadInfo();
loadDocuments();
watchLibrary();
$("question").focus();
