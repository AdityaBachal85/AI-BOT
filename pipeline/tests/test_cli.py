from __future__ import annotations

from typer.testing import CliRunner

from companyai import __version__, cli
from companyai.config import Settings

runner = CliRunner()


def test_version():
    result = runner.invoke(cli.app, ["version"])
    assert result.exit_code == 0
    assert result.output.strip() == __version__


def test_check_fails_with_exit_code_1_when_secrets_missing(monkeypatch):
    monkeypatch.setattr(cli, "get_settings", lambda: Settings(_env_file=None))
    result = runner.invoke(cli.app, ["check"])
    assert result.exit_code == 1
    assert "[FAIL] Settings" in result.output
    assert "QDRANT_API_KEY" in result.output


def test_check_and_init_against_s3(monkeypatch, s3_settings):
    monkeypatch.setattr(cli, "get_settings", lambda: s3_settings)
    result = runner.invoke(cli.app, ["init"])
    assert result.exit_code == 0, result.output
    assert "[ OK ] S3 bucket" in result.output

    result = runner.invoke(cli.app, ["check"])
    # PostgreSQL and Qdrant are not running in unit tests, S3 is.
    assert result.exit_code == 1
    assert (
        f"[ OK ] S3 storage  {s3_settings.s3_endpoint}  bucket '{s3_settings.s3_bucket}' ready"
        in result.output
    )
