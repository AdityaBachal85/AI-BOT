"""Docling reads Word and Excel without downloading models, so those run as unit tests.
PDFs (layout, tables, OCR) need the models: see test_integration.py."""

from __future__ import annotations

import pytest
from conftest import SAMPLE_DOCS

from companyai.parsing import HEADING, TABLE, TEXT, ParseError, parse_document, table_lines, tidy_number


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


@pytest.mark.parametrize(
    ("cell", "tidy"),
    [
        ("612.3456789012345", "612.35"),
        ("1338.3100000000002", "1338.31"),
        ("70.44000000000001", "70.44"),
        ("0.08680000001", "0.0868"),
        ("12.5", "12.5"),
        ("12,220,000", "12,220,000"),
        ("2.000", "2"),
        ("Unit 1.2345", "Unit 1.2345"),
    ],
)
def test_long_decimals_are_rounded(cell, tidy):
    assert tidy_number(cell) == tidy


def test_header_must_be_words_not_figures_or_a_merged_title():
    # A row of figures is data, not column names.
    header, lines = table_lines([["Core Roof", "612.3457", "0%", "NA"], ["Terrace", "1015.5", "0%", "0%"]])
    assert header == "" and lines[0] == "Core Roof | 612.35 | 0% | NA"
    # A bill of quantities item: number, description, unit, quantity.
    header, _ = table_lines([["6.4.1", "Slab waterproofing", "Sqm", "1500.25"], ["a", "50mm", "Nos", "28"]])
    assert header == ""
    # A title merged across the row repeats in every cell; the real header is below it.
    header, lines = table_lines(
        [
            ["Detailed cost sheet", "Detailed cost sheet", "Detailed cost sheet"],
            ["Sr. No", "Description", "Total Cost"],
            ["1", "Site fencing", "0.2511"],
        ]
    )
    assert header == "Sr. No | Description | Total Cost"
    assert lines == [
        "Detailed cost sheet | Detailed cost sheet | Detailed cost sheet",
        "Sr. No: 1; Description: Site fencing; Total Cost: 0.2511",
    ]


def make_workbook(path, sheets):
    from openpyxl import Workbook

    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    book.save(path)


def test_workbook_sheet_names_become_headings(tmp_path):
    path = tmp_path / "MEP Budget.xlsx"
    make_workbook(
        path,
        {
            "Summary": [["Particulars", "Budget in Rs. Cr."], ["Electrical system", 3.2512345678]],
            "Electrical": [["Item", "Amount"], ["Lightning arrestor", 350000]],
        },
    )
    blocks = parse_document(path)
    assert [(b.kind, b.text) for b in blocks if b.kind == HEADING] == [
        (HEADING, "Summary"),
        (HEADING, "Electrical"),
    ]
    tables = [b.text for b in blocks if b.kind == TABLE]
    assert tables == [
        "Particulars: Electrical system; Budget in Rs. Cr.: 3.25",
        "Item: Lightning arrestor; Amount: 350000",
    ]


def test_workbook_with_a_broken_print_area_is_read(tmp_path):
    import zipfile

    good = tmp_path / "good.xlsx"
    make_workbook(good, {"Rates": [["Item", "Rate"], ["Vitrified tiles", 55]]})
    broken = tmp_path / "Electrical budget.xlsx"
    with zipfile.ZipFile(good) as source, zipfile.ZipFile(broken, "w") as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "xl/workbook.xml":
                names = (
                    '<definedNames><definedName name="_xlnm.Print_Area" localSheetId="0">#N/A</definedName>'
                )
                names += '<definedName name="Old">#REF!</definedName></definedNames>'
                data = data.decode().replace("</sheets>", "</sheets>" + names).encode()
            target.writestr(item, data)
    before = broken.read_bytes()
    blocks = parse_document(broken)
    assert any(b.kind == TABLE and "Item: Vitrified tiles; Rate: 55" in b.text for b in blocks)
    assert broken.read_bytes() == before  # the original is never changed
