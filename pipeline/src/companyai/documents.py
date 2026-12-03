"""Which files in the documents folder count as documents."""

from __future__ import annotations

from pathlib import Path


def is_document(path: Path) -> bool:
    """Same rule as the chat app: files starting with "_" or "." are ignored, and so
    are the "~$" lock files Office leaves next to open documents."""
    return path.is_file() and not path.name.startswith(("_", ".", "~$"))


def list_documents(docs_dir: Path) -> list[str]:
    """Every document under docs_dir, as a path relative to it with "/" separators."""
    if not docs_dir.is_dir():
        return []
    found = []
    for path in docs_dir.rglob("*"):
        relative = path.relative_to(docs_dir)
        if any(part.startswith((".", "_")) for part in relative.parts[:-1]):
            continue
        if is_document(path):
            found.append(relative.as_posix())
    return sorted(found, key=str.lower)
