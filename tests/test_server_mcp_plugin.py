from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from reqproof.cli import main

REPO = Path(__file__).resolve().parents[1]
PORTABLE_SKILL_KEYS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}


@pytest.fixture
def client(workspace: Path):
    from fastapi.testclient import TestClient

    from reqproof.server import create_app

    return TestClient(create_app(workspace), base_url="http://127.0.0.1")


def test_health_and_security_headers(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert r.headers["x-frame-options"] == "DENY"
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert "unsafe-inline" not in r.headers["content-security-policy"]


def test_ui_assets_served(client):
    assert "reqproof" in client.get("/").text
    assert client.get("/app.js").status_code == 200
    assert client.get("/styles.css").status_code == 200
    assert ".innerHTML" not in client.get("/app.js").text


def test_analyze_preview_then_save_and_verify(client, workspace: Path):
    body = {"sources": [{"name": "n.md", "text": "The system shall send a confirmation email.\n"}]}
    r = client.post("/api/analyze", json=body)
    assert r.status_code == 200 and r.json()["saved"] is False
    assert client.get("/api/spec").status_code == 404
    r = client.post("/api/analyze", json={**body, "save": True})
    assert r.status_code == 200 and client.get("/api/spec").json()["requirements"][0]["id"] == "REQ-001"
    junit = '<testsuite><testcase name="test_ac_001_01_sends"/></testsuite>'
    r = client.post("/api/verify", json={"junit_xml": junit})
    assert r.status_code == 200 and r.json()["execution"]["mode"] == "imported_results"
    assert client.get("/api/evidence").json()["verdict"] == "pass"
    runs = client.get("/api/runs").json()
    assert {x["kind"] for x in runs} == {"analyze", "verify"}
    assert client.get(f"/api/runs/{runs[0]['id']}").status_code == 200


def test_api_rejects_bad_input(client):
    assert client.post("/api/analyze", json={"sources": []}).status_code == 422
    assert client.post("/api/analyze", json={"sources": [{"name": "x", "text": "  "}]}).status_code == 422
    assert client.post("/api/verify", json={"junit_xml": "<x/>"}).status_code == 409  # no spec yet
    assert client.get("/api/runs/..%2F..%2Fetc").status_code in (400, 404)
    assert client.get("/api/runs/.hidden").status_code == 400


def test_no_command_execution_endpoint(client):
    paths = {route.path for route in client.app.app.routes}
    assert not any("exec" in p or "run-tests" in p or "shell" in p for p in paths)


def test_mcp_tools_work_and_stay_inside_workspace(workspace: Path):
    pytest.importorskip("mcp")
    from reqproof import mcp_server

    (workspace / "req.md").write_text("The system shall export invoices as CSV.\n")
    assert mcp_server.reqproof_status()["spec"] is None
    res = mcp_server.reqproof_analyze(["req.md"])
    assert res["requirements"] == 1 and res["verdict"] in {"pass", "warn", "fail"}
    assert mcp_server.reqproof_requirements("csv")[0]["id"] == "REQ-001"
    assert mcp_server.reqproof_criteria("REQ-001")
    assert "error" in mcp_server.reqproof_analyze(["../../etc/passwd"])
    assert "not been approved" in mcp_server.reqproof_verify()["error"]  # model cannot run unapproved commands


def test_plugin_and_marketplace_manifests_are_valid_json():
    market = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text())
    assert market["plugins"][0]["source"] == "./plugin"
    plugin = json.loads((REPO / "plugin" / ".claude-plugin" / "plugin.json").read_text())
    assert plugin["name"] == "reqproof" and plugin["license"] == "Apache-2.0"
    hooks = json.loads((REPO / "plugin" / "hooks" / "hooks.json").read_text())
    assert set(hooks["hooks"]) == {"SessionStart", "Stop"}
    mcp = json.loads((REPO / "plugin" / ".mcp.json").read_text())
    assert mcp["mcpServers"]["reqproof"]["args"] == ["mcp"]


def _frontmatter(path: Path) -> dict:
    text = path.read_text()
    m = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    assert m, f"{path} has no frontmatter on line 1"
    return yaml.safe_load(m.group(1))


def test_skills_use_only_portable_agent_skills_fields():
    skills = sorted((REPO / "plugin" / "skills").glob("*/SKILL.md"))
    assert len(skills) == 3
    for skill in skills:
        fm = _frontmatter(skill)
        assert set(fm) <= PORTABLE_SKILL_KEYS, skill
        assert fm["name"] == skill.parent.name and 20 < len(fm["description"]) < 1024


def test_agents_have_required_fields_and_verifiers_cannot_edit():
    for agent in (REPO / "plugin" / "agents").glob("*.md"):
        fm = _frontmatter(agent)
        assert fm["name"] == agent.stem and fm["description"]
    for name in ("ba-validator", "independent-verifier"):
        fm = _frontmatter(REPO / "plugin" / "agents" / f"{name}.md")
        assert "Write" in fm["disallowedTools"] and "Edit" in fm["disallowedTools"]


def test_cli_rules_lists_all(capsys):
    assert main(["rules"]) == 0
    assert "RP014" in capsys.readouterr().out


def _package_module():
    import importlib.util

    spec = importlib.util.spec_from_file_location("package_skills", REPO / "scripts" / "package_skills.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_skill_rules_reference_is_current():
    pkg = _package_module()
    assert (REPO / "plugin" / "skills" / "requirements-quality" / "reference" / "rules.md").read_text() == (
        pkg.rules_markdown()
    )


def test_skill_zips_are_self_contained(tmp_path: Path, monkeypatch):
    import zipfile

    pkg = _package_module()
    monkeypatch.setattr(pkg, "OUT", tmp_path)
    archive = pkg.build_zip(REPO / "plugin" / "skills" / "requirements-quality")
    names = zipfile.ZipFile(archive).namelist()
    assert {
        "requirements-quality/SKILL.md",
        "requirements-quality/LICENSE",
        "requirements-quality/README.md",
        "requirements-quality/reference/rules.md",
    } <= set(names)
    assert pkg.build_zip(REPO / "plugin" / "skills" / "requirements-quality").read_bytes() == archive.read_bytes()


def test_skills_never_install_software_themselves():
    for skill in (REPO / "plugin" / "skills").glob("*/SKILL.md"):
        text = skill.read_text()
        assert "## Setup" in text and "do not install anything" in text
        assert "pip install reqproof\n" not in text and "Bash(pip" not in text and "Bash(pipx" not in text
