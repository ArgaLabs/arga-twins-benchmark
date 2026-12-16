"""Offline round trips through the registered v2 candidate transports."""

from __future__ import annotations

import asyncio
import json
import os
import runpy
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from arga_twins_benchmark.agents import invoke_model
from arga_twins_benchmark.agents.v2 import ASTRA, BASELINES, NEON
from arga_twins_benchmark.errors import RetryableInfrastructureError

PREFLIGHT = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts" / "preflight_argabench_v2.py"))

# Exercise the real sandbox configuration, strict envelopes and tool feedback.
# The substitute executable checks that it never gets a tool or secret.
FAKE_CODEX = """
import json, os, sys
from pathlib import Path

assert not {"GEMINI_API_KEY", "ARGA_API_KEY", "OPENAI_API_KEY", "PYTHONPATH"} & os.environ.keys()
assert not list(Path.cwd().iterdir())
assert sys.argv[sys.argv.index("--model") + 1] == "gpt-6.3-astra"
assert sys.argv[sys.argv.index("--sandbox") + 1] == "read-only"
assert "--ignore-user-config" in sys.argv and "--ephemeral" in sys.argv
assert 'model_reasoning_effort="high"' in sys.argv
assert {"shell_tool", "apps", "browser_use", "computer_use", "code_mode", "code_mode_host"} <= {
    sys.argv[i + 1] for i, arg in enumerate(sys.argv) if arg == "--disable"
}
assert not any(arg.startswith("mcp_servers") for arg in sys.argv)
schema = json.loads(Path(sys.argv[sys.argv.index("--output-schema") + 1]).read_text())
assert schema["required"] == ["calls", "answer"]
prompt, history = sys.stdin.read().rsplit("History: ", 1)
history = json.loads(history)
print(json.dumps({"type":"item.completed","item":{"type":"error","severity":"warning"}}))
print(json.dumps({"type":"turn.started"}))
if "external" in prompt:
    print(json.dumps({"type":"item.completed","item":{"type":"tool_call","tool":"exec"}}))
if "fallback" in prompt:
    print(json.dumps({"type": "turn.started", "model": "gpt-6-astra"}))
print(json.dumps({"type":"item.completed","item":{"type":"reasoning","text":"private"}}))
print(json.dumps({"type":"turn.completed","usage":{"output_tokens":25}}))
calls = [{"name":"adapter_echo", "arguments":{"value":"profile-ok"}}]
if "malformed" in prompt:
    calls.append({"name":"unknown_tool", "arguments":{}})
if history:
    result = {"calls":[], "answer":history[0]["result"]["code"]}
else:
    result = {"calls":calls, "answer":""}
Path(sys.argv[sys.argv.index("--output-last-message") + 1]).write_text(json.dumps(result))
"""


