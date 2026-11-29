"""Provenance checks: does a cited excerpt really exist in the source text?

This is the hallucination guard for anything an LLM proposes. It is a pure function and
deterministic: exact (normalised) substring → VERIFIED; strong token overlap with a window of
the source → PARTIAL; otherwise UNVERIFIED. Unverified items never enter the specification.
"""

from __future__ import annotations

from .models import ProvenanceStatus
from .textutil import normalize, words


def locate(excerpt: str, source_text: str, partial_threshold: float = 0.8) -> tuple[ProvenanceStatus, int, int]:
    """Return (status, line_start, line_end) for ``excerpt`` within ``source_text``.

    Line numbers are 1-based; (0, 0) when not found.
    """
    target = normalize(excerpt)
    if not target:
        return ProvenanceStatus.UNVERIFIED, 0, 0
    lines = source_text.splitlines()
    norm_lines = [normalize(line) for line in lines]

    # Exact match on a sliding window of up to 6 joined lines (excerpts can wrap).
    for width in range(1, 7):
        for i in range(0, max(0, len(norm_lines) - width + 1)):
            window = " ".join(x for x in norm_lines[i : i + width] if x)
            if target in window:
                return ProvenanceStatus.VERIFIED, i + 1, i + width

    # Fuzzy: share of excerpt tokens present in the best window.
    target_tokens = words(excerpt)
    if not target_tokens:
        return ProvenanceStatus.UNVERIFIED, 0, 0
    best, best_span = 0.0, (0, 0)
    for width in range(1, 7):
        for i in range(0, max(0, len(lines) - width + 1)):
            window_tokens = set(words(" ".join(lines[i : i + width])))
            if not window_tokens:
                continue
            ratio = sum(1 for t in target_tokens if t in window_tokens) / len(target_tokens)
            if ratio > best:
                best, best_span = ratio, (i + 1, i + width)
    if best >= partial_threshold:
        return ProvenanceStatus.PARTIAL, *best_span
    return ProvenanceStatus.UNVERIFIED, 0, 0
