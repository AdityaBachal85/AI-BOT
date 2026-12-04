from __future__ import annotations

import pytest
from typer.testing import CliRunner

from companyai import __version__, cli, parsing
from companyai.answer import Timing
from companyai.config import Settings
from companyai.embedding import OllamaError
from companyai.parsing import HEADING, TEXT, Block

runner = CliRunner()


def test_version():
    result = runner.invoke(cli.app, ["version"])
    assert result.exit_code == 0
    assert result.output.strip() == __version__


@pytest.fixture
def workspace(tmp_path, monkeypatch, fake_embedder):
    """A repository with two documents, the questions about them, and a fake Ollama."""
    docs = tmp_path / "company-docs"
    docs.mkdir()
    (docs / "Tower A lease.pdf").write_text("Licence fee\nThe licence fee is ₹1,85,000 per month.")
    (docs / "Leave policy.docx").write_text("Leave\nEmployees get 24 paid leaves a year.")
    (tmp_path / "eval").mkdir()
    (tmp_path / "eval" / "questions.csv").write_text(
        "id,type,question,expected_answer,source,pages,notes\n"
        'Q1,answer,What is the licence fee?,"₹1,85,000",Tower A lease.pdf,1,\n'
        "Q2,answer,How many paid leaves?,24,Leave policy.docx,,\n"
        "Q3,answer,Who is the licensee?,Nirmal,Tower A lease.pdf,4,\n"
        "Q4,not-in-docs,What is the repo rate?,,,,\n",
        encoding="utf-8",
    )
    settings = Settings(_env_file=None).resolved(tmp_path)
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(cli, "embedder_for", lambda s: fake_embedder)

    def parse(path):
        heading, text = path.read_text().split("\n", 1)
        return [Block(HEADING, heading, 1), Block(TEXT, text, 1 if path.suffix == ".pdf" else None)]

    monkeypatch.setattr(parsing, "parse_document", parse)
    return settings


def test_ingest_search_eval(workspace):
    result = runner.invoke(cli.app, ["ingest"])
    assert result.exit_code == 0, result.output
    assert "Added 2, updated 0, unchanged 0, removed 0, failed 0. 2 passages in the index." in result.output
    assert workspace.index_file.is_file()

    result = runner.invoke(cli.app, ["ingest"])
    assert "Added 0, updated 0, unchanged 2" in result.output

    result = runner.invoke(cli.app, ["search", "licence fee per month", "-k", "1"])
    assert result.exit_code == 0, result.output
    assert "1. Tower A lease.pdf, page 1  (Licence fee)" in result.output
    assert "₹1,85,000" in result.output

    result = runner.invoke(cli.app, ["eval", "-k", "1"])
    assert result.exit_code == 0, result.output
    assert "(3 answer questions)" in result.output
    assert "Q3  Who is the licensee?" in result.output  # page 4 doesn't exist: a miss
    assert "expected: Tower A lease.pdf, pages 4" in result.output
    assert "Found in top 1: 2/3 = 67%    first result right: 67%" in result.output

    result = runner.invoke(cli.app, ["eval", "-k", "1", "--min-hit-rate", "0.9"])
    assert result.exit_code == 1
    assert "[FAIL] below the required 90%" in result.output


def test_search_and_eval_need_an_index(workspace):
    for command in (["search", "rent"], ["eval"]):
        result = runner.invoke(cli.app, command)
        assert result.exit_code == 1
        assert "No index yet. Run first:  uv run companyai ingest" in result.output


def test_sample_uses_its_own_index(workspace):
    result = runner.invoke(cli.app, ["search", "rent", "--sample"])
    assert "uv run companyai ingest --sample" in result.output


def test_ingest_reports_failed_files(workspace, monkeypatch):
    def parse(path):
        raise parsing.ParseError("no text found")

    monkeypatch.setattr(parsing, "parse_document", parse)
    result = runner.invoke(cli.app, ["ingest"])
    assert result.exit_code == 0
    assert "failed 2" in result.output
    assert "[FAIL] Leave policy.docx: no text found" in result.output


def test_ollama_problems_are_explained(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "get_settings", lambda: Settings(_env_file=None).resolved(tmp_path))

    class Down:
        def __init__(self, *args):
            pass

        def check(self):
            raise OllamaError("Ollama is not reachable at http://127.0.0.1:11434. Start the Ollama app")

    monkeypatch.setattr(cli, "OllamaEmbedder", Down)
    result = runner.invoke(cli.app, ["status"])
    assert result.exit_code == 1
    assert "[FAIL] Ollama is not reachable" in result.output


def test_status(workspace):
    runner.invoke(cli.app, ["ingest"])
    result = runner.invoke(cli.app, ["status"])
    assert result.exit_code == 0, result.output
    assert "[ OK ] Ollama" in result.output
    assert "2 documents, 2 passages, 0 failed" in result.output


