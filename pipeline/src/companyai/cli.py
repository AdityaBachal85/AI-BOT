"""Command line: companyai serve | status | ingest | search | ask | summarize | eval | questions | version

Every command takes --sample to work on the practice set in eval/sample/ instead of the
real documents; it has its own index, so the two never mix.
"""

from __future__ import annotations

import csv
import textwrap
import time

import typer

from companyai import __version__, evalset
from companyai.answer import Answer, OllamaChat, check_facts, location
from companyai.answer import answer as make_answer
from companyai.config import Settings, get_settings
from companyai.embedding import OllamaEmbedder, OllamaError
from companyai.evalset import Passage
from companyai.index import Index

app = typer.Typer(add_completion=False, no_args_is_help=True, help="Company AI document chatbot.")

SAMPLE = typer.Option(False, "--sample", help="Use the practice set in eval/sample/ (made-up documents).")


def settings_for(sample: bool) -> Settings:
    settings = get_settings()
    return settings.sample() if sample else settings


def embedder_for(settings: Settings) -> OllamaEmbedder:
    embedder = OllamaEmbedder(settings.ollama_url, settings.embed_model)
    try:
        embedder.check()
    except OllamaError as error:
        typer.echo(f"[FAIL] {error}")
        raise typer.Exit(1) from error
    return embedder


def chat_for(settings: Settings) -> OllamaChat:
    chat = OllamaChat(settings.ollama_url, settings.chat_model, settings.context_length)
    try:
        chat.check()
    except OllamaError as error:
        typer.echo(f"[FAIL] {error}")
        raise typer.Exit(1) from error
    return chat


def answer_question(question: str, settings: Settings, index: Index, embedder, chat) -> Answer:
    return make_answer(
        question,
        index,
        embedder,
        chat,
        company=settings.company_name,
        k=settings.passages,
        min_relevance=settings.min_relevance,
    )


def open_index(settings: Settings, must_exist: bool = True) -> Index:
    if must_exist and not settings.index_file.is_file():
        sample = " --sample" if "sample" in settings.index_file.name else ""
        typer.echo(f"[FAIL] No index yet. Run first:  uv run companyai ingest{sample}")
        raise typer.Exit(1)
    return Index(settings.index_file)


def pages_text(pages) -> str:
    if not pages:
        return ""
    ordered = sorted(pages)
    return f", page {ordered[0]}" if len(ordered) == 1 else f", pages {ordered[0]}-{ordered[-1]}"


@app.command()
def status(sample: bool = SAMPLE) -> None:
    """Check Ollama and the embedding model, and show what the index holds."""
    settings = settings_for(sample)
    embedder_for(settings)
    typer.echo(f"[ OK ] Ollama  {settings.ollama_url}  model {settings.embed_model}")
    if settings.index_file.is_file():
        index = Index(settings.index_file)
        ok, failed, chunks = index.counts()
        index.close()
        mark = "[WARN]" if failed else "[ OK ]"
        typer.echo(
            f"{mark} Index   {settings.index_file}: {ok} documents, {chunks} passages, {failed} failed"
        )
    else:
        typer.echo(f"[WARN] Index   {settings.index_file} does not exist yet: run  uv run companyai ingest")


@app.command()
def ingest(sample: bool = SAMPLE) -> None:
    """Read new and changed documents into the search index; remove deleted ones."""
    from companyai import parsing
    from companyai.ingest import ingest as run_ingest

    settings = settings_for(sample)
    if not settings.docs_dir.is_dir():
        typer.echo(f"[FAIL] Folder not found: {settings.docs_dir}")
        raise typer.Exit(1)
    embedder = embedder_for(settings)
    typer.echo(f"Documents: {settings.docs_dir}")
    typer.echo(f"Index:     {settings.index_file}")
    typer.echo("The first PDF downloads Docling's reading models (a few hundred MB, one time).\n")
    index = open_index(settings, must_exist=False)
    started = time.monotonic()
    try:
        summary = run_ingest(
            settings.docs_dir, index, embedder, parse=parsing.parse_document, report=typer.echo
        )
    except OllamaError as error:
        typer.echo(f"[FAIL] {error}")
        raise typer.Exit(1) from error
    finally:
        index.close()

    typer.echo(
        f"\nAdded {len(summary.added)}, updated {len(summary.updated)}, unchanged {len(summary.unchanged)}, "
        f"removed {len(summary.removed)}, failed {len(summary.failed)}. "
        f"{summary.chunks} passages in the index. ({time.monotonic() - started:.0f} s)"
    )
    for path, error in summary.failed.items():
        typer.echo(f"[FAIL] {path}: {error}")
    if summary.failed:
        typer.echo("Files that failed are skipped until they change. Send the message above to Claude.")


