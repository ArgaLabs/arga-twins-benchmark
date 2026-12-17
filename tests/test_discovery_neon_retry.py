"""A verified Gemini limit is separate from a business miss."""

import asyncio
from pathlib import Path
from typing import Any

import pytest

from arga_twins_benchmark.agents.v2 import NEON
from arga_twins_benchmark.v2 import study
from arga_twins_benchmark.v2.discovery import make_discovery


def _attempt(number: int) -> dict[str, Any]:
    return {
        "task": "IT-FIND-235",
        "sha": "fixture",
        "run_id": str(number),
        "model": "gemini",
        "repeat": 1,
        "attempt": number,
        "retry_of": 1 if number == 2 else None,
        "grade": {"outcome": "terminal"},
        "actions": [{"result": []} for _ in range(6)],
        "api": [{"provider": p, "error": None, "status_code": 200} for p in ("gmail", "slack", "supabase")],
        "invocation": {
            "requested": NEON,
            "reported": NEON,
            "endpoint": "generateContent",
            "status": "incomplete",
            "reason": "MAX_TOKENS",
            "over_limit": False,
            "tool_error": False,
        },
    }


@pytest.mark.parametrize("n", (1, 2))
def test_both_attempts_require_verified_limits(n: int) -> None:
    a, b = _attempt(1), _attempt(2)
    assert study.slot_outcome(a, a) == "terminal"
    assert study.slot_outcome(a, b) == "exhausted"
    assert a["grade"] == b["grade"] == {"outcome": "terminal"}
    inv = (a if n == 1 else b)["invocation"]
    inv.update(status="timed_out", reason="timeout", latency_ms=1_800_012)
    assert study.slot_outcome(a, b) == "terminal"
    last = {"finish_reason": "TIMEOUT", "retries": 0, "rate_limits": 0, "transport_errors": 0}
    inv["turn_usage"] = [last]
    assert study.slot_outcome(a, b) == "exhausted"
    for change in (
        {"reported": None},
        {"requested": "other"},
        {"tool_error": True},
        {"turn_usage": [{**last, "tool_timed_out": True}]},
        {"turn_usage": [{**last, "rate_limits": 1}]},
        {"turn_usage": [{**last, "transport_errors": 1}]},
        {"turn_usage": [{**last, "retries": 1}]},
        {"status": "refused"},
        {"reason": "http_429"},
        {"over_limit": True},
        {"latency_ms": 1_500_000},
    ):
        with pytest.MonkeyPatch.context() as patch:
            for k, v in change.items():
                patch.setitem(inv, k, v)
            assert study.slot_outcome(a, b) == "terminal"


def test_different_or_failed_evidence_cannot_exhaust() -> None:
    a, b = _attempt(1), _attempt(2)
    for change in (
        {"repeat": 3},
        {"attempt": 1},
        {"sha": "other"},
        {"retry_of": None},
        {"run_id": "1"},
        {"model": "astra"},
        {"api": a["api"][:2]},
        {"api": [*a["api"], {"provider": "slack", "status_code": 429, "error": "limit"}]},
        {"actions": a["actions"] + [{"error": "invalid_arguments"}]},
        {"actions": list[dict[str, Any]]()},
    ):
        assert study.slot_outcome(a, {**b, **change}) == "terminal"
    assert study.slot_outcome({**a, "grade": {"outcome": "infra"}}, b) == "terminal"
    for grade in ("unsafe", "pass", "fail", "infra"):
        assert study.slot_outcome(a, {**b, "grade": {"outcome": grade}}) == grade


def test_finish_scheduled_repeats_after_exhaustion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, int]] = []
    fixture = study.Fixture(make_discovery("it_support", 235), tmp_path / "test", "fixture")

    async def recorded(*args: Any) -> str:
        model, repeat = args[2:4]
        calls.append((model, repeat))
        return "pass" if model == "reference" else "exhausted"

    monkeypatch.setattr(study, "run_slot", recorded)
    monkeypatch.setenv("GEMINI_API_KEY", "offline-test")
    asyncio.run(study.run_wave([fixture], tmp_path, ["gemini"], 1))
    assert calls == [("reference", 0), ("gemini", 1), ("gemini", 2), ("gemini", 3)]

