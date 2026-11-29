"""Optional LLM layer: provider adapters, a token ledger, and validated enrichment steps.

Principle: the LLM *proposes*, deterministic code *disposes*.

* Proposed requirements must cite an excerpt that provenance checks can find in the source;
  otherwise they are rejected and reported (rule RP016).
* Proposed findings must reference existing requirement IDs and are capped at "warning".
* Refined acceptance criteria keep their IDs; malformed output is ignored, never trusted.

Adapters talk to HTTP APIs directly through ``httpx`` (no vendor SDK required):
Anthropic Messages API, OpenAI-compatible Chat Completions (OpenAI, local servers such as
Ollama or vLLM), and Azure OpenAI. Token counts come from the provider's ``usage`` field.
Costs are only estimated when the user has configured prices in ``reqproof.yaml``.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from .config import Config, ProviderConfig
from .models import (
    AcceptanceCriterion,
    Finding,
    Origin,
    ProvenanceStatus,
    Requirement,
    Severity,
    SourceRef,
    UsageRecord,
)
from .provenance import locate

ANTHROPIC_VERSION = "2023-06-01"


class LLMError(RuntimeError):
    pass


@dataclass
class Completion:
    text: str
    input_tokens: int
    output_tokens: int
    model: str


class Provider(Protocol):
    name: str
    model: str

    def complete(self, system: str, user: str) -> Completion: ...


def _api_key(cfg: ProviderConfig, default_env: str) -> str:
    env = cfg.api_key_env or default_env
    key = os.environ.get(env)
    if not key:
        raise LLMError(f"Environment variable {env} is not set (provider '{cfg.name}').")
    return key


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, cfg: ProviderConfig, client: httpx.Client | None = None) -> None:
        if not cfg.model:
            raise LLMError("provider.model must be set for the anthropic provider")
        self.cfg, self.model = cfg, cfg.model
        self.client = client or httpx.Client(timeout=cfg.timeout_seconds)
        self.base = (cfg.base_url or "https://api.anthropic.com").rstrip("/")

    def complete(self, system: str, user: str) -> Completion:
        resp = self.client.post(
            f"{self.base}/v1/messages",
            headers={
                "x-api-key": _api_key(self.cfg, "ANTHROPIC_API_KEY"),
                "anthropic-version": ANTHROPIC_VERSION,
                "content-type": "application/json",
            },
            json={
                "model": self.model,
                "max_tokens": self.cfg.max_tokens,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
        )
        if resp.status_code >= 400:
            raise LLMError(f"Anthropic API error {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        text = "".join(block.get("text", "") for block in data.get("content", []) if block.get("type") == "text")
        usage = data.get("usage", {})
        return Completion(
            text,
            int(usage.get("input_tokens", 0)),
            int(usage.get("output_tokens", 0)),
            data.get("model", self.model),
        )


class OpenAICompatibleProvider:
    """OpenAI Chat Completions, any OpenAI-compatible endpoint, or Azure OpenAI."""

    name: str
    model: str

    def __init__(self, cfg: ProviderConfig, client: httpx.Client | None = None) -> None:
        self.cfg = cfg
        self.name = cfg.name
        self.client = client or httpx.Client(timeout=cfg.timeout_seconds)
        if cfg.name == "azure_openai":
            if not (cfg.base_url and cfg.azure_deployment and cfg.azure_api_version):
                raise LLMError("azure_openai needs provider.base_url, azure_deployment and azure_api_version")
            self.model = cfg.model or cfg.azure_deployment
            self.url = (
                f"{cfg.base_url.rstrip('/')}/openai/deployments/{cfg.azure_deployment}/chat/completions"
                f"?api-version={cfg.azure_api_version}"
            )
        else:
            if not cfg.model:
                raise LLMError("provider.model must be set for the openai provider")
            self.model = cfg.model
            self.url = f"{(cfg.base_url or 'https://api.openai.com/v1').rstrip('/')}/chat/completions"

    def complete(self, system: str, user: str) -> Completion:
        if self.cfg.name == "azure_openai":
            headers = {"api-key": _api_key(self.cfg, "AZURE_OPENAI_API_KEY")}
            body: dict[str, Any] = {}
        else:
            local = self.cfg.base_url is not None and self.cfg.api_key_env is None
            headers = {} if local else {"Authorization": f"Bearer {_api_key(self.cfg, 'OPENAI_API_KEY')}"}
            body = {"model": self.model}
        body.update(
            {
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "max_tokens": self.cfg.max_tokens,
            }
        )
        resp = self.client.post(self.url, headers=headers, json=body)
        if resp.status_code >= 400:
            raise LLMError(f"{self.name} API error {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        text = data["choices"][0]["message"].get("content") or ""
        usage = data.get("usage", {})
        return Completion(
            text,
            int(usage.get("prompt_tokens", 0)),
            int(usage.get("completion_tokens", 0)),
            data.get("model", self.model),
        )


def make_provider(cfg: Config, client: httpx.Client | None = None) -> Provider | None:
    p = cfg.provider
    if p.name == "offline":
        return None
    if p.name == "anthropic":
        return AnthropicProvider(p, client)
    return OpenAICompatibleProvider(p, client)


class Ledger:
    """Collects token usage per stage and estimates cost from user-configured prices only."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.records: list[UsageRecord] = []

    def record(self, stage: str, provider: Provider, c: Completion) -> None:
        price = self.cfg.pricing.get(c.model) or self.cfg.pricing.get(provider.model)
        cost = None
        if price:
            cost = round(c.input_tokens / 1e6 * price.input_per_mtok + c.output_tokens / 1e6 * price.output_per_mtok, 6)
        self.records.append(
            UsageRecord(
                stage=stage,
                provider=provider.name,
                model=c.model,
                input_tokens=c.input_tokens,
                output_tokens=c.output_tokens,
                estimated_cost_usd=cost,
            )
        )


