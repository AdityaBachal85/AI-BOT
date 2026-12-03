"""The test set: real staff questions with known answers, used to measure every change.

The file is a spreadsheet saved as CSV (eval/questions.csv), one question per row:

    id      Q001, Q002, ...
    type    "answer"       the documents contain the answer
            "not-in-docs"  the documents do not; the chatbot must say so
    question         the question as staff would type it
    expected_answer  the correct answer, short (empty for not-in-docs)
    source           the file in company-docs/ holding the answer; several separated by ";"
    pages            optional page numbers: "4", "4-6" or "4; 9" (only with one source)
    notes            optional, free text

See eval/README.md for how to write good questions.
"""

from __future__ import annotations

import csv
import difflib
import io
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

COLUMNS = ("id", "type", "question", "expected_answer", "source", "pages", "notes")
REQUIRED_COLUMNS = ("id", "type", "question", "expected_answer", "source")
ANSWER = "answer"
NOT_IN_DOCS = "not-in-docs"
TYPES = (ANSWER, NOT_IN_DOCS)
GOAL_ANSWER = 50
GOAL_NOT_IN_DOCS = 10
MAX_PAGE_RANGE = 100


@dataclass(frozen=True)
class Question:
    row: int
    id: str
    type: str
    question: str
    expected_answer: str
    sources: tuple[str, ...]
    pages: frozenset[int] = frozenset()
    notes: str = ""


@dataclass
class Report:
    questions: list[Question] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    documents: list[str] = field(default_factory=list)

    @property
    def answerable(self) -> list[Question]:
        return [q for q in self.questions if q.type == ANSWER]

    @property
    def not_in_docs(self) -> list[Question]:
        return [q for q in self.questions if q.type == NOT_IN_DOCS]

    def per_document(self) -> Counter[str]:
        return Counter(source for q in self.answerable for source in q.sources)

    def unused_documents(self) -> list[str]:
        used = self.per_document()
        return [doc for doc in self.documents if doc not in used]


# ---------------------------------------------------------------- documents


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


def match_document(name: str, documents: Sequence[str]) -> tuple[str | None, str]:
    """Find the document a source cell means. Returns (document, "") or (None, reason).

    Accepts the path inside company-docs/ with either slash, any letter case
    (Windows ignores case), or just the file name when only one file has it."""
    name = name.strip()
    wanted = name.replace("\\", "/").strip("/")
    if wanted.lower().startswith("company-docs/"):
        wanted = wanted[len("company-docs/") :]
    by_path = [doc for doc in documents if doc.lower() == wanted.lower()]
    if len(by_path) == 1:
        return by_path[0], ""
    if "/" not in wanted:
        by_name = [doc for doc in documents if doc.rsplit("/", 1)[-1].lower() == wanted.lower()]
        if len(by_name) == 1:
            return by_name[0], ""
        if len(by_name) > 1:
            return None, f'"{name}" matches several files, write the folder too: {", ".join(by_name)}'
    close = difflib.get_close_matches(wanted, documents, n=1, cutoff=0.6)
    hint = f' Did you mean "{close[0]}"?' if close else ""
    return None, f'"{name}" is not in company-docs.{hint}'


# ---------------------------------------------------------------- reading the file


class FileFormatError(ValueError):
    """The file is not a CSV file at all, e.g. an Excel workbook renamed to .csv."""


def decode(data: bytes) -> str:
    """Excel saves "CSV UTF-8" with a byte-order mark, plain "CSV" in the Windows code
    page and "Unicode Text" as UTF-16; accept all three."""
    if data.startswith(b"PK\x03\x04"):
        raise FileFormatError(
            "This is an Excel workbook (.xlsx), not a CSV file. In Excel use File > Save As and "
            'pick "CSV UTF-8 (Comma delimited)".'
        )
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def column_name(header: str) -> str:
    return re.sub(r"[\s-]+", "_", header.strip().lower())


def parse_pages(text: str) -> frozenset[int]:
    """ "4", "4-6", "4; 9", "4, 9-10" -> page numbers. Raises ValueError if malformed."""
    pages: set[int] = set()
    for part in re.split(r"[;,\s]+", text.strip()):
        if not part:
            continue
        bounds = re.fullmatch(r"(\d+)(?:[-–](\d+))?", part)
        if not bounds:
            raise ValueError(f'"{part}" is not a page number or range like 4-6')
        first = int(bounds.group(1))
        last = int(bounds.group(2) or first)
        if first < 1 or last < first or last - first >= MAX_PAGE_RANGE:
            raise ValueError(f'"{part}" is not a valid page range')
        pages.update(range(first, last + 1))
    return frozenset(pages)


