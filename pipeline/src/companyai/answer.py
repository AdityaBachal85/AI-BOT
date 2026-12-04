"""Answering a question from the documents only.

1. Search: the 5 best passages (index.py).
2. Gate: if even the best passage is not similar enough to the question, reply "not in the
   documents" without asking the AI model. Catches off-topic questions cheaply.
3. The model gets only those passages, numbered [1]..[5], with strict rules: use only them,
   cite each fact as [n], and reply NOT_FOUND when they don't hold the answer.
4. Check: an answer must cite at least one passage, and only passages it was given.
   Otherwise it is replaced by "not in the documents": an answer without evidence is
   worse than no answer.

The numbers [n] are what the model writes; the app turns them into file and page.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from companyai.embedding import Embedder, OllamaError
from companyai.index import Index, Result
from companyai.parsing import SPREADSHEET_SUFFIXES

NOT_FOUND = "NOT_FOUND"
NOT_FOUND_REPLY = "I couldn't find this in the documents."
KEEP_ALIVE = "30m"

# Why an answer was refused
LOW_RELEVANCE = "no passage is close enough to the question"
MODEL_NOT_FOUND = "the model found no answer in the passages"
NO_CITATION = "the answer cited no passage"
BAD_CITATION = "the answer cited a passage it was not given"

SYSTEM_PROMPT = """You answer questions from staff of {company} using ONLY the numbered excerpts \
from company documents that come with each question.

Rules:
1. Use only facts written in the excerpts. Never use outside knowledge, never guess, never \
calculate new figures that are not in the excerpts.
2. After every fact, cite its excerpt number in square brackets, like [1] or [2][3].
3. If the excerpts do not contain the answer, reply with exactly: {not_found}
4. If the question is about something the excerpts don't cover (another unit, project, \
person or date), reply with exactly: {not_found}
5. Be brief: one to three sentences. For a summary or a list, use short bullet points.
6. Reply in English unless the question is written in another language."""


@dataclass(frozen=True)
class Answer:
    question: str
    text: str  # what the user sees
    refused: bool
    reason: str = ""  # why it was refused
    passages: tuple[Result, ...] = ()  # what the model was given
    cited: tuple[int, ...] = ()  # passage numbers (1-based) the answer cites
    raw: str = ""  # the model's reply before checking
    seconds: float = 0.0

    @property
    def sources(self) -> list[tuple[int, Result]]:
        return [(n, self.passages[n - 1]) for n in self.cited]


class Chat(Protocol):
    name: str

    def complete(self, system: str, user: str) -> str: ...


class StreamingChat(Chat, Protocol):
    def stream(self, system: str, user: str) -> Iterator[str]:
        """The reply in pieces, as the model writes it."""
        ...


class OllamaChat:
    def __init__(
        self,
        url: str,
        model: str,
        context_length: int = 8192,
        timeout: float = 600,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.url = url.rstrip("/")
        self.name = model
        self.context_length = context_length
        self.client = httpx.Client(timeout=timeout, trust_env=False, transport=transport)
        self.last_timing: Timing | None = None

    def check(self) -> None:
        try:
            tags = self.client.get(f"{self.url}/api/tags").json()
        except httpx.HTTPError as error:
            raise OllamaError(
                f"Ollama is not reachable at {self.url}. Start the Ollama app and try again."
            ) from error
        names = {m.get("name", "") for m in tags.get("models", [])}
        if self.name not in names and f"{self.name}:latest" not in names:
            raise OllamaError(f"The chat model is not installed. Run:  ollama pull {self.name}")

    def _body(self, messages: list[dict], stream: bool) -> dict:
        return {
            "model": self.name,
            "messages": messages,
            "stream": stream,
            # The same num_ctx on every call: a different one makes Ollama reload the model.
            "options": {"temperature": 0, "num_ctx": self.context_length},
            # Keep the model in memory between questions (Ollama's default is 5 minutes);
            # loading it again takes several seconds.
            "keep_alive": KEEP_ALIVE,
        }

    @staticmethod
    def _messages(system: str, user: str) -> list[dict]:
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def complete(self, system: str, user: str) -> str:
        try:
            response = self.client.post(
                f"{self.url}/api/chat", json=self._body(self._messages(system, user), stream=False)
            )
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise OllamaError(f"Ollama chat failed: {error}") from error
        data = response.json()
        self.last_timing = Timing.from_ollama(data)
        return strip_thinking(data["message"]["content"])

    def stream(self, system: str, user: str) -> Iterator[str]:
        body = self._body(self._messages(system, user), stream=True)
        try:
            with self.client.stream("POST", f"{self.url}/api/chat", json=body) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if data.get("error"):
                        raise OllamaError(f"Ollama chat failed: {data['error']}")
                    piece = (data.get("message") or {}).get("content") or ""
                    if piece:
                        yield piece
                    if data.get("done"):
                        self.last_timing = Timing.from_ollama(data)
        except httpx.HTTPError as error:
            raise OllamaError(f"Ollama chat failed: {error}") from error

    def warm_up(self) -> None:
        """Load the model into memory now, so the first question doesn't wait for it."""
        try:
            self.client.post(f"{self.url}/api/chat", json=self._body([], stream=False)).raise_for_status()
        except httpx.HTTPError as error:
            raise OllamaError(f"Ollama could not load {self.name}: {error}") from error


