"""The search index: one SQLite file (data/companyai/index.db) holding the documents,
their chunks, a keyword index and the embeddings. SQLite is part of Python, so there is
no database server to install.

Search is hybrid: meaning (embeddings, cosine similarity) and keywords (SQLite FTS5,
BM25 ranking) each give their top results, which are merged by reciprocal rank fusion.
Keyword search catches exact things that meaning search misses: unit numbers, names,
clause numbers. The embeddings are compared with numpy in memory: for tens of thousands
of chunks that takes milliseconds.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from companyai.chunking import Chunk
from companyai.embedding import Embedder

SCHEMA_VERSION = 1
CANDIDATES = 30  # results taken from each search before merging
RRF_K = 60  # standard reciprocal rank fusion constant

STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "has",
        "have",
        "how",
        "i",
        "in",
        "is",
        "it",
        "its",
        "me",
        "my",
        "of",
        "on",
        "or",
        "our",
        "the",
        "their",
        "there",
        "this",
        "to",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "will",
        "with",
        "you",
        "your",
    ]
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    sha256 TEXT NOT NULL,
    status TEXT NOT NULL,          -- ok | failed
    error TEXT,
    title TEXT,
    chunks INTEGER NOT NULL DEFAULT 0,
    pipeline TEXT NOT NULL,        -- embedding model and chunker version used
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    headings TEXT NOT NULL,        -- JSON list
    pages TEXT NOT NULL,           -- JSON list
    text TEXT NOT NULL,
    embedding BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_document ON chunks(document_id);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(body, tokenize = 'unicode61 remove_diacritics 2');
"""


@dataclass(frozen=True)
class DocumentRecord:
    path: str
    sha256: str
    status: str
    error: str | None
    title: str | None
    chunks: int
    pipeline: str


@dataclass(frozen=True)
class Result:
    chunk_id: int
    source: str
    title: str
    headings: tuple[str, ...]
    pages: frozenset[int]
    text: str
    score: float
    # Cosine similarity between the question and this passage (meaning search), -1..1.
    # Unlike the fused score it is comparable across questions, so it can gate answers.
    similarity: float = 0.0


def keyword_query(question: str) -> str | None:
    """An FTS5 query matching any of the question's words (quoted, so nothing in the
    question can be read as FTS syntax). BM25 ranks chunks with more and rarer words first."""
    tokens = [t for t in re.findall(r"\w+", question.lower()) if t not in STOPWORDS]
    tokens = list(dict.fromkeys(tokens))
    return " OR ".join(f'"{t}"' for t in tokens) or None


