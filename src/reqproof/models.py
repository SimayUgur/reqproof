"""Typed artefacts that flow through the reqproof pipeline.

Every stage consumes and produces these Pydantic models. They are serialisable to JSON,
carry stable IDs, and keep provenance back to the source text, so that any claim in a
report can be traced to a line in an input file or to an executed test.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

SCHEMA_VERSION = "1.0"


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


class StrEnum(str, Enum):
    def __str__(self) -> str:
        return self.value


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class Priority(StrEnum):
    MUST = "must"
    SHOULD = "should"
    COULD = "could"
    WONT = "wont"
    UNSPECIFIED = "unspecified"


class RequirementKind(StrEnum):
    FUNCTIONAL = "functional"
    NON_FUNCTIONAL = "non_functional"
    CONSTRAINT = "constraint"


class ProvenanceStatus(StrEnum):
    VERIFIED = "verified"  # excerpt found verbatim (normalised) in the source
    PARTIAL = "partial"  # strong fuzzy match, needs a human glance
    UNVERIFIED = "unverified"  # not found: treated as a possible hallucination


class Origin(StrEnum):
    DETERMINISTIC = "deterministic"
    IMPORTED = "imported"
    LLM = "llm"


class SourceRef(BaseModel):
    file: str
    line_start: int
    line_end: int
    excerpt: str
    provenance: ProvenanceStatus = ProvenanceStatus.VERIFIED


class SourceDocument(BaseModel):
    path: str
    sha256: str
    format: str
    line_count: int


class Requirement(BaseModel):
    id: str
    text: str
    kind: RequirementKind = RequirementKind.FUNCTIONAL
    category: str | None = None
    priority: Priority = Priority.UNSPECIFIED
    actor: str | None = None
    original_id: str | None = None
    ears_pattern: str | None = None
    section: str | None = None
    tags: list[str] = Field(default_factory=list)
    source: SourceRef
    origin: Origin = Origin.DETERMINISTIC


class Finding(BaseModel):
    rule_id: str
    rule_name: str
    severity: Severity
    characteristic: str  # ISO/IEC/IEEE 29148 quality characteristic it relates to
    message: str
    requirement_ids: list[str] = Field(default_factory=list)
    evidence: str | None = None
    suggestion: str | None = None
    question: str | None = None
    origin: Origin = Origin.DETERMINISTIC


class AcceptanceCriterion(BaseModel):
    id: str
    title: str
    requirement_ids: list[str] = Field(default_factory=list)
    story_id: str | None = None
    given: list[str] = Field(default_factory=list)
    when: list[str] = Field(default_factory=list)
    then: list[str] = Field(default_factory=list)
    kind: str = "positive"  # positive | negative | measurement | imported
    origin: Origin = Origin.DETERMINISTIC
    needs_review: bool = True


class UserStory(BaseModel):
    id: str
    title: str
    actor: str
    capability: str
    benefit: str | None = None
    requirement_ids: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    priority: Priority = Priority.UNSPECIFIED
    origin: Origin = Origin.DETERMINISTIC


class GateVerdict(StrEnum):
    PASS = "pass"  # noqa: S105  # nosec B105 - a verdict, not a password
    WARN = "warn"
    FAIL = "fail"


class QualityReport(BaseModel):
    score: float
    verdict: GateVerdict
    counts: dict[str, int]
    findings: list[Finding]
    missing_categories: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    rules_version: str = "1"


class Approval(BaseModel):
    approver: str
    approved_at: datetime = Field(default_factory=utcnow)
    spec_sha256: str
    note: str | None = None


class UsageRecord(BaseModel):
    stage: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float | None = None


class Spec(BaseModel):
    schema_version: str = SCHEMA_VERSION
    tool_version: str
    project: str
    generated_at: datetime = Field(default_factory=utcnow)
    sources: list[SourceDocument] = Field(default_factory=list)
    requirements: list[Requirement] = Field(default_factory=list)
    stories: list[UserStory] = Field(default_factory=list)
    acceptance_criteria: list[AcceptanceCriterion] = Field(default_factory=list)
    quality: QualityReport | None = None
    approvals: list[Approval] = Field(default_factory=list)
    usage: list[UsageRecord] = Field(default_factory=list)

    def requirement(self, req_id: str) -> Requirement | None:
        return next((r for r in self.requirements if r.id == req_id), None)

    def all_ids(self) -> list[str]:
        ids = [r.id for r in self.requirements]
        ids += [r.original_id for r in self.requirements if r.original_id and _is_token_id(r.original_id)]
        ids += [a.id for a in self.acceptance_criteria]
        return list(dict.fromkeys(ids))


def _is_token_id(value: str) -> bool:
    return bool(value) and " " not in value and any(ch.isdigit() for ch in value)


class TestStatus(StrEnum):
    __test__ = False  # not a pytest test class

    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"
    SKIPPED = "skipped"


class TestCaseResult(BaseModel):
    __test__ = False  # not a pytest test class

    name: str
    classname: str | None = None
    file: str | None = None
    status: TestStatus
    duration_seconds: float = 0.0
    message: str | None = None
    linked_ids: list[str] = Field(default_factory=list)


class TraceStatus(StrEnum):
    VERIFIED = "verified"  # at least one linked passing test, none failing
    FAILING = "failing"  # at least one linked failing test
    PARTIAL = "partial"  # some criteria verified, others not
    UNVERIFIED = "unverified"  # linked tests exist but none passed (e.g. skipped)
    UNCOVERED = "uncovered"  # no linked test at all


class TraceRow(BaseModel):
    id: str
    kind: str  # requirement | acceptance_criterion
    priority: Priority | None = None
    status: TraceStatus
    tests: list[str] = Field(default_factory=list)
    children: list[str] = Field(default_factory=list)


class ExecutionRecord(BaseModel):
    mode: str  # executed_by_reqproof | imported_results
    command: list[str] | None = None
    exit_code: int | None = None
    started_at: datetime | None = None
    duration_seconds: float | None = None
    output_tail: str | None = None
    timed_out: bool = False


class Evidence(BaseModel):
    schema_version: str = SCHEMA_VERSION
    tool_version: str
    created_at: datetime = Field(default_factory=utcnow)
    project: str
    spec_sha256: str
    results_sha256: str | None = None
    git_commit: str | None = None
    git_dirty: bool | None = None
    worktree_sha256: str | None = None  # HEAD + uncommitted changes + untracked files at verification time
    config_sha256: str | None = None  # reqproof.yaml used for the run
    environment: dict[str, Any] = Field(default_factory=dict)
    execution: ExecutionRecord
    tests: list[TestCaseResult] = Field(default_factory=list)
    trace: list[TraceRow] = Field(default_factory=list)
    verdict: GateVerdict
    reasons: list[str] = Field(default_factory=list)
    summary: dict[str, int] = Field(default_factory=dict)
