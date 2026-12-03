"""Command line: companyai status | ingest | search | eval | questions | version

Every command takes --sample to work on the practice set in eval/sample/ instead of the
real documents; it has its own index, so the two never mix.
"""

from __future__ import annotations

import textwrap
import time

import typer

from companyai import __version__, evalset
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
        typer.echo(f"\n{rank}. {result.source}{pages_text(result.pages)}" + (f"  ({place})" if place else ""))
        snippet = textwrap.shorten(" ".join(result.text.split()), 400, placeholder=" ...")
        typer.echo(textwrap.indent(textwrap.fill(snippet, 100), "   "))


@app.command("eval")
def evaluate(
    k: int = typer.Option(5, "-k", help="Count a question as found if a correct passage is in the top k."),
    min_hit_rate: float = typer.Option(0.0, help="Fail (exit code 1) below this hit rate, e.g. 0.9."),
    sample: bool = SAMPLE,
) -> None:
    """Measure search on the test set: is a correct passage in the top k?"""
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
    if score.hit_rate < min_hit_rate:
        typer.echo(f"[FAIL] below the required {min_hit_rate:.0%}")
        raise typer.Exit(1)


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
