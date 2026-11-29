from __future__ import annotations

from pathlib import Path

import pytest

from reqproof.config import Config
from reqproof.models import Priority, Requirement, RequirementKind, SourceRef

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def isolated_trust_store(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Never touch the developer's real ~/.config/reqproof/trusted-commands.json."""
    path = tmp_path_factory.mktemp("trust") / "trusted.json"
    monkeypatch.setenv("REQPROOF_TRUST_FILE", str(path))
    return path


@pytest.fixture
def cfg() -> Config:
    return Config(project="test")


def make_req(
    text: str,
    rid: str = "REQ-001",
    kind: RequirementKind = RequirementKind.FUNCTIONAL,
    priority: Priority = Priority.MUST,
    category: str | None = None,
) -> Requirement:
    return Requirement(
        id=rid,
        text=text,
        kind=kind,
        priority=priority,
        category=category,
        source=SourceRef(file="x.md", line_start=1, line_end=1, excerpt=text),
    )


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An initialised, empty reqproof workspace as the current directory."""
    from reqproof.cli import main

    monkeypatch.chdir(tmp_path)
    assert main(["init", ".", "--project", "ws"]) == 0
    return tmp_path
