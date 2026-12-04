"""The chat screen: a small web app that runs on this PC (or a company server).

    uv run companyai serve            ->  http://127.0.0.1:8000

One page (static/index.html) talks to the JSON endpoints below. Answers and summaries are
streamed as lines of JSON, so words appear while the model writes them. Everything stays
on this machine: the page loads nothing from the internet.

Speed: the index, the search vectors and both models are loaded once when the app starts
and kept loaded; a question costs one embedding, one search (milliseconds) and one model
call.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from companyai import __version__
from companyai.answer import Answer, StreamingChat, answer_stream, location
from companyai.config import Settings, find_repo_root
from companyai.embedding import Embedder, OllamaError
from companyai.index import Index, Result
from companyai.ingest import ingest
from companyai.parsing import Block, parse_document
from companyai.summary import document_markdown, summarize

STATIC = Path(__file__).parent / "static"

# What can be added from the chat screen: what the QS platform takes (Excel workbooks and
# CSV: sales MIS, budgets, TDD sheets) and the usual office documents.
UPLOAD_SUFFIXES = (
    ".xlsx", ".xlsm", ".xls", ".csv",
    ".pdf", ".docx", ".doc", ".pptx", ".ppt",
    ".txt", ".md", ".html", ".htm",
    ".png", ".jpg", ".jpeg", ".tif", ".tiff",
)  # fmt: skip
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
UPLOAD_FOLDER = "Uploaded"


class Library:
    """Brings the index up to date with the documents folder in the background, one run at
    a time; a request during a run makes one more run afterwards."""

    def __init__(self, run: Callable[[Callable[[str], None]], object]) -> None:
        self.run = run
        self.lock = threading.Lock()
        self.running = False
        self.again = False
        self.lines: deque[str] = deque(maxlen=30)
        self.runs = 0

    def update(self) -> None:
        with self.lock:
            if self.running:
                self.again = True
                return
            self.running = True
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self) -> None:
        while True:
            try:
                self.run(self.lines.append)
            except Exception as error:  # reported on the screen; the app keeps running
                self.lines.append(f"FAILED: {type(error).__name__}: {error}")
            with self.lock:
                self.runs += 1
                if not self.again:
                    self.running = False
                    return
                self.again = False


class ChatLog:
    """Every question, answer and rating, in a small SQLite file next to the index. Used to
    find what goes wrong and to grow the test set."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS log (id INTEGER PRIMARY KEY, at TEXT NOT NULL, "
            "question TEXT NOT NULL, document TEXT, answer TEXT NOT NULL, refused INTEGER NOT NULL, "
            "reason TEXT, sources TEXT, seconds REAL, rating INTEGER)"
        )
        self.db.commit()

    def add(self, result: Answer, document: str | None, seconds: float) -> int:
        sources = "; ".join(f"[{n}] {location(p)}" for n, p in result.sources)
        with self.lock, self.db:
            cur = self.db.execute(
                "INSERT INTO log(at, question, document, answer, refused, reason, sources, seconds) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    datetime.now(UTC).isoformat(timespec="seconds"),
                    result.question,
                    document,
                    result.text,
                    int(result.refused),
                    result.reason,
                    sources,
                    round(seconds, 1),
                ),
            )
        return int(cur.lastrowid)

    def rate(self, entry: int, rating: int) -> bool:
        with self.lock, self.db:
            cur = self.db.execute("UPDATE log SET rating = ? WHERE id = ?", (rating, entry))
        return cur.rowcount == 1


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    document_id: int | None = None  # ask only this document


class Rating(BaseModel):
    id: int
    rating: int = Field(ge=-1, le=1)


def line(event: dict) -> str:
    return json.dumps(event, ensure_ascii=False) + "\n"


def passage_json(n: int, passage: Result, ids: dict[str, int]) -> dict:
    pages = sorted(passage.pages)
    return {
        "n": n,
        "document_id": ids.get(passage.source),
        "source": passage.source,
        "location": location(passage),
        "page": pages[0] if pages else None,
        "section": " > ".join(passage.headings),
        "text": passage.text,
        "similarity": round(passage.similarity, 3),
    }


