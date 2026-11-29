"""The analysis pipeline: intake → import → (LLM proposals) → IDs → quality → stories & criteria.

Stages are plain functions over typed artefacts; there is no hidden global state. The
pipeline is linear on purpose (simple to reason about, easy to replay); parallelism, where
useful, belongs inside a stage.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__
from .config import Config
from .importers import TOKEN_ID, ImportResult, detect_format, import_source
from .llm import Ledger, LLMError, make_provider, propose_requirements, refine_criteria, review_requirements
from .models import Finding, Origin, Requirement, SourceDocument, Spec
from .quality import analyze
from .stories import build_stories_and_criteria
from .textutil import content_words, jaccard, normalize

MAX_FILE_BYTES = 2 * 1024 * 1024
TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".feature", ".rst", ".text", ""}


class IntakeError(ValueError):
    """Raised with a stable reason code when an input is rejected."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code


@dataclass
class Source:
    path: str
    text: str
    sha256: str
    format: str


@dataclass
class PipelineResult:
    spec: Spec
    warnings: list[str] = field(default_factory=list)


def read_source(path: Path, display: str | None = None) -> Source:
    if not path.is_file():
        raise IntakeError("not_found", f"{path} does not exist or is not a file")
    if path.suffix.lower() not in TEXT_SUFFIXES:
        raise IntakeError(
            "unsupported_type",
            f"{path.name}: only text formats are supported in v0.1 "
            f"({', '.join(sorted(s for s in TEXT_SUFFIXES if s))})",
        )
    size = path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise IntakeError("too_large", f"{path.name} is {size} bytes; limit is {MAX_FILE_BYTES}")
    raw = path.read_bytes()
    return source_from_bytes(display or str(path), raw)


def source_from_bytes(name: str, raw: bytes) -> Source:
    if b"\x00" in raw[:8192]:
        raise IntakeError("binary", f"{name} looks like a binary file")
    if len(raw) > MAX_FILE_BYTES:
        raise IntakeError("too_large", f"{name} exceeds {MAX_FILE_BYTES} bytes")
    text = raw.decode("utf-8-sig", errors="replace")
    if not text.strip():
        raise IntakeError("empty", f"{name} is empty")
    return Source(path=name, text=text, sha256=hashlib.sha256(raw).hexdigest(), format=detect_format(name, text))


# --------------------------------------------------------------------------- IDs


def assign_requirement_ids(reqs: list[Requirement], previous: Spec | None) -> None:
    """Assign stable IDs.

    1. Keep a source ID (``FR-001``) when it is a token ID and unique.
    2. Otherwise reuse the ID of a previous requirement with (nearly) the same text.
    3. Otherwise take the next free ``REQ-nnn``.
    """
    used: set[str] = set()
    prev = previous.requirements if previous else []
    prev_bags = [(p, content_words(p.text), normalize(p.text)) for p in prev]
    max_num = max((int(m.group(1)) for p in prev if (m := re.fullmatch(r"REQ-(\d+)", p.id))), default=0)
    pending: list[Requirement] = []
    for req in reqs:
        oid = (req.original_id or "").upper()
        if oid and TOKEN_ID.match(oid) and oid not in used:
            req.id = oid
            used.add(oid)
            continue
        norm, bag = normalize(req.text), content_words(req.text)
        match = next((p for p, b, n in prev_bags if p.id not in used and (n == norm or jaccard(b, bag) >= 0.9)), None)
        if match:
            req.id = match.id
            used.add(match.id)
        else:
            pending.append(req)
    counter = max_num
    for req in pending:
        counter += 1
        while f"REQ-{counter:03d}" in used:
            counter += 1
        req.id = f"REQ-{counter:03d}"
        used.add(req.id)


def _merge_llm(deterministic: list[Requirement], proposed: list[Requirement]) -> list[Requirement]:
    """Add LLM proposals that do not duplicate a deterministic requirement from the same lines."""
    merged = list(deterministic)
    for p in proposed:
        overlap = any(
            d.source.file == p.source.file
            and d.source.line_start <= p.source.line_end
            and p.source.line_start <= d.source.line_end
            for d in deterministic
        )
        duplicate = any(jaccard(content_words(d.text), content_words(p.text)) >= 0.7 for d in merged)
        if not overlap and not duplicate:
            merged.append(p)
    return merged


