"""Real Docling models and a real Ollama with bge-m3. Run with:  uv run pytest -m integration
(the first run downloads Docling's models; Ollama must be running with bge-m3 pulled)."""

from __future__ import annotations

import re

import numpy as np
import pytest
from conftest import SAMPLE_DOCS

from companyai.config import Settings
from companyai.embedding import OllamaEmbedder
from companyai.parsing import HEADING, TABLE, parse_document

pytestmark = pytest.mark.integration


def page_text(blocks, page: int) -> str:
    return " ".join(" ".join(b.text.split()) for b in blocks if b.page == page)


def test_pdf_pages_headings_and_tables():
    blocks = parse_document(SAMPLE_DOCS / "Leases" / "Tower A - Unit 504 lease.pdf")
    assert any(b.kind == HEADING and "Licence fee" in b.text for b in blocks)
    tables = [b for b in blocks if b.kind == TABLE]
    assert tables, [b.kind for b in blocks]
    assert tables[0].page == 2
    assert "₹1,85,000" in tables[0].text
    assert "Nirmal Textiles" in page_text(blocks, 1)
    assert "90 days" in page_text(blocks, 4)


def test_scanned_pdf_is_read_with_ocr():
    blocks = parse_document(SAMPLE_DOCS / "Projects" / "Site visit report 12 Nov 2026 (scanned).pdf")
    text = " ".join(b.text for b in blocks).lower()
    assert re.search(r"24\s*th floor", text), text
    assert "seepage" in text
    # OCR sometimes drops the space between words ("10december2026"); the words themselves
    # must be right. Meaning search copes with the missing spaces (see eval --sample).
    squeezed = re.sub(r"\s+", "", text)
    assert "nextinspection:10december2026" in squeezed, text


def test_bge_m3_embeddings_capture_meaning():
    settings = Settings()
    embedder = OllamaEmbedder(settings.ollama_url, settings.embed_model)
    embedder.check()
    question, related, unrelated = embedder.embed(
        [
            "How much notice must the tenant give before leaving?",
            "The licensee may end this agreement by giving 90 days' notice in writing.",
            "The swimming pool is 25 m long.",
        ]
    )
    assert question.shape == (1024,)
    assert np.isclose(np.linalg.norm(question), 1.0, atol=1e-4)
    assert question @ related > question @ unrelated + 0.1
