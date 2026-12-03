from __future__ import annotations

import json

import httpx
import numpy as np
import pytest

from companyai.embedding import BATCH, OllamaEmbedder, OllamaError


def fake_ollama(models=("bge-m3:latest",), fail=False):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if fail:
            raise httpx.ConnectError("refused")
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": m} for m in models]})
        body = json.loads(request.content)
        return httpx.Response(200, json={"embeddings": [[3.0, 4.0] for _ in body["input"]]})

    return httpx.MockTransport(handler), requests


def test_embed_batches_and_normalizes():
    transport, requests = fake_ollama()
    embedder = OllamaEmbedder("http://ollama:11434/", "bge-m3", transport=transport)
    vectors = embedder.embed([f"text {i}" for i in range(BATCH + 3)])
    assert vectors.shape == (BATCH + 3, 2)
    assert vectors.dtype == np.float32
    np.testing.assert_allclose(vectors[0], [0.6, 0.8])
    assert [len(json.loads(r.content)["input"]) for r in requests] == [BATCH, 3]
    assert str(requests[0].url) == "http://ollama:11434/api/embed"
    assert json.loads(requests[0].content)["model"] == "bge-m3"


def test_check_accepts_model_with_or_without_tag():
    OllamaEmbedder("http://x", "bge-m3", transport=fake_ollama(["bge-m3:latest"])[0]).check()
    OllamaEmbedder("http://x", "bge-m3:567m", transport=fake_ollama(["bge-m3:567m"])[0]).check()


def test_check_explains_missing_model():
    embedder = OllamaEmbedder("http://x", "bge-m3", transport=fake_ollama(["gemma4:e2b"])[0])
    with pytest.raises(OllamaError, match="ollama pull bge-m3"):
        embedder.check()


def test_check_explains_ollama_not_running():
    embedder = OllamaEmbedder("http://127.0.0.1:11434", "bge-m3", transport=fake_ollama(fail=True)[0])
    with pytest.raises(OllamaError, match="Start the Ollama app"):
        embedder.check()


def test_embed_error_is_an_ollama_error():
    with pytest.raises(OllamaError):
        OllamaEmbedder("http://x", "bge-m3", transport=fake_ollama(fail=True)[0]).embed(["a"])
