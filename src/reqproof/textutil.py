"""Small, dependency-free text helpers shared by importers, rules and provenance checks."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_WS = re.compile(r"\s+")
_WORD = re.compile(r"[a-z0-9]+(?:[-'][a-z0-9]+)*")

STOPWORDS = frozenset(
    [
        "a",
        "an",
        "the",
        "and",
        "or",
        "of",
        "to",
        "in",
        "on",
        "for",
        "with",
        "by",
        "at",
        "from",
        "as",
        "is",
        "are",
        "be",
        "been",
        "being",
        "this",
        "that",
        "these",
        "those",
        "it",
        "its",
        "into",
        "than",
        "then",
        "there",
        "their",
        "they",
        "them",
        "we",
        "our",
        "you",
        "your",
        "he",
        "she",
        "his",
        "her",
        "i",
        "me",
        "my",
        "shall",
        "must",
        "should",
        "will",
        "would",
        "could",
        "may",
        "might",
        "can",
        "cannot",
        "not",
        "no",
        "do",
        "does",
        "did",
        "has",
        "have",
        "had",
        "need",
        "needs",
        "required",
        "require",
        "system",
        "able",
        "allow",
        "allows",
        "user",
        "users",
    ]
)

MODAL_PATTERN = re.compile(
    r"\b(shall not|must not|should not|will not|won't|shall|must|should|will need to|will|needs? to|has to|have to|"
    r"is required to|are required to|is expected to|are expected to|would like|wants? to|may|could|can't|cannot)\b",
    re.IGNORECASE,
)


def normalize(text: str) -> str:
    """Lower-case, strip accents' compatibility forms, collapse whitespace and Markdown emphasis."""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("**", "").replace("__", "").replace("`", "")
    text = text.replace("’", "'").replace("“", '"').replace("”", '"')
    return _WS.sub(" ", text).strip().lower()


def words(text: str) -> list[str]:
    return _WORD.findall(normalize(text))


def content_words(text: str) -> set[str]:
    return {w for w in words(text) if w not in STOPWORDS and not w.isdigit() and len(w) > 2}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


@dataclass(frozen=True)
class Sentence:
    text: str
    line_start: int  # 1-based
    line_end: int
    section: str | None


_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_BULLET = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+")
_SPEAKER = re.compile(r"^\s*(?:\[?\(?\d{1,2}:\d{2}(?::\d{2})?\)?\]?\s*)?([A-Z][\w .'-]{0,40}?)\s*:\s+(?=\S)")
_TIMESTAMP = re.compile(r"^\s*\[?\(?\d{1,2}:\d{2}(?::\d{2})?\)?\]?\s*")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'(\[])")
_ABBREV = re.compile(r"\b(e\.g|i\.e|etc|vs|approx|incl|min|max|no)\.$", re.IGNORECASE)


def strip_speaker(line: str) -> tuple[str, str | None]:
    """Remove a transcript speaker label such as ``[00:12] Priya:``; return (text, speaker)."""
    m = _SPEAKER.match(line)
    if m and len(m.group(1).split()) <= 4:
        return line[m.end() :], m.group(1).strip()
    return _TIMESTAMP.sub("", line, count=1), None


def split_sentences(text: str) -> list[Sentence]:
    """Split Markdown/plain text into sentences, tracking line numbers and current heading.

    Bullets and lines that start a new paragraph always begin a new sentence. A sentence may
    continue over several physical lines (wrapped paragraphs).
    """
    sentences: list[Sentence] = []
    section: str | None = None
    buf: list[str] = []
    buf_start = 0
    buf_end = 0

    def flush() -> None:
        nonlocal buf
        if not buf:
            return
        joined = _WS.sub(" ", " ".join(buf)).strip()
        if joined:
            for part in _split_keep_abbrev(joined):
                sentences.append(Sentence(part, buf_start, buf_end, section))
        buf = []

    for idx, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip()
        heading = _HEADING.match(line)
        if heading:
            flush()
            section = heading.group(2).strip()
            continue
        if not line.strip() or line.strip().startswith(("```", "|---", "<!--")):
            flush()
            continue
        content, _speaker = strip_speaker(line)
        is_bullet = bool(_BULLET.match(content))
        if is_bullet or _speaker is not None:
            flush()
            content = _BULLET.sub("", content, count=1)
        if not buf:
            buf_start = idx
        buf.append(content.strip())
        buf_end = idx
    flush()
    return sentences


def _split_keep_abbrev(text: str) -> list[str]:
    parts = _SENTENCE_END.split(text)
    merged: list[str] = []
    for part in parts:
        if merged and _ABBREV.search(merged[-1]):
            merged[-1] = f"{merged[-1]} {part}"
        else:
            merged.append(part)
    return [p.strip() for p in merged if p.strip()]


_NUMBER_UNIT = re.compile(
    r"(?P<num>\d+(?:[.,]\d+)?)\s*(?P<unit>%|percent|ms|milliseconds?|s\b|sec(?:onds?)?|minutes?|mins?|hours?|"
    r"hrs?|days?|weeks?|months?|years?|kb|mb|gb|tb|requests?|rps|users?|concurrent|times|x\b|attempts?|"
    r"characters?|chars?|digits?|items?|records?|seats?|nines)",
    re.IGNORECASE,
)


def quantities(text: str) -> list[tuple[float, str]]:
    """Return (value, canonical unit) pairs found in the text."""
    found = []
    for m in _NUMBER_UNIT.finditer(text):
        value = float(m.group("num").replace(",", "."))
        found.append((value, canonical_unit(m.group("unit"))))
    return found


def canonical_unit(unit: str) -> str:
    u = unit.lower().rstrip("s") if unit.lower() not in {"s", "ms", "rps", "x"} else unit.lower()
    aliases = {
        "percent": "%",
        "millisecond": "ms",
        "sec": "s",
        "second": "s",
        "min": "minute",
        "hr": "hour",
        "request": "request",
        "char": "character",
    }
    return aliases.get(u, u)
