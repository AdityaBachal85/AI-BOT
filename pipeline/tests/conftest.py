from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest

from companyai.config import get_settings
from companyai.embedding import normalize

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DOCS = REPO_ROOT / "eval" / "sample" / "company-docs"


@pytest.fixture(autouse=True)
def _clean_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class FakeEmbedder:
    """Bag-of-words vectors: texts sharing words point the same way. Deterministic and
    instant, so search logic can be tested without Ollama."""

    name = "fake-embed"
    dims = 512

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        self.calls.append(list(texts))
        rows = np.zeros((len(texts), self.dims), dtype=np.float32)
        for i, text in enumerate(texts):
            for word in re.findall(r"\w+", text.lower()):
                h = int(hashlib.md5(word.encode()).hexdigest(), 16)
                rows[i, h % self.dims] += 1.0
        return normalize(rows)


@pytest.fixture
def fake_embedder() -> FakeEmbedder:
    return FakeEmbedder()