@dataclass(frozen=True)
class Timing:
    """Where the model's time went, from the numbers Ollama returns (nanoseconds)."""

    total: float = 0.0
    loading: float = 0.0
    reading: float = 0.0  # reading the prompt: instructions, passages, question
    read_tokens: int = 0
    writing: float = 0.0  # writing the reply, including any hidden thinking
    written_tokens: int = 0
    thinking_chars: int = 0  # length of hidden reasoning, if the model did any

    @classmethod
    def from_ollama(cls, data: dict) -> Timing:
        def seconds(key: str) -> float:
            return (data.get(key) or 0) / 1e9

        message = data.get("message") or {}
        thinking = message.get("thinking") or ""
        thinking += "".join(re.findall(r"<think>(.*?)</think>", message.get("content") or "", flags=re.S))
        return cls(
            seconds("total_duration"),
            seconds("load_duration"),
            seconds("prompt_eval_duration"),
            data.get("prompt_eval_count") or 0,
            seconds("eval_duration"),
            data.get("eval_count") or 0,
            len(thinking),
        )


def strip_thinking(text: str) -> str:
    """Some models write their reasoning in <think>...</think> before the answer."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def location(result: Result) -> str:
    """Where a passage is: "Leases/Tower A lease.pdf, page 2"; in a workbook, its sheet."""
    if result.source.lower().endswith(SPREADSHEET_SUFFIXES):
        return f"{result.source}, sheet {result.headings[0]}" if result.headings else result.source
    pages = sorted(result.pages)
    if not pages:
        where = ""
    elif len(pages) == 1:
        where = f", page {pages[0]}"
    else:
        where = f", pages {pages[0]}-{pages[-1]}"
    return f"{result.source}{where}"


def user_prompt(question: str, passages: Sequence[Result]) -> str:
    parts = ["Excerpts:\n"]
    for n, passage in enumerate(passages, start=1):
        section = " > ".join(passage.headings)
        parts.append(f"[{n}] {location(passage)}" + (f" ({section})" if section else ""))
        parts.append(passage.text.strip() + "\n")
    parts.append(f"Question: {question}")
    return "\n".join(parts)


CITATION = re.compile(r"\[\s*(?:excerpt\s*)?(\d+(?:\s*[,;]\s*(?:excerpt\s*)?\d+)*)\s*\]", re.I)


def citations(text: str) -> list[int]:
    """Passage numbers cited as [1], [1, 2], [1][2] or [Excerpt 1], in order of first use."""
    found: list[int] = []
    for match in CITATION.finditer(text):
        for number in re.findall(r"\d+", match.group(1)):
            if int(number) not in found:
                found.append(int(number))
    return found


def is_not_found(text: str) -> bool:
    return NOT_FOUND in text.upper().replace(" ", "_") or not text.strip()


def answer(
    question: str,
    index: Index,
    embedder: Embedder,
    chat: Chat,
    company: str = "our company",
    k: int = 5,
    min_relevance: float = 0.0,
    log: Callable[[str], None] = lambda line: None,
) -> Answer:
    started = time.monotonic()
    passages = tuple(index.search(question, embedder, k=k))

    def refuse(reason: str, raw: str = "") -> Answer:
        log(f"refused: {reason}")
        return Answer(question, NOT_FOUND_REPLY, True, reason, passages, (), raw, time.monotonic() - started)

    best = max((p.similarity for p in passages), default=0.0)
    if not passages or best < min_relevance:
        return refuse(LOW_RELEVANCE)

    system = SYSTEM_PROMPT.format(company=company, not_found=NOT_FOUND)
    raw = chat.complete(system, user_prompt(question, passages))
    return checked(question, raw, passages, started, log)


def checked(
    question: str,
    raw: str,
    passages: tuple[Result, ...],
    started: float,
    log: Callable[[str], None] = lambda line: None,
) -> Answer:
    """The model's reply if it passes the checks; otherwise the refusal."""
    raw = strip_thinking(raw)
    cited = citations(raw)
    if is_not_found(raw):
        reason = MODEL_NOT_FOUND
    elif not cited:
        reason = NO_CITATION
    elif any(n < 1 or n > len(passages) for n in cited):
        reason = BAD_CITATION
    else:
        return Answer(question, raw, False, "", passages, tuple(cited), raw, time.monotonic() - started)
    log(f"refused: {reason}")
    return Answer(question, NOT_FOUND_REPLY, True, reason, passages, (), raw, time.monotonic() - started)