@app.command()
def search(
    question: str = typer.Argument(..., help="The question, in quotes."),
    k: int = typer.Option(5, "-k", help="How many passages to show."),
    sample: bool = SAMPLE,
) -> None:
    """Show the passages the chatbot would read to answer a question."""
    settings = settings_for(sample)
    index = open_index(settings)
    results = index.search(question, embedder_for(settings), k=k)
    index.close()
    if not results:
        typer.echo("Nothing found. Is the index empty? Run: uv run companyai ingest")
        return
    for rank, result in enumerate(results, start=1):
        place = " > ".join(result.headings)
        where = location(result)
        typer.echo(f"\n{rank}. {where}" + (f"  ({place})" if place and place not in where else ""))
        snippet = textwrap.shorten(" ".join(result.text.split()), 400, placeholder=" ...")
        typer.echo(textwrap.indent(textwrap.fill(snippet, 100), "   "))


@app.command()
def ask(
    question: str = typer.Argument(..., help="The question, in quotes."),
    show_passages: bool = typer.Option(False, "--passages", help="Also show the passages the model read."),
    sample: bool = SAMPLE,
) -> None:
    """Answer a question from the documents, with sources."""
    settings = settings_for(sample)
    index = open_index(settings)
    embedder, chat = embedder_for(settings), chat_for(settings)
    typer.echo(f"Thinking ({settings.chat_model}) ...\n")
    try:
        result = answer_question(question, settings, index, embedder, chat)
    except OllamaError as error:
        typer.echo(f"[FAIL] {error}")
        raise typer.Exit(1) from error
    finally:
        index.close()
    print_answer(result, show_passages)
    print_timing(result, chat)


def print_timing(result: Answer, chat: OllamaChat) -> None:
    timing = getattr(chat, "last_timing", None)
    if timing is None:  # refused before asking the model
        return

    def rate(tokens: int, seconds: float) -> str:
        return f"{tokens} tokens, {tokens / seconds:.0f} per second" if seconds else f"{tokens} tokens"

    typer.echo("Where the time went:")
    typer.echo(f"  search and the rest:   {max(0.0, result.seconds - timing.total):5.1f} s")
    typer.echo(f"  loading the model:     {timing.loading:5.1f} s   (only slow if it wasn't loaded yet)")
    typer.echo(
        f"  reading the passages:  {timing.reading:5.1f} s   ({rate(timing.read_tokens, timing.reading)})"
    )
    typer.echo(
        f"  writing the answer:    {timing.writing:5.1f} s   ({rate(timing.written_tokens, timing.writing)})"
    )
    if timing.thinking_chars:
        typer.echo(f"  of which hidden thinking: {timing.thinking_chars} characters")


def print_answer(result: Answer, show_passages: bool = False) -> None:
    typer.echo(result.text)
    if result.refused:
        typer.echo(f"\n(Why: {result.reason}.)")
    else:
        typer.echo("\nSources:")
        for n, passage in result.sources:
            typer.echo(f"  [{n}] {location(passage)}")
    if show_passages:
        typer.echo("\nPassages given to the model:")
        for n, passage in enumerate(result.passages, start=1):
            snippet = textwrap.shorten(" ".join(passage.text.split()), 300, placeholder=" ...")
            typer.echo(f"  [{n}] {location(passage)}  (similarity {passage.similarity:.2f})")
            typer.echo(textwrap.indent(textwrap.fill(snippet, 96), "      "))
    typer.echo(f"\n({result.seconds:.0f} s)")


