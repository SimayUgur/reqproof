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

from .config import find_root, load_config
from .models import GateVerdict
from .store import Store
from .verify import VerificationError, spec_digest, verify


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
    cfg = load_config(root)
    mode = cfg.hooks.stop
    if mode == "off":
        return 0, ""
    if mode == "warn":
        ev = store.load_evidence()
        if ev is None:
            msg = "reqproof: no verification evidence yet. Run `reqproof verify` before calling the work done."
        elif ev.spec_sha256 != spec_digest(spec):
            msg = "reqproof: evidence is stale (the spec changed since the last run). Run `reqproof verify`."
        elif ev.verdict is not GateVerdict.PASS:
            msg = f"reqproof: last verification verdict is {ev.verdict.value.upper()}: " + "; ".join(ev.reasons[:3])
        else:
            return 0, ""
        return 0, json.dumps({"systemMessage": msg})
    try:
        ev = verify(spec, cfg, root)
    except VerificationError as exc:
        return 0, json.dumps({"decision": "block", "reason": f"reqproof could not verify the work: {exc}"})
    store.save_evidence(ev)
    if ev.verdict is GateVerdict.PASS:
        return 0, json.dumps({"systemMessage": "reqproof: evidence PASS — all required criteria verified."})
    reasons = "\n".join(f"- {r}" for r in ev.reasons[:12])
    return 0, json.dumps(
        {
            "decision": "block",
            "reason": (
                f"reqproof verification verdict is {ev.verdict.value.upper()}. The work is not done yet:\n{reasons}\n"
                "Fix the failing or missing tests (tag tests with the acceptance-criterion IDs), then finish. "
                "See .reqproof/EVIDENCE.md."
            ),
        }
    )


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
        stale = " (stale: spec changed)" if ev.spec_sha256 != spec_digest(spec) else ""
        status = f"last verification {ev.verdict.value.upper()} at {ev.created_at.isoformat()}{stale}"
    text = (
        f"reqproof: this project has a requirements spec with {len(spec.requirements)} requirements "
        f"({must} mandatory) and {len(spec.acceptance_criteria)} acceptance criteria; {status}. "
        "Read .reqproof/SPEC.md and .reqproof/TASKS.md before implementing. Tag tests with acceptance-criterion "
        "IDs (e.g. test_ac_001_01_...) and run `reqproof verify` before claiming completion."
    )
    return 0, text