def fuse(*rankings: list[int], k: int = RRF_K) -> list[tuple[int, float]]:
    """Reciprocal rank fusion: an item's score is the sum of 1/(k + rank) over the lists."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1 / (k + rank)
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))


class Index:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.executescript(SCHEMA)
        self.db.execute(
            "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),)
        )
        self.db.commit()
        self._matrix: np.ndarray | None = None
        self._ids: np.ndarray | None = None

    def close(self) -> None:
        self.db.close()

    # ------------------------------------------------------------ documents

    def documents(self) -> dict[str, DocumentRecord]:
        rows = self.db.execute("SELECT path, sha256, status, error, title, chunks, pipeline FROM documents")
        return {row[0]: DocumentRecord(*row) for row in rows}

    def replace_document(
        self,
        path: str,
        sha256: str,
        pipeline: str,
        title: str,
        chunks: list[Chunk],
        search_texts: list[str],
        embeddings: np.ndarray,
    ) -> None:
        with self.db:
            self._delete(path)
            cur = self.db.execute(
                "INSERT INTO documents(path, sha256, status, title, chunks, pipeline, updated_at) "
                "VALUES (?, ?, 'ok', ?, ?, ?, ?)",
                (path, sha256, title, len(chunks), pipeline, _now()),
            )
            document_id = cur.lastrowid
            for seq, (chunk, body, vector) in enumerate(zip(chunks, search_texts, embeddings, strict=True)):
                cur = self.db.execute(
                    "INSERT INTO chunks(document_id, seq, headings, pages, text, embedding) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        document_id,
                        seq,
                        json.dumps(list(chunk.headings), ensure_ascii=False),
                        json.dumps(sorted(chunk.pages)),
                        chunk.text,
                        np.asarray(vector, dtype=np.float32).tobytes(),
                    ),
                )
                self.db.execute("INSERT INTO chunks_fts(rowid, body) VALUES (?, ?)", (cur.lastrowid, body))
        self._matrix = None

    def mark_failed(self, path: str, sha256: str, pipeline: str, error: str) -> None:
        with self.db:
            self._delete(path)
            self.db.execute(
                "INSERT INTO documents(path, sha256, status, error, pipeline, updated_at) "
                "VALUES (?, ?, 'failed', ?, ?, ?)",
                (path, sha256, error[:2000], pipeline, _now()),
            )
        self._matrix = None

    def remove(self, paths: Iterable[str]) -> None:
        with self.db:
            for path in paths:
                self._delete(path)
        self._matrix = None

    def _delete(self, path: str) -> None:
        self.db.execute(
            "DELETE FROM chunks_fts WHERE rowid IN "
            "(SELECT c.id FROM chunks c JOIN documents d ON d.id = c.document_id WHERE d.path = ?)",
            (path,),
        )
        self.db.execute("DELETE FROM documents WHERE path = ?", (path,))

    def counts(self) -> tuple[int, int, int]:
        """(documents indexed, documents failed, chunks)"""
        ok = self.db.execute("SELECT count(*) FROM documents WHERE status = 'ok'").fetchone()[0]
        failed = self.db.execute("SELECT count(*) FROM documents WHERE status = 'failed'").fetchone()[0]
        chunks = self.db.execute("SELECT count(*) FROM chunks").fetchone()[0]
        return ok, failed, chunks

    # ------------------------------------------------------------ search

    def _vectors(self) -> tuple[np.ndarray, np.ndarray]:
        if self._matrix is None:
            rows = self.db.execute("SELECT id, embedding FROM chunks ORDER BY id").fetchall()
            self._ids = np.array([row[0] for row in rows], dtype=np.int64)
            self._matrix = (
                np.vstack([np.frombuffer(row[1], dtype=np.float32) for row in rows])
                if rows
                else np.zeros((0, 0), dtype=np.float32)
            )
        return self._ids, self._matrix

    def similarities(self, query_vector: np.ndarray) -> dict[int, float]:
        """Cosine similarity of the question to every passage (vectors are unit length)."""
        ids, matrix = self._vectors()
        if not len(ids):
            return {}
        scores = matrix @ np.asarray(query_vector, dtype=np.float32)
        return dict(zip(ids.tolist(), scores.tolist(), strict=True))

    def vector_search(self, query_vector: np.ndarray, limit: int = CANDIDATES) -> list[int]:
        scores = self.similarities(query_vector)
        return sorted(scores, key=lambda i: (-scores[i], i))[:limit]

    def keyword_search(self, question: str, limit: int = CANDIDATES) -> list[int]:
        query = keyword_query(question)
        if not query:
            return []
        rows = self.db.execute(
            "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT ?",
            (query, limit),
        )
        return [row[0] for row in rows]

    def search(self, question: str, embedder: Embedder, k: int = 5) -> list[Result]:
        query_vector = embedder.embed([question])[0]
        similarity = self.similarities(query_vector)
        by_meaning = sorted(similarity, key=lambda i: (-similarity[i], i))[:CANDIDATES]
        fused = fuse(by_meaning, self.keyword_search(question))[:k]
        return self.results(fused, similarity)

    def results(
        self, scored: list[tuple[int, float]], similarity: dict[int, float] | None = None
    ) -> list[Result]:
        out = []
        for chunk_id, score in scored:
            row = self.db.execute(
                "SELECT d.path, d.title, c.headings, c.pages, c.text FROM chunks c "
                "JOIN documents d ON d.id = c.document_id WHERE c.id = ?",
                (chunk_id,),
            ).fetchone()
            if row:
                path, title, headings, pages, text = row
                out.append(
                    Result(
                        chunk_id,
                        path,
                        title or "",
                        tuple(json.loads(headings)),
                        frozenset(json.loads(pages)),
                        text,
                        score,
                        (similarity or {}).get(chunk_id, 0.0),
                    )
                )
        return out


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
