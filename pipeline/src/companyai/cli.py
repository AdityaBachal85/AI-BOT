"""Command line: companyai check | init | questions | version"""

from __future__ import annotations

import typer

from companyai import __version__, evalset
from companyai.checks import init_storage, run_checks
from companyai.config import get_settings

app = typer.Typer(add_completion=False, no_args_is_help=True, help="Company AI document pipeline.")


@app.command()
def check() -> None:
    """Check that PostgreSQL, Qdrant and S3 storage are reachable."""
    results = run_checks(get_settings())
    for result in results:
        mark = "[ OK ]" if result.ok else "[FAIL]"
        typer.echo(f"{mark} {result.name}  {result.detail}")
    if not all(result.ok for result in results):
        typer.echo("\nSome services are not ready. See pipeline/README.md > Troubleshooting.")
        raise typer.Exit(1)
    typer.echo("\nAll services are ready.")


@app.command()
def init() -> None:
    """Create the storage bucket the pipeline uses. Safe to run again."""
    settings = get_settings()
    missing = settings.missing_secrets()
    if missing:
        typer.echo(f"[FAIL] not set in .env: {', '.join(missing)}")
        raise typer.Exit(1)
    for line in init_storage(settings):
        typer.echo(f"[ OK ] {line}")


@app.command()
def questions(
    sample: bool = typer.Option(
        False, "--sample", help="Use the practice set in eval/sample/ (made-up documents and questions)."
    ),
) -> None:
    """Check the test set (eval/questions.csv) against the documents in company-docs."""
    settings = get_settings()
    path, docs_dir = settings.questions_file, settings.docs_dir
    if sample:
        path, docs_dir = evalset.sample_paths(settings.questions_file)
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
    """Print the pipeline version."""
    typer.echo(__version__)


if __name__ == "__main__":
    app()