def create_app(
    settings: Settings,
    index: Index,
    embedder: Embedder,
    chat: StreamingChat,
    warm_up: bool = True,
    parse: Callable[[Path], list[Block]] = parse_document,
) -> FastAPI:
    log_file = settings.index_file.stem.replace("index", "chat-log") + ".db"
    log = ChatLog(settings.index_file.with_name(log_file))
    sample = "sample" in settings.index_file.name
    library = Library(lambda report: ingest(settings.docs_dir, index, embedder, parse=parse, report=report))
    state = {"ready": not warm_up, "warm_up_error": ""}

    def load_models() -> None:
        try:
            embedder.embed(["warm up"])
            if hasattr(chat, "warm_up"):
                chat.warm_up()
            state["ready"] = True
        except OllamaError as error:
            state["warm_up_error"] = str(error)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if warm_up:
            threading.Thread(target=load_models, daemon=True).start()
        yield

    app = FastAPI(title="Company documents chatbot", version=__version__, lifespan=lifespan, docs_url=None)

    def document(document_id: int) -> str:
        path = index.document_path(document_id)
        if path is None:
            raise HTTPException(404, "No such document.")
        return path

    @app.get("/api/info")
    def info() -> dict:
        ok, failed, chunks = index.counts()
        return {
            "company": settings.company_name,
            "chat_model": settings.chat_model,
            "documents": ok,
            "failed": failed,
            "chunks": chunks,
            "sample": sample,
            "ready": state["ready"],
            "warm_up_error": state["warm_up_error"],
            "version": __version__,
        }

    @app.get("/api/documents")
    def documents() -> list[dict]:
        ids = index.document_ids()
        out = []
        for path, record in sorted(index.documents().items(), key=lambda item: item[0].lower()):
            out.append(
                {
                    "id": ids[path],
                    "path": path,
                    "name": Path(path).name,
                    "folder": str(Path(path).parent).replace("\\", "/").strip("."),
                    "title": record.title or Path(path).stem,
                    "status": record.status,
                    "error": record.error,
                    "chunks": record.chunks,
                    "has_summary": record.status == "ok" and index.summary(path, chat.name) is not None,
                }
            )
        return out

    @app.post("/api/ask")
    def ask(request: AskRequest) -> StreamingResponse:
        only = document(request.document_id) if request.document_id is not None else None
        question = request.question.strip()

        def events() -> Iterator[str]:
            started = time.monotonic()
            try:
                for kind, value in answer_stream(
                    question,
                    index,
                    embedder,
                    chat,
                    company=settings.company_name,
                    k=settings.passages,
                    min_relevance=settings.min_relevance,
                    only=only,
                ):
                    if kind == "passages":
                        ids = index.document_ids()
                        passages = [passage_json(n, p, ids) for n, p in enumerate(value, start=1)]
                        yield line({"type": "passages", "passages": passages})
                    elif kind == "text":
                        yield line({"type": "text", "text": value})
                    else:
                        result: Answer = value
                        seconds = time.monotonic() - started
                        entry = log.add(result, only, seconds)
                        yield line(
                            {
                                "type": "answer",
                                "id": entry,
                                "text": result.text,
                                "refused": result.refused,
                                "reason": result.reason,
                                "cited": list(result.cited),
                                "seconds": round(seconds, 1),
                            }
                        )
            except OllamaError as error:
                yield line({"type": "error", "message": str(error)})

        return StreamingResponse(events(), media_type="application/x-ndjson")

    @app.post("/api/documents/{document_id}/summary")
    def summary(document_id: int, refresh: bool = False) -> StreamingResponse:
        path = document(document_id)
        record = index.documents()[path]
        if record.status != "ok":
            raise HTTPException(409, "This document could not be read, so it has no summary.")
        cached = None if refresh else index.summary(path, chat.name)

        def events() -> Iterator[str]:
            if cached:
                yield line({"type": "summary", "text": cached, "cached": True})
                return
            started = time.monotonic()
            try:
                for kind, value in summarize(
                    record.title or Path(path).stem, index.document_chunks(path), chat, settings.company_name
                ):
                    if kind == "progress":
                        part, parts = value
                        yield line({"type": "progress", "part": part, "parts": parts})
                    elif kind == "text":
                        yield line({"type": "text", "text": value})
                    else:
                        index.save_summary(path, chat.name, value)
                        yield line(
                            {
                                "type": "summary",
                                "text": value,
                                "cached": False,
                                "seconds": round(time.monotonic() - started, 1),
                            }
                        )
            except OllamaError as error:
                yield line({"type": "error", "message": str(error)})

        return StreamingResponse(events(), media_type="application/x-ndjson")

    @app.get("/api/documents/{document_id}/text")
    def text(document_id: int, download: bool = False) -> PlainTextResponse:
        path = document(document_id)
        record = index.documents()[path]
        body = document_markdown(record.title or Path(path).stem, index.document_chunks(path))
        headers = {}
        if download:
            name = quote(f"{Path(path).stem}.md")
            headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{name}"
        return PlainTextResponse(body, headers=headers, media_type="text/markdown; charset=utf-8")

    @app.get("/api/documents/{document_id}/file")
    def original(document_id: int) -> FileResponse:
        path = document(document_id)
        root = settings.docs_dir.resolve()
        file = (root / path).resolve()
        if not file.is_relative_to(root) or not file.is_file():
            raise HTTPException(404, "The original file is no longer in the documents folder.")
        return FileResponse(file, filename=file.name, content_disposition_type="inline")

    @app.get("/api/library")
    def library_state() -> dict:
        return {
            "running": library.running,
            "runs": library.runs,
            "lines": list(library.lines),
            "uploads": not sample,
            "accept": ",".join(UPLOAD_SUFFIXES),
        }

    @app.post("/api/library/update")
    def library_update() -> dict:
        library.update()
        return {"running": True}

    @app.post("/api/documents/upload")
    async def upload(request: Request, name: str) -> dict:
        """One file, sent as the request body (as the QS platform takes its workbooks), saved
        under Uploaded/ in the documents folder and read in the background."""
        if sample:
            raise HTTPException(403, "Adding documents is off for the practice set.")
        filename = Path(name.replace("\\", "/")).name.strip()
        target_dir = settings.docs_dir / UPLOAD_FOLDER
        if not filename or filename.startswith(("_", ".", "~$")):
            # Such files are skipped by ingest (Office lock files, hidden files).
            raise HTTPException(400, "This file name can't be used: it must not start with _ . or ~$")
        if Path(filename).suffix.lower() not in UPLOAD_SUFFIXES:
            kinds = ", ".join(UPLOAD_SUFFIXES)
            raise HTTPException(400, f"This kind of file can't be read. Accepted: {kinds}")
        if int(request.headers.get("content-length") or 0) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "The file is over 200 MB.")
        data = await request.body()
        if not data:
            raise HTTPException(400, "The file is empty.")
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "The file is over 200 MB.")
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / filename
        number = 2
        while target.exists() and target.read_bytes() != data:
            target = target_dir / f"{Path(filename).stem} ({number}){Path(filename).suffix}"
            number += 1
        if not target.exists():
            target.write_bytes(data)
        library.update()
        return {"saved": target.relative_to(settings.docs_dir).as_posix()}

    @app.post("/api/feedback")
    def feedback(rating: Rating) -> dict:
        if not log.rate(rating.id, rating.rating):
            raise HTTPException(404, "No such answer.")
        return {"ok": True}

    repo = find_repo_root()
    if repo and (repo / "theme").is_dir():
        app.mount("/brand", StaticFiles(directory=repo / "theme"), name="brand")
    app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
    return app