@app.command("eval")
def evaluate(
    k: int = typer.Option(5, "-k", help="Count a question as found if a correct passage is in the top k."),
    min_hit_rate: float = typer.Option(0.0, help="Fail (exit code 1) below this hit rate, e.g. 0.9."),
    answers: bool = typer.Option(
        False, "--answers", help="Also let the model answer every question (slow) and check the answers."
    ),
    quick: bool = typer.Option(
        False, "--quick", help="With --answers: only every 4th question (about 4 times faster)."
    ),
    min_correct: float = typer.Option(0.0, help="With --answers: fail below this share of correct answers."),
    min_refused: float = typer.Option(
        0.0, help="With --answers: fail below this share of not-in-docs questions refused."
    ),
    sample: bool = SAMPLE,
) -> None:
    """Measure search on the test set (is a correct passage in the top k?) and, with
    --answers, the answers too."""
    settings = settings_for(sample)
    if not settings.questions_file.is_file():
        typer.echo(f"[FAIL] {settings.questions_file} not found. See eval/README.md.")
        raise typer.Exit(1)
    report = evalset.load_file(settings.questions_file, settings.docs_dir)
    if report.errors:
        typer.echo(
            f"[FAIL] The test set has {len(report.errors)} problem(s). Run: uv run companyai questions"
        )
        raise typer.Exit(1)
    index = open_index(settings)
    embedder = embedder_for(settings)
    found: dict[str, list] = {}

    def run(question: str) -> list[Passage]:
        results = index.search(question, embedder, k=k)
        found[question] = results
        return [Passage(r.source, r.pages) for r in results]

    started = time.monotonic()
    score = evalset.score_retrieval(report.questions, run, k=k)
    index.close()

    typer.echo(f"Test set: {settings.questions_file}  ({score.total} answer questions)")
    if score.misses:
        typer.echo(f"\nNot found in the top {k}:")
        for q in score.misses:
            expected = "; ".join(q.sources) + (
                f", pages {','.join(map(str, sorted(q.pages)))}" if q.pages else ""
            )
            got = found[q.question][0] if found[q.question] else None
            typer.echo(f"  {q.id}  {q.question}")
            typer.echo(f"        expected: {expected}")
            if got:
                typer.echo(f"        first result: {got.source}{pages_text(got.pages)}")
            if q.notes:
                typer.echo(f"        note: {q.notes}")
    typer.echo(
        f"\nFound in top {k}: {score.hits}/{score.total} = {score.hit_rate:.0%}    "
        f"first result right: {score.first_rate:.0%}    MRR: {score.mrr:.2f}    "
        f"({time.monotonic() - started:.0f} s)"
    )
    failed = False
    if score.hit_rate < min_hit_rate:
        typer.echo(f"[FAIL] below the required {min_hit_rate:.0%}")
        failed = True
    if answers:
        if quick:
            report.questions = report.questions[::4]
        failed |= evaluate_answers(settings, report, min_correct, min_refused)
    if failed:
        raise typer.Exit(1)


