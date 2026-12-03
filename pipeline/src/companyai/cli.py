"""Command line: companyai check | init | version"""

from __future__ import annotations

import typer

from companyai import __version__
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
def version() -> None:
    """Print the pipeline version."""
    typer.echo(__version__)


if __name__ == "__main__":
    app()
