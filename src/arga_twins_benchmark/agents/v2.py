"""Fixed ArgaBench v2 profiles. Both calibration and preflight use these settings."""

import os
from typing import Final, TypedDict


class Settings(TypedDict):
    api_effort: str
    thinking: str


ASTRA: Final = "gpt-6.3-astra"
NEON: Final = "gemini-4-neon"
BASELINES: Final[dict[str, Settings]] = {
    ASTRA: {"api_effort": "high", "thinking": "reasoning"},
    NEON: {"api_effort": "default", "thinking": "model_default"},
}


def astra_transport() -> str:
    transport = os.environ.get("ARGABENCH_ASTRA_TRANSPORT", "codex_exec")
    if transport not in {"codex_exec", "responses"}:
        raise ValueError("ARGABENCH_ASTRA_TRANSPORT must be codex_exec or responses")
    return transport
