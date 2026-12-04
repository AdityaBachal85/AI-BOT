from __future__ import annotations

from pathlib import Path

import pytest

from companyai import chunking
from companyai.index import Index
from companyai.ingest import document_name, ingest, pipeline_id, title_of
from companyai.parsing import HEADING, TEXT, Block, ParseError


class FakeParser:
    """Reads the file's text: one heading line, then paragraphs. "BROKEN" fails."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, path: Path) -> list[Block]:
        self.calls.append(path.name)
        text = path.read_text()
        if "BROKEN" in text:
            raise ParseError("no text found")
        heading, *paragraphs = text.split("\n")
        return [Block(HEADING, heading, 1)] + [Block(TEXT, p, 1) for p in paragraphs if p]


@pytest.fixture
def setup(tmp_path, fake_embedder):
    docs = tmp_path / "company-docs"
    (docs / "Leases").mkdir(parents=True)
    (docs / "Leases" / "Tower A lease.pdf").write_text("Agreement\nRent is ₹1,85,000 per month.")
    (docs / "Leave policy.docx").write_text("Leave Policy\n24 paid leaves a year.")
    (docs / "_README.md").write_text("ignored")
    index = Index(tmp_path / "index.db")
    yield docs, index, fake_embedder, FakeParser()
    index.close()


def test_first_run_reads_everything(setup):
    docs, index, embedder, parse = setup
    lines = []
    summary = ingest(docs, index, embedder, parse=parse, report=lines.append)
    assert summary.added == ["Leases/Tower A lease.pdf", "Leave policy.docx"]
    assert summary.chunks == 2
    assert sorted(parse.calls) == ["Leave policy.docx", "Tower A lease.pdf"]
    assert index.counts() == (2, 0, 2)
    assert lines[0] == "[1/2] reading Leases/Tower A lease.pdf ..."
    assert "1 passages" in lines[1]
    # The document name is part of what is embedded and searched.
    assert embedder.calls[0] == ["Leases/Tower A lease > Agreement\nRent is ₹1,85,000 per month."]
    assert index.documents()["Leases/Tower A lease.pdf"].title == "Agreement"


def test_second_run_skips_unchanged_files(setup):
    docs, index, embedder, parse = setup
    ingest(docs, index, embedder, parse=parse)
    parse.calls.clear()
    summary = ingest(docs, index, embedder, parse=parse)
    assert parse.calls == []
    assert summary.unchanged == ["Leases/Tower A lease.pdf", "Leave policy.docx"]
    assert summary.chunks == 2


def test_changed_file_is_read_again_and_deleted_file_removed(setup):
    docs, index, embedder, parse = setup
    ingest(docs, index, embedder, parse=parse)
    parse.calls.clear()
    (docs / "Leave policy.docx").write_text("Leave Policy\n30 paid leaves a year.\nSick leave 8 days.")
    (docs / "Leases" / "Tower A lease.pdf").unlink()
    lines = []
    summary = ingest(docs, index, embedder, parse=parse, report=lines.append)
    assert parse.calls == ["Leave policy.docx"]
    assert summary.updated == ["Leave policy.docx"]
    assert summary.removed == ["Leases/Tower A lease.pdf"]
    assert "removed    Leases/Tower A lease.pdf" in lines
    assert index.counts() == (1, 0, 1)
    assert "30 paid leaves" in index.search("paid leaves", embedder)[0].text


def test_failed_file_is_recorded_and_not_retried_until_it_changes(setup):
    docs, index, embedder, parse = setup
    (docs / "scan.pdf").write_text("BROKEN")
    summary = ingest(docs, index, embedder, parse=parse)
    assert summary.failed == {"scan.pdf": "no text found"}
    assert len(summary.added) == 2
    parse.calls.clear()
    summary = ingest(docs, index, embedder, parse=parse)
    assert parse.calls == []
    assert summary.failed == {"scan.pdf": "no text found"}
    (docs / "scan.pdf").write_text("Site report\nSlab up to the 24th floor.")
    summary = ingest(docs, index, embedder, parse=parse)
    assert summary.failed == {}
    assert summary.updated == ["scan.pdf"]


def test_new_embedding_model_or_chunker_reads_everything_again(setup, monkeypatch):
    docs, index, embedder, parse = setup
    ingest(docs, index, embedder, parse=parse)
    parse.calls.clear()
    monkeypatch.setattr(chunking, "VERSION", chunking.VERSION + 1)
    summary = ingest(docs, index, embedder, parse=parse)
    assert len(parse.calls) == 2
    assert len(summary.updated) == 2


def test_helpers(fake_embedder):
    assert document_name("Leases/Tower A lease.pdf") == "Leases/Tower A lease"
    assert title_of([Block(TEXT, "x"), Block(HEADING, "Agreement")], "a/b.pdf") == "Agreement"
    assert title_of([Block(TEXT, "x")], "a/b c.pdf") == "b c"
    assert pipeline_id(fake_embedder).startswith(f"embed=fake-embed;chunker={chunking.VERSION};docling=")


def test_a_spreadsheet_is_titled_by_its_file_name_not_its_first_sheet():
    from companyai.ingest import title_of
    from companyai.parsing import HEADING, Block

    blocks = [Block(HEADING, "Work Status"), Block(HEADING, "Cost Sheet")]
    assert title_of(blocks, "TDD/Sunrise Heights TDD.xlsx") == "Sunrise Heights TDD"
    assert title_of(blocks, "Leases/Tower A lease.pdf") == "Work Status"
