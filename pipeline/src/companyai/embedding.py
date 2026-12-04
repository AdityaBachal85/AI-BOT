"""Embeddings (text -> vector of numbers that captures its meaning) from the local Ollama app.

Default model: bge-m3 (multilingual, MIT licence). Install it once:  ollama pull bge-m3
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

import httpx
import numpy as np

BATCH = 16


class Embedder(Protocol):
    name: str

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        """One unit-length float32 row per text."""
        ...


class OllamaError(RuntimeError):
    pass


def normalize(vectors: np.ndarray) -> np.ndarray:
    vectors = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.where(norms == 0, 1, norms)


class OllamaEmbedder:
    def __init__(
        self, url: str, model: str, timeout: float = 300, transport: httpx.BaseTransport | None = None
    ):
        self.url = url.rstrip("/")
        self.name = model
        # Local: never through a proxy (trust_env=False ignores HTTP_PROXY and the like).
        self.client = httpx.Client(timeout=timeout, trust_env=False, transport=transport)

    def check(self) -> None:
        """Clear errors for the two usual problems: Ollama not running, model not pulled."""
        try:
            tags = self.client.get(f"{self.url}/api/tags").json()
        except httpx.HTTPError as error:
            raise OllamaError(
                f"Ollama is not reachable at {self.url} ({type(error).__name__}). "
                "Start the Ollama app (llama icon near the clock) and try again."
            ) from error
        names = {m.get("name", "") for m in tags.get("models", [])}
        if self.name not in names and f"{self.name}:latest" not in names:
            raise OllamaError(f"The embedding model is not installed. Run:  ollama pull {self.name}")

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        rows = []
        for start in range(0, len(texts), BATCH):
            batch = list(texts[start : start + BATCH])
            try:
                response = self.client.post(
                    f"{self.url}/api/embed",
                    json={"model": self.name, "input": batch, "truncate": True, "keep_alive": "30m"},
                )
                response.raise_for_status()
            except httpx.HTTPError as error:
                raise OllamaError(f"Ollama embedding failed: {error}") from error
            rows.extend(response.json()["embeddings"])
        if not rows:
            return np.zeros((0, 0), dtype=np.float32)
        return normalize(np.array(rows))
