"""Bringing the index up to date with the documents folder.

New and changed files are read, split and embedded; unchanged files are skipped (compared
by a fingerprint of their contents, so renaming a folder or copying files back doesn't
trigger work); files that were deleted are removed from the index. A file that cannot be
read is recorded as failed and the others carry on.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path, PurePosixPath

from companyai import chunking
from companyai.documents import list_documents
from companyai.embedding import Embedder
from companyai.index import Index
from companyai.parsing import HEADING, SPREADSHEET_SUFFIXES, Block, ParseError, parse_document


@dataclass
class Summary:
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    chunks: int = 0


def fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def pipeline_id(embedder: Embedder) -> str:
    """Changes to any of these mean every document has to be processed again."""
    try:
        docling = version("docling")
    except PackageNotFoundError:
        docling = "?"
    return f"embed={embedder.name};chunker={chunking.VERSION};docling={docling}"


def document_name(relative_path: str) -> str:
    """ "Leases/Tower A lease.pdf" -> "Leases/Tower A lease": the name searched with every chunk."""
    return str(PurePosixPath(relative_path).with_suffix(""))


def title_of(blocks: list[Block], relative_path: str) -> str:
    """The first heading; for a spreadsheet the file name, as its headings are sheet names."""
    name = PurePosixPath(relative_path)
    if name.suffix.lower() in SPREADSHEET_SUFFIXES:
        return name.stem
    first_heading = next((b.text for b in blocks if b.kind == HEADING), "")
    return first_heading or name.stem


def ingest(
    docs_dir: Path,
    index: Index,
    embedder: Embedder,
    parse: Callable[[Path], list[Block]] = parse_document,
    report: Callable[[str], None] = lambda line: None,
) -> Summary:
    summary = Summary()
    pipeline = pipeline_id(embedder)
    known = index.documents()
    on_disk = list_documents(docs_dir)

    summary.removed = sorted(set(known) - set(on_disk), key=str.lower)
    if summary.removed:
        index.remove(summary.removed)
        for path in summary.removed:
            report(f"removed    {path}")

    for number, relative in enumerate(on_disk, start=1):
        path = docs_dir / relative
        sha = fingerprint(path)
        record = known.get(relative)
        if record and record.sha256 == sha and record.pipeline == pipeline:
            if record.status == "failed":
                summary.failed[relative] = record.error or "could not be read"
            else:
                summary.unchanged.append(relative)
                summary.chunks += record.chunks
            continue

        prefix = f"[{number}/{len(on_disk)}]"
        report(f"{prefix} reading {relative} ...")
        started = time.monotonic()
        try:
            blocks = parse(path)
        except ParseError as error:
            index.mark_failed(relative, sha, pipeline, str(error))
            summary.failed[relative] = str(error)
            report(f"{prefix} FAILED  {relative}: {error}")
            continue
        chunks = chunking.chunk_blocks(blocks)
        name = document_name(relative)
        texts = [chunk.search_text(name) for chunk in chunks]
        vectors = embedder.embed(texts)
        index.replace_document(relative, sha, pipeline, title_of(blocks, relative), chunks, texts, vectors)
        (summary.updated if record else summary.added).append(relative)
        summary.chunks += len(chunks)
        report(f"{prefix} done    {relative}: {len(chunks)} passages, {time.monotonic() - started:.0f} s")
    return summary
