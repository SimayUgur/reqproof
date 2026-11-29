"""Independent verification: run the tests (or import results), link them to IDs, decide.

Evidence is only ever derived from executed test results in JUnit XML — the de-facto
interchange format produced by pytest, Jest (jest-junit), Vitest, Go (go-junit-report),
Maven/Gradle Surefire, .NET (JunitXml.TestLogger) and most CI systems. An agent's claim that
"the tests pass" is never accepted as evidence.

Tests are linked to requirement / acceptance-criterion IDs through:

1. the test name or class name (``test_ac_001_01_rejects_double_booking``),
2. JUnit ``<property>`` values (pytest ``record_property("covers", "AC-001-01")``),
3. for Python test files, any ID mentioned in the test function's decorators, docstring
   or body (e.g. ``# covers: AC-001-01``).
"""

from __future__ import annotations

import hashlib
import os
import platform
import re
import shlex
import subprocess  # nosec B404 - running the configured test command is the purpose of verify
import sys
import tempfile
import time
from collections.abc import Iterable
from pathlib import Path

from defusedxml import ElementTree as SafeET

from . import __version__
from .config import Config
from .models import (
    Evidence,
    ExecutionRecord,
    GateVerdict,
    Priority,
    Spec,
    TestCaseResult,
    TestStatus,
    TraceRow,
    TraceStatus,
    utcnow,
)

MAX_RESULTS_BYTES = 20 * 1024 * 1024


class VerificationError(RuntimeError):
    pass


# --------------------------------------------------------------------------- JUnit


def parse_junit(xml_bytes: bytes) -> list[TestCaseResult]:
    if len(xml_bytes) > MAX_RESULTS_BYTES:
        raise VerificationError("JUnit XML exceeds the 20 MB limit")
    try:
        root = SafeET.fromstring(xml_bytes)
    except Exception as exc:  # defusedxml raises several exception types
        raise VerificationError(f"Could not parse JUnit XML: {exc}") from exc
    results: list[TestCaseResult] = []
    for case in root.iter("testcase"):
        status = TestStatus.PASSED
        message = None
        for child in case:
            tag = child.tag.lower()
            if tag == "failure":
                status, message = TestStatus.FAILED, child.get("message") or (child.text or "")[:500]
            elif tag == "error":
                status, message = TestStatus.ERROR, child.get("message") or (child.text or "")[:500]
            elif tag == "skipped" and status is TestStatus.PASSED:
                status, message = TestStatus.SKIPPED, child.get("message")
        props = [p.get("value", "") for p in case.iter("property")]
        try:
            duration = float(case.get("time") or 0.0)
        except ValueError:
            duration = 0.0
        results.append(
            TestCaseResult(
                name=case.get("name", ""),
                classname=case.get("classname"),
                file=case.get("file"),
                status=status,
                duration_seconds=duration,
                message=(message or None) and message[:500],
                linked_ids=[p for p in props if p],
            )
        )
    return results


# --------------------------------------------------------------------------- linking


def id_pattern(ids: Iterable[str]) -> dict[str, re.Pattern[str]]:
    """Separator-tolerant, case-insensitive patterns: AC-001-01 matches ``ac_001_01``."""
    patterns: dict[str, re.Pattern[str]] = {}
    for ident in ids:
        parts = [re.escape(p) for p in re.split(r"[-_.\s]+", ident) if p]
        body = r"[-_.\s]?".join(parts)
        patterns[ident] = re.compile(rf"(?<![A-Za-z0-9]){body}(?![0-9])", re.IGNORECASE)
    return patterns


_DEF_LINE = re.compile(r"^[ \t]*(?:async[ \t]+)?def[ \t]+(test\w*)[ \t]*\(")


def _python_test_bodies(paths: list[Path]) -> dict[str, str]:
    """Map Python test function names to their decorators, comments and body (best effort).

    A block starts at the decorator/comment lines directly above ``def test_*`` and ends where
    the next test block starts, so IDs never leak between neighbouring tests.
    """
    bodies: dict[str, str] = {}
    for base in paths:
        files = [base] if base.is_file() else sorted(set(base.rglob("test*.py")) | set(base.rglob("*_test.py")))
        for file in files:
            try:
                lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            starts: list[tuple[int, str]] = []
            for i, line in enumerate(lines):
                m = _DEF_LINE.match(line)
                if not m:
                    continue
                j = i
                while j > 0 and lines[j - 1].lstrip().startswith(("@", "#")):
                    j -= 1
                starts.append((j, m.group(1)))
            for k, (j, name) in enumerate(starts):
                stop = starts[k + 1][0] if k + 1 < len(starts) else len(lines)
                bodies[name] = bodies.get(name, "") + "\n" + "\n".join(lines[j:stop])
    return bodies