def evaluate_answers(
    settings: Settings, report: evalset.Report, min_correct: float, min_refused: float
) -> bool:
    """Answer every test question; print the results; write them all to a CSV for review.
    Returns True when a required minimum was not met."""
    index = open_index(settings)
    embedder, chat = embedder_for(settings), chat_for(settings)
    out_file = settings.index_file.with_name(settings.index_file.stem.replace("index", "answers") + ".csv")
    total = len(report.questions)
    typer.echo(f"\nAnswering {total} questions with {settings.chat_model} ...")
    rows, started = [], time.monotonic()
    correct, wrongly_refused, missing_facts, refused_ok, answered_bad = [], [], [], [], []
    best: dict[str, list[float]] = {evalset.ANSWER: [], evalset.NOT_IN_DOCS: []}
    try:
        for number, q in enumerate(report.questions, start=1):
            result = answer_question(q.question, settings, index, embedder, chat)
            similarity = max((p.similarity for p in result.passages), default=0.0)
            best[q.type].append(similarity)
            check = check_facts(q.expected_answer, result.text) if q.type == evalset.ANSWER else None
            if q.type == evalset.NOT_IN_DOCS:
                (refused_ok if result.refused else answered_bad).append((q, result, None))
                verdict = "ok: refused" if result.refused else "WRONG: answered"
            elif result.refused:
                wrongly_refused.append((q, result, None))
                verdict = "WRONG: refused"
            elif check.ok:
                correct.append((q, result, check))
                verdict = "ok"
            else:
                missing_facts.append((q, result, check))
                verdict = "CHECK: facts missing"
            typer.echo(f"  [{number}/{total}] {q.id} {verdict}  ({result.seconds:.0f} s)")
            rows.append(
                {
                    "id": q.id,
                    "type": q.type,
                    "question": q.question,
                    "expected_answer": q.expected_answer,
                    "answer": result.text,
                    "verdict": verdict,
                    "missing": "; ".join(check.missing) if check else "",
                    "refused_because": result.reason,
                    "sources": "; ".join(f"[{n}] {location(p)}" for n, p in result.sources),
                    "best_similarity": f"{similarity:.3f}",
                    "seconds": f"{result.seconds:.1f}",
                    "model_reply": result.raw,
                }
            )
    except OllamaError as error:
        typer.echo(f"[FAIL] {error}")
        raise typer.Exit(1) from error
    finally:
        index.close()

    out_file.parent.mkdir(parents=True, exist_ok=True)
    with out_file.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["id"])
        writer.writeheader()
        writer.writerows(rows)

    def show(title: str, items) -> None:
        if not items:
            return
        typer.echo(f"\n{title}:")
        for q, result, check in items:
            typer.echo(f"  {q.id}  {q.question}")
            typer.echo(f"        expected: {q.expected_answer or '(refusal)'}")
            typer.echo("        got:      " + textwrap.shorten(" ".join(result.text.split()), 200))
            if check and check.missing:
                typer.echo(f"        missing:  {'; '.join(check.missing)}")
            elif result.reason:
                typer.echo(f"        why:      {result.reason}")

    show("Answered although NOT in the documents (most serious)", answered_bad)
    show("Refused although the answer IS in the documents", wrongly_refused)
    show("Answered, but expected facts not found (check by hand: may be worded differently)", missing_facts)

    n_answer, n_not = len(report.answerable), len(report.not_in_docs)
    share_correct = len(correct) / n_answer if n_answer else 1.0
    share_refused = len(refused_ok) / n_not if n_not else 1.0
    seconds = time.monotonic() - started
    typer.echo(f"\nAnswers by {settings.chat_model}, gate {settings.min_relevance:.2f}:")
    typer.echo(f"  correct (automatic check):        {len(correct)}/{n_answer} = {share_correct:.0%}")
    typer.echo(f"  refused, but answer in documents: {len(wrongly_refused)}")
    typer.echo(f"  not-in-docs questions refused:    {len(refused_ok)}/{n_not} = {share_refused:.0%}")
    if best[evalset.ANSWER] and best[evalset.NOT_IN_DOCS]:
        typer.echo(
            f"  best-passage similarity:          answer questions lowest {min(best[evalset.ANSWER]):.2f}, "
            f"not-in-docs highest {max(best[evalset.NOT_IN_DOCS]):.2f}"
        )
    typer.echo(f"  time: {seconds:.0f} s, {seconds / max(1, total):.0f} s per question")
    typer.echo(f"  every answer is in {out_file}  (open it in Excel)")

    failed = False
    if share_correct < min_correct:
        typer.echo(f"[FAIL] correct answers below the required {min_correct:.0%}")
        failed = True
    if share_refused < min_refused:
        typer.echo(f"[FAIL] not-in-docs refusals below the required {min_refused:.0%}")
        failed = True
    return failed


@app.command()
def serve(
    host: str = typer.Option(
        "127.0.0.1", help="127.0.0.1: this PC only. 0.0.0.0: also other PCs on the office network."
    ),
    port: int = typer.Option(8000, help="The port in the address, http://127.0.0.1:PORT"),
    open_browser: bool = typer.Option(True, "--open/--no-open", help="Open the browser when ready."),
    sample: bool = SAMPLE,
) -> None:
    """Start the chat screen in the browser."""
    import threading
    import webbrowser

    import uvicorn

    from companyai.web import create_app

    settings = settings_for(sample)
    if not settings.index_file.is_file() and sample:
        typer.echo("[FAIL] No practice index yet. Run first:  uv run companyai ingest --sample")
        raise typer.Exit(1)
    index = open_index(settings, must_exist=False)
    embedder, chat = embedder_for(settings), chat_for(settings)
    shown = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    url = f"http://{shown}:{port}"
    ok, failed, _chunks = index.counts()
    typer.echo(
        f"Documents: {settings.docs_dir}  ({ok} in the index" + (f", {failed} unreadable)" if failed else ")")
    )
    typer.echo(f"Chat model: {settings.chat_model}   search model: {settings.embed_model}")
    typer.echo(f"\nThe chat screen is at  {url}")
    if host != "127.0.0.1":
        typer.echo(
            "Other PCs on the network use this PC's address instead of 127.0.0.1 "
            "(find it with: ipconfig). There is no login yet: anyone who can reach this PC can use it."
        )
    typer.echo("Leave this window open while you use it; Ctrl+C stops it.\n")
    if open_browser:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    try:
        uvicorn.run(create_app(settings, index, embedder, chat), host=host, port=port, log_level="warning")
    finally:
        index.close()


