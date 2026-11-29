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

import ast
import hashlib
import os
import platform
import re
import shlex
import signal
import subprocess  # nosec B404 - running the configured test command is the purpose of verify
import sys
import tempfile
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from defusedxml import ElementTree as SafeET

from . import __version__
from .config import CONFIG_FILENAME, STATE_DIRNAME, Config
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
from .trust import is_trusted

MAX_RESULTS_BYTES = 20 * 1024 * 1024


class VerificationError(RuntimeError):
    pass


class UntrustedCommandError(VerificationError):
    """The configured test command has not been approved for this workspace."""

    def __init__(self, command: list[str]) -> None:
        super().__init__(
            "The test command in reqproof.yaml has not been approved for this workspace:\n"
            f"  {shlex.join(command)}\n"
            "Review it, then run `reqproof trust` in a terminal (or `reqproof verify --trust`)."
        )
        self.command = command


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


_SEP = r"[-_.\s]"


def id_pattern(ids: Iterable[str]) -> dict[str, re.Pattern[str]]:
    """Case-insensitive patterns that tolerate a different separator but never a missing one.

    ``AC-001-01`` matches ``test_ac_001_01_x`` and ``covers: AC-001-01``; it does not match
    ``ac_001_011``, ``ac00101`` or a longer ID such as ``AC-001-01-2``. ``FR-1`` does not match
    ``fr_1_1`` (which could be ``FR-1.1``): ambiguous text links to nothing.
    """
    patterns: dict[str, re.Pattern[str]] = {}
    for ident in ids:
        parts = [re.escape(p) for p in re.split(r"[-_.\s]+", ident) if p]
        body = _SEP.join(parts)
        patterns[ident] = re.compile(rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9]|[-_.]\d)", re.IGNORECASE)
    return patterns


@dataclass(frozen=True)
class PythonTest:
    module: str  # dotted path relative to the workspace root, e.g. "tests.test_booking"
    cls: str | None
    func: str
    file: str
    text: str  # comments directly above, decorators, signature, docstring and body (+ class docstring)


def _module_name(file: Path, root: Path) -> str:
    try:
        rel = file.resolve().relative_to(root.resolve())
    except ValueError:
        rel = Path(file.name)
    return ".".join(rel.with_suffix("").parts)


