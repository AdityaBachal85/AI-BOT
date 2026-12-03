from __future__ import annotations

from companyai.chunking import MAX_WORDS, Chunk, chunk_blocks, split_text, words
from companyai.parsing import HEADING, TABLE, TEXT, Block


def para(n: int, page: int | None = 1, word: str = "word") -> Block:
    return Block(TEXT, " ".join([word] * n), page)


def test_short_sections_are_merged_with_their_headings_kept():
    blocks = [
        Block(HEADING, "Lease", 1, level=1),
        Block(HEADING, "1. Parties", 1, level=2),
        Block(TEXT, "Licensee: Nirmal Textiles LLP.", 1),
        Block(HEADING, "2. Premises", 2, level=2),
        Block(TEXT, "Unit 504, carpet area 2,450 sq ft.", 2),
    ]
    chunks = chunk_blocks(blocks)
    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk.headings == ("Lease", "1. Parties")
    assert chunk.pages == frozenset({1, 2})
    assert chunk.text.split("\n") == [
        "Licensee: Nirmal Textiles LLP.",
        "2. Premises",
        "Unit 504, carpet area 2,450 sq ft.",
    ]


def test_a_new_section_starts_a_new_chunk_once_the_current_one_is_long_enough():
    blocks = [
        Block(HEADING, "A", 1),
        para(150, 1),
        Block(HEADING, "B", 2),
        para(20, 2),
    ]
    chunks = chunk_blocks(blocks)
    assert [c.headings for c in chunks] == [("A",), ("B",)]
    assert [c.pages for c in chunks] == [frozenset({1}), frozenset({2})]


def test_heading_levels_build_a_path_and_sibling_replaces_sibling():
    blocks = [
        Block(HEADING, "Policy", level=1),
        Block(HEADING, "Leave", level=2),
        para(200),
        Block(HEADING, "Sick leave", level=3),
        para(200),
        Block(HEADING, "Holidays", level=2),
        para(200),
    ]
    assert [c.headings for c in chunk_blocks(blocks)] == [
        ("Policy", "Leave"),
        ("Policy", "Leave", "Sick leave"),
        ("Policy", "Holidays"),
    ]


def test_long_text_is_split_and_no_chunk_exceeds_the_maximum():
    blocks = [Block(HEADING, "Long", level=1)] + [para(200, page=p) for p in range(1, 8)]
    chunks = chunk_blocks(blocks)
    assert len(chunks) > 2
    assert all(words(c.text) <= MAX_WORDS for c in chunks)
    assert sum(words(c.text) for c in chunks) == 7 * 200
    assert all(c.headings == ("Long",) for c in chunks)


def test_one_huge_paragraph_is_cut_at_sentences():
    sentence = " ".join(["word"] * 49) + " end"
    text = ". ".join([sentence] * 30) + "."
    pieces = split_text(text, 350)
    assert len(pieces) == 5
    assert all(words(p) <= 350 for p in pieces)
    assert all(p.endswith("end.") for p in pieces)
    assert sum(words(p) for p in pieces) == words(text)


def test_a_sentence_longer_than_the_limit_is_cut_by_words():
    assert [words(p) for p in split_text(" ".join(["w"] * 1000), 400)] == [400, 400, 200]


def test_large_tables_split_by_rows_and_repeat_the_column_names():
    rows = [f"Unit: {u}; Type: 2 BHK; Price: {u * 1000}; Status: Available" for u in range(100, 300)]
    block = Block(TABLE, "\n".join(rows), page=1, header="Unit | Type | Price | Status")
    chunks = chunk_blocks([Block(HEADING, "Inventory", 1), block])
    assert len(chunks) > 3
    for chunk in chunks:
        lines = chunk.text.split("\n")
        assert lines[0] == "Columns: Unit | Type | Price | Status"
        assert all(line.startswith("Unit: ") for line in lines[1:])
        assert words(chunk.text) <= MAX_WORDS
    all_rows = [line for c in chunks for line in c.text.split("\n")[1:]]
    assert all_rows == rows


def test_small_table_joins_the_text_around_it():
    blocks = [
        Block(HEADING, "4. Licence fee", 2),
        Block(TEXT, "The fee increases by 5% every year:", 2),
        Block(TABLE, "Year: 1; Fee: ₹1,85,000\nYear: 2; Fee: ₹1,94,250", 2, header="Year | Fee"),
        Block(TEXT, "Payable by the 7th of each month.", 2),
    ]
    (chunk,) = chunk_blocks(blocks)
    assert "Columns: Year | Fee\nYear: 1; Fee: ₹1,85,000" in chunk.text
    assert chunk.text.endswith("Payable by the 7th of each month.")


def test_pages_missing_for_word_files():
    (chunk,) = chunk_blocks([Block(TEXT, "Maternity leave: 26 weeks.", None)])
    assert chunk.pages == frozenset()
    assert chunk.headings == ()


def test_search_text_starts_with_document_and_headings():
    chunk = Chunk("Rent ₹1,85,000", ("Agreement", "4. Licence fee"), frozenset({2}))
    assert chunk.search_text("Leases/Tower A - Unit 504 lease") == (
        "Leases/Tower A - Unit 504 lease > Agreement > 4. Licence fee\nRent ₹1,85,000"
    )


def test_empty_document():
    assert chunk_blocks([]) == []
