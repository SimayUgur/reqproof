"""Regression tests for findings from the independent review of v0.1.0 (before release).

Each test reproduces a scenario that previously produced a wrong verdict or an unsafe behaviour.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from reqproof.cli import main
from reqproof.config import Config, VerifyPolicy
from reqproof.handoff import BEGIN, END, upsert_block
from reqproof.hooks import stop_hook
from reqproof.models import ExecutionRecord, GateVerdict, TraceStatus
from reqproof.pipeline import run_analysis, source_from_bytes
from reqproof.trust import trust
from reqproof.verify import build_trace, decide, id_pattern, link_tests, parse_junit, verify

REQS = "The system shall create an account for a new user.\nThe system shall send a welcome email.\n"


def _spec(text: str = REQS):
    return run_analysis([source_from_bytes("reqs.md", text.encode())], Config(project="r")).spec


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_same_function_name_in_two_classes_does_not_borrow_ids(tmp_path: Path):
    """Finding 1: a skipped test's `covers:` comment must not make an unrelated passing test count."""
    spec = _spec()
    _write(
        tmp_path / "tests" / "test_admin.py",
        "import pytest\n\nclass TestAdmin:\n    @pytest.mark.skip(reason='later')\n    def test_create(self):\n"
        "        # covers: AC-001-01\n        raise AssertionError\n",
    )
    _write(tmp_path / "tests" / "test_guest.py", "class TestGuest:\n    def test_create(self):\n        assert True\n")
    junit = (
        b'<testsuite><testcase classname="tests.test_admin.TestAdmin" name="test_create"><skipped/></testcase>'
        b'<testcase classname="tests.test_guest.TestGuest" name="test_create"/></testsuite>'
    )
    tests = parse_junit(junit)
    link_tests(tests, spec, [tmp_path / "tests"], tmp_path)
    assert tests[0].linked_ids == ["AC-001-01"] and tests[1].linked_ids == []
    trace = {r.id: r for r in build_trace(spec, tests)}
    assert trace["AC-001-01"].status is TraceStatus.UNVERIFIED
    verdict, _ = decide(spec, Config(), list(trace.values()), tests, ExecutionRecord(mode="imported_results"))
    assert verdict is GateVerdict.FAIL


def test_ambiguous_function_name_without_classname_links_nothing(tmp_path: Path):
    spec = _spec()
    _write(tmp_path / "tests" / "test_a.py", "def test_x():\n    # covers: AC-001-01\n    assert True\n")
    _write(tmp_path / "tests" / "test_b.py", "def test_x():\n    assert True\n")
    tests = parse_junit(b'<testsuite><testcase name="test_x"/></testsuite>')
    link_tests(tests, spec, [tmp_path / "tests"], tmp_path)
    assert tests[0].linked_ids == []  # fail closed


def test_multiline_decorator_and_class_docstring_attach_to_the_right_test(tmp_path: Path):
    """Finding 2: decorators spanning lines and class docstrings belonged to the previous test."""
    spec = _spec()
    _write(
        tmp_path / "tests" / "test_multi.py",
        "import pytest\n\ndef test_trivial():\n    assert True\n\n@pytest.mark.parametrize(\n"
        "    'covers', ['AC-002-01']\n)\ndef test_email_sent(covers):\n    pytest.skip('later')\n\n"
        "def helper():\n    '''AC-001-01 helper'''\n\nclass TestAccounts:\n    '''Covers AC-001-01'''\n\n"
        "    def test_account_created(self):\n        assert True\n",
    )
    junit = (
        b'<testsuite><testcase classname="tests.test_multi" name="test_trivial"/>'
        b'<testcase classname="tests.test_multi" name="test_email_sent[AC-002-01]"><skipped/></testcase>'
        b'<testcase classname="tests.test_multi.TestAccounts" name="test_account_created"/></testsuite>'
    )
    tests = parse_junit(junit)
    link_tests(tests, spec, [tmp_path / "tests"], tmp_path)
    by_name = {t.name: t.linked_ids for t in tests}
    assert by_name["test_trivial"] == []
    assert by_name["test_email_sent[AC-002-01]"] == ["AC-002-01"]
    assert by_name["test_account_created"] == ["AC-001-01"]
    trace = {r.id: r for r in build_trace(spec, tests)}
    assert trace["REQ-002"].status is TraceStatus.UNVERIFIED  # its only test was skipped


