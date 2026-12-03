"""Docling reads Word and Excel without downloading models, so those run as unit tests.
PDFs (layout, tables, OCR) need the models: see test_integration.py."""

from __future__ import annotations

import pytest
from conftest import SAMPLE_DOCS

from companyai.parsing import HEADING, TABLE, TEXT, ParseError, parse_document, table_lines


def test_table_lines_use_the_header_row_and_keep_title_rows():
    grid = [
        ["SAMPLE - price list", "", "", ""],
        ["Unit", "Type", "Price (₹)", "Status"],
        ["1204", "2 BHK", "12,220,000", "Available"],
        ["803", "1 BHK", "", "Sold"],
        ["", "", "", ""],
    ]
    header, lines = table_lines(grid)
    assert header == "Unit | Type | Price (₹) | Status"
    assert lines == [
        "SAMPLE - price list",
        "Unit: 1204; Type: 2 BHK; Price (₹): 12,220,000; Status: Available",
        "Unit: 803; Type: 1 BHK; Status: Sold",
    ]


def test_table_lines_without_a_header_join_cells():
    header, lines = table_lines([["a", "", ""], ["b", "", "c"]])
    assert header == ""
    assert lines == ["a", "b | c"]


def test_table_lines_empty_header_cells_get_names_and_whitespace_is_tidied():
    header, lines = table_lines([["Year", "", "Fee"], ["1", "x", "₹1,85,000\n per month"], ["2", "y", "z"]])
    assert header == "Year | Column 2 | Fee"
    assert lines[0] == "Year: 1; Column 2: x; Fee: ₹1,85,000 per month"


def test_table_lines_empty():
    assert table_lines([]) == ("", [])


def test_word_document_headings_and_paragraphs():
    blocks = parse_document(SAMPLE_DOCS / "HR" / "Leave policy.docx")
    headings = [(b.text, b.level) for b in blocks if b.kind == HEADING]
    assert ("Leave Policy", 1) in headings
    assert ("Sick leave", 2) in headings
    texts = [b.text for b in blocks if b.kind == TEXT]
    assert "Maternity leave: 26 weeks. Paternity leave: 10 working days." in texts
    assert all(b.page is None for b in blocks)


def test_excel_rows_become_column_value_lines():
    blocks = parse_document(SAMPLE_DOCS / "Sales" / "Sunrise Heights inventory.xlsx")
    tables = [b for b in blocks if b.kind == TABLE]
    assert len(tables) == 1
    table = tables[0]
    assert table.header == "Unit | Floor | Type | Carpet area (sq ft) | Price (₹) | Status"
    lines = table.text.split("\n")
    assert lines[0].startswith("SAMPLE DOCUMENT")
    assert any(line.startswith("Unit: 1204; Floor: 12; Type: 2 BHK;") for line in lines)
    assert len(lines) == 1 + 14 * 4


def test_unreadable_file_raises_parse_error(tmp_path):
    broken = tmp_path / "broken.docx"
    broken.write_bytes(b"not really a word file")
    with pytest.raises(ParseError):
        parse_document(broken)


def test_model_download_warnings_are_silenced(monkeypatch):
    import logging
    import os

    from companyai.parsing import quiet_model_downloads

    monkeypatch.delenv("HF_HUB_DISABLE_SYMLINKS_WARNING", raising=False)
    quiet_model_downloads()
    assert os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] == "1"
    assert logging.getLogger("huggingface_hub").level == logging.ERROR
