from __future__ import annotations

import sys
from pathlib import Path

import pytest

from reqproof.config import Config, VerifyPolicy
from reqproof.models import ExecutionRecord, GateVerdict, TestStatus, TraceStatus
from reqproof.pipeline import run_analysis, source_from_bytes
from reqproof.trust import trust
from reqproof.verify import (
    UntrustedCommandError,
    VerificationError,
    build_trace,
    decide,
    id_pattern,
    link_tests,
    parse_junit,
    verify,
)

JUNIT = b"""<?xml version="1.0"?>
<testsuites><testsuite name="s">
  <testcase classname="tests.test_x" name="test_ac_001_01_books" time="0.01"/>
  <testcase classname="tests.test_x" name="test_ac_002_01_rejects" time="0.02">
    <failure message="assert 1 == 2">trace</failure></testcase>
  <testcase classname="tests.test_x" name="test_prop" time="0.01">
    <properties><property name="covers" value="AC-003-01"/></properties></testcase>
  <testcase classname="tests.test_x" name="test_skipped_one"><skipped message="later"/></testcase>
  <testcase classname="tests.test_x" name="test_unrelated"/>
</testsuite></testsuites>"""

SPEC_TEXT = (
    "Patients must be able to book an appointment.\n"
    "The system shall reject a booking for a taken slot.\n"
    "The system shall send a confirmation email.\n"
    "Receptionists should be able to print the day list.\n"
)


@pytest.fixture
def spec():
    return run_analysis([source_from_bytes("n.md", SPEC_TEXT.encode())], Config(project="v")).spec


def test_parse_junit_statuses_and_properties():
    tests = parse_junit(JUNIT)
    assert [t.status for t in tests] == [
        TestStatus.PASSED,
        TestStatus.FAILED,
        TestStatus.PASSED,
        TestStatus.SKIPPED,
        TestStatus.PASSED,
    ]
    assert tests[2].linked_ids == ["AC-003-01"]


def test_parse_junit_rejects_entity_expansion():
    bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]><testsuite>&b;</testsuite>'
    with pytest.raises(VerificationError):
        parse_junit(bomb)


def test_id_pattern_is_separator_tolerant_and_bounded():
    pat = id_pattern(["AC-001-01"])["AC-001-01"]
    assert pat.search("test_ac_001_01_x") and pat.search("covers: AC-001-01")
    assert not pat.search("test_ac_001_011") and not pat.search("XAC-001-01")


def test_trace_and_decision(spec, tmp_path: Path):
    tests = parse_junit(JUNIT)
    link_tests(tests, spec, [tmp_path])
    trace = {r.id: r for r in build_trace(spec, tests)}
    assert trace["AC-001-01"].status is TraceStatus.VERIFIED
    assert trace["AC-002-01"].status is TraceStatus.FAILING
    assert trace["AC-003-01"].status is TraceStatus.VERIFIED
    assert trace["REQ-001"].status is TraceStatus.PARTIAL  # AC-001-02 (invalid input) untested
    assert trace["REQ-002"].status is TraceStatus.FAILING
    assert trace["REQ-004"].status is TraceStatus.UNCOVERED
    verdict, reasons = decide(spec, Config(), list(trace.values()), tests, ExecutionRecord(mode="imported_results"))
    assert verdict is GateVerdict.FAIL
    assert any("failing test" in r for r in reasons) and any("REQ-001" in r for r in reasons)


def test_policy_none_and_pass(spec):
    tests = parse_junit(b'<testsuite><testcase name="test_ac_003_01"/></testsuite>')
    link_tests(tests, spec, [])
    trace = build_trace(spec, tests)
    cfg = Config(verify=VerifyPolicy(require={"must": "none", "should": "none"}))
    verdict, _ = decide(spec, cfg, trace, tests, ExecutionRecord(mode="imported_results"))
    assert verdict is GateVerdict.PASS


def test_empty_results_fail(spec):
    verdict, reasons = decide(spec, Config(), [], [], ExecutionRecord(mode="imported_results"))
    assert verdict is GateVerdict.FAIL and "No test results" in reasons[0]


def test_python_comment_linking_does_not_leak_between_tests(spec, tmp_path: Path):
    (tmp_path / "test_a.py").write_text(
        "def test_one():\n    # covers: AC-001-01\n    assert True\n\n\n"
        "# covers: AC-003-01\ndef test_two():\n    assert True\n"
    )
    tests = parse_junit(b'<testsuite><testcase name="test_one"/><testcase name="test_two"/></testsuite>')
    link_tests(tests, spec, [tmp_path])
    assert tests[0].linked_ids == ["AC-001-01"]
    assert tests[1].linked_ids == ["AC-003-01"]


def test_verify_executes_real_tests(spec, tmp_path: Path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_real.py").write_text(
        "def test_ac_001_01_ok():\n    assert 1 + 1 == 2\n\n\ndef test_ac_002_01_broken():\n    assert 1 == 2\n"
    )
    cfg = Config(
        verify=VerifyPolicy(
            command=[
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                "--junitxml={junit}",
                "tests",
            ],
            timeout_seconds=120,
        )
    )
    with pytest.raises(UntrustedCommandError):
        verify(spec, cfg, tmp_path)  # never runs an unapproved command
    trust(tmp_path, cfg.verify.command)
    ev = verify(spec, cfg, tmp_path)
    assert ev.execution.mode == "executed_by_reqproof" and ev.execution.exit_code == 1
    assert ev.summary["passed"] == 1 and ev.summary["failed"] == 1
    assert ev.verdict is GateVerdict.FAIL
    assert len(ev.results_sha256 or "") == 64 and len(ev.spec_sha256) == 64


def test_verify_reports_missing_junit_and_missing_command(spec, tmp_path: Path):
    cfg = Config(verify=VerifyPolicy(command=[sys.executable, "-c", "print('no junit')"]))
    trust(tmp_path, cfg.verify.command)
    with pytest.raises(VerificationError, match="did not write JUnit"):
        verify(spec, cfg, tmp_path)
    cfg = Config(verify=VerifyPolicy(command=["definitely-not-a-real-binary-xyz"]))
    trust(tmp_path, cfg.verify.command)
    with pytest.raises(VerificationError, match="Cannot run"):
        verify(spec, cfg, tmp_path)


def test_imported_results_are_labelled(spec, tmp_path: Path):
    f = tmp_path / "junit.xml"
    f.write_bytes(JUNIT)
    ev = verify(spec, Config(), tmp_path, junit_file=f)
    assert ev.execution.mode == "imported_results" and ev.execution.exit_code is None