def _block(lines: list[str], node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """Comment lines directly above + decorators + the function itself."""
    start = min([d.lineno for d in node.decorator_list] + [node.lineno])
    j = start - 1
    while j > 0 and lines[j - 1].strip().startswith("#"):
        j -= 1
    return "\n".join(lines[j : node.end_lineno])


def _class_header(lines: list[str], node: ast.ClassDef) -> str:
    decorators = ["\n".join(lines[d.lineno - 1 : d.end_lineno or d.lineno]) for d in node.decorator_list]
    return "\n".join([ast.get_docstring(node) or "", *decorators])


def _test_files(base: Path) -> list[Path]:
    if base.is_file():
        return [base]
    return sorted(set(base.rglob("test*.py")) | set(base.rglob("*_test.py")))


def collect_python_tests(root: Path, paths: list[Path]) -> list[PythonTest]:
    """Parse test files with ``ast`` so text is attributed to exactly one test function."""
    found: list[PythonTest] = []
    funcs = (ast.FunctionDef, ast.AsyncFunctionDef)
    for base in paths:
        for file in _test_files(base):
            try:
                source = file.read_text(encoding="utf-8", errors="replace")
                tree = ast.parse(source)
            except (OSError, SyntaxError, ValueError):
                continue
            lines = source.splitlines()
            module = _module_name(file, root)
            for node in tree.body:
                if isinstance(node, funcs) and node.name.startswith("test"):
                    found.append(PythonTest(module, None, node.name, str(file), _block(lines, node)))
                elif isinstance(node, ast.ClassDef):
                    header = _class_header(lines, node)
                    for item in node.body:
                        if isinstance(item, funcs) and item.name.startswith("test"):
                            text = header + "\n" + _block(lines, item)
                            found.append(PythonTest(module, node.name, item.name, str(file), text))
    return found


def _match_python_test(t: TestCaseResult, candidates: list[PythonTest]) -> PythonTest | None:
    """Pick the single source function for a JUnit test case, or None when ambiguous."""
    func = t.name.split("[", 1)[0]
    pool = [c for c in candidates if c.func == func]
    if t.file:
        wanted = t.file.replace("\\", "/")
        pool = [c for c in pool if c.file.replace("\\", "/").endswith(wanted)]
    if t.classname:
        cn = t.classname

        def same(c: PythonTest) -> bool:
            dotted = f"{c.module}.{c.cls}" if c.cls else c.module
            return cn == dotted or cn.endswith("." + dotted) or dotted.endswith("." + cn)

        pool = [c for c in pool if same(c)]
    return pool[0] if len(pool) == 1 else None


def link_tests(tests: list[TestCaseResult], spec: Spec, test_paths: list[Path], root: Path | None = None) -> None:
    patterns = id_pattern(spec.all_ids())
    existing = [p for p in test_paths if p.exists()]
    sources = collect_python_tests(root or Path.cwd(), existing)
    for t in tests:
        haystack = " ".join(filter(None, [t.name, t.classname or "", " ".join(t.linked_ids)]))
        source = _match_python_test(t, sources)
        if source is not None:
            haystack += "\n" + source.text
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


_PRIO_ORDER = [Priority.MUST, Priority.SHOULD, Priority.UNSPECIFIED, Priority.COULD, Priority.WONT]


def build_trace(spec: Spec, tests: list[TestCaseResult]) -> list[TraceRow]:
    by_id: dict[str, list[TestCaseResult]] = {}
    for t in tests:
        for ident in t.linked_ids:
            by_id.setdefault(ident.upper(), []).append(t)
    rows: list[TraceRow] = []
    ac_status: dict[str, TraceStatus] = {}
    req_prio = {r.id: r.priority for r in spec.requirements}
    story_prio = {s.id: s.priority for s in spec.stories}
    for ac in spec.acceptance_criteria:
        linked = by_id.get(ac.id.upper(), [])
        st = _status([t.status for t in linked])
        ac_status[ac.id] = st
        prios = [req_prio[r] for r in ac.requirement_ids if r in req_prio]
        if not prios and ac.story_id in story_prio:
            prios = [story_prio[ac.story_id]]
        prio = min(prios, key=_PRIO_ORDER.index) if prios else Priority.UNSPECIFIED
        rows.append(
            TraceRow(
                id=ac.id,
                kind="acceptance_criterion",
                priority=prio,
                status=st,
                tests=sorted({t.name for t in linked}),
                children=list(ac.requirement_ids),
            )
        )
    for req in spec.requirements:
        direct = list(by_id.get(req.id.upper(), []))
        if req.original_id and req.original_id.upper() != req.id.upper():
            direct += by_id.get(req.original_id.upper(), [])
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
    req_rows = [r for r in trace if r.kind == "requirement"]
    ac_rows = [r for r in trace if r.kind == "acceptance_criterion"]
    if not req_rows and not ac_rows:
        fail = True
        reasons.append("The specification has no requirements or acceptance criteria; there is nothing to verify.")
    elif not any(r.status is TraceStatus.VERIFIED for r in trace):
        fail = True
        reasons.append("No requirement or acceptance criterion is verified by a passing, linked test.")
    # Criteria that trace to a requirement are judged through that requirement; others on their own.
    gated = req_rows + [r for r in ac_rows if not r.children]
    for row in gated:
        level = rules.get((row.priority or Priority.UNSPECIFIED).value, "covered")
        label = "criterion " + row.id if row.kind == "acceptance_criterion" else row.id
        if level == "verified" and row.status is not TraceStatus.VERIFIED:
            fail = True
            reasons.append(f"{label} ({row.priority}) is {row.status}; policy requires verified.")
        elif level == "covered" and row.status in (TraceStatus.UNCOVERED, TraceStatus.FAILING):
            warn = True
            reasons.append(f"{label} ({row.priority}) is {row.status}; policy expects at least one linked test.")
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
    """Execute the configured command without a shell. ``{junit}`` is substituted.

    The command must have been approved for this workspace (see ``reqproof trust``). On timeout the
    whole process group is killed so no test processes are left behind.
    """
    if not cfg.verify.command:
        raise VerificationError("verify.command is empty")
    if not is_trusted(root, cfg.verify.command):
        raise UntrustedCommandError(cfg.verify.command)
    command = [part.replace("{junit}", str(junit_path)) for part in cfg.verify.command]
    started = utcnow()
    t0 = time.monotonic()
    timed_out = False
    posix = os.name == "posix"
    try:
        proc = subprocess.Popen(  # nosec B603 - argv list, no shell; command approved via reqproof trust
            command,
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env={**os.environ, "REQPROOF_VERIFY": "1"},
            start_new_session=posix,
        )
    except FileNotFoundError as exc:
        raise VerificationError(f"Cannot run {shlex.join(command)}: {exc}") from exc
    try:
        out_bytes, _ = proc.communicate(timeout=cfg.verify.timeout_seconds)
        code: int | None = proc.returncode
    except subprocess.TimeoutExpired:
        timed_out, code = True, None
        if posix:
            os.killpg(proc.pid, signal.SIGKILL)
        else:  # pragma: no cover - Windows
            proc.kill()
        out_bytes, _ = proc.communicate()
    output = (out_bytes or b"").decode("utf-8", errors="replace")
    return ExecutionRecord(
        mode="executed_by_reqproof",
        command=command,
        exit_code=code,
        started_at=started,
        duration_seconds=round(time.monotonic() - t0, 3),
        output_tail=output[-4000:],
        timed_out=timed_out,
    )


def worktree_fingerprint(root: Path) -> str | None:
    """Hash of HEAD + uncommitted changes + untracked files (excluding .reqproof/). None outside git."""
    if _git(root, "rev-parse", "--is-inside-work-tree") != "true":
        return None
    exclude = f":(exclude){STATE_DIRNAME}"
    head = _git(root, "rev-parse", "HEAD")
    diff = _git(root, "diff", "HEAD" if head else "--cached", "--binary", "--", ".", exclude) or ""
    untracked = _git(root, "ls-files", "--others", "--exclude-standard", "--", ".", exclude) or ""
    h = hashlib.sha256((head or "no-commit").encode() + b"\0" + diff.encode())
    for rel in sorted(untracked.splitlines())[:5000]:
        path = root / rel
        h.update(rel.encode() + b"\0")
        try:
            if path.is_file() and path.stat().st_size <= 10 * 1024 * 1024:
                h.update(hashlib.sha256(path.read_bytes()).digest())
        except OSError:
            continue
    return h.hexdigest()


def config_digest(root: Path) -> str | None:
    path = root / CONFIG_FILENAME
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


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
    link_tests(tests, spec, [root / p for p in cfg.verify.test_paths], root)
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
        worktree_sha256=worktree_fingerprint(root),
        config_sha256=config_digest(root),
        environment={"python": sys.version.split()[0], "platform": platform.platform(), "cwd": str(root)},
        execution=execution,
        tests=tests,
        trace=trace,
        verdict=verdict,
        reasons=reasons,
        summary=summary,
    )