# --------------------------------------------------------------------------- prompts

SYSTEM_PROMPT = (
    "You are a meticulous requirements engineer. You only use information present in the provided "
    "source text. You never invent facts. You answer with a single JSON object and nothing else."
)

EXTRACT_PROMPT = """Extract every product requirement stated or clearly agreed in the SOURCE below.
For each requirement return:
- "statement": the requirement rewritten as one clear sentence using "shall" (do not add facts)
- "excerpt": the exact sentence or phrase from SOURCE that supports it (copy it verbatim)
- "kind": "functional" | "non_functional" | "constraint"
- "priority": "must" | "should" | "could" | "wont" | "unspecified"

Return: {{"requirements": [ ... ]}}

SOURCE ({filename}):
<<<
{text}
>>>"""

REVIEW_PROMPT = """Review these requirements for quality problems that simple word lists miss:
ambiguity, missing conditions, untestable statements, hidden assumptions, contradictions.
Only report problems you can justify from the text. Use the given IDs.

Return: {{"findings": [{{"requirement_ids": ["REQ-001"], "message": "...", "question": "..."}}]}}

REQUIREMENTS:
{requirements}"""

REFINE_PROMPT = """Rewrite each draft acceptance criterion so it is concrete and testable, using only facts
from its requirement. Keep the same "id". Use short Given/When/Then clauses.

Return: {{"criteria": [{{"id": "...", "given": ["..."], "when": ["..."], "then": ["..."]}}]}}

REQUIREMENTS:
{requirements}

DRAFT CRITERIA:
{criteria}"""

_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)