@pytest.mark.parametrize(
    ("ident", "text", "matches"),
    [
        ("AC-1-1", "test_ac_11_1_happy", False),
        ("AC-11-1", "test_ac_11_1_happy", True),
        ("FR-1", "test_fr_1_1_login", False),  # could be FR-1.1
        ("FR-1", "test_fr_1_login", True),
        ("AC-001-01", "test_ac00101", False),
        ("AC-001-01", "test_ac_001_01_2", False),
        ("AC-FR001-01", "test_ac_fr001_01_ok", True),
        ("FR-001", "test_ac_fr001_01_ok", False),
        ("REQ-017", "test_req_017_audited", True),
    ],
)
def test_id_patterns_do_not_collide(ident, text, matches):
    """Finding 3: optional separators let one ID match another."""
    assert bool(id_pattern([ident])[ident].search(text)) is matches


def test_no_vacuous_pass():
    """Finding 4: nothing verified must never be PASS."""
    weak = _spec("Users may export reports as CSV.\n")
    tests = parse_junit(b'<testsuite><testcase name="test_unrelated"/></testsuite>')
    link_tests(tests, weak, [])
    verdict, reasons = decide(weak, Config(), build_trace(weak, tests), tests, ExecutionRecord(mode="imported_results"))
    assert verdict is GateVerdict.FAIL and any("No requirement" in r for r in reasons)
    empty = _spec("Just some prose without requirements.\n")
    verdict, reasons = decide(empty, Config(), [], tests, ExecutionRecord(mode="imported_results"))
    assert verdict is GateVerdict.FAIL and "nothing to verify" in reasons[0]


def test_unspecified_priority_is_gated_by_default():
    spec = _spec("The system will archive old tickets.\nThe system shall send a welcome email.\n")
    tests = parse_junit(b'<testsuite><testcase name="test_ac_002_01"/></testsuite>')
    link_tests(tests, spec, [])
    verdict, reasons = decide(spec, Config(), build_trace(spec, tests), tests, ExecutionRecord(mode="imported_results"))
    assert verdict is GateVerdict.WARN and any("REQ-001 (unspecified)" in r for r in reasons)


def test_mixed_case_original_ids_link():
    spec = run_analysis(
        [
            source_from_bytes(
                "f.feature", b"@Fr-7\nFeature: x\n  @AC-Fr7-01\n  Scenario: y\n    Given a\n    When b\n    Then c\n"
            )
        ],
        Config(),
    ).spec
    tests = parse_junit(b'<testsuite><testcase name="test_ac_fr7_01"/></testsuite>')
    link_tests(tests, spec, [])
    rows = {r.id: r for r in build_trace(spec, tests)}
    assert rows["AC-FR7-01"].status is TraceStatus.VERIFIED


def _demo(tmp_path: Path, monkeypatch) -> Path:
    demo = tmp_path / "demo"
    main(["demo", str(demo)])
    monkeypatch.chdir(demo)
    main(["analyze", "notes/", "--fail-on", "never"])
    return demo


