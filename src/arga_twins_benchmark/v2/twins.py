"""Trusted CLI lifecycle for ArgaBench v2. Only the runner may see the yielded TwinRun."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any, cast
from uuid import UUID

from arga_twins_benchmark.arga_cli import ArgaCliError, SubprocessArgaCli, TwinRun
from arga_twins_benchmark.lifecycle import (
    CLEAN_TERMINAL_TWIN_RUN_STATUSES,
    CLEANUP_CONFIRM_TIMEOUT_SECONDS,
    CONTENT_HASH_TAG_PREFIX,
    STOP_WAITING_TWIN_RUN_STATUSES,
    TWIN_RUN_POLL_INTERVAL_SECONDS,
    write_private_json,
)

from .cases import canonical, digest

_STAGE_LOCK = asyncio.Lock()


async def _call[T](operation: str, action: Awaitable[T]) -> T:
    # CLI diagnostics can contain model-independent secrets such as the owner token.
    try:
        return await action
    except (ArgaCliError, OSError, UnicodeError):
        raise ArgaCliError(f"Arga CLI {operation} failed or returned an invalid response") from None


async def _read_cli[T](operation: str, request: Callable[[], Awaitable[T]]) -> T:
    """Retry transport errors only on read-only control operations.

    Never replay create, import or reset when a reply is lost. Validate the
    first successful response normally, even if its content is unexpected.
    """
    for delay in (2, 5, 10, 20):
        try:
            return await _call(operation, request())
        except ArgaCliError:
            await asyncio.sleep(delay)
    return await _call(operation, request())


def _identifier(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", value):
        raise ArgaCliError("Missing or invalid Scenario or Twin Run ID")
    return value


def _read(path: Path) -> tuple[dict[str, Any], str]:
    raw: object = json.loads(path.read_bytes())
    if not isinstance(raw, dict):
        raise ValueError("Expected a v2 Scenario object")
    data = cast(dict[str, Any], raw)
    if set(data) != {"name", "description", "twins", "seed_config", "tags"}:
        raise ValueError("Expected an exact v2 Scenario without prompt or evaluation metadata")
    if not isinstance(data["name"], str) or not data["name"].strip() or len(data["name"]) > 80:
        raise ValueError("Expected a human-readable Scenario name of 1–80 characters")
    if not isinstance(data["description"], str) or not data["description"].strip():
        raise ValueError("Expected the task in description")
    names, seeds, tags = data["twins"], data["seed_config"], data["tags"]
    if (
        not isinstance(names, list)
        or not names
        or not all(isinstance(n, str) and re.fullmatch("[a-z][a-z0-9_]*", n) for n in cast(list[object], names))
        or not isinstance(seeds, dict)
        or sorted(cast(list[str], names)) != sorted(cast(dict[str, Any], seeds))
        or not all(isinstance(v, dict) for v in cast(dict[str, object], seeds).values())
    ):
        raise ValueError("Expected exactly one seed object per twin")
    content = digest({k: v for k, v in data.items() if k != "tags"})
    if (
        not isinstance(tags, list)
        or not all(isinstance(t, str) for t in cast(list[object], tags))
        or [t for t in cast(list[str], tags) if t.startswith(CONTENT_HASH_TAG_PREFIX)]
        != [CONTENT_HASH_TAG_PREFIX + content]
    ):
        raise ValueError("Missing or incorrect Scenario content digest")
    return data, content


async def stage(cli: SubprocessArgaCli, path: Path) -> str:
    """Reuse an exact saved Scenario or import it once. Always fetch its full content."""
    data, content = _read(path)
    tag = CONTENT_HASH_TAG_PREFIX + content
    # Concurrent repeats may reach the first import simultaneously.
    async with _STAGE_LOCK:
        matches = await _read_cli("list scenarios", lambda: cli.list_scenarios(tag=tag))
        imported_id = None
        if not matches:
            imported = await _call("import scenario", cli.import_scenario(path))
            imported_id = _identifier(imported.get("id"))
            matches = await _read_cli("list scenarios", lambda: cli.list_scenarios(tag=tag))
        if len(matches) != 1:
            raise ArgaCliError("Expected one saved Scenario with this content digest")
        scenario_id = _identifier(matches[0].get("id"))
        if imported_id and scenario_id != imported_id:
            raise ArgaCliError("Imported and persisted Scenario IDs differ")
        saved = await _read_cli("get scenario", lambda: cli.get_scenario(scenario_id))
        if (
            saved.get("id") != scenario_id
            or saved.get("prompt") is not None
            or saved.get("is_preset", False) is not False
            or canonical({k: saved.get(k) for k in data}) != canonical(data)
        ):
            raise ArgaCliError("Stored Scenario differs from the checked-in fixture")
        return scenario_id


def _check_results(raw: object, names: set[str], status: str) -> None:
    if not isinstance(raw, dict):
        raise ArgaCliError("Missing seed or reset results")
    results = cast(dict[str, Any], raw)
    if results.get("error") or results.get("errors"):
        raise ArgaCliError("Seed or reset reported errors")
    payload: object = results.get("results", results)
    if not isinstance(payload, dict):
        raise ArgaCliError("Invalid seed or reset results")
    results = cast(dict[str, Any], payload)
    if set(results) != names:
        raise ArgaCliError("Seed or reset results do not cover the requested twins")
    for name, item in results.items():
        info = cast(Mapping[str, Any], item)
        if not isinstance(item, dict) or info.get("status") != status or info.get("error") or info.get("errors"):
            raise ArgaCliError(f"Expected {status} confirmation for {name}")


def _inspect(run: TwinRun, names: set[str]) -> None:
    if (
        run.raw.get("is_public") is not True
        or run.raw.get("access_profile") != "candidate_api_only"
        or run.raw.get("error")
        or not run.proxy_token
        or set(run.twins) != names
    ):
        raise ArgaCliError("CLI did not confirm the requested candidate-safe environment")
    _check_results(run.seed_results, names, "seeded")
    try:
        run_hex = UUID(run.run_id).hex
    except ValueError:
        raise ArgaCliError("Invalid run ID for provider origin verification") from None
    for name, twin in run.twins.items():
        host = f"r{run_hex}--{name.replace('_', '-')}.sandbox.argalabs.com"
        if twin.base_url != f"https://pub-{host}" or twin.admin_url != f"https://{host}":
            raise ArgaCliError(f"Unexpected provider origin for {name}")


async def _wait(cli: SubprocessArgaCli, run_id: str, *, cleanup: bool = False) -> TwinRun:
    try:
        async with asyncio.timeout(CLEANUP_CONFIRM_TIMEOUT_SECONDS if cleanup else 600):
            while True:
                run = await _read_cli("twin status", lambda: cli.status(run_id))
                if run.run_id != run_id:
                    raise ArgaCliError("CLI returned another Twin Run")
                if cleanup:
                    if run.status in CLEAN_TERMINAL_TWIN_RUN_STATUSES and run.raw.get("twins") == {}:
                        return run
                elif run.status == "ready":
                    return run
                elif run.status in STOP_WAITING_TWIN_RUN_STATUSES:
                    raise ArgaCliError("Twin Run ended before readiness")
                await asyncio.sleep(TWIN_RUN_POLL_INTERVAL_SECONDS)
    except TimeoutError:
        raise ArgaCliError("Timed out confirming Twin Run status") from None


@asynccontextmanager
async def provision(path: Path, receipts: Path, *, reset: bool = True) -> AsyncGenerator[TwinRun]:
    """Provision an isolated trial. Disabling reset is for unscored diagnostics only."""
    data, content = _read(path)
    names = set(cast(list[str], data["twins"]))
    async with SubprocessArgaCli() as cli:
        scenario_id = await stage(cli, path)
        if _read(path)[1] != content:
            raise ArgaCliError("Scenario changed during staging")
        created = await _call(
            "create twins",
            cli.create_twin_run(twins=sorted(names), scenario_id=scenario_id, ttl_minutes=60, candidate_safe=True),
        )
        run_id = _identifier(created.run_id)
        receipt_path = receipts / f"{run_id}.json"
        receipt: dict[str, Any] = {
            "run_id": run_id,
            "scenario_id": scenario_id,
            "content_sha256": content,
            "twins": sorted(names),
            "seed_verified": False,
            "reset_requested": reset,
            "reset_verified": False,
            "ready": False,
            "cleanup_succeeded": False,
            "terminal_status": None,
        }
        try:
            write_private_json(receipt_path, receipt)
            run = await _wait(cli, run_id)
            _inspect(run, names)
            receipt["seed_verified"] = True
            if reset:
                result = await _call("reset twins", cli.reset(run_id))
                if (
                    result.get("run_id") != run_id
                    or result.get("status") != "reset_complete"
                    or result.get("baseline_kind") != "scenario"
                ):
                    raise ArgaCliError("Reset did not restore the Scenario baseline")
                _check_results(result.get("factory_reset"), names, "ok")
                _check_results(result.get("seed_results"), names, "seeded")
                run = await _wait(cli, run_id)
                _inspect(run, names)
                receipt["reset_verified"] = True
            receipt["ready"] = True
            write_private_json(receipt_path, receipt)
            yield run
        finally:
            # Even an expired run can reject teardown. Only an independent status
            # confirming the same run is terminal with no twins proves cleanup.
            try:
                with suppress(ArgaCliError):
                    await _call("teardown twins", cli.teardown(run_id))
                terminal = await _wait(cli, run_id, cleanup=True)
                receipt.update(cleanup_succeeded=True, terminal_status=terminal.status)
            except ArgaCliError:
                raise ArgaCliError(f"Could not confirm teardown of {run_id}") from None
            finally:
                write_private_json(receipt_path, receipt)
