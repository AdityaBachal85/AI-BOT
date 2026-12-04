"""Summaries and clean text of whole documents.

A short document is summarized in one call. A long one is read in parts of about 2,500
words: the model takes notes on each part, then writes the summary from the notes. Pages
are kept as "(page N)" so the summary says where each point comes from. Summaries are
saved in the index and reused until the document or the model changes.

On a laptop without a graphics card a summary takes from under a minute (a few pages) to
several minutes (a long lease); `companyai summarize --all` makes them all in advance.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence

from companyai.answer import Chat, StreamingChat, visible

PART_WORDS = 2500  # fits the model's 8192-token window with room for the reply

Chunks = Sequence[tuple[tuple[str, ...], frozenset[int], str]]

RULES = """Rules:
1. Use ONLY the text given. Never add outside knowledge, guesses or advice.
2. Keep names, numbers, amounts and dates exactly as written.
3. After each point, give its page in brackets, like (page 3), when the text shows the page.
4. Reply in English."""

SUMMARY_PROMPT = (
    """You summarize company documents of {company} for its staff.

Write a summary of the document below in 5 to 10 short bullet points ("- "), most important
first: what it is, who is involved, key dates and periods, amounts, obligations, conditions
and anything unusual. Start with one line saying what the document is.

"""
    + RULES
)

NOTES_PROMPT = (
    """You take notes on one part of a longer company document of {company}.

List the key facts in this part as short bullet points ("- "): names, dates, amounts,
obligations, conditions. Skip anything unimportant. If the part has no key facts, reply "- (none)".

"""
    + RULES
)

COMBINE_PROMPT = (
    """You summarize company documents of {company} for its staff.

Below are notes taken on each part of one document. Write the summary of the whole document
in 5 to 10 short bullet points ("- "), most important first. Start with one line saying
what the document is. Keep the (page N) references from the notes.

"""
    + RULES
)


def words(text: str) -> int:
    return len(text.split())


def page_label(pages: frozenset[int]) -> str:
    ordered = sorted(pages)
    if not ordered:
        return ""
    if len(ordered) == 1:
        return f"[page {ordered[0]}] "
    return f"[pages {ordered[0]}-{ordered[-1]}] "


def parts(chunks: Chunks, limit: int | None = None) -> list[str]:
    """The document as text with page labels, cut into parts of at most `limit` words."""
    limit = limit or PART_WORDS
    out: list[str] = []
    current: list[str] = []
    size = 0
    for headings, pages, text in chunks:
        section = f"({' > '.join(headings)}) " if headings else ""
        piece = f"{page_label(pages)}{section}{text.strip()}"
        if current and size + words(piece) > limit:
            out.append("\n\n".join(current))
            current, size = [], 0
        current.append(piece)
        size += words(piece)
    if current:
        out.append("\n\n".join(current))
    return out


def summarize(
    title: str, chunks: Chunks, chat: StreamingChat, company: str = "our company"
) -> Iterator[tuple[str, object]]:
    """Yields ("progress", (part, parts)) while taking notes on a long document,
    ("text", piece) while the summary is written and ("summary", text) at the end."""
    sections = parts(chunks)
    if not sections:
        yield "summary", "This document has no text."
        return
    if len(sections) == 1:
        system, source = SUMMARY_PROMPT, sections[0]
    else:
        notes_list: list[str] = []
        for event in take_notes(sections, chat, company):
            if event[0] == "progress":
                yield event
            else:
                notes_list = event[1]
        system, source = COMBINE_PROMPT, "\n\n".join(notes_list)
    raw, shown = "", ""
    prompt = f"Document: {title}\n\n{source}"
    for piece in chat.stream(system.format(company=company), prompt):
        raw += piece
        now = visible(raw)
        if now.startswith(shown) and len(now) > len(shown):
            yield "text", now[len(shown) :]
            shown = now
    yield "summary", (visible(raw) or raw).strip()


def take_notes(sections: list[str], chat: Chat, company: str) -> Iterator[tuple[str, object]]:
    """Notes on each part; if the notes are still too long for one call, notes on the notes."""
    system = NOTES_PROMPT.format(company=company)
    total = len(sections)
    notes = []
    for number, section in enumerate(sections, start=1):
        yield "progress", (number, total)
        notes.append(f"Notes on part {number}:\n" + chat.complete(system, section).strip())
    while words("\n\n".join(notes)) > PART_WORDS and len(notes) > 1:
        grouped = parts([((), frozenset(), note) for note in notes])
        if len(grouped) >= len(notes):  # can't shrink further
            break
        notes = [chat.complete(system, group).strip() for group in grouped]
    yield "notes", notes


def document_markdown(title: str, chunks: Chunks) -> str:
    """The clean text of a document as read by Docling, with its headings: for reading,
    copying and downloading."""
    lines = [f"# {title}", ""]
    previous: tuple[str, ...] = ()
    for headings, _pages, text in chunks:
        if headings != previous:
            same = 0
            while same < min(len(headings), len(previous)) and headings[same] == previous[same]:
                same += 1
            for depth in range(same, len(headings)):
                lines += [f"{'#' * min(depth + 2, 6)} {headings[depth]}", ""]
            previous = headings
        lines += [text.strip(), ""]
    return "\n".join(lines).rstrip() + "\n"
