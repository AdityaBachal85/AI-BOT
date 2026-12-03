from __future__ import annotations

import json

import httpx
import pytest

from companyai.answer import (
    BAD_CITATION,
    LOW_RELEVANCE,
    MODEL_NOT_FOUND,
    NO_CITATION,
    NOT_FOUND,
    NOT_FOUND_REPLY,
    OllamaChat,
    Timing,
    answer,
    check_facts,
    citations,
    is_not_found,
    location,
    strip_thinking,
    user_prompt,
)
from companyai.chunking import Chunk
from companyai.embedding import OllamaError
from companyai.index import Index, Result


class FakeChat:
    name = "fake-chat"

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        return self.reply


@pytest.fixture
def index(tmp_path, fake_embedder):
    idx = Index(tmp_path / "index.db")
    chunks = [
        Chunk("The licence fee is ₹1,85,000 per month.", ("4. Licence fee",), frozenset({2})),
        Chunk("Notice period: 90 days in writing.", ("9. Termination",), frozenset({4})),
    ]
    texts = [c.search_text("Leases/Tower A lease") for c in chunks]
    idx.replace_document(
        "Leases/Tower A lease.pdf", "s", "p", "Tower A lease", chunks, texts, fake_embedder.embed(texts)
    )
    yield idx
    idx.close()


def test_answer_with_valid_citation(index, fake_embedder):
    chat = FakeChat("The licence fee is ₹1,85,000 per month [1].")
    result = answer(
        "What is the licence fee per month?", index, fake_embedder, chat, company="Example Realty"
    )
    assert not result.refused
    assert result.text == "The licence fee is ₹1,85,000 per month [1]."
    assert result.cited == (1,)
    assert location(result.sources[0][1]) == "Leases/Tower A lease.pdf, page 2"
    system, user = chat.calls[0]
    assert "Example Realty" in system and NOT_FOUND in system
    assert user.startswith(
        "Excerpts:\n\n[1] Leases/Tower A lease.pdf, page 2 (4. Licence fee)\nThe licence fee"
    )
    assert user.endswith("Question: What is the licence fee per month?")


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        ("NOT_FOUND", MODEL_NOT_FOUND),
        ("not found", MODEL_NOT_FOUND),
        ("", MODEL_NOT_FOUND),
        ("The rent is ₹2,00,000.", NO_CITATION),
        ("The rent is ₹2,00,000 [7].", BAD_CITATION),
        ("The rent is ₹1,85,000 [1] and parking free [0].", BAD_CITATION),
    ],
)
def test_unsupported_answers_are_refused(index, fake_embedder, reply, reason):
    result = answer("What is the licence fee?", index, fake_embedder, FakeChat(reply))
    assert result.refused
    assert result.reason == reason
    assert result.text == NOT_FOUND_REPLY
    assert result.raw == reply
    assert result.cited == ()


def test_gate_refuses_without_asking_the_model(index, fake_embedder):
    chat = FakeChat("should not be called [1]")
    result = answer("Write me a poem about Mumbai", index, fake_embedder, chat, min_relevance=0.9)
    assert result.refused and result.reason == LOW_RELEVANCE
    assert chat.calls == []
    assert len(result.passages) == 2  # still shown, to explain the refusal


def test_empty_index_is_refused(tmp_path, fake_embedder):
    empty = Index(tmp_path / "empty.db")
    result = answer("anything", empty, fake_embedder, FakeChat("x [1]"))
    assert result.refused and result.reason == LOW_RELEVANCE
    empty.close()


def test_citations_in_the_forms_models_write():
    assert citations("A [1]. B [2][3]. C [1, 4]. D [Excerpt 5]. E [excerpt 2; excerpt 6]") == [
        1,
        2,
        3,
        4,
        5,
        6,
    ]
    assert citations("No citations, but [note] and [a1] and 2024.") == []


def test_is_not_found_and_strip_thinking():
    assert is_not_found("NOT_FOUND") and is_not_found("  not found.") and is_not_found("Not_Found")
    assert not is_not_found("Found it [1]")
    assert strip_thinking("<think>the user wants...</think>\nAnswer [1]") == "Answer [1]"


def test_user_prompt_without_pages_or_headings():
    passage = Result(1, "HR/Leave policy.docx", "Leave", (), frozenset(), "24 paid leaves.", 0.1)
    assert user_prompt("How many?", [passage]) == (
        "Excerpts:\n\n[1] HR/Leave policy.docx\n24 paid leaves.\n\nQuestion: How many?"
    )
    passage = Result(1, "a.pdf", "", (), frozenset({3, 4, 5}), "x", 0.1)
    assert location(passage) == "a.pdf, pages 3-5"