def visible(raw: str) -> str:
    """What may be shown of a reply that is still being written: no hidden thinking, and
    nothing while it could still turn out to be NOT_FOUND."""
    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.S)
    if "<think>" in text:
        text = text[: text.index("<think>")]
    text = text.lstrip()
    start = text[: len(NOT_FOUND)].upper().replace(" ", "_")
    if NOT_FOUND.startswith(start) or NOT_FOUND in text.upper().replace(" ", "_"):
        return ""
    return text


def answer_stream(
    question: str,
    index: Index,
    embedder: Embedder,
    chat: StreamingChat,
    company: str = "our company",
    k: int = 5,
    min_relevance: float = 0.0,
    only: str | None = None,
) -> Iterator[tuple[str, object]]:
    """Like answer(), but yields events while working, for the chat screen:
    ("passages", tuple of Result) once search is done, ("text", piece) as the answer is
    written, and finally ("answer", Answer) after the checks. If the checks refuse the
    answer, the screen replaces what it has shown with the refusal."""
    started = time.monotonic()
    passages = tuple(index.search(question, embedder, k=k, only=only))
    yield "passages", passages
    best = max((p.similarity for p in passages), default=0.0)
    if not passages or best < min_relevance:
        refusal = Answer(question, NOT_FOUND_REPLY, True, LOW_RELEVANCE, passages)
        yield "answer", refusal
        return
    system = SYSTEM_PROMPT.format(company=company, not_found=NOT_FOUND)
    raw, shown = "", ""
    for piece in chat.stream(system, user_prompt(question, passages)):
        raw += piece
        now = visible(raw)
        if now.startswith(shown) and len(now) > len(shown):
            yield "text", now[len(shown) :]
            shown = now
    yield "answer", checked(question, raw, passages, started)


# ---------------------------------------------------------------- checking answers in eval

NUMBER = re.compile(r"\d+(?:\.\d+)?")
WORD = re.compile(r"[^\W\d_]{3,}")
IGNORED_WORDS = frozenset(
    [
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "are",
        "was",
        "were",
        "per",
        "its",
        "their",
        "has",
        "have",
        "not",
        "but",
        "any",
        "all",
        "also",
        "each",
        "every",
        "than",
        "then",
        "them",
        "they",
        "into",
        "only",
        "must",
        "mention",
        "yes",
    ]
)


def _numbers(text: str) -> set[str]:
    # "₹1,85,000" and "185000" are the same number; "2,450" -> "2450".
    return set(NUMBER.findall(re.sub(r"(?<=\d),(?=\d)", "", text)))


def _words(text: str) -> set[str]:
    return {w for w in WORD.findall(text.lower()) if w not in IGNORED_WORDS}


@dataclass
class FactCheck:
    found: int
    total: int
    missing: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.total == 0 or self.found / self.total >= 0.7


def check_facts(expected: str, answer_text: str) -> FactCheck:
    """A rough automatic check: does the answer contain the expected facts?

    The expected answer is split into facts at ";" (summaries list their must-have points
    that way). A fact with numbers needs all its numbers in the answer; a fact without
    numbers needs half of its words; text in brackets is extra context, not required.
    Good at numbers and names, blind to wording; the answers file is there for a human
    to judge the rest."""
    text = expected.split(":", 1)[1] if expected.lower().startswith("must mention:") else expected
    facts = [f.strip() for f in text.split(";") if f.strip()] or [text]
    if len(facts) > 1 and not expected.lower().startswith("must mention:"):
        facts = [text]  # a single answer that happens to contain ";" is one fact
    numbers, words = _numbers(answer_text), _words(answer_text)
    found, missing = 0, []
    for fact in facts:
        # "(2 BHK, 680 sq ft, sold)" after the answer is extra context, not required.
        core = re.sub(r"\s*\([^)]*\)", "", fact).strip() or fact
        fact_numbers, fact_words = _numbers(core), _words(core)
        if fact_numbers:
            ok = fact_numbers <= numbers
        elif fact_words:
            ok = len(fact_words & words) / len(fact_words) >= 0.5
        else:
            ok = True
        found += ok
        if not ok:
            missing.append(fact)
    return FactCheck(found, len(facts), missing)
