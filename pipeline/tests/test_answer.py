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
    answer_stream,
    check_facts,
    citations,
    is_not_found,
    location,
    strip_thinking,
    user_prompt,
    visible,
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


# ---------------------------------------------------------------- streaming, for the chat screen


@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        ("", ""),
        ("NOT", ""),  # could still become NOT_FOUND: wait
        ("NOT_FOUND", ""),
        ("not found.", ""),
        ("Notice is 90 days [1].", "Notice is 90 days [1]."),
        ("  The fee", "The fee"),
        ("<think>the user wants", ""),
        ("<think>hmm</think>\nThe fee is", "The fee is"),
    ],
)
def test_visible_part_of_a_reply_being_written(raw, shown):
    assert visible(raw) == shown


class StreamingChat(FakeChat):
    def stream(self, system: str, user: str):
        self.calls.append((system, user))
        for word in self.reply.split(" "):
            yield word + " "


def test_answer_stream_yields_passages_text_then_the_checked_answer(index, fake_embedder):
    chat = StreamingChat("The licence fee is ₹1,85,000 per month [1].")
    events = list(answer_stream("What is the licence fee?", index, fake_embedder, chat))
    kinds = [kind for kind, _ in events]
    assert kinds[0] == "passages" and kinds[-1] == "answer" and set(kinds[1:-1]) == {"text"}
    assert (
        "".join(v for k, v in events if k == "text").strip() == "The licence fee is ₹1,85,000 per month [1]."
    )
    result = events[-1][1]
    assert not result.refused and result.cited == (1,)


def test_answer_stream_refuses_without_showing_anything(index, fake_embedder):
    for reply in ("NOT_FOUND", "The rent is ₹2,00,000 [9]."):
        events = list(answer_stream("What is the rent?", index, fake_embedder, StreamingChat(reply)))
        result = events[-1][1]
        assert result.refused and result.text == NOT_FOUND_REPLY
    shown = [k for k, _ in answer_stream("x", index, fake_embedder, StreamingChat("NOT_FOUND"))]
    assert "text" not in shown


def test_answer_stream_gate_and_one_document(index, fake_embedder):
    chat = StreamingChat("x [1]")
    events = list(answer_stream("poem", index, fake_embedder, chat, min_relevance=0.99))
    assert events[-1][1].reason == LOW_RELEVANCE and chat.calls == []
    events = list(answer_stream("notice", index, fake_embedder, chat, only="Leases/Tower A lease.pdf"))
    assert {p.source for p in events[0][1]} == {"Leases/Tower A lease.pdf"}
    events = list(answer_stream("notice", index, fake_embedder, chat, only="nothing.pdf"))
    assert events[0][1] == () and events[-1][1].refused


def ollama_stream(lines):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        body = "".join(json.dumps(line) + "\n" for line in lines)
        return httpx.Response(200, content=body.encode())

    return httpx.MockTransport(handler), requests


def test_ollama_chat_streams_pieces_and_keeps_the_timing():
    transport, requests = ollama_stream(
        [
            {"message": {"content": "The fee "}, "done": False},
            {"message": {"content": "is ₹1,85,000 [1]."}, "done": False},
            {"message": {"content": ""}, "done": True, "prompt_eval_count": 2900, "eval_count": 9},
        ]
    )
    chat = OllamaChat("http://x", "gemma4:e2b", context_length=8192, transport=transport)
    assert list(chat.stream("s", "u")) == ["The fee ", "is ₹1,85,000 [1]."]
    body = json.loads(requests[0].content)
    assert body["stream"] is True and body["keep_alive"] == "30m"
    assert body["options"] == {"temperature": 0, "num_ctx": 8192}
    assert chat.last_timing.read_tokens == 2900


def test_ollama_chat_stream_error_and_warm_up():
    transport, _ = ollama_stream([{"error": "model not found"}])
    chat = OllamaChat("http://x", "gemma4:e2b", transport=transport)
    with pytest.raises(OllamaError, match="model not found"):
        list(chat.stream("s", "u"))
    transport, requests = ollama_stream([{"done": True}])
    OllamaChat("http://x", "gemma4:e2b", context_length=4096, transport=transport).warm_up()
    body = json.loads(requests[0].content)
    assert body["messages"] == [] and body["options"]["num_ctx"] == 4096 and body["keep_alive"] == "30m"


def test_location_of_a_spreadsheet_passage_is_its_sheet():
    passage = Result(1, "Budgets/MEP Budget.xlsx", "MEP Budget", ("Electrical",), frozenset({3}), "x", 0.1)
    assert location(passage) == "Budgets/MEP Budget.xlsx, sheet Electrical"
    passage = Result(1, "MIS.csv", "MIS", (), frozenset({1}), "x", 0.1)
    assert location(passage) == "MIS.csv"