# ---------------------------------------------------------------- Ollama chat client


def ollama(reply="Answer [1]", models=("gemma4:e2b",), fail=False):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if fail:
            raise httpx.ConnectError("refused")
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": m} for m in models]})
        return httpx.Response(200, json={"message": {"role": "assistant", "content": reply}})

    return httpx.MockTransport(handler), requests


def test_ollama_chat_sends_strict_settings():
    transport, requests = ollama("<think>hmm</think>The fee is ₹1,85,000 [1].")
    chat = OllamaChat("http://x:11434/", "gemma4:e2b", context_length=8192, transport=transport)
    assert chat.complete("system text", "user text") == "The fee is ₹1,85,000 [1]."
    body = json.loads(requests[0].content)
    assert str(requests[0].url) == "http://x:11434/api/chat"
    assert body["options"] == {"temperature": 0, "num_ctx": 8192}
    assert body["stream"] is False
    assert body["keep_alive"] == "30m"
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert chat.last_timing.thinking_chars == len("hmm")


def test_timing_from_ollama():
    timing = Timing.from_ollama(
        {
            "message": {"content": "Answer [1]", "thinking": "Let me look at excerpt 1."},
            "total_duration": 30_000_000_000,
            "load_duration": 1_000_000_000,
            "prompt_eval_count": 2900,
            "prompt_eval_duration": 20_000_000_000,
            "eval_count": 80,
            "eval_duration": 9_000_000_000,
        }
    )
    assert timing == Timing(30.0, 1.0, 20.0, 2900, 9.0, 80, len("Let me look at excerpt 1."))
    assert Timing.from_ollama({"message": {"content": "x"}}) == Timing()


def test_ollama_chat_check():
    OllamaChat("http://x", "gemma4:e2b", transport=ollama()[0]).check()
    with pytest.raises(OllamaError, match="ollama pull qwen3.5:4b"):
        OllamaChat("http://x", "qwen3.5:4b", transport=ollama()[0]).check()
    with pytest.raises(OllamaError, match="Start the Ollama app"):
        OllamaChat("http://x", "gemma4:e2b", transport=ollama(fail=True)[0]).check()
    with pytest.raises(OllamaError):
        OllamaChat("http://x", "gemma4:e2b", transport=ollama(fail=True)[0]).complete("s", "u")


# ---------------------------------------------------------------- automatic answer check


@pytest.mark.parametrize(
    ("expected", "answer_text", "ok"),
    [
        ("₹1,85,000 per month", "The licence fee is ₹1,85,000 per month [1].", True),
        ("₹1,85,000 per month", "It is 185000 rupees [1].", True),
        ("₹1,85,000 per month", "It is ₹1,94,250 [1].", False),
        ("31 March 2031", "The lease ends on 31 March 2031 [1].", True),
        ("Nirmal Textiles LLP", "The licensee is Nirmal Textiles LLP [1].", True),
        ("Nirmal Textiles LLP", "The licensee is Brightpath Learning [1].", False),
        ("No: its status is Sold", "Unit 803 is sold [1].", True),
        ("Yes, on every parking level", "Yes, EV charging is on every parking level [1].", True),
        ("18% per annum; rent is due by the 7th of each month", "Interest is 18% per annum [1].", False),
        ("₹1,38,04,000 (2 BHK, 680 sq ft, sold)", "The price of unit 1204 is ₹13,804,000 [1].", True),
        ("The 24th floor (site visit on 12 November 2026)", "Slab work is up to the 24th floor [1].", True),
        ("The 24th floor (site visit on 12 November 2026)", "Slab work is up to the 20th floor [1].", False),
    ],
)
def test_check_facts(expected, answer_text, ok):
    assert check_facts(expected, answer_text).ok is ok


def test_check_facts_summary_points():
    expected = "Must mention: 24 paid leaves (2 a month); carry forward up to 10; maternity 26 weeks"
    full = check_facts(
        expected, "- 24 paid leaves, 2 per month [1]\n- carry forward 10 [1]\n- maternity 26 weeks [2]"
    )
    assert (full.found, full.total, full.ok) == (3, 3, True)
    partial = check_facts(expected, "- 24 paid leaves, 2 per month [1]")
    assert (partial.found, partial.ok) == (1, False)
    assert partial.missing == ["carry forward up to 10", "maternity 26 weeks"]
