from __future__ import annotations

import os
from typing import Literal, cast

from arga_twins_benchmark.agents.anthropic import AnthropicMessagesAdapter
from arga_twins_benchmark.agents.codex import invoke_astra
from arga_twins_benchmark.agents.google import GOOGLE_GENERATIVE_LANGUAGE_URL, GoogleGenerateContentAdapter
from arga_twins_benchmark.agents.models import (
    ModelInvocationResult,
    ToolExecutor,
    ToolSchemaInput,
)
from arga_twins_benchmark.agents.openai import OPENAI_RESPONSES_URL, OpenAIResponsesAdapter
from arga_twins_benchmark.agents.v2 import ASTRA, BASELINES, NEON, astra_transport

SUPPORTED_MODEL_IDS = (
    *BASELINES,
    "claude-opus-4-8",
    "claude-opus-5",
    "claude-fable-5",
    "claude-sonnet-5",
    "gpt-5.6-sol",
    "gpt-5.6-terra",
    "gpt-5.6-luna",
    "gpt-6-astra",
    "gemini-3.1-pro-preview",
    "gemini-3.5-flash",
    "gemini-3.7-flash",
    "gemini-3.8-flash",
)


async def invoke_model(
    model_id: str,
    system_prompt: str,
    user_prompt: str,
    tool_schema: ToolSchemaInput,
    execute_tool: ToolExecutor,
    max_tool_calls: int,
    timeout_seconds: float,
    *,
    api_effort: str = "high",
    thinking: str = "adaptive",
) -> ModelInvocationResult:
    """Invoke exactly one preregistered candidate model with no fallback."""

    if model_id in BASELINES:
        if BASELINES[model_id] != {"api_effort": api_effort, "thinking": thinking}:
            raise ValueError(f"expected the registered v2 settings for {model_id}")
        if model_id == ASTRA and astra_transport() == "codex_exec":
            return await invoke_astra(
                system_prompt, user_prompt, tool_schema, execute_tool, max_tool_calls, timeout_seconds
            )

    if model_id in {"claude-opus-4-8", "claude-opus-5", "claude-fable-5", "claude-sonnet-5"}:
        if api_effort not in {"low", "medium", "high", "xhigh", "max"}:
            raise ValueError(f"unsupported Anthropic effort {api_effort!r}")
        if thinking not in {"adaptive", "model_default"}:
            raise ValueError(f"unsupported Anthropic thinking mode {thinking!r}")
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY is required")
        adapter = AnthropicMessagesAdapter(
            api_key=api_key,
            model_id=cast(
                Literal[
                    "claude-opus-4-8",
                    "claude-opus-5",
                    "claude-fable-5",
                    "claude-sonnet-5",
                ],
                model_id,
            ),
            effort=cast(Literal["low", "medium", "high", "xhigh", "max"], api_effort),
            thinking_mode=cast(Literal["adaptive", "model_default"], thinking),
            endpoint=os.environ.get("ANTHROPIC_MESSAGES_URL", "https://api.anthropic.com/v1/messages"),
        )
    elif model_id in {"gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna", "gpt-6-astra", ASTRA}:
        if api_effort not in {"low", "medium", "high", "xhigh", "max"}:
            raise ValueError(f"unsupported OpenAI effort {api_effort!r}")
        api_key = os.environ.get("OPENAI_API_KEY", "")
        if not api_key:
            raise ValueError("OPENAI_API_KEY is required")
        endpoint = os.environ.get("OPENAI_RESPONSES_URL", OPENAI_RESPONSES_URL)
        if model_id == ASTRA and endpoint != OPENAI_RESPONSES_URL:
            raise ValueError("Astra requires the official OpenAI API endpoint")
        adapter = OpenAIResponsesAdapter(
            api_key=api_key,
            model_id=cast(
                Literal["gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna", "gpt-6-astra", "gpt-6.3-astra"],
                model_id,
            ),
            effort=cast(Literal["low", "medium", "high", "xhigh", "max"], api_effort),
            endpoint=endpoint,
        )
    elif model_id in {"gemini-3.1-pro-preview", "gemini-3.5-flash", "gemini-3.7-flash", "gemini-3.8-flash", NEON}:
        if api_effort != "default" or thinking != "model_default":
            raise ValueError("Gemini benchmark profiles must use provider-default thinking")
        api_key = os.environ.get("GEMINI_API_KEY", "")
        if not api_key:
            raise ValueError("GEMINI_API_KEY is required")
        endpoint = os.environ.get(
            "GOOGLE_GENERATIVE_LANGUAGE_URL",
            GOOGLE_GENERATIVE_LANGUAGE_URL,
        )
        if model_id == NEON and endpoint != GOOGLE_GENERATIVE_LANGUAGE_URL:
            raise ValueError("Neon requires the official Google API endpoint")
        adapter = GoogleGenerateContentAdapter(
            api_key=api_key,
            model_id=cast(
                Literal[
                    "gemini-3.1-pro-preview",
                    "gemini-3.5-flash",
                    "gemini-3.7-flash",
                    "gemini-3.8-flash",
                    "gemini-4-neon",
                ],
                model_id,
            ),
            endpoint=endpoint,
        )
    else:
        supported = ", ".join(SUPPORTED_MODEL_IDS)
        raise ValueError(f"unsupported model {model_id!r}; expected one of: {supported}")

    return await adapter.invoke(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        tool_schema=tool_schema,
        execute_tool=execute_tool,
        max_tool_calls=max_tool_calls,
        timeout_seconds=timeout_seconds,
    )
