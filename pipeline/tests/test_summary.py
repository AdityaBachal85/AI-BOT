from __future__ import annotations

from companyai.summary import (
    COMBINE_PROMPT,
    NOTES_PROMPT,
    SUMMARY_PROMPT,
    document_markdown,
    parts,
    summarize,
)


class Chat:
    name = "fake-chat"

    def __init__(self) -> None:
        self.completed: list[tuple[str, str]] = []
        self.streamed: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.completed.append((system, user))
        return f"- note {len(self.completed)} (page {len(self.completed)})"

    def stream(self, system: str, user: str):
        self.streamed.append((system, user))
        yield "This is a lease.\n"
        yield "- Fee ₹1,85,000 (page 2)"


CHUNKS = [
    (("Lease", "1. Parties"), frozenset({1}), "Licensee: Nirmal Textiles LLP."),
    (("Lease", "4. Licence fee"), frozenset({2, 3}), "The licence fee is ₹1,85,000 per month."),
    ((), frozenset(), "Signed by both parties."),
]


def test_parts_label_pages_and_sections_and_split_at_the_limit():
    assert parts(CHUNKS) == [
        "[page 1] (Lease > 1. Parties) Licensee: Nirmal Textiles LLP.\n\n"
        "[pages 2-3] (Lease > 4. Licence fee) The licence fee is ₹1,85,000 per month.\n\n"
        "Signed by both parties."
    ]
    assert len(parts(CHUNKS, limit=10)) == 3
    assert parts([]) == []


def test_short_document_is_summarized_in_one_call():
    chat = Chat()
    events = list(summarize("Tower A lease", CHUNKS, chat, company="Example Realty"))
    assert [kind for kind, _ in events] == ["text", "text", "summary"]
    assert events[-1][1] == "This is a lease.\n- Fee ₹1,85,000 (page 2)"
    system, user = chat.streamed[0]
    assert system == SUMMARY_PROMPT.format(company="Example Realty")
    assert user.startswith("Document: Tower A lease\n\n[page 1] (Lease > 1. Parties)")
    assert chat.completed == []


def test_long_document_is_read_in_parts_then_combined(monkeypatch):
    monkeypatch.setattr("companyai.summary.PART_WORDS", 10)
    chat = Chat()
    events = list(summarize("Tower A lease", CHUNKS, chat))
    assert [value for kind, value in events if kind == "progress"] == [(1, 3), (2, 3), (3, 3)]
    assert all(system == NOTES_PROMPT.format(company="our company") for system, _ in chat.completed)
    system, user = chat.streamed[0]
    assert system == COMBINE_PROMPT.format(company="our company")
    assert "Notes on part 1:\n- note 1 (page 1)" in user and "Notes on part 3:" in user
    assert events[-1] == ("summary", "This is a lease.\n- Fee ₹1,85,000 (page 2)")


def test_document_without_text():
    assert list(summarize("Empty", [], Chat())) == [("summary", "This document has no text.")]


def test_document_markdown_keeps_the_headings_once():
    assert document_markdown("Tower A lease", CHUNKS) == (
        "# Tower A lease\n\n## Lease\n\n### 1. Parties\n\nLicensee: Nirmal Textiles LLP.\n\n"
        "### 4. Licence fee\n\nThe licence fee is ₹1,85,000 per month.\n\nSigned by both parties.\n"
    )
