"""Splitting a document's Blocks into chunks: the passages that search finds and the
chatbot reads.

Rules:
- A new section starts a new chunk once the current one has MIN_WORDS; shorter sections
  are merged. Chunks are about TARGET_WORDS long; long sections split between paragraphs.
- Tables are split by rows, never mid-row; each piece repeats the column names.
- Every chunk knows its section headings and the pages it covers.
- The text that is searched starts with the document's name and the headings
  ("Tower A - Unit 504 lease > 4. Licence fee"), because a page often doesn't repeat
  which document or unit it is about.
"""

from __future__ import annotations

from dataclasses import dataclass

from companyai.parsing import HEADING, TABLE, Block

# Change this when the reading or chunking rules change: every document is then read again.
# 2: spreadsheets keep sheet names, better header rows, tidied numbers.
VERSION = 2
MIN_WORDS = 120
TARGET_WORDS = 350
MAX_WORDS = 500


@dataclass
class Chunk:
    text: str
    headings: tuple[str, ...] = ()
    pages: frozenset[int] = frozenset()

    def search_text(self, document_name: str) -> str:
        context = " > ".join((document_name, *self.headings))
        return f"{context}\n{self.text}"


def words(text: str) -> int:
    return len(text.split())


def split_text(text: str, limit: int) -> list[str]:
    """A paragraph longer than the limit, cut into pieces at sentence ends where possible."""
    pieces, current = [], []
    for sentence in text.replace("\n", " ").split(". "):
        sentence = sentence.strip()
        if not sentence:
            continue
        if current and words(" ".join(current)) + words(sentence) > limit:
            pieces.append(". ".join(current) + ".")
            current = []
        if words(sentence) > limit:  # one enormous "sentence": cut by words
            tokens = sentence.split()
            for start in range(0, len(tokens), limit):
                pieces.append(" ".join(tokens[start : start + limit]))
            continue
        current.append(sentence.rstrip("."))
    if current:
        pieces.append(". ".join(current) + ("." if text.rstrip().endswith(".") else ""))
    return pieces


class _Chunker:
    def __init__(self, target: int, maximum: int) -> None:
        self.target, self.maximum = target, maximum
        self.chunks: list[Chunk] = []
        self.headings: list[tuple[int, str]] = []  # (level, text) of the current section path
        self.parts: list[str] = []
        self.pages: set[int] = set()
        self.size = 0
        self.chunk_headings: tuple[str, ...] = ()

    @property
    def path(self) -> tuple[str, ...]:
        return tuple(text for _, text in self.headings)

    def flush(self) -> None:
        if self.parts:
            self.chunks.append(Chunk("\n".join(self.parts), self.chunk_headings, frozenset(self.pages)))
        self.parts, self.pages, self.size = [], set(), 0

    def add(self, text: str, page: int | None) -> None:
        """Add text to the current chunk, starting a new one if it would get too long."""
        if self.size and self.size + words(text) > self.maximum:
            self.flush()
        if not self.parts:
            self.chunk_headings = self.path
        self.parts.append(text)
        self.size += words(text)
        if page is not None:
            self.pages.add(page)

    def heading(self, block: Block) -> None:
        # Short sections are merged: a one-line section alone makes a poor passage.
        if self.size >= MIN_WORDS:
            self.flush()
        self.headings = [(level, text) for level, text in self.headings if level < block.level]
        self.headings.append((block.level, block.text))
        # A sub-heading inside a chunk stays in its text, so merged sections keep their titles.
        if self.parts:
            self.add(block.text, block.page)

    def table(self, block: Block) -> None:
        header = f"Columns: {block.header}" if block.header else ""
        budget = self.maximum - words(header)
        piece: list[str] = []
        for row in block.text.split("\n"):
            if piece and words("\n".join(piece)) + words(row) > budget:
                self.add("\n".join([header, *piece] if header else piece), block.page)
                piece = []
            piece.append(row)
        if piece:
            self.add("\n".join([header, *piece] if header else piece), block.page)

    def text(self, block: Block) -> None:
        pieces = [block.text] if words(block.text) <= self.maximum else split_text(block.text, self.target)
        for piece in pieces:
            self.add(piece, block.page)
            if self.size >= self.target:
                self.flush()


def chunk_blocks(blocks: list[Block], target: int = TARGET_WORDS, maximum: int = MAX_WORDS) -> list[Chunk]:
    chunker = _Chunker(target, maximum)
    for block in blocks:
        if block.kind == HEADING:
            chunker.heading(block)
        elif block.kind == TABLE:
            chunker.table(block)
        else:
            chunker.text(block)
    chunker.flush()
    return chunker.chunks
