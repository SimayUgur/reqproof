"""Workspace configuration (``reqproof.yaml``).

All organisation-specific behaviour lives in this file, never in code. Secrets are never
stored here: the provider section only names the *environment variable* holding a key.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, PrivateAttr

CONFIG_FILENAME = "reqproof.yaml"
STATE_DIRNAME = ".reqproof"

ProviderName = Literal["offline", "anthropic", "openai", "azure_openai"]
HookMode = Literal["off", "warn", "block"]
Requirement = Literal["verified", "covered", "none"]


class ProviderConfig(BaseModel):
    name: ProviderName = "offline"
    model: str | None = None
    base_url: str | None = None  # OpenAI-compatible or local endpoint (e.g. Ollama, vLLM)
    api_key_env: str | None = None  # name of the env var with the key, never the key itself
    azure_deployment: str | None = None
    azure_api_version: str | None = None
    max_tokens: int = 4096
    timeout_seconds: float = 120.0


class GatePolicy(BaseModel):
    max_errors: int = 0
    max_warnings: int = 25
    min_score: float = 70.0
    llm_findings_affect_gate: bool = False


class RuleOverride(BaseModel):
    enabled: bool = True
    severity: Literal["error", "warning", "info"] | None = None


class QualityPolicy(BaseModel):
    nfr_checklist: list[str] = Field(
        default_factory=lambda: [
            "security",
            "performance",
            "availability",
            "privacy",
            "accessibility",
            "observability",
        ]
    )
    gate: GatePolicy = Field(default_factory=GatePolicy)
    rules: dict[str, RuleOverride] = Field(default_factory=dict)
    extra_vague_terms: list[str] = Field(default_factory=list)
    require_ears: bool = False


def _default_require() -> dict[str, Requirement]:
    return {"must": "verified", "should": "covered", "unspecified": "covered", "could": "none", "wont": "none"}


class VerifyPolicy(BaseModel):
    command: list[str] = Field(default_factory=lambda: ["pytest", "-q", "--junitxml={junit}"])
    timeout_seconds: int = 900
    test_paths: list[str] = Field(default_factory=lambda: ["tests"])
    require: dict[str, Requirement] = Field(default_factory=_default_require)


class HookPolicy(BaseModel):
    stop: HookMode = "warn"


class ModelPrice(BaseModel):
    input_per_mtok: float
    output_per_mtok: float


class Config(BaseModel):
    version: int = 1
    project: str = "untitled-project"
    provider: ProviderConfig = Field(default_factory=ProviderConfig)
    quality: QualityPolicy = Field(default_factory=QualityPolicy)
    verify: VerifyPolicy = Field(default_factory=VerifyPolicy)
    hooks: HookPolicy = Field(default_factory=HookPolicy)
    pricing: dict[str, ModelPrice] = Field(default_factory=dict)
    _root: Path | None = PrivateAttr(default=None)

    @property
    def root(self) -> Path:
        return self._root or Path.cwd()

    def with_root(self, root: Path) -> Config:
        self._root = root
        return self


def find_root(start: Path | None = None) -> Path:
    """Walk up from ``start`` to find a directory containing reqproof.yaml or .reqproof/."""
    here = (start or Path.cwd()).resolve()
    for candidate in [here, *here.parents]:
        if (candidate / CONFIG_FILENAME).is_file() or (candidate / STATE_DIRNAME).is_dir():
            return candidate
    return here


def load_config(root: Path | None = None) -> Config:
    base = find_root(root)
    path = base / CONFIG_FILENAME
    data: dict[str, Any] = {}
    if path.is_file():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(loaded, dict):
            raise ValueError(f"{path} must contain a YAML mapping")
        data = loaded
    return Config.model_validate(data).with_root(base)


TEMPLATE = """\
# reqproof workspace configuration. Commit this file; never put secrets in it.
version: 1
project: {project}

provider:
  # offline needs no network or API key and is fully deterministic.
  # Options: offline | anthropic | openai | azure_openai
  name: offline
  model: null            # e.g. a Claude, OpenAI or local model name
  base_url: null         # OpenAI-compatible/local endpoint, e.g. http://localhost:11434/v1
  api_key_env: null      # NAME of the environment variable that holds the key
  azure_deployment: null
  azure_api_version: null

quality:
  # Non-functional categories every specification is expected to address.
  nfr_checklist: [security, performance, availability, privacy, accessibility, observability]
  gate:
    max_errors: 0
    max_warnings: 25
    min_score: 70
    llm_findings_affect_gate: false
  rules: {{}}            # e.g. {{RP006: {{enabled: false}}, RP008: {{severity: warning}}}}
  extra_vague_terms: []
  require_ears: false

verify:
  # Executed without a shell. {{junit}} is replaced with the results path.
  command: [pytest, -q, "--junitxml={{junit}}"]
  timeout_seconds: 900
  test_paths: [tests]
  require: {{must: verified, should: covered, unspecified: covered, could: none, wont: none}}

hooks:
  stop: warn             # off | warn | block  (Claude Code Stop hook behaviour)

# Optional: prices you have confirmed for the models you use (USD per million tokens).
# reqproof never guesses prices; without entries, only token counts are reported.
pricing: {{}}
"""


def write_template(root: Path, project: str) -> Path:
    path = root / CONFIG_FILENAME
    path.write_text(TEMPLATE.format(project=project), encoding="utf-8")
    return path