def link_tests(tests: list[TestCaseResult], spec: Spec, test_paths: list[Path]) -> None:
    patterns = id_pattern(spec.all_ids())
    bodies = _python_test_bodies([p for p in test_paths if p.exists()])
    for t in tests:
        haystack = " ".join(filter(None, [t.name, t.classname or "", " ".join(t.linked_ids)]))
        func = t.name.split("[", 1)[0]
        haystack += "\n" + bodies.get(func, "")
        found = [ident for ident, pat in patterns.items() if pat.search(haystack)]
        t.linked_ids = sorted(set(found))


# --------------------------------------------------------------------------- trace & gate


def _status(statuses: list[TestStatus]) -> TraceStatus:
    if not statuses:
        return TraceStatus.UNCOVERED
    if any(s in (TestStatus.FAILED, TestStatus.ERROR) for s in statuses):
        return TraceStatus.FAILING
    if any(s is TestStatus.PASSED for s in statuses):
        return TraceStatus.VERIFIED
    return TraceStatus.UNVERIFIED


def build_trace(spec: Spec, tests: list[TestCaseResult]) -> list[TraceRow]:
    by_id: dict[str, list[TestCaseResult]] = {}
    for t in tests:
        for ident in t.linked_ids:
            by_id.setdefault(ident, []).append(t)
    rows: list[TraceRow] = []
    ac_status: dict[str, TraceStatus] = {}
    for ac in spec.acceptance_criteria:
        linked = by_id.get(ac.id, [])
        st = _status([t.status for t in linked])
        ac_status[ac.id] = st
        rows.append(
            TraceRow(id=ac.id, kind="acceptance_criterion", status=st, tests=[t.name for t in linked], children=[])
        )
    for req in spec.requirements:
        direct = by_id.get(req.id, []) + (by_id.get(req.original_id.upper(), []) if req.original_id else [])
        acs = [ac.id for ac in spec.acceptance_criteria if req.id in ac.requirement_ids]
        child_states = [ac_status[a] for a in acs]
        direct_state = _status([t.status for t in direct]) if direct else None
        states = child_states + ([direct_state] if direct_state else [])
        if not states or all(s is TraceStatus.UNCOVERED for s in states):
            st = TraceStatus.UNCOVERED
        elif any(s is TraceStatus.FAILING for s in states):
            st = TraceStatus.FAILING
        elif all(s is TraceStatus.VERIFIED for s in states) or (
            direct_state is TraceStatus.VERIFIED and not child_states
        ):
            st = TraceStatus.VERIFIED
        elif any(s is TraceStatus.VERIFIED for s in states):
            st = TraceStatus.PARTIAL
        else:
            st = TraceStatus.UNVERIFIED
        rows.append(
            TraceRow(
                id=req.id,
                kind="requirement",
                priority=req.priority,
                status=st,
                tests=sorted({t.name for t in direct}),
                children=acs,
            )
        )
    return rows


def decide(
    spec: Spec, cfg: Config, trace: list[TraceRow], tests: list[TestCaseResult], execution: ExecutionRecord
) -> tuple[GateVerdict, list[str]]:
    reasons: list[str] = []
    fail = False
    warn = False
    if execution.mode == "executed_by_reqproof":
        if execution.timed_out:
            fail = True
            reasons.append("Test command timed out.")
        elif execution.exit_code not in (0, None):
            fail = True
            reasons.append(f"Test command exited with code {execution.exit_code}.")
    if not tests:
        fail = True
        reasons.append("No test results were found; nothing can be verified.")
    failing = [t.name for t in tests if t.status in (TestStatus.FAILED, TestStatus.ERROR)]
    if failing:
        fail = True
        reasons.append(f"{len(failing)} failing test(s): {', '.join(failing[:5])}{'…' if len(failing) > 5 else ''}")
    rules = cfg.verify.require
    for row in trace:
        if row.kind != "requirement":
            continue
        level = rules.get((row.priority or Priority.UNSPECIFIED).value, "none")
        if level == "verified" and row.status is not TraceStatus.VERIFIED:
            fail = True
            reasons.append(f"{row.id} ({row.priority}) is {row.status}; policy requires verified.")
        elif level == "covered" and row.status in (TraceStatus.UNCOVERED, TraceStatus.FAILING):
            warn = True
            reasons.append(f"{row.id} ({row.priority}) is {row.status}; policy expects at least one linked test.")
    if fail:
        return GateVerdict.FAIL, reasons
    if warn:
        return GateVerdict.WARN, reasons
    return GateVerdict.PASS, reasons or ["All policy requirements are verified by passing tests."]


