from __future__ import annotations

import numpy as np
import pytest

from companyai.chunking import Chunk
from companyai.index import Index, fuse, keyword_query


def add(index: Index, embedder, path: str, chunks: list[Chunk], sha: str = "s1") -> None:
    name = path.rsplit(".", 1)[0]
    texts = [c.search_text(name) for c in chunks]
    index.replace_document(path, sha, "p1", name, chunks, texts, embedder.embed(texts))


@pytest.fixture
def index(tmp_path, fake_embedder):
    idx = Index(tmp_path / "data" / "index.db")
    add(
        idx,
        fake_embedder,
        "Leases/Tower A lease.pdf",
        [
            Chunk("Licensee: Nirmal Textiles LLP. Carpet area 2,450 sq ft.", ("Parties",), frozenset({1})),
            Chunk(
                "The licence fee is ₹1,85,000 per month, rising 5% a year.", ("Licence fee",), frozenset({2})
            ),
            Chunk("Notice period: 90 days in writing.", ("Termination",), frozenset({4})),
        ],
    )
    add(
        idx,
        fake_embedder,
        "HR/Leave policy.docx",
        [Chunk("Employees get 24 paid leaves per year. Sick leave: 8 days.", ("Annual leave",))],
    )
    yield idx
    idx.close()


def test_keyword_query_quotes_words_and_drops_stopwords():
    assert keyword_query('What is the rent for "Unit 504"?') == '"rent" OR "unit" OR "504"'
    assert keyword_query("OR AND NOT * (") == '"not"'
    assert keyword_query("what is the") is None
    assert keyword_query("tower a ka rent kitna hai") == '"tower" OR "ka" OR "rent" OR "kitna" OR "hai"'


def test_fuse_rewards_items_found_by_both_searches():
    fused = fuse([1, 2, 3], [3, 4])
    assert [item for item, _ in fused] == [3, 1, 2, 4]
    assert fused[0][1] == pytest.approx(1 / 63 + 1 / 61)


def test_keyword_search_finds_exact_numbers(index):
    results = index.results([(i, 0.0) for i in index.keyword_search("2,450 sq ft")])
    assert results[0].source == "Leases/Tower A lease.pdf"
    assert results[0].pages == frozenset({1})


def test_search_returns_sources_pages_and_headings(index, fake_embedder):
    results = index.search("How much is the licence fee per month?", fake_embedder, k=2)
    first = results[0]
    assert first.source == "Leases/Tower A lease.pdf"
    assert first.pages == frozenset({2})
    assert first.headings == ("Licence fee",)
    assert "₹1,85,000" in first.text
    assert first.title == "Leases/Tower A lease"
    assert len(results) == 2


def test_search_document_name_is_searchable(index, fake_embedder):
    # "Tower A" appears only in the file name, which is part of every chunk's search text.
    results = index.search("tower a notice", fake_embedder, k=1)
    assert results[0].text == "Notice period: 90 days in writing."


def test_replace_document_replaces_all_its_chunks(index, fake_embedder):
    add(index, fake_embedder, "HR/Leave policy.docx", [Chunk("Maternity leave: 26 weeks.")], sha="s2")
    assert index.counts() == (2, 0, 4)
    assert index.documents()["HR/Leave policy.docx"].sha256 == "s2"
    assert index.keyword_search("sick") == []
    results = index.search("maternity leave", fake_embedder, k=1)
    assert results[0].text == "Maternity leave: 26 weeks."


def test_remove_and_mark_failed(index):
    index.remove(["Leases/Tower A lease.pdf"])
    assert index.keyword_search("licence") == []
    index.mark_failed("scan.pdf", "s9", "p1", "no text found")
    record = index.documents()["scan.pdf"]
    assert (record.status, record.error, record.chunks) == ("failed", "no text found", 0)
    assert index.counts() == (1, 1, 1)


def test_index_survives_reopening(tmp_path, fake_embedder):
    path = tmp_path / "index.db"
    first = Index(path)
    add(first, fake_embedder, "a.pdf", [Chunk("Possession in December 2027.", (), frozenset({4}))])
    first.close()
    second = Index(path)
    assert second.search("possession", fake_embedder)[0].pages == frozenset({4})
    second.close()


def test_empty_index_search(tmp_path, fake_embedder):
    index = Index(tmp_path / "empty.db")
    assert index.search("anything", fake_embedder) == []
    assert index.vector_search(np.ones(3)) == []
    index.close()


def test_search_in_one_document(index, fake_embedder):
    results = index.search("paid leaves per year", fake_embedder, k=5, only="Leases/Tower A lease.pdf")
    assert results and {r.source for r in results} == {"Leases/Tower A lease.pdf"}
    assert index.search("leave", fake_embedder, only="Nothing.pdf") == []


def test_document_lookups(index):
    ids = index.document_ids()
    assert set(ids) == {"Leases/Tower A lease.pdf", "HR/Leave policy.docx"}
    assert index.document_path(ids["HR/Leave policy.docx"]) == "HR/Leave policy.docx"
    assert index.document_path(999) is None
    chunks = index.document_chunks("Leases/Tower A lease.pdf")
    assert [c[0] for c in chunks] == [("Parties",), ("Licence fee",), ("Termination",)]
    assert chunks[1][1] == frozenset({2}) and chunks[2][2] == "Notice period: 90 days in writing."


def test_summary_is_kept_until_the_document_or_model_changes(index, fake_embedder):
    path = "Leases/Tower A lease.pdf"
    assert index.summary(path, "gemma") is None
    index.save_summary(path, "gemma", "- A lease")
    assert index.summary(path, "gemma") == "- A lease"
    assert index.summary(path, "other-model") is None
    index.save_summary(path, "gemma", "- A lease, again")
    assert index.summary(path, "gemma") == "- A lease, again"
    add(index, fake_embedder, path, [Chunk("Changed.", ())], sha="s2")  # the file changed
    assert index.summary(path, "gemma") is None


def test_changes_by_another_program_are_seen_without_reopening(tmp_path, fake_embedder):
    reader = Index(tmp_path / "index.db")
    assert reader.search("licence fee", fake_embedder) == []
    writer = Index(tmp_path / "index.db")  # e.g. `companyai ingest` while the chat screen runs
    add(writer, fake_embedder, "Lease.pdf", [Chunk("The licence fee is ₹1,85,000.", ())])
    writer.close()
    assert [r.source for r in reader.search("licence fee", fake_embedder)] == ["Lease.pdf"]
    reader.close()
