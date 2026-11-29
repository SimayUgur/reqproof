from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

from reqproof.cli import main
from reqproof.handoff import BEGIN, END, upsert_block
from reqproof.hooks import session_start_hook, stop_hook
from reqproof.trust import trust

REPO = Path(__file__).resolve().parents[1]


def _set_hook_mode(root: Path, mode: str, command: list[str] | None = None) -> None:
    cfg = yaml.safe_load((root / "reqproof.yaml").read_text())
    cfg["hooks"] = {"stop": mode}
    if command:
        cfg["verify"]["command"] = command
    (root / "reqproof.yaml").write_text(yaml.safe_dump(cfg))


def test_upsert_block_is_idempotent_and_preserves_user_text(tmp_path: Path):
    target = tmp_path / "CLAUDE.md"
    target.write_text("# My project\n\nKeep this line.\n")
    block = f"{BEGIN}\nv1\n{END}"
    assert upsert_block(target, block) == "updated"
    assert upsert_block(target, block) == "unchanged"
    assert upsert_block(target, f"{BEGIN}\nv2\n{END}") == "updated"
    text = target.read_text()
    assert "Keep this line." in text and "v2" in text and "v1" not in text and text.count(BEGIN) == 1


def test_end_to_end_demo_project(tmp_path: Path, monkeypatch, capsys):
    """The documented quick start: demo → analyze → handoff → verify → report → approve."""
    demo = tmp_path / "demo"
    assert main(["demo", str(demo)]) == 0
    monkeypatch.chdir(demo)
    assert main(["analyze", "notes/"]) == 1  # the synthetic notes contain real defects → gate FAIL
    out = capsys.readouterr().out
    assert "RP014" in out and "Quality gate: FAIL" in out
    assert main(["handoff"]) == 0
    assert "reqproof:begin" in (demo / "CLAUDE.md").read_text()
    assert (demo / "AGENTS.md").exists() and list((demo / ".reqproof" / "features").glob("*.feature"))
    assert main(["verify"]) == 2  # non-interactive and the command is not approved yet → refuses to run
    assert main(["verify", "--trust"]) == 1  # partial implementation → FAIL with reasons
    out = capsys.readouterr().out
    assert "REQ-007 (must) is uncovered" in out
    ev = json.loads((demo / ".reqproof" / "evidence.json").read_text())
    verified = {r["id"] for r in ev["trace"] if r["status"] == "verified"}
    assert {"REQ-001", "REQ-003", "REQ-004", "REQ-006", "REQ-012", "REQ-017"} <= verified
    assert main(["report", "--format", "sarif", "-o", "findings.sarif"]) == 0
    sarif = json.loads((demo / "findings.sarif").read_text())
    assert sarif["version"] == "2.1.0" and sarif["runs"][0]["results"]
    assert main(["report", "--format", "csv", "-o", "trace.csv"]) == 0
    assert main(["approve", "--by", "Test Approver"]) == 0
    spec = json.loads((demo / ".reqproof" / "spec.json").read_text())
    assert spec["approvals"][0]["approver"] == "Test Approver"
    # Re-running analysis keeps IDs stable.
    assert main(["analyze", "notes/", "--fail-on", "never"]) == 0
    spec2 = json.loads((demo / ".reqproof" / "spec.json").read_text())
    assert [r["id"] for r in spec2["requirements"]] == [r["id"] for r in spec["requirements"]]


def test_stop_hook_modes(tmp_path: Path, monkeypatch):
    demo = tmp_path / "demo"
    main(["demo", str(demo)])
    monkeypatch.chdir(demo)
    stdin = json.dumps({"cwd": str(demo), "hook_event_name": "Stop", "stop_hook_active": False})

    # No spec yet → silent.
    assert stop_hook(stdin) == (0, "")
    main(["analyze", "notes/", "--fail-on", "never"])

    _set_hook_mode(demo, "warn")
    code, out = stop_hook(stdin)
    assert code == 0 and "no verification evidence" in json.loads(out)["systemMessage"]

    _set_hook_mode(demo, "off")
    assert stop_hook(stdin) == (0, "")

    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--junitxml={junit}"]
    _set_hook_mode(demo, "block", command)
    code, out = stop_hook(stdin)
    assert "not been approved" in json.loads(out)["systemMessage"]  # untrusted → tests are not run
    assert not (demo / ".reqproof" / "evidence.json").exists()
    trust(demo, command)
    code, out = stop_hook(stdin)
    decision = json.loads(out)
    assert code == 0 and decision["decision"] == "block" and "REQ-007" in decision["reason"]

    # Loop protection: a stop that is already a continuation is never blocked again.
    assert stop_hook(json.dumps({"cwd": str(demo), "stop_hook_active": True})) == (0, "")

    code, text = session_start_hook(json.dumps({"cwd": str(demo)}))
    assert "17 requirements" in text and "FAIL" in text


def test_hook_cli_never_crashes_on_garbage(monkeypatch, tmp_path: Path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO("not json"))
    assert main(["hook", "stop"]) == 0


def test_plugin_hook_script_is_safe_without_reqproof(tmp_path: Path):
    script = REPO / "plugin" / "scripts" / "reqproof-hook.sh"
    sh = shutil.which("sh")
    assert sh
    env = {"PATH": str(tmp_path)}  # reqproof not on PATH
    res = subprocess.run([sh, str(script), "stop"], input="{}", capture_output=True, text=True, env=env, check=False)
    assert res.returncode == 0 and res.stdout == ""
    res = subprocess.run(
        [sh, str(script), "rm -rf /"],
        input="{}",
        capture_output=True,
        text=True,
        env={**os.environ},
        check=False,
    )
    assert res.returncode == 0


def test_cli_errors_are_exit_code_2(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["analyze", "missing.md"]) == 2
    assert main(["verify"]) == 2  # no spec
    assert "No specification" in capsys.readouterr().err