def parse_json(text: str) -> dict[str, Any]:
    """Lenient JSON extraction: accept fenced or prefixed output, reject anything non-object."""
    m = _JSON_BLOCK.search(text)
    if not m:
        raise LLMError("model output contained no JSON object")
    try:
        value = json.loads(m.group(0))
    except json.JSONDecodeError as exc:
        raise LLMError(f"model output was not valid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise LLMError("model output JSON is not an object")
    return value


# --------------------------------------------------------------------------- enrichment steps

_KINDS = {"functional", "non_functional", "constraint"}
_PRIOS = {"must", "should", "could", "wont", "unspecified"}


def propose_requirements(
    provider: Provider, ledger: Ledger, filename: str, text: str, max_chars: int = 60_000
) -> tuple[list[Requirement], list[Finding]]:
    """Ask the model for requirements; keep only those whose excerpt is found in the source."""
    c = provider.complete(SYSTEM_PROMPT, EXTRACT_PROMPT.format(filename=filename, text=text[:max_chars]))
    ledger.record("extract", provider, c)
    data = parse_json(c.text)
    accepted: list[Requirement] = []
    rejected: list[Finding] = []
    for item in data.get("requirements", []) if isinstance(data.get("requirements"), list) else []:
        if not isinstance(item, dict):
            continue
        statement = str(item.get("statement", "")).strip()
        excerpt = str(item.get("excerpt", "")).strip()
        if not statement:
            continue
        status, start, end = locate(excerpt, text)
        if status is ProvenanceStatus.UNVERIFIED:
            rejected.append(
                Finding(
                    rule_id="RP016",
                    rule_name="unverified-provenance",
                    severity=Severity.ERROR,
                    characteristic="correct",
                    origin=Origin.LLM,
                    message=f"Rejected model-proposed requirement: excerpt not found in {filename}.",
                    evidence=excerpt[:200] or None,
                    requirement_ids=[],
                    suggestion=f"Proposed text: {statement[:200]}",
                )
            )
            continue
        kind = str(item.get("kind", "functional"))
        prio = str(item.get("priority", "unspecified"))
        req = Requirement(
            id="",
            text=statement,
            kind=kind if kind in _KINDS else "functional",  # type: ignore[arg-type]
            priority=prio if prio in _PRIOS else "unspecified",  # type: ignore[arg-type]
            source=SourceRef(file=filename, line_start=start, line_end=end, excerpt=excerpt, provenance=status),
            origin=Origin.LLM,
        )
        accepted.append(req)
    return accepted, rejected


def review_requirements(provider: Provider, ledger: Ledger, reqs: list[Requirement]) -> list[Finding]:
    listing = "\n".join(f"{r.id}: {r.text}" for r in reqs)
    c = provider.complete(SYSTEM_PROMPT, REVIEW_PROMPT.format(requirements=listing))
    ledger.record("review", provider, c)
    data = parse_json(c.text)
    known = {r.id for r in reqs}
    findings: list[Finding] = []
    for item in data.get("findings", []) if isinstance(data.get("findings"), list) else []:
        if not isinstance(item, dict):
            continue
        ids = [i for i in item.get("requirement_ids", []) if isinstance(i, str) and i in known]
        message = str(item.get("message", "")).strip()
        if not ids or not message:
            continue  # unanchored claims are dropped
        findings.append(
            Finding(
                rule_id="RP900",
                rule_name="llm-review",
                severity=Severity.WARNING,
                characteristic="unambiguous",
                message=message[:500],
                requirement_ids=ids,
                question=(str(item.get("question") or "")[:300] or None),
                origin=Origin.LLM,
            )
        )
    return findings


def refine_criteria(
    provider: Provider, ledger: Ledger, reqs: list[Requirement], criteria: list[AcceptanceCriterion]
) -> int:
    drafts = [c for c in criteria if c.needs_review and c.origin is Origin.DETERMINISTIC]
    if not drafts:
        return 0
    ids = {r for c in drafts for r in c.requirement_ids}
    listing = "\n".join(f"{r.id}: {r.text}" for r in reqs if r.id in ids)
    crit_json = json.dumps(
        [
            {
                "id": c.id,
                "requirement_ids": c.requirement_ids,
                "given": c.given,
                "when": c.when,
                "then": c.then,
            }
            for c in drafts
        ],
        ensure_ascii=False,
    )
    c = provider.complete(SYSTEM_PROMPT, REFINE_PROMPT.format(requirements=listing, criteria=crit_json))
    ledger.record("refine", provider, c)
    data = parse_json(c.text)
    by_id = {d.id: d for d in drafts}
    changed = 0
    for item in data.get("criteria", []) if isinstance(data.get("criteria"), list) else []:
        if not isinstance(item, dict) or item.get("id") not in by_id:
            continue
        parts = {k: [str(x)[:400] for x in item.get(k, []) if str(x).strip()] for k in ("given", "when", "then")}
        if not all(parts.values()):
            continue
        target = by_id[item["id"]]
        target.given, target.when, target.then = parts["given"], parts["when"], parts["then"]
        target.origin = Origin.LLM
        target.needs_review = True
        changed += 1
    return changed
