"""Trust-on-first-use for test commands.

``verify.command`` comes from a repository's ``reqproof.yaml``. A cloned repository (or an agent
editing that file) must not be able to make reqproof run a new command silently — from a Claude
Code hook, the MCP server or a pre-approved skill. reqproof therefore only executes a command
after a human has approved that exact command for that exact workspace. Approvals live in the
user's config directory, outside every repository.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path


def trust_file() -> Path:
    override = os.environ.get("REQPROOF_TRUST_FILE")
    if override:
        return Path(override)
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "reqproof" / "trusted-commands.json"


def command_key(root: Path, command: list[str]) -> str:
    payload = json.dumps({"root": str(root.resolve()), "command": command}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def _load() -> dict[str, dict[str, object]]:
    path = trust_file()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def is_trusted(root: Path, command: list[str]) -> bool:
    return command_key(root, command) in _load()


def trust(root: Path, command: list[str]) -> Path:
    data = _load()
    data[command_key(root, command)] = {"root": str(root.resolve()), "command": command}
    path = trust_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path
