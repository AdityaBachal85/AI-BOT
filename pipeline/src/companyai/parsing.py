"""Reading documents with Docling: PDF (with OCR for scanned pages), Word, Excel, PowerPoint.

Docling's result is turned into a flat list of Blocks (headings, paragraphs, tables) in
reading order, each with its page number. Everything after this step (chunking, search)
works on Blocks only, so it can be tested without Docling.

The first PDF read downloads Docling's layout, table and OCR models (a few hundred MB,
one time) into the Hugging Face cache in your user folder.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
import warnings
import zipfile
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from docling.document_converter import DocumentConverter
    from docling_core.types.doc import DoclingDocument

HEADING = "heading"
TEXT = "text"
TABLE = "table"

SPREADSHEET_SUFFIXES = (".xlsx", ".xlsm", ".xltx", ".xltm", ".xls", ".csv", ".ods")


@dataclass(frozen=True)
class Block:
    kind: str  # HEADING, TEXT or TABLE
    text: str  # for TABLE: one line per row, see table_lines()
    page: int | None = None  # None for formats without pages (Word)
    level: int = 1  # heading level, 1 = top
    header: str = ""  # for TABLE: the column names line, repeated when a table is split


class ParseError(RuntimeError):
    pass


def quiet_model_downloads() -> None:
    """The model download library warns about things that don't matter here: Windows
    without Developer Mode can't make symlinks (files are copied instead), and the models
    are public, so no Hugging Face token is needed."""
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    warnings.filterwarnings("ignore", message=".*symlinks.*")
    logging.getLogger("huggingface_hub").setLevel(logging.ERROR)
    try:
        from huggingface_hub.utils import logging as hf_logging

        hf_logging.set_verbosity_error()
    except ImportError:
        pass


@cache
def converter() -> DocumentConverter:
    quiet_model_downloads()
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions
    from docling.document_converter import DocumentConverter, ImageFormatOption, PdfFormatOption

    # OCR for scanned pages: RapidOCR with the English model. The default (Chinese) model
    # drops the spaces between English words ("nextinspection: 10december2026").
    options = PdfPipelineOptions(ocr_options=RapidOcrOptions(lang=["en"], backend="onnxruntime"))
    return DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(pipeline_options=options),
            InputFormat.IMAGE: ImageFormatOption(pipeline_options=options),
        }
    )


def parse_document(path: Path) -> list[Block]:
    try:
        result = converter().convert(path, raises_on_error=True)
    except Exception as error:  # Docling raises many kinds; the file is reported and skipped
        result = _retry_repaired_workbook(path)
        if result is None:
            raise ParseError(f"{type(error).__name__}: {error}") from error
    blocks = blocks_from_docling(result.document)
    if not blocks:
        raise ParseError("no text found")
    return blocks


BROKEN_NAME = re.compile(r"<definedName\b[^>]*>[^<]*#(?:N/A|REF!|NAME\?|VALUE!)[^<]*</definedName>")


def _retry_repaired_workbook(path: Path):
    """Excel workbooks often carry a print area or named range that points at a deleted
    cell (#REF!, #N/A). Excel ignores it; the reading library refuses the whole file. Read
    a temporary copy without those names instead. The original is never changed."""
    if path.suffix.lower() not in (".xlsx", ".xlsm"):
        return None
    folder = Path(tempfile.mkdtemp(prefix="companyai-"))
    try:
        copy = folder / path.name
        with zipfile.ZipFile(path) as source, zipfile.ZipFile(copy, "w", zipfile.ZIP_DEFLATED) as target:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename == "xl/workbook.xml":
                    data = BROKEN_NAME.sub("", data.decode("utf-8")).encode("utf-8")
                target.writestr(item, data)
        return converter().convert(copy, raises_on_error=True)
    except Exception:
        return None
    finally:
        shutil.rmtree(folder, ignore_errors=True)


NUMBER_CELL = re.compile(r"[-+]?(?:[₹$]\s?)?[\d,]*\.?\d+\s?%?")
LONG_DECIMAL = re.compile(r"^-?\d+\.\d{3,}$")


def tidy_number(cell: str) -> str:
    """Spreadsheets store 612.3456789012345 where the sheet shows 612.35; long decimals
    waste the model's attention and never match what people type. Values of 1 or more
    keep 2 decimals, smaller ones 4 (rates such as 0.0825)."""
    if not LONG_DECIMAL.match(cell):
        return cell
    value = float(cell)
    text = f"{value:.2f}" if abs(value) >= 1 else f"{value:.4f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


ITEM_NUMBER = re.compile(r"\d+(?:\.\d+)+[a-z]?|[a-z]\)?|\(?[ivx]+\)", re.I)


def is_number(cell: str) -> bool:
    """Figures, and the item numbers of a bill of quantities (6.4.1, a, (iii))."""
    return (
        bool(NUMBER_CELL.fullmatch(cell))
        or bool(ITEM_NUMBER.fullmatch(cell))
        or cell.upper() in {"NA", "N/A", "N.A.", "-", "NIL"}
    )


def table_lines(grid: list[list[str]]) -> tuple[str, list[str]]:
    """A table as (header line, one line per row) in "Column: value; Column: value" form,
    so every row carries its own column names: a row found on its own still makes sense,
    and keyword search finds "Unit: 1204".

    The header is the first of the top 5 rows with most cells filled, mostly with words
    rather than numbers; rows above it (titles) are kept as plain lines. Without a usable
    header, rows are joined with " | "."""
    rows = [[tidy_number(" ".join(cell.split())) for cell in row] for row in grid]
    rows = [row for row in rows if any(row)]
    if not rows:
        return "", []
    width = max(len(row) for row in rows)

    def looks_like_header(row: list[str]) -> bool:
        # Most cells filled, with words rather than figures, and different words: a title
        # merged across the row repeats itself in every cell.
        filled = [c for c in row if c]
        words = [c for c in filled if not is_number(c)]
        return (
            len(filled) > width / 2
            and len(words) >= 0.8 * len(filled)
            and len(set(filled)) >= 0.6 * len(filled)
        )

    header_at = next((i for i, row in enumerate(rows[:5]) if looks_like_header(row)), None)
    if header_at is None or len(rows) - header_at < 2:
        return "", [" | ".join(c for c in row if c) for row in rows]
    names = rows[header_at]
    names = [name or f"Column {i + 1}" for i, name in enumerate(names)]
    lines = [" | ".join(c for c in row if c) for row in rows[:header_at]]
    for row in rows[header_at + 1 :]:
        pairs = [f"{name}: {value}" for name, value in zip(names, row, strict=False) if value]
        if pairs:
            lines.append("; ".join(pairs))
    return " | ".join(names), lines


def blocks_from_docling(doc: DoclingDocument) -> list[Block]:
    from docling_core.types.doc import (
        GroupItem,
        GroupLabel,
        ListItem,
        SectionHeaderItem,
        TableItem,
        TextItem,
        TitleItem,
    )

    blocks: list[Block] = []
    for item, _depth in doc.iterate_items(with_groups=True):
        prov = getattr(item, "prov", None)
        page = prov[0].page_no if prov else None
        if isinstance(item, GroupItem):
            # A spreadsheet's sheets: the sheet name heads everything on it.
            if item.label == GroupLabel.SHEET and item.name.strip():
                blocks.append(Block(HEADING, item.name.strip(), None, level=1))
            continue
        if isinstance(item, TableItem):
            grid = [[cell.text for cell in row] for row in item.data.grid]
            header, lines = table_lines(grid)
            if lines:
                blocks.append(Block(TABLE, "\n".join(lines), page, header=header))
        elif isinstance(item, TitleItem):
            blocks.append(Block(HEADING, item.text.strip(), page, level=1))
        elif isinstance(item, SectionHeaderItem):
            blocks.append(Block(HEADING, item.text.strip(), page, level=max(1, item.level)))
        elif isinstance(item, ListItem):
            text = item.text.strip()
            if text:
                marker = item.marker.strip() if getattr(item, "marker", "") else "-"
                blocks.append(Block(TEXT, f"{marker} {text}", page))
        elif isinstance(item, TextItem):
            text = item.text.strip()
            if text:
                blocks.append(Block(TEXT, text, page))
    return [block for block in blocks if block.text]