class FakeChat:
    name = "fake-chat"
    last_timing = Timing(
        total=20.0, loading=0.5, reading=15.0, read_tokens=3000, writing=4.5, written_tokens=45
    )

    def complete(self, system: str, user: str) -> str:
        if "licence fee" in user.split("Question:")[-1]:
            return "The licence fee is ₹1,85,000 per month [1]."
        if "paid leaves" in user.split("Question:")[-1]:
            return "Employees get 24 paid leaves a year [1]."
        return "NOT_FOUND"


@pytest.fixture
def with_chat(workspace, monkeypatch):
    monkeypatch.setattr(cli, "chat_for", lambda s: FakeChat())
    runner.invoke(cli.app, ["ingest"])
    return workspace


def test_ask_answers_with_sources(with_chat):
    result = runner.invoke(cli.app, ["ask", "What is the licence fee?", "--passages"])
    assert result.exit_code == 0, result.output
    assert "The licence fee is ₹1,85,000 per month [1]." in result.output
    assert "Sources:\n  [1] Tower A lease.pdf, page 1" in result.output
    assert "Passages given to the model:" in result.output
    assert "reading the passages:   15.0 s   (3000 tokens, 200 per second)" in result.output
    assert "writing the answer:      4.5 s   (45 tokens, 10 per second)" in result.output
    assert "hidden thinking" not in result.output


def test_ask_refusal_explains_why(with_chat):
    result = runner.invoke(cli.app, ["ask", "What is the repo rate?"])
    assert result.exit_code == 0, result.output
    assert "I couldn't find this in the documents." in result.output
    assert "(Why: the model found no answer in the passages.)" in result.output


def test_eval_answers(with_chat):
    result = runner.invoke(cli.app, ["eval", "--answers", "--min-correct", "0.6", "--min-refused", "1"])
    assert result.exit_code == 0, result.output
    assert "Answering 4 questions with gemma4:e2b" in result.output
    assert "correct (automatic check):        2/3 = 67%" in result.output
    assert "not-in-docs questions refused:    1/1 = 100%" in result.output
    assert "Refused although the answer IS in the documents:\n  Q3  Who is the licensee?" in result.output
    answers_file = with_chat.index_file.with_name("answers.csv")
    assert f"every answer is in {answers_file}" in result.output
    text = answers_file.read_text(encoding="utf-8-sig")
    assert text.startswith("id,type,question,expected_answer,answer,verdict")
    assert "Q1,answer,What is the licence fee?" in text

    result = runner.invoke(cli.app, ["eval", "--answers", "--min-correct", "0.9"])
    assert result.exit_code == 1
    assert "[FAIL] correct answers below the required 90%" in result.output


def test_eval_answers_quick_takes_every_4th_question(with_chat):
    result = runner.invoke(cli.app, ["eval", "--answers", "--quick"])
    assert result.exit_code == 0, result.output
    assert "Answering 1 questions" in result.output
    assert "correct (automatic check):        1/1 = 100%" in result.output


class SummaryChat(FakeChat):
    def stream(self, system: str, user: str):
        yield "- A lease of Unit 504 (page 1)"


def test_summarize_one_and_all(workspace, monkeypatch):
    monkeypatch.setattr(cli, "chat_for", lambda s: SummaryChat())
    runner.invoke(cli.app, ["ingest"])
    result = runner.invoke(cli.app, ["summarize", "tower a lease.pdf"])
    assert result.exit_code == 0, result.output
    assert "- A lease of Unit 504 (page 1)" in result.output and "saved)" in result.output
    result = runner.invoke(cli.app, ["summarize", "--all"])
    assert "Tower A lease.pdf: saved already" in result.output
    assert "[1/2] Leave policy.docx" in result.output
    result = runner.invoke(cli.app, ["summarize", "nothing.pdf"])
    assert result.exit_code == 1 and "No document called" in result.output


def test_serve_starts_the_chat_screen(workspace, monkeypatch):
    import uvicorn

    started = {}
    monkeypatch.setattr(cli, "chat_for", lambda s: SummaryChat())
    monkeypatch.setattr(
        uvicorn, "run", lambda app, host, port, log_level: started.update(host=host, port=port)
    )
    runner.invoke(cli.app, ["ingest"])
    result = runner.invoke(cli.app, ["serve", "--no-open", "--port", "8123"])
    assert result.exit_code == 0, result.output
    assert started == {"host": "127.0.0.1", "port": 8123}
    assert "The chat screen is at  http://127.0.0.1:8123" in result.output
    assert "2 in the index" in result.output
    result = runner.invoke(cli.app, ["serve", "--no-open", "--host", "0.0.0.0"])
    assert "There is no login yet" in result.output
