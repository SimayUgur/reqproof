"""Claude Code hook handlers.

``Stop`` hook (``reqproof hook stop``), behaviour set by ``hooks.stop`` in reqproof.yaml:

* ``off``   — do nothing.
* ``warn``  — never blocks; shows a message to the user when evidence is missing, stale or failing.
* ``block`` — runs verification; if the verdict is not PASS, returns ``{"decision": "block"}`` with
  the reasons so Claude keeps working. ``stop_hook_active`` is honoured to avoid infinite loops.

``SessionStart`` hook (``reqproof hook session-start``) adds a short status summary to context.
Projects without ``.reqproof/spec.json`` are ignored, so the plugin is safe to enable globally.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from .config import find_root, load_config
from .models import GateVerdict
from .store import Store
from .trust import is_trusted
from .verify import VerificationError, config_digest, spec_digest, verify, worktree_fingerprint

HOOK_VERIFY_BUDGET_SECONDS = 1100  # below the 1200 s timeout declared in plugin/hooks/hooks.json


def _read(stdin_text: str) -> dict[str, Any]:
    try:
        data = json.loads(stdin_text) if stdin_text.strip() else {}
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def stop_hook(stdin_text: str) -> tuple[int, str]:
    data = _read(stdin_text)
    if data.get("stop_hook_active"):
        return 0, ""
    root = find_root(Path(data.get("cwd") or Path.cwd()))
    store = Store(root)
    spec = store.load_spec()
    if spec is None:
        return 0, ""
    try:
        cfg = load_config(root)
    except (ValidationError, ValueError, OSError, yaml.YAMLError) as exc:
        # Fail closed: the project opted into reqproof (it has a spec) but its policy is unreadable.
        return 0, _block(f"reqproof.yaml could not be loaded ({exc}). Fix it, or set hooks.stop: off.")
    mode = cfg.hooks.stop
    if mode == "off":
        return 0, ""
    if mode == "warn":
        problem = evidence_problem(root, store, spec)
        return (0, json.dumps({"systemMessage": f"reqproof: {problem}"})) if problem else (0, "")
    # block mode: run the tests ourselves, but only an approved command.
    if not is_trusted(root, cfg.verify.command):
        return 0, json.dumps(
            {
                "systemMessage": "reqproof: the Stop hook did not run tests because the test command in reqproof.yaml "
                "has not been approved for this workspace. Review it and run `reqproof trust` in a terminal."
            }
        )
    cfg.verify.timeout_seconds = min(cfg.verify.timeout_seconds, HOOK_VERIFY_BUDGET_SECONDS)
    try:
        ev = verify(spec, cfg, root)
    except VerificationError as exc:
        return 0, _block(f"reqproof could not verify the work: {exc}")
    store.save_evidence(ev)
    if ev.verdict is GateVerdict.PASS:
        return 0, json.dumps({"systemMessage": "reqproof: evidence PASS — all required criteria verified."})
    reasons = "\n".join(f"- {r}" for r in ev.reasons[:12])
    return 0, _block(
        f"reqproof verification verdict is {ev.verdict.value.upper()}. The work is not done yet:\n{reasons}\n"
        "Fix the failing or missing tests (tag tests with the acceptance-criterion IDs), then finish. "
        "See .reqproof/EVIDENCE.md."
    )


def _block(reason: str) -> str:
    return json.dumps({"decision": "block", "reason": reason})


def evidence_problem(root: Path, store: Store, spec: object) -> str | None:
    """Why the latest evidence cannot be relied on, or None when it is a fresh, executed PASS."""
    ev = store.load_evidence()
    if ev is None:
        return "no verification evidence yet. Run `reqproof verify` before calling the work done."
    if ev.spec_sha256 != spec_digest(spec):  # type: ignore[arg-type]
        return "evidence is stale (the spec changed since the last run). Run `reqproof verify`."
    if ev.config_sha256 is not None and ev.config_sha256 != config_digest(root):
        return "evidence is stale (reqproof.yaml changed since the last run). Run `reqproof verify`."
    now = worktree_fingerprint(root)
    if ev.worktree_sha256 and now and now != ev.worktree_sha256:
        return "evidence is stale (files changed since the last verification). Run `reqproof verify`."
    if ev.execution.mode != "executed_by_reqproof":
        return "the latest evidence was imported, not produced by running the tests. Run `reqproof verify`."
    if ev.verdict is not GateVerdict.PASS:
        return f"last verification verdict is {ev.verdict.value.upper()}: " + "; ".join(ev.reasons[:3])
    return None


def session_start_hook(stdin_text: str) -> tuple[int, str]:
    data = _read(stdin_text)
    root = find_root(Path(data.get("cwd") or Path.cwd()))
    store = Store(root)
    spec = store.load_spec()
    if spec is None:
        return 0, ""
    must = sum(1 for r in spec.requirements if r.priority.value == "must")
    ev = store.load_evidence()
    if ev is None:
        status = "no verification evidence yet"
    else:
        problem = evidence_problem(root, store, spec)
        status = f"last verification {ev.verdict.value.upper()} at {ev.created_at.isoformat()}"
        if problem and "stale" in problem:
            status += " (stale)"
    text = (
        f"reqproof: this project has a requirements spec with {len(spec.requirements)} requirements "
        f"({must} mandatory) and {len(spec.acceptance_criteria)} acceptance criteria; {status}. "
        "Read .reqproof/SPEC.md and .reqproof/TASKS.md before implementing. Tag tests with acceptance-criterion "
        "IDs (e.g. test_ac_001_01_...) and run `reqproof verify` before claiming completion."
    )
    return 0, text