@pytest.fixture
def cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGABENCH_ASTRA_TRANSPORT", raising=False)
    executable = tmp_path / "codex"
    executable.write_text(f"#!{sys.executable}\n{FAKE_CODEX}")
    executable.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    for key in ("GEMINI_API_KEY", "ARGA_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.setenv(key, "secret")
    monkeypatch.delenv("GOOGLE_GENERATIVE_LANGUAGE_URL", raising=False)


def test_isolated_cli_and_google_tool_handshake(cli: None, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def post(_client: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
        calls.append(url)
        body = kwargs["json"]
        assert kwargs["headers"]["x-goog-api-key"] == "secret"
        assert "thinkingConfig" not in body["generationConfig"]
        if len(calls) == 1:
            part = {"functionCall": {"name": "adapter_echo", "args": {"value": "profile-ok"}}}
        else:
            reply = body["contents"][-1]["parts"][0]["functionResponse"]
            assert "id" not in reply
            part = {"text": reply["response"]["code"]}
        candidate = {"finishReason": "STOP", "content": {"role": "model", "parts": [part]}}
        return httpx.Response(200, json={"modelVersion": NEON, "candidates": [candidate]})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    report = asyncio.run(PREFLIGHT["check_baselines"]())
    assert report["passed"], report
    assert [item["model_id"] for item in report["results"]] == [ASTRA, NEON]
    assert [item["identity"] for item in report["results"]] == ["cli_request", "provider_response"]
    assert "secret" not in json.dumps(report)
    assert "private" not in json.dumps(report)
    assert calls == ["https://generativelanguage.googleapis.com/v1beta/models/gemini-4-neon:generateContent"] * 2


async def echo(_name: str, _args: dict[str, Any]) -> object:
    return {"code": "ok"}


@pytest.mark.parametrize(
    ("prompt", "limit", "reason"),
    [
        ("external", 1, "unexpected_item"),
        ("fallback", 1, "unexpected_model"),
        ("limited", 0, "tool_limit_exceeded"),
        ("malformed", 1, "invalid_action_schema"),
    ],
)
def test_codex_rejects_invalid_trajectories(cli: None, prompt: str, limit: int, reason: str) -> None:
    inv = asyncio.run(invoke_model(ASTRA, "test", prompt, PREFLIGHT["TOOL"], echo, limit, 10, **BASELINES[ASTRA]))
    assert inv.status != "completed" and inv.stop_reason == reason
    assert inv.tool_calls == 0
    assert "private" not in json.dumps(inv.as_dict())


def test_codex_propagates_infrastructure_error(cli: None) -> None:
    async def fail(_name: str, _args: dict[str, Any]) -> object:
        raise RetryableInfrastructureError("twin unavailable")

    with pytest.raises(RetryableInfrastructureError):
        asyncio.run(invoke_model(ASTRA, "test", "fault", PREFLIGHT["TOOL"], fail, 1, 10, **BASELINES[ASTRA]))


@pytest.mark.parametrize("version", [None, "gemini-3.8-flash", "gemini-4-neon-unrelated"])
def test_neon_rejects_unverified_model_before_action(version: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    async def post(*args: Any, **kwargs: Any) -> httpx.Response:
        call = {"functionCall": {"name": "adapter_echo", "args": {"value": "profile-ok"}}}
        response = {"modelVersion": version, "candidates": [{"content": {"parts": [call]}}]}
        return httpx.Response(200, json=response)

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    monkeypatch.delenv("GOOGLE_GENERATIVE_LANGUAGE_URL", raising=False)
    row = asyncio.run(PREFLIGHT["preflight"](NEON))
    assert not row["passed"] and row["tool_calls"] == 0 and row["response_model"] is None
    assert row["stop_reason"] == "unverified_model_version"


def test_no_substitution_or_secret_leak(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARGABENCH_ASTRA_TRANSPORT", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("PATH", "")
    report = asyncio.run(PREFLIGHT["check_baselines"]())
    assert not report["passed"]
    assert [item["status"] for item in report["results"]] == ["missing_codex", "missing_GEMINI_API_KEY"]
    monkeypatch.setenv("GOOGLE_GENERATIVE_LANGUAGE_URL", "https://example.com/secret")
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    row = asyncio.run(PREFLIGHT["preflight"](NEON))
    assert row["status"] == "adapter_error" and "secret" not in json.dumps(row)
    for model in BASELINES:
        with pytest.raises(ValueError, match="registered"):
            asyncio.run(invoke_model(model, "test", "unsupported", PREFLIGHT["TOOL"], echo, 1, 10))


@pytest.mark.parametrize("version", [ASTRA, "gpt-6-astra", None])
def test_explicit_responses_transport_verifies_every_turn(monkeypatch: pytest.MonkeyPatch, version: str | None) -> None:
    monkeypatch.setenv("ARGABENCH_ASTRA_TRANSPORT", "responses")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_RESPONSES_URL", raising=False)
    assert asyncio.run(PREFLIGHT["preflight"](ASTRA))["status"] == "missing_OPENAI_API_KEY"
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    calls = 0

    async def post(_client: httpx.AsyncClient, url: str, **kwargs: Any) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert url == "https://api.openai.com/v1/responses"
        body = kwargs["json"]
        assert body["model"] == ASTRA and body["reasoning"] == {"effort": "high"}
        assert body["store"] is False and body["tools"][0]["strict"] is False
        if calls == 1:
            item = {
                "type": "function_call",
                "name": "adapter_echo",
                "call_id": "echo",
                "arguments": '{"value":"profile-ok"}',
            }
        else:
            text = json.loads(body["input"][-1]["output"])["code"]
            item = {"type": "message", "content": [{"type": "output_text", "text": text}]}
        return httpx.Response(
            200, json={"model": ASTRA if calls == 1 else version, "output": [item], "status": "completed"}
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    row = asyncio.run(PREFLIGHT["preflight"](ASTRA))
    assert row["transport"] == "responses"
    assert row["passed"] == (version == ASTRA)
    assert calls == 2


def test_isolated_turns_recover_omitted_optional_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    from arga_twins_benchmark.agents import codex

    monkeypatch.delenv("ARGABENCH_ASTRA_TRANSPORT", raising=False)
    tool = {
        "name": "provider_api",
        "input_schema": {
            "type": "object",
            "properties": {"operation": {"type": "string"}, "offset": {"type": "integer"}},
            "required": ["operation"],
            "additionalProperties": False,
        },
    }
    observed: list[dict[str, Any]] = []

    async def turn(schema: str, prompt: str) -> tuple[bytes, str]:
        variants = json.loads(schema)["properties"]["calls"]["items"]["anyOf"]
        arguments = variants[0]["properties"]["arguments"]
        assert "offset" in arguments["required"]
        assert {"type": "null"} in arguments["properties"]["offset"]["anyOf"]
        output: dict[str, Any] = (
            {"calls": [], "answer": "ok"}
            if observed
            else {
                "calls": [{"name": "provider_api", "arguments": {"operation": "events", "offset": None}}],
                "answer": "",
            }
        )
        return b'{"type":"turn.started"}\n{"type":"turn.completed","usage":{"input_tokens":10}}', json.dumps(output)

    async def handle(name: str, args: dict[str, Any]) -> object:
        observed.append(args)
        return {"received": True}

    monkeypatch.setattr(codex, "_turn", turn)
    inv = asyncio.run(invoke_model(ASTRA, "test", "dispatch", tool, handle, 1, 10, **BASELINES[ASTRA]))
    assert inv.status == "completed" and inv.final_text == "ok"
    assert inv.config["turns"] == 2 and inv.usage["input_tokens"] == 20
    assert observed == [{"operation": "events"}]


@pytest.mark.parametrize("model", [ASTRA, NEON])
@pytest.mark.parametrize("failure", [RuntimeError, TimeoutError])
def test_model_adapters_propagate_twin_failures(
    model: str, failure: type[Exception], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ARGABENCH_ASTRA_TRANSPORT", "responses")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.delenv("OPENAI_RESPONSES_URL", raising=False)
    monkeypatch.delenv("GOOGLE_GENERATIVE_LANGUAGE_URL", raising=False)

    async def post(*args: Any, **kwargs: Any) -> httpx.Response:
        if model == ASTRA:
            call = {"type": "function_call", "call_id": "echo", "name": "adapter_echo", "arguments": "{}"}
            return httpx.Response(200, json={"model": model, "output": [call], "status": "completed"})
        part: dict[str, Any] = {"functionCall": {"name": "adapter_echo", "args": {}}}
        return httpx.Response(200, json={"modelVersion": model, "candidates": [{"content": {"parts": [part]}}]})

    async def fail(_name: str, _args: dict[str, Any]) -> object:
        raise failure("twin unavailable")

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    with pytest.raises(failure, match="twin unavailable"):
        asyncio.run(invoke_model(model, "test", "fault", PREFLIGHT["TOOL"], fail, 1, 10, **BASELINES[model]))


@pytest.mark.parametrize(
    ("reason", "status"),
    [
        ("MALFORMED_FUNCTION_CALL", "invalid_response"),
        ("MAX_TOKENS", "incomplete"),
        ("SAFETY", "refused"),
        ("PROHIBITED_CONTENT", "refused"),
        ("BLOCKLIST", "refused"),
        ("RECITATION", "refused"),
        ("SPII", "refused"),
    ],
)
@pytest.mark.parametrize("shape", ["missing_content", "missing_parts", "partial_call"])
def test_neon_terminal_reason_precedes_content(
    reason: str, status: str, shape: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    candidate: dict[str, Any] = {"finishReason": reason}
    if shape == "missing_parts":
        candidate["content"] = {"role": "model"}
    if shape == "partial_call":
        call = {"functionCall": {"name": "adapter_echo", "args": {"value": "partial"}}}
        candidate["content"] = {"parts": [call]}

    async def post(*args: Any, **kwargs: Any) -> httpx.Response:
        return httpx.Response(
            200, json={"modelVersion": NEON, "candidates": [candidate], "usageMetadata": {"promptTokenCount": 42}}
        )

    async def forbidden(_name: str, _args: dict[str, Any]) -> object:
        raise AssertionError("partial calls must not execute")

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.delenv("GOOGLE_GENERATIVE_LANGUAGE_URL", raising=False)
    inv = asyncio.run(invoke_model(NEON, "test", "input", PREFLIGHT["TOOL"], forbidden, 1, 10, **BASELINES[NEON]))
    assert inv.status == status and inv.stop_reason == reason
    assert inv.response_model == NEON and inv.usage["input_tokens"] == 42
    assert inv.tool_calls == 0 and not inv.final_text
    assert inv.events[-1]["finish_reason"] == reason


@pytest.mark.parametrize(("model", "reason"), [("gemini-3.8-flash", "MALFORMED_FUNCTION_CALL"), (NEON, "STOP")])
def test_missing_content_without_neon_terminal_reason(model: str, reason: str, monkeypatch: pytest.MonkeyPatch) -> None:
    async def post(*args: Any, **kwargs: Any) -> httpx.Response:
        return httpx.Response(200, json={"modelVersion": model, "candidates": [{"finishReason": reason}]})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.delenv("GOOGLE_GENERATIVE_LANGUAGE_URL", raising=False)
    inv = asyncio.run(invoke_model(model, "test", "input", PREFLIGHT["TOOL"], echo, 1, 10, **BASELINES[NEON]))
    assert inv.status == "invalid_response" and inv.stop_reason == "missing_candidate_content"