# --------------------------------------------------------------------------- main entry


def run_analysis(
    sources: list[Source],
    cfg: Config,
    previous: Spec | None = None,
    use_llm: bool | None = None,
    llm_client: object | None = None,
) -> PipelineResult:
    warnings: list[str] = []
    imports: list[ImportResult] = []
    for src in sources:
        imports.append(import_source(src.path, src.text, src.format))

    requirements: list[Requirement] = [r for imp in imports for r in imp.requirements]
    questions = [q for imp in imports for (q, _f, _l) in imp.questions]

    provider = None
    ledger = Ledger(cfg)
    llm_findings: list[Finding] = []
    want_llm = cfg.provider.name != "offline" if use_llm is None else use_llm
    if want_llm:
        try:
            provider = make_provider(cfg, llm_client)  # type: ignore[arg-type]
        except LLMError as exc:
            warnings.append(f"LLM disabled: {exc}")
    if provider is not None:
        for src, imp in zip(sources, imports, strict=True):
            if imp.format != "text":
                continue
            try:
                proposed, rejected = propose_requirements(provider, ledger, src.path, src.text)
                requirements = _merge_llm(requirements, proposed)
                llm_findings.extend(rejected)
            except LLMError as exc:
                warnings.append(f"LLM extraction skipped for {src.path}: {exc}")

    assign_requirement_ids(requirements, previous)

    # Resolve importer-local references (original IDs and "#index") to final IDs.
    resolve: dict[str, str] = {}
    for imp in imports:
        for r in imp.requirements:
            if r.original_id:
                resolve[r.original_id.upper()] = r.id
    for r in requirements:
        resolve[r.id] = r.id

    if provider is not None and requirements:
        try:
            llm_findings.extend(review_requirements(provider, ledger, requirements))
        except LLMError as exc:
            warnings.append(f"LLM review skipped: {exc}")

    quality = analyze(requirements, cfg.quality, questions, llm_findings)

    prev_ac: dict[tuple[str, str], str] = {}
    if previous:
        for ac in previous.acceptance_criteria:
            for rid in ac.requirement_ids:
                prev_ac[(rid, ac.title.lower())] = ac.id

    # Resolve importer-local references ("#index" or source IDs) to final requirement IDs.
    for imp in imports:
        for crit in imp.criteria:
            refs: list[str] = []
            for ref in crit.requirement_refs:
                if ref.startswith("#") and ref[1:].isdigit() and int(ref[1:]) < len(imp.requirements):
                    refs.append(imp.requirements[int(ref[1:])].id)
                elif ref.upper() in resolve:
                    refs.append(resolve[ref.upper()])
                else:
                    warnings.append(f"{crit.file}:{crit.line}: tag {ref} does not match any requirement")
            crit.requirement_refs = refs
    identity = {r.id: r.id for r in requirements}
    stories, criteria = build_stories_and_criteria(
        requirements,
        [st for imp in imports for st in imp.stories],
        [c for imp in imports for c in imp.criteria],
        identity,
        prev_ac,
    )

    if provider is not None and criteria:
        try:
            refine_criteria(provider, ledger, requirements, criteria)
        except LLMError as exc:
            warnings.append(f"LLM refinement skipped: {exc}")

    spec = Spec(
        tool_version=__version__,
        project=cfg.project,
        sources=[
            SourceDocument(path=s.path, sha256=s.sha256, format=s.format, line_count=len(s.text.splitlines()))
            for s in sources
        ],
        requirements=requirements,
        stories=stories,
        acceptance_criteria=criteria,
        quality=quality,
        approvals=[],
        usage=ledger.records,
    )
    if any(r.origin is Origin.LLM for r in requirements):
        warnings.append("Some requirements were proposed by an LLM; review items marked origin=llm.")
    return PipelineResult(spec=spec, warnings=warnings)
