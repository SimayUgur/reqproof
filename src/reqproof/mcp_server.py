"""MCP server (stdio) exposing reqproof to any MCP client (Claude Code, Codex, IDEs).

Security: tools only read files inside the workspace root, and ``reqproof_verify`` only runs the
command configured in ``reqproof.yaml`` — a model cannot pass an arbitrary command.
Works with the MCP Python SDK v1 (``FastMCP``) and v2 (``MCPServer``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .config import find_root, load_config
from .pipeline import IntakeError, read_source, run_analysis
from .store import Store
from .trust import is_trusted
from .verify import VerificationError, verify

try:  # MCP SDK v2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # MCP SDK v1
    from mcp.server.fastmcp import FastMCP as _Server  # type: ignore[no-redef,attr-defined]

INSTRUCTIONS = (
    "reqproof keeps a requirements specification with stable IDs (REQ-001, AC-001-01) and verifies work "
    "with executed tests. Use reqproof_status first. Tag tests with acceptance-criterion IDs. Call "
    "reqproof_verify before claiming a task is complete and report its verdict honestly."
)

server = _Server(name="reqproof", instructions=INSTRUCTIONS)


def _root() -> Path:
    return find_root(Path.cwd())


def _inside(root: Path, raw: str) -> Path:
    path = (root / raw).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"{raw} is outside the workspace")
    return path


@server.tool()
def reqproof_status() -> dict[str, Any]:
    """Summarise the current specification, quality gate and latest verification evidence."""
    store = Store(_root())
    spec = store.load_spec()
    if spec is None:
        return {"spec": None, "hint": "No spec yet. Call reqproof_analyze with requirement files."}
    ev = store.load_evidence()
    q = spec.quality
    return {
        "project": spec.project,
        "requirements": len(spec.requirements),
        "mandatory": sum(r.priority.value == "must" for r in spec.requirements),
        "acceptance_criteria": len(spec.acceptance_criteria),
        "quality_verdict": q.verdict.value if q else None,
        "quality_score": q.score if q else None,
        "evidence_verdict": ev.verdict.value if ev else None,
        "evidence_reasons": ev.reasons[:10] if ev else [],
    }


@server.tool()
def reqproof_analyze(paths: list[str]) -> dict[str, Any]:
    """Analyze requirement sources (paths relative to the workspace) and save the specification."""
    root = _root()
    store = Store(root)
    try:
        sources = [read_source(_inside(root, p), p) for p in paths]
    except (IntakeError, ValueError) as exc:
        return {"error": str(exc)}
    result = run_analysis(sources, load_config(root), previous=store.load_spec())
    store.save_spec(result.spec)
    q = result.spec.quality
    if q is None:  # pragma: no cover - run_analysis always sets quality
        return {"error": "analysis produced no quality report"}
    return {
        "verdict": q.verdict.value,
        "score": q.score,
        "counts": q.counts,
        "requirements": len(result.spec.requirements),
        "top_findings": [
            f"{f.severity.value} {f.rule_id} {','.join(f.requirement_ids)}: {f.message}"
            for f in q.findings
            if f.severity.value != "info"
        ][:20],
        "warnings": result.warnings,
    }


@server.tool()
def reqproof_requirements(query: str | None = None) -> list[dict[str, Any]]:
    """List requirements (optionally filtered by a case-insensitive text query)."""
    spec = Store(_root()).load_spec()
    if spec is None:
        return []
    items = spec.requirements
    if query:
        items = [r for r in items if query.lower() in f"{r.id} {r.text} {r.category}".lower()]
    return [
        {
            "id": r.id,
            "priority": r.priority.value,
            "kind": r.kind.value,
            "text": r.text,
            "source": f"{r.source.file}:{r.source.line_start}",
        }
        for r in items
    ]


@server.tool()
def reqproof_criteria(requirement_id: str | None = None) -> list[dict[str, Any]]:
    """Acceptance criteria (Given/When/Then) — all, or only those tracing to one requirement."""
    spec = Store(_root()).load_spec()
    if spec is None:
        return []
    items = spec.acceptance_criteria
    if requirement_id:
        items = [a for a in items if requirement_id in a.requirement_ids]
    return [a.model_dump(mode="json") for a in items]


@server.tool()
def reqproof_verify() -> dict[str, Any]:
    """Run the configured test command, link results to IDs and return the evidence verdict."""
    root = _root()
    store = Store(root)
    spec = store.load_spec()
    if spec is None:
        return {"error": "No specification. Call reqproof_analyze first."}
    cfg = load_config(root)
    if not is_trusted(root, cfg.verify.command):
        return {
            "error": "The test command in reqproof.yaml has not been approved for this workspace. "
            "Ask the user to review it and run `reqproof trust` in a terminal. Do not run it yourself."
        }
    try:
        ev = verify(spec, cfg, root)
    except VerificationError as exc:
        return {"error": str(exc)}
    store.save_evidence(ev)
    return {
        "verdict": ev.verdict.value,
        "summary": ev.summary,
        "reasons": ev.reasons[:20],
        "evidence_file": ".reqproof/EVIDENCE.md",
    }


def main() -> None:
    server.run()