def load(text: str, documents: Sequence[str]) -> Report:
    """Read and check a test set. Problems that make a row unusable are errors;
    things worth improving are warnings."""
    report = Report(documents=list(documents))
    misplaced = [doc for doc in documents if re.search(r"questions[^/]*\.(csv|xlsx)$", doc, re.I)]
    for doc in misplaced:
        report.errors.append(
            f'"{doc}" is in company-docs. Move it out: the chatbot would read the expected answers '
            "from it, and the test would mean nothing. The test set belongs in the eval folder."
        )
    if not text.strip():
        report.errors.append("The file is empty. Start from eval/questions.example.csv.")
        return report
    first_line = text.split("\n", 1)[0]
    delimiter = max(("\t", ";", ","), key=first_line.count)
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    # The header is normally the first row; allow a title row or blank rows above it.
    header_at = next(
        (
            i
            for i, row in enumerate(rows[:10])
            if all(c in {column_name(h) for h in row} for c in REQUIRED_COLUMNS)
        ),
        None,
    )
    if header_at is None:
        first = next((row for row in rows if any(cell.strip() for cell in row)), [])
        shown = ", ".join(cell.strip() for cell in first if cell.strip())[:120]
        report.errors.append(
            f"No header row found. The first row must be exactly: {','.join(COLUMNS)} "
            f'(the first row now is: "{shown}"). Start from eval/questions.example.csv.'
        )
        return report
    columns = [column_name(h) for h in rows[header_at]]
    if not documents:
        report.errors.append("No documents found in company-docs. Put the documents there first.")
        return report

    seen_ids: dict[str, int] = {}
    seen_questions: dict[str, int] = {}
    for row_number, values in enumerate(rows[header_at + 1 :], start=header_at + 2):
        cells = {name: (values[i].strip() if i < len(values) else "") for i, name in enumerate(columns)}
        if not any(cells.values()):
            continue  # Excel leaves empty rows behind
        where = f"row {row_number}" + (f" ({cells['id']})" if cells["id"] else "")
        problems: list[str] = []

        qid = cells["id"]
        if not qid:
            problems.append("id is empty")
        elif qid.lower() in seen_ids:
            problems.append(f'id "{qid}" is also used in row {seen_ids[qid.lower()]}')
        else:
            seen_ids[qid.lower()] = row_number

        kind = cells["type"].lower()
        if kind not in TYPES:
            problems.append(f'type must be "{ANSWER}" or "{NOT_IN_DOCS}", not "{cells["type"]}"')

        question = cells["question"]
        if not question:
            problems.append("question is empty")
        else:
            key = " ".join(question.lower().split())
            if key in seen_questions:
                report.warnings.append(f"{where}: same question as row {seen_questions[key]}")
            else:
                seen_questions[key] = row_number

        sources: list[str] = []
        raw_sources = [s for s in cells["source"].split(";") if s.strip()]
        if kind == ANSWER:
            if not cells["expected_answer"]:
                problems.append("expected_answer is empty")
            if not raw_sources:
                problems.append("source is empty: which document has the answer?")
            for raw in raw_sources:
                document, reason = match_document(raw, documents)
                if document:
                    sources.append(document)
                else:
                    problems.append(f"source {reason}")
        elif kind == NOT_IN_DOCS and raw_sources:
            problems.append("a not-in-docs question has no source; empty the source cell")

        pages: frozenset[int] = frozenset()
        if cells.get("pages"):
            if kind == NOT_IN_DOCS:
                problems.append("a not-in-docs question has no pages; empty the pages cell")
            elif len(raw_sources) > 1:
                problems.append("pages only work with one source; put each source in its own question")
            else:
                try:
                    pages = parse_pages(cells["pages"])
                except ValueError as error:
                    problems.append(f"pages: {error}")

        if problems:
            report.errors.extend(f"{where}: {problem}" for problem in problems)
            continue
        report.questions.append(
            Question(
                row=row_number,
                id=qid,
                type=kind,
                question=question,
                expected_answer=cells["expected_answer"],
                sources=tuple(dict.fromkeys(sources)),
                pages=pages,
                notes=cells.get("notes", ""),
            )
        )

    if len(report.answerable) < GOAL_ANSWER:
        report.warnings.append(
            f'{len(report.answerable)} "{ANSWER}" questions; aim for at least {GOAL_ANSWER}.'
        )
    if len(report.not_in_docs) < GOAL_NOT_IN_DOCS:
        report.warnings.append(
            f'{len(report.not_in_docs)} "{NOT_IN_DOCS}" questions; aim for at least {GOAL_NOT_IN_DOCS}.'
        )
    return report


def sample_paths(questions_file: Path) -> tuple[Path, Path]:
    """The practice set next to the real test set: eval/sample/questions.csv and
    eval/sample/company-docs/ (made-up documents, safe to publish)."""
    folder = questions_file.parent / "sample"
    return folder / "questions.csv", folder / "company-docs"


def load_file(path: Path, docs_dir: Path) -> Report:
    documents = list_documents(docs_dir)
    try:
        text = decode(path.read_bytes())
    except FileFormatError as error:
        return Report(errors=[str(error)], documents=documents)
    return load(text, documents)


# ---------------------------------------------------------------- scoring retrieval


@dataclass(frozen=True)
class Passage:
    """One search result: the document it came from and the pages it covers
    (empty when the format has no pages, such as Word files)."""

    source: str
    pages: frozenset[int] = frozenset()


def is_hit(question: Question, passage: Passage) -> bool:
    if passage.source not in question.sources:
        return False
    if question.pages and passage.pages:
        return bool(question.pages & passage.pages)
    return True


@dataclass
class RetrievalScore:
    k: int
    total: int
    hits: int
    reciprocal_rank_sum: float
    misses: list[Question]

    @property
    def hit_rate(self) -> float:
        """Share of questions with a correct passage in the top k."""
        return self.hits / self.total if self.total else 0.0

    @property
    def mrr(self) -> float:
        """Mean reciprocal rank: 1.0 when the correct passage is always first."""
        return self.reciprocal_rank_sum / self.total if self.total else 0.0


def score_retrieval(
    questions: Sequence[Question], search: Callable[[str], Sequence[Passage]], k: int = 5
) -> RetrievalScore:
    """Ask every answerable question and check whether a correct passage comes back
    in the top k. not-in-docs questions are scored later, by the answer gate."""
    answerable = [q for q in questions if q.type == ANSWER]
    hits = 0
    rr_sum = 0.0
    misses = []
    for question in answerable:
        results = list(search(question.question))[:k]
        rank = next((i for i, passage in enumerate(results, start=1) if is_hit(question, passage)), None)
        if rank is None:
            misses.append(question)
        else:
            hits += 1
            rr_sum += 1 / rank
    return RetrievalScore(k=k, total=len(answerable), hits=hits, reciprocal_rank_sum=rr_sum, misses=misses)
