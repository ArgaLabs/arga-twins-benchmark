"""Allowlisted Neon turn statistics for private study receipts."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, cast

from arga_twins_benchmark.agents.v2 import NEON

_COUNTS = {
    "promptTokenCount": "prompt_tokens",
    "cachedContentTokenCount": "cached_tokens",
    "toolUsePromptTokenCount": "tool_prompt_tokens",
    "candidatesTokenCount": "candidate_tokens",
    "thoughtsTokenCount": "thought_tokens",
    "totalTokenCount": "total_tokens",
}
_FINISH = {
    "STOP",
    "MAX_TOKENS",
    "SAFETY",
    "RECITATION",
    "BLOCKLIST",
    "PROHIBITED_CONTENT",
    "SPII",
    "MALFORMED_FUNCTION_CALL",
    "UNEXPECTED_TOOL_CALL",
}


def _count(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


def turn_usage(events: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Summarize each generation separately from the calls it dispatched.

    Missing usage stays absent. A retry counts only if its request began.
    A rate limit counts each 429, including the one that ends an attempt.
    """
    turns: list[dict[str, Any]] = []
    rate_limits = transport_errors = 0
    for event in events:
        kind = event.get("type")
        if kind == "invocation_started" and event.get("requested_model") != NEON:
            return []
        if kind == "http_retry":
            rate_limits += int(event.get("status_code") == 429)
        elif kind == "transport_error":
            transport_errors += 1
        elif kind == "tool_call" and turns:
            turns[-1]["tool_calls"] += 1
            turns[-1]["tool_latency_ms"] += _count(event.get("latency_ms")) or 0
        elif kind in ("assistant_response", "invalid_response", "api_error", "timed_out"):
            if kind == "timed_out" and "attempts" not in event and turns:
                turns[-1]["tool_timed_out"] = True
                continue
            turn: dict[str, Any] = {"turn": len(turns) + 1, "tool_calls": 0, "tool_latency_ms": 0}
            if kind == "assistant_response":
                reason = event.get("finish_reason")
                turn["finish_reason"] = reason if type(reason) is str and reason in _FINISH else "OTHER"
                raw = event.get("usage")
                if isinstance(raw, dict):
                    usage = cast(dict[str, object], raw)
                    for key, label in _COUNTS.items():
                        if (number := _count(usage.get(key))) is not None:
                            turn[label] = number
            elif kind == "api_error":
                code = _count(event.get("status_code"))
                turn["finish_reason"] = "API_ERROR"
                if code is not None and 400 <= code <= 599:
                    turn["http_status"] = code
                    rate_limits += int(code == 429)
            elif kind == "timed_out":
                turn["finish_reason"] = "TIMEOUT"
            else:
                turn["finish_reason"] = "INVALID_RESPONSE"
            if (latency := _count(event.get("latency_ms"))) is not None:
                turn["latency_ms"] = latency
            if attempts := _count(event.get("attempts")):
                turn["retries"] = attempts - 1
            turn["rate_limits"] = rate_limits
            turn["transport_errors"] = transport_errors
            turns.append(turn)
            rate_limits = transport_errors = 0
    return turns
