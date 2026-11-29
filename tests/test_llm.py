"""LLM adapters are tested against recorded-shape fake HTTP responses (no network, no keys)."""

from __future__ import annotations

import json

import httpx
import pytest

from reqproof.config import Config, ModelPrice, ProviderConfig
from reqproof.llm import (
    AnthropicProvider,
    LLMError,
    OpenAICompatibleProvider,
    parse_json,
)
from reqproof.models import Origin
from reqproof.pipeline import run_analysis, source_from_bytes

SOURCE = "Dana: Patients must be able to book online.\nOmar: We also discussed that invoices go out monthly by post\n"


def anthropic_transport(payloads: list[dict], seen: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = payloads.pop(0)
        return httpx.Response(
            200,
            json={
                "model": "test-model",
                "content": [{"type": "text", "text": json.dumps(body)}],
                "usage": {"input_tokens": 100, "output_tokens": 20},
            },
        )

    return httpx.MockTransport(handler)


def test_anthropic_request_shape_and_usage(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    seen: list[httpx.Request] = []
    client = httpx.Client(transport=anthropic_transport([{"ok": True}], seen))
    p = AnthropicProvider(ProviderConfig(name="anthropic", model="test-model"), client)
    c = p.complete("sys", "hello")
    req = seen[0]
    assert req.url.path == "/v1/messages"
    assert req.headers["x-api-key"] == "test-key" and req.headers["anthropic-version"] == "2023-06-01"
    sent = json.loads(req.content)
    assert sent["system"] == "sys" and sent["messages"][0]["content"] == "hello"
    assert (c.input_tokens, c.output_tokens) == (100, 20)


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    p = AnthropicProvider(ProviderConfig(name="anthropic", model="m"), httpx.Client())
    with pytest.raises(LLMError, match="ANTHROPIC_API_KEY"):
        p.complete("s", "u")


def test_openai_compatible_local_and_azure_urls(monkeypatch):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "model": "m",
                "choices": [{"message": {"content": "{}"}}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3},
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    local = OpenAICompatibleProvider(
        ProviderConfig(name="openai", model="llama", base_url="http://localhost:11434/v1"), client
    )
    assert local.complete("s", "u").input_tokens == 7
    assert str(seen[0].url) == "http://localhost:11434/v1/chat/completions"
    assert "authorization" not in seen[0].headers  # local servers need no key

    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "az")
    azure = OpenAICompatibleProvider(
        ProviderConfig(
            name="azure_openai",
            base_url="https://example.openai.azure.com",
            azure_deployment="dep",
            azure_api_version="2024-10-21",
        ),
        client,
    )
    azure.complete("s", "u")
    assert seen[1].url.path == "/openai/deployments/dep/chat/completions"
    assert seen[1].headers["api-key"] == "az"


def test_parse_json_is_lenient_but_strict_about_type():
    assert parse_json('Here you go:\n```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(LLMError):
        parse_json("no json here")


def test_hallucination_guard_rejects_unsupported_requirements(monkeypatch):
    """The model proposes one grounded and one invented requirement; only the grounded one survives."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    payloads = [
        {
            "requirements": [
                {
                    "statement": "The system shall let patients book online.",
                    "excerpt": "Patients must be able to book online",
                    "kind": "functional",
                    "priority": "must",
                },
                {
                    "statement": "The system shall accept cryptocurrency.",
                    "excerpt": "payments in bitcoin are required",
                    "kind": "functional",
                    "priority": "must",
                },
                {
                    "statement": "Invoices shall be sent monthly by post.",
                    "excerpt": "invoices go out monthly by post",
                    "kind": "functional",
                    "priority": "should",
                },
            ]
        },
        {
            "findings": [
                {
                    "requirement_ids": ["REQ-001"],
                    "message": "Booking channel constraints are unclear.",
                    "question": "Web only?",
                },
                {"requirement_ids": ["REQ-999"], "message": "Refers to a non-existent requirement."},
            ]
        },
        {
            "criteria": [
                {
                    "id": "AC-001-01",
                    "given": ["a registered patient"],
                    "when": ["they pick a free slot"],
                    "then": ["the appointment is confirmed"],
                }
            ]
        },
    ]
    seen: list[httpx.Request] = []
    cfg = Config(
        project="llm",
        provider=ProviderConfig(name="anthropic", model="test-model"),
        pricing={"test-model": ModelPrice(input_per_mtok=1.0, output_per_mtok=2.0)},
    )
    client = httpx.Client(transport=anthropic_transport(payloads, seen))
    result = run_analysis([source_from_bytes("call.md", SOURCE.encode())], cfg, llm_client=client)
    spec = result.spec
    texts = [r.text for r in spec.requirements]
    assert "The system shall accept cryptocurrency." not in texts
    llm_reqs = [r for r in spec.requirements if r.origin is Origin.LLM]
    assert [r.text for r in llm_reqs] == ["Invoices shall be sent monthly by post."]
    assert llm_reqs[0].source.line_start == 2
    rp016 = [f for f in spec.quality.findings if f.rule_id == "RP016"]
    assert len(rp016) == 1 and "bitcoin" in (rp016[0].evidence or "")
    review = [f for f in spec.quality.findings if f.rule_id == "RP900"]
    assert len(review) == 1 and review[0].requirement_ids == ["REQ-001"]  # unanchored claim dropped
    ac = next(a for a in spec.acceptance_criteria if a.id == "AC-001-01")
    assert ac.then == ["the appointment is confirmed"] and ac.origin is Origin.LLM
    assert len(spec.usage) == 3 and all(u.estimated_cost_usd == pytest.approx(0.00014) for u in spec.usage)


def test_llm_findings_do_not_change_gate_by_default(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    payloads = [
        {"requirements": []},
        {"findings": [{"requirement_ids": ["REQ-001"], "message": "x"} for _ in range(50)]},
        {"criteria": []},
    ]
    cfg = Config(project="llm", provider=ProviderConfig(name="anthropic", model="m"))
    client = httpx.Client(transport=anthropic_transport(payloads, []))
    text = "The system shall send a confirmation email when a booking is created.\n"
    spec = run_analysis([source_from_bytes("a.md", text.encode())], cfg, llm_client=client).spec
    assert spec.quality.counts["warning"] < 50  # 50 LLM warnings were not counted toward the gate


def test_provider_errors_degrade_gracefully(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500, text="boom")))
    cfg = Config(project="x", provider=ProviderConfig(name="anthropic", model="m"))
    result = run_analysis([source_from_bytes("a.md", b"The system shall log in users.\n")], cfg, llm_client=client)
    assert result.spec.requirements and any("skipped" in w for w in result.warnings)