@app.command()
def summarize(
    document: str = typer.Argument(None, help='File name or path, e.g. "Tower A lease.pdf".'),
    all_documents: bool = typer.Option(False, "--all", help="Make the missing summaries of all documents."),
    again: bool = typer.Option(False, "--again", help="Make it again even if one is saved."),
    sample: bool = SAMPLE,
) -> None:
    """Summarize a document (saved for the chat screen). --all makes them in advance."""
    from companyai.summary import summarize as make_summary

    settings = settings_for(sample)
    index = open_index(settings)
    records = {path: r for path, r in index.documents().items() if r.status == "ok"}
    if all_documents:
        targets = sorted(records, key=str.lower)
    elif document:
        wanted = document.replace("\\", "/").lower()
        targets = [p for p in records if p.lower() == wanted or p.lower().rsplit("/", 1)[-1] == wanted]
        if not targets:
            typer.echo(f"[FAIL] No document called {document!r} in the index. See: uv run companyai status")
            raise typer.Exit(1)
    else:
        typer.echo("Name a document, or use --all.")
        raise typer.Exit(1)
    chat = chat_for(settings)
    try:
        for number, path in enumerate(targets, start=1):
            saved = None if again else index.summary(path, chat.name)
            if saved and all_documents:
                typer.echo(f"[{number}/{len(targets)}] {path}: saved already")
                continue
            typer.echo(f"\n[{number}/{len(targets)}] {path}")
            if saved:
                typer.echo(saved)
                continue
            started = time.monotonic()
            title = records[path].title or path
            for kind, value in make_summary(title, index.document_chunks(path), chat, settings.company_name):
                if kind == "progress":
                    typer.echo(f"  reading part {value[0]} of {value[1]} ...")
                elif kind == "summary":
                    index.save_summary(path, chat.name, value)
                    typer.echo(value)
            typer.echo(f"({time.monotonic() - started:.0f} s, saved)")
    except OllamaError as error:
        typer.echo(f"[FAIL] {error}")
        raise typer.Exit(1) from error
    finally:
        index.close()


@app.command()
def questions(sample: bool = SAMPLE) -> None:
    """Check the test set (eval/questions.csv) against the documents in company-docs."""
    settings = settings_for(sample)
    path, docs_dir = settings.questions_file, settings.docs_dir
    if not path.is_file():
        typer.echo(f"[FAIL] {path} not found.")
        typer.echo("Create it from the example (in the repository folder):")
        typer.echo("  Windows:      copy eval\\questions.example.csv eval\\questions.csv")
        typer.echo("  Mac / Linux:  cp eval/questions.example.csv eval/questions.csv")
        raise typer.Exit(1)

    report = evalset.load_file(path, docs_dir)
    typer.echo(f"Test set:  {path}")
    typer.echo(f"Documents: {docs_dir}  ({len(report.documents)} files)\n")
    for error in report.errors:
        typer.echo(f"[FAIL] {error}")
    for warning in report.warnings:
        typer.echo(f"[WARN] {warning}")
    if report.errors or report.warnings:
        typer.echo("")

    typer.echo(
        f"Usable questions: {len(report.answerable)} {evalset.ANSWER}, "
        f"{len(report.not_in_docs)} {evalset.NOT_IN_DOCS}"
    )
    per_document = report.per_document()
    if per_document:
        typer.echo("\nQuestions per document:")
        for document, count in sorted(per_document.items(), key=lambda item: (-item[1], item[0].lower())):
            typer.echo(f"  {count:3}  {document}")
    unused = report.unused_documents()
    if unused and report.documents:
        typer.echo(f"\nDocuments with no questions yet ({len(unused)}):")
        for document in unused:
            typer.echo(f"       {document}")

    if not report.documents:
        typer.echo("\nCopy the documents into that folder (sub-folders are fine), then run this again.")
        raise typer.Exit(1)
    if report.errors:
        typer.echo(f"\n{len(report.errors)} problem(s) to fix. Fix them in Excel, then save as CSV UTF-8.")
        raise typer.Exit(1)
    typer.echo("\nNo errors." + (" See the warnings above." if report.warnings else ""))


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)


if __name__ == "__main__":
    app()