# --------------------------------------------------------------------------- execution


def _git(root: Path, *args: str) -> str | None:
    try:
        # git is resolved from PATH on purpose; arguments are fixed by reqproof, never user input.
        out = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=10, check=False)  # noqa: S607  # nosec B603 B607
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def run_tests(cfg: Config, root: Path, junit_path: Path) -> ExecutionRecord:
    """Execute the configured command without a shell. ``{junit}`` is substituted."""
    command = [part.replace("{junit}", str(junit_path)) for part in cfg.verify.command]
    if not command:
        raise VerificationError("verify.command is empty")
    started = utcnow()
    t0 = time.monotonic()
    timed_out = False
    try:
        proc = subprocess.run(  # nosec B603 - argv list, no shell; command comes from the committed config
            command,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=cfg.verify.timeout_seconds,
            check=False,
            env={**os.environ, "REQPROOF_VERIFY": "1"},
        )
        code, output = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired as exc:
        timed_out, code = True, None
        output = str(exc.stdout or "")
    except FileNotFoundError as exc:
        raise VerificationError(f"Cannot run {shlex.join(command)}: {exc}") from exc
    return ExecutionRecord(
        mode="executed_by_reqproof",
        command=command,
        exit_code=code,
        started_at=started,
        duration_seconds=round(time.monotonic() - t0, 3),
        output_tail=output[-4000:],
        timed_out=timed_out,
    )


def spec_digest(spec: Spec) -> str:
    payload = spec.model_dump_json(exclude={"generated_at", "approvals", "usage"}).encode()
    return hashlib.sha256(payload).hexdigest()


def verify(
    spec: Spec, cfg: Config, root: Path, junit_file: Path | None = None, junit_bytes: bytes | None = None
) -> Evidence:
    """Produce an evidence record.

    * With neither ``junit_file`` nor ``junit_bytes``: run ``verify.command`` and read its JUnit output.
    * Otherwise: import existing results (recorded honestly as ``imported_results``).
    """
    if junit_bytes is None and junit_file is None:
        with tempfile.TemporaryDirectory(prefix="reqproof-") as tmp:
            junit_path = Path(tmp) / "junit.xml"
            execution = run_tests(cfg, root, junit_path)
            if not junit_path.exists():
                raise VerificationError(
                    "The test command did not write JUnit XML to {junit}. "
                    "Check verify.command in reqproof.yaml (pytest: --junitxml={junit})."
                    + (f"\nOutput tail:\n{execution.output_tail[-800:]}" if execution.output_tail else "")
                )
            junit_bytes = junit_path.read_bytes()
    else:
        if junit_bytes is None and junit_file is not None:
            if junit_file.stat().st_size > MAX_RESULTS_BYTES:
                raise VerificationError("JUnit XML exceeds the 20 MB limit")
            junit_bytes = junit_file.read_bytes()
        execution = ExecutionRecord(mode="imported_results")
    if junit_bytes is None:  # pragma: no cover - both branches above set it
        raise VerificationError("no test results to verify")
    tests = parse_junit(junit_bytes)
    link_tests(tests, spec, [root / p for p in cfg.verify.test_paths])
    trace = build_trace(spec, tests)
    verdict, reasons = decide(spec, cfg, trace, tests, execution)
    summary = {
        "tests": len(tests),
        "passed": sum(t.status is TestStatus.PASSED for t in tests),
        "failed": sum(t.status in (TestStatus.FAILED, TestStatus.ERROR) for t in tests),
        "skipped": sum(t.status is TestStatus.SKIPPED for t in tests),
        "linked_tests": sum(bool(t.linked_ids) for t in tests),
        "requirements": sum(r.kind == "requirement" for r in trace),
        "requirements_verified": sum(r.kind == "requirement" and r.status is TraceStatus.VERIFIED for r in trace),
        "criteria": sum(r.kind == "acceptance_criterion" for r in trace),
        "criteria_verified": sum(r.kind == "acceptance_criterion" and r.status is TraceStatus.VERIFIED for r in trace),
    }
    dirty = _git(root, "status", "--porcelain")
    return Evidence(
        tool_version=__version__,
        project=spec.project,
        spec_sha256=spec_digest(spec),
        results_sha256=hashlib.sha256(junit_bytes).hexdigest(),
        git_commit=_git(root, "rev-parse", "HEAD"),
        git_dirty=None if dirty is None else bool(dirty),
        environment={"python": sys.version.split()[0], "platform": platform.platform(), "cwd": str(root)},
        execution=execution,
        tests=tests,
        trace=trace,
        verdict=verdict,
        reasons=reasons,
        summary=summary,
    )
