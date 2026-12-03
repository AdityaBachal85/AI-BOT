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
import warnings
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
        raise ParseError(f"{type(error).__name__}: {error}") from error
    blocks = blocks_from_docling(result.document)
    if not blocks:
        raise ParseError("no text found")
    return blocks


def table_lines(grid: list[list[str]]) -> tuple[str, list[str]]:
    """A table as (header line, one line per row) in "Column: value; Column: value" form,
    so every row carries its own column names: a row found on its own still makes sense,
    and keyword search finds "Unit: 1204".

    The header is the first row with most cells filled; rows above it (titles) are kept
    as plain lines. Without a usable header, rows are joined with " | "."""
    rows = [[" ".join(cell.split()) for cell in row] for row in grid]
    rows = [row for row in rows if any(row)]
    if not rows:
        return "", []
    width = max(len(row) for row in rows)
    header_at = next((i for i, row in enumerate(rows[:5]) if sum(bool(c) for c in row) > width / 2), None)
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
    from docling_core.types.doc import ListItem, SectionHeaderItem, TableItem, TextItem, TitleItem

    blocks: list[Block] = []
    for item, _depth in doc.iterate_items():
        prov = getattr(item, "prov", None)
        page = prov[0].page_no if prov else None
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
