"""Offline provider calls exercise the exact events used by private receipts."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Coroutine
from typing import Any

import httpx
import pytest

from arga_twins_benchmark.agents import common, google
from arga_twins_benchmark.agents.models import ModelInvocationResult, ToolExecutor
from arga_twins_benchmark.agents.v2 import ASTRA, NEON
from arga_twins_benchmark.v2.neon_usage import turn_usage


async def _unexpected(_name: str, _args: dict[str, Any]) -> object:
    pytest.fail("unexpected tool execution")


async def _invoke(
    handler: Callable[[httpx.Request], Coroutine[None, None, httpx.Response]],
    tool: ToolExecutor = _unexpected,
    timeout: float = 5,
) -> ModelInvocationResult:
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = google.GoogleGenerateContentAdapter(api_key="private", model_id=NEON, client=client)
        return await adapter.invoke(
            system_prompt="private",
            user_prompt="private",
            tool_schema={"name": "lookup", "input_schema": {"type": "object"}},
            execute_tool=tool,
            max_tool_calls=4,
            timeout_seconds=timeout,
        )


def _response(reason: str, calls: int, **usage: object) -> httpx.Response:
    part = {"functionCall": {"name": "lookup", "args": {"q": "private"}}, "thoughtSignature": "private"}
    candidate = {"finishReason": reason, "content": {"role": "model", "parts": [part] * calls}}
    return httpx.Response(200, json={"modelVersion": NEON, "candidates": [candidate], "usageMetadata": usage})


def test_neon_usage_distinguishes_thoughts_calls_and_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 100.0
    attempts = 0

    async def wait(seconds: float) -> None:
        nonlocal now
        now += seconds

    async def tool(_name: str, _args: dict[str, Any]) -> object:
        await wait(0.5)
        return {"result": "private"}

    async def post(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        assert json.loads(request.content)["generationConfig"] == {"maxOutputTokens": 65_536}
        attempts += 1
        await wait(0.25)
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "1"}, text="private")
        if attempts == 2:
            raise httpx.ReadError("private")
        if attempts == 3:
            return _response(
                "STOP",
                2,
                promptTokenCount=80,
                cachedContentTokenCount=36,
                toolUsePromptTokenCount=9,
                candidatesTokenCount=20,
                thoughtsTokenCount=100,
                totalTokenCount=200,
                promptTokensDetails=[{"modality": "private"}],
            )
        return _response("MAX_TOKENS", 1, promptTokenCount=250, candidatesTokenCount=0, thoughtsTokenCount=65_536)

    monkeypatch.setattr(common, "monotonic", lambda: now)
    monkeypatch.setattr(google, "monotonic", lambda: now)
    monkeypatch.setattr(asyncio, "sleep", wait)
    inv = asyncio.run(_invoke(post, tool))
    assert inv.status == "incomplete" and inv.tool_calls == 2 and inv.latency_ms == 5000
    assert inv.usage["output_tokens"] == 65_656
    assert turn_usage(inv.events) == [
        {
            "turn": 1,
            "finish_reason": "STOP",
            "latency_ms": 3750,
            "retries": 2,
            "rate_limits": 1,
            "transport_errors": 1,
            "tool_calls": 2,
            "tool_latency_ms": 1000,
            "prompt_tokens": 80,
            "cached_tokens": 36,
            "tool_prompt_tokens": 9,
            "candidate_tokens": 20,
            "thought_tokens": 100,
            "total_tokens": 200,
        },
        {
            "turn": 2,
            "finish_reason": "MAX_TOKENS",
            "latency_ms": 250,
            "retries": 0,
            "rate_limits": 0,
            "transport_errors": 0,
            "tool_calls": 0,
            "tool_latency_ms": 0,
            "prompt_tokens": 250,
            "candidate_tokens": 0,
            "thought_tokens": 65_536,
        },
    ]


def test_neon_statistics_allow_only_known_reasons_and_nonnegative_counts() -> None:
    event: dict[str, Any] = {
        "type": "assistant_response",
        "finish_reason": "private",
        "content": "private",
        "latency_ms": False,
        "usage": {
            "promptTokenCount": -1,
            "thoughtsTokenCount": "private",
            "candidatesTokenCount": True,
            "toolUsePromptTokenCount": 0.5,
            "totalTokenCount": 0,
            "extra": "private",
        },
    }
    assert turn_usage([event]) == [
        {
            "turn": 1,
            "finish_reason": "OTHER",
            "total_tokens": 0,
            "transport_errors": 0,
            "rate_limits": 0,
            "tool_calls": 0,
            "tool_latency_ms": 0,
        }
    ]
    assert event["finish_reason"] == "private"
    assert turn_usage([{"type": "invocation_started", "requested_model": ASTRA}, event]) == []


@pytest.mark.parametrize("failure", ["rate_limit", "transport", "model_mismatch"])
def test_neon_failed_requests_do_not_export_provider_details(failure: str, monkeypatch: pytest.MonkeyPatch) -> None:
    async def post(_request: httpx.Request) -> httpx.Response:
        if failure == "transport":
            raise httpx.ConnectError("private")
        if failure == "rate_limit":
            return httpx.Response(429, text="private")
        return httpx.Response(200, json={"modelVersion": "private", "usageMetadata": {"totalTokenCount": 377}})

    async def wait(_seconds: float) -> None:
        pass

    monkeypatch.setattr(asyncio, "sleep", wait)
    inv = asyncio.run(_invoke(post))
    [row] = turn_usage(inv.events)
    assert row["latency_ms"] >= 0 and row["tool_calls"] == 0
    assert "private" not in json.dumps(row) and "total_tokens" not in row
    if failure == "model_mismatch":
        assert row["finish_reason"] == "INVALID_RESPONSE" and row["retries"] == 0
    else:
        assert row["finish_reason"] == "API_ERROR" and row["retries"] == 7
        if failure == "rate_limit":
            assert row["rate_limits"] == 8 and row["http_status"] == 429
        else:
            assert row["transport_errors"] == 8 and "http_status" not in row


@pytest.mark.parametrize("phase", ["request", "backoff", "tool"])
def test_deadline_distinguishes_http_from_tool_timeouts(phase: str) -> None:
    async def post(_request: httpx.Request) -> httpx.Response:
        if phase == "request":
            await asyncio.Event().wait()
        if phase == "backoff":
            return httpx.Response(429)
        return _response("STOP", 1, promptTokenCount=30)

    async def tool(_name: str, _args: dict[str, Any]) -> object:
        await asyncio.Event().wait()

    inv = asyncio.run(_invoke(post, tool, timeout=0.05))
    assert inv.status == "timed_out"
    [row] = turn_usage(inv.events)
    assert row["tool_calls"] == 0 and row["retries"] == 0
    assert row["rate_limits"] == int(phase == "backoff")
    if phase == "tool":
        assert row["finish_reason"] == "STOP" and row["tool_timed_out"] is True
        assert row["prompt_tokens"] == 30
    else:
        assert row["finish_reason"] == "TIMEOUT" and "tool_timed_out" not in row
        assert "prompt_tokens" not in row