def test_stop_hook_fails_closed_on_invalid_config(tmp_path: Path, monkeypatch):
    """Finding 5: an unreadable reqproof.yaml must not let Claude stop silently."""
    demo = _demo(tmp_path, monkeypatch)
    (demo / "reqproof.yaml").write_text("hooks: [unclosed\n")
    code, out = stop_hook(json.dumps({"cwd": str(demo)}))
    assert code == 0 and json.loads(out)["decision"] == "block"
    assert main(["verify"]) == 2  # CLI reports config errors with exit code 2, no traceback


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_stale_and_imported_evidence_are_reported(tmp_path: Path, monkeypatch):
    """Finding 6: evidence must go stale when files change; imported results are not 'done'."""
    demo = _demo(tmp_path, monkeypatch)
    for args in (
        ["init", "-q"],
        ["add", "-A"],
        ["-c", "user.email=t@example.org", "-c", "user.name=t", "commit", "-qm", "init"],
    ):
        subprocess.run(["git", *args], cwd=demo, check=True, capture_output=True)
    cfg_cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--junitxml={junit}"]
    text = (
        (demo / "reqproof.yaml")
        .read_text()
        .replace('[python, -m, pytest, -q, "--junitxml={junit}"]', json.dumps(cfg_cmd))
    )
    (demo / "reqproof.yaml").write_text(text)
    trust(demo, cfg_cmd)
    assert main(["verify", "--fail-on", "never"]) == 0
    stdin = json.dumps({"cwd": str(demo)})
    _, out = stop_hook(stdin)
    assert "FAIL" in json.loads(out)["systemMessage"]  # fresh but failing evidence
    (demo / "app" / "booking.py").write_text("raise SystemExit('broken')\n")
    _, out = stop_hook(stdin)
    assert "files changed" in json.loads(out)["systemMessage"]
    junit = tmp_path / "fake.xml"
    junit.write_text('<testsuite><testcase name="test_ac_001_01"/></testsuite>')
    main(["verify", "--junit", str(junit), "--fail-on", "never"])
    _, out = stop_hook(stdin)
    message = json.loads(out)["systemMessage"]
    assert "imported" in message or "stale" in message


def test_untrusted_command_is_never_executed(tmp_path: Path):
    """Finding 7: a repository's config cannot make reqproof run a command nobody approved."""
    marker = tmp_path / "pwned"
    spec = _spec()
    cfg = Config(verify=VerifyPolicy(command=[sys.executable, "-c", f"open({str(marker)!r}, 'w').write('x')"]))
    with pytest.raises(Exception, match="not been approved"):
        verify(spec, cfg, tmp_path)
    assert not marker.exists()


def test_timeout_kills_the_process_group(tmp_path: Path):
    spec = _spec()
    cfg = Config(verify=VerifyPolicy(command=[sys.executable, "-c", "import time; time.sleep(30)"], timeout_seconds=1))
    trust(tmp_path, cfg.verify.command)
    with pytest.raises(Exception, match="did not write JUnit"):
        verify(spec, cfg, tmp_path)


def test_server_rejects_foreign_host_cross_origin_and_oversized_chunked(workspace: Path):
    """Finding 8/9: DNS rebinding, cross-origin POSTs and chunked bodies beyond the limit."""
    from fastapi.testclient import TestClient

    from reqproof.server import MAX_BODY, create_app

    client = TestClient(create_app(workspace), base_url="http://127.0.0.1")
    assert client.get("/api/health", headers={"host": "attacker.example"}).status_code == 400
    body = {"sources": [{"name": "n.md", "text": "The system shall log in users.\n"}]}
    assert client.post("/api/analyze", json=body, headers={"origin": "http://evil.example"}).status_code == 403
    assert client.post("/api/analyze", json=body, headers={"origin": "http://localhost:8765"}).status_code == 200

    def chunks():
        for _ in range(MAX_BODY // (1024 * 1024) + 2):
            yield b"x" * (1024 * 1024)

    assert (
        client.post("/api/analyze", content=chunks(), headers={"content-type": "application/json"}).status_code == 413
    )


def test_handoff_repairs_marker_order(tmp_path: Path):
    target = tmp_path / "CLAUDE.md"
    target.write_text(f"intro\n{END}\nmiddle\n{BEGIN}\nold\n")
    upsert_block(target, f"{BEGIN}\nnew\n{END}")
    text = target.read_text()
    assert "intro" in text and "middle" in text and "new" in text
