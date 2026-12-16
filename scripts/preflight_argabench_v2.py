#!/usr/bin/env python3
"""Test tool round trips and exact v2 profiles without booting a Scenario."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from arga_twins_benchmark.agents import invoke_model
from arga_twins_benchmark.agents.v2 import ASTRA, BASELINES, NEON, astra_transport
from arga_twins_benchmark.lifecycle import write_private_json

TOOL = {
    "name": "adapter_echo",
    "description": "Return a unique confirmation code for a profile check.",
    "input_schema": {
        "type": "object",
        "properties": {"value": {"type": "string"}},
        "required": ["value"],
        "additionalProperties": False,
    },
}


async def preflight(model_id: str) -> dict[str, Any]:
    row: dict[str, Any] = {"model_id": model_id, **BASELINES[model_id], "passed": False}
    transport = astra_transport() if model_id == ASTRA else "generateContent"
    row["transport"] = transport
    if transport == "responses" and not os.environ.get("OPENAI_API_KEY"):
        return {**row, "status": "missing_OPENAI_API_KEY"}
    if transport == "codex_exec" and not shutil.which("codex"):
        return {**row, "status": "missing_codex"}
    if model_id == NEON and not os.environ.get("GEMINI_API_KEY"):
        return {**row, "status": "missing_GEMINI_API_KEY"}
    code = secrets.token_hex(8)
    valid = False

    async def echo(name: str, arguments: dict[str, Any]) -> object:
        nonlocal valid
        valid = name == "adapter_echo" and arguments == {"value": "profile-ok"}
        return {"code": code} if valid else {"error": "invalid_arguments"}

    try:
        invocation = await invoke_model(
            model_id=model_id,
            system_prompt=(
                "Call adapter_echo exactly once with value profile-ok. "
                "Reply only with the confirmation code returned by the tool."
            ),
            user_prompt="Check the adapter now.",
            tool_schema=TOOL,
            execute_tool=echo,
            max_tool_calls=1,
            timeout_seconds=300,
            **BASELINES[model_id],
        )
    except Exception as exc:
        # Provider error bodies and exception messages can contain secrets.
        return {**row, "status": "adapter_error", "error_type": type(exc).__name__}
    pinned = (
        model_id == ASTRA
        and invocation.config.get("endpoint") == "codex_exec"
        and invocation.config.get("model_identity") == "cli_request"
        and invocation.response_model is None
    )
    reason = invocation.stop_reason
    safe_reasons = {
        "completed",
        "STOP",
        "timeout",
        "unexpected_item",
        "codex_error",
        "tool_limit_exceeded",
        "invalid_action_schema",
        "unverified_model_version",
        "unexpected_model",
        "model_rerouted",
        "transport_error",
        "incomplete_turn",
        "MALFORMED_FUNCTION_CALL",
        "refusal",
        "MAX_TOKENS",
    }
    return {
        **row,
        "status": invocation.status,
        "stop_reason": reason
        if reason in safe_reasons or (reason.startswith("http_") and len(reason) == 8 and reason[5:].isdigit())
        else "other",
        "identity": "cli_request" if pinned else "provider_response",
        "response_model": invocation.response_model if invocation.response_model == model_id else None,
        "tool_calls": invocation.tool_calls,
        "passed": (
            invocation.status == "completed"
            and invocation.requested_model == model_id
            and (pinned or invocation.response_model == model_id)
            and invocation.tool_calls == 1
            and valid
            and invocation.final_text.strip() == code
        ),
    }


async def check_baselines() -> dict[str, Any]:
    rows = await asyncio.gather(*(preflight(model_id) for model_id in BASELINES))
    return {
        "protocol": "argabench-v2-preflight/1",
        "finished_at": datetime.now(UTC).isoformat(),
        "passed": all(row["passed"] for row in rows),
        "results": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("runs/v2/calibration/preflight.json"))
    args = parser.parse_args()
    report = asyncio.run(check_baselines())
    write_private_json(args.output.resolve(), report)
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
