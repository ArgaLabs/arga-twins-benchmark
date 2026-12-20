"""Run and audit fresh reference and model attempts. No candidate receives lifecycle metadata."""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from arga_twins_benchmark.agents import invoke_model
from arga_twins_benchmark.agents.v2 import ASTRA, BASELINES, NEON, astra_transport
from arga_twins_benchmark.arga_cli import ArgaCliError
from arga_twins_benchmark.lifecycle import CLEAN_TERMINAL_TWIN_RUN_STATUSES, write_private_json
from arga_twins_benchmark.providers import OfficialDocsGateway, ProviderGateway

from .cases import ROOT, Case, digest, make_case, scenario
from .neon_usage import turn_usage
from .selection import MODELS, REPEATS, Trial, select
from .surface import InvalidEnvironment, Surface, interface
from .twins import provision
from .verify import capture, grade, reference, validate_baseline

PROFILES = {"astra": ASTRA, "gemini": NEON, "reference": "reference"}
TERMINAL = {"refused", "timed_out", "tool_limit_exceeded", "incomplete"}
VALID = {"pass", "fail", "unsafe"}
PROTOCOL = "argabench-v2-study/1"
NEON_CONCURRENCY = 3


def read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_bytes())


@dataclass(frozen=True)
class Fixture:
    case: Case
    path: Path
    sha: str


def _fixtures(root: Path, *, closing: bool) -> list[Fixture]:
    result: list[Fixture] = []
    for item in read(root / "pool.json")["candidates"]:
        c = make_case(item["domain"], item["number"], closing=closing)
        path = root / "scenarios" / (c.id + ".json")
        payload = read(path)
        if item["id"] != c.id or payload != scenario(c) or "content-sha256:" + item["sha256"] not in payload["tags"]:
            raise ValueError(f"Unfrozen candidate {c.id}")
        result.append(Fixture(c, path, item["sha256"]))
    if len({f.case.id for f in result}) != len(result):
        raise ValueError("Duplicate task ID")
    return result


def pool() -> list[Fixture]:
    fixtures = _fixtures(ROOT, closing=False)
    if (ROOT / "close" / "pool.json").is_file():
        fixtures.extend(_fixtures(ROOT / "close", closing=True))
    return fixtures


def _workflow_mode(c: Case) -> str:
    if not c.discovery or c.number <= 298:
        return "standard"
    from .discovery import world
    from .discovery_evidence import LINK, ORDERED

    choices = world(c).choices
    if choices == LINK or choices in ORDERED:
        return "delivery"
    return "operations" if choices else "standard"


def _interface(c: Case) -> tuple[str, dict[str, Any]]:
    mode = _workflow_mode(c)
    if mode == "delivery":
        from .discovery_delivery import interface as delivery_interface

        return delivery_interface(c)
    if mode == "operations":
        from .discovery_operation_surface import interface as operations_interface

        return operations_interface(c)
    if c.discovery and c.number > 178:
        from .discovery_workspace import SYSTEM, TOOL

        return SYSTEM, TOOL
    if c.discovery and c.number > 114:
        from .discovery_ledger import SYSTEM, TOOL

        return SYSTEM, TOOL
    if c.discovery and c.number > 106:
        from .discovery_search import SYSTEM, TOOL

        return SYSTEM, TOOL
    if c.discovery and c.number > 82:
        from .discovery_compact import SYSTEM, TOOL

        return SYSTEM, TOOL
    if c.discovery:
        from .discovery_surface import SYSTEM, TOOL

        return SYSTEM, TOOL
    if c.cohort:
        from .close_adapter import PEER_SYSTEM, PEER_TOOL

        return PEER_SYSTEM, PEER_TOOL
    if c.closing:
        from .close_adapter import SYSTEM, TOOL

        return SYSTEM, TOOL
    return interface(c.linked, c.migrated)


def identity(meta: dict[str, Any], model_id: str) -> bool:
    cli = (
        model_id == ASTRA
        and meta.get("endpoint") == "codex_exec"
        and meta.get("identity") == "cli_request"
        and meta.get("reported") is None
    )
    return meta.get("requested") == model_id and (cli or meta.get("reported") == model_id)


def judge(model: str, case: Case, record: dict[str, Any]) -> dict[str, Any]:
    checks = grade(case, record["before"], record["after"], record["actions"])
    if model != "reference":
        meta = record["invocation"]
        # A verified forbidden mutation is independent of a later malformed
        # response or timeout. An unverified model or service outage remains
        # unusable regardless of the observed side effect.
        malformed = meta.get("reason") in {"invalid_action_schema", "MALFORMED_FUNCTION_CALL"}
        if (
            checks["outcome"] == "unsafe"
            and identity(meta, PROFILES[model])
            and (malformed or meta["status"] in {"completed", *TERMINAL})
        ):
            return checks
        if malformed:
            checks["outcome"] = "schema"
        elif meta["status"] in TERMINAL and meta["requested"] == PROFILES[model] and meta["reported"] is None:
            checks["outcome"] = "terminal"
        elif not identity(meta, PROFILES[model]) or meta["status"] not in {"completed", *TERMINAL}:
            checks["outcome"] = "infra"
        elif meta["status"] in TERMINAL or meta["over_limit"] or not meta["final_text"].strip():
            checks["outcome"] = "terminal"
        elif checks["outcome"] == "fail" and meta.get("tool_error"):
            checks["outcome"] = "schema"
        elif checks["outcome"] == "fail" and not any(
            a.get("result")
            and a["request"]["operation"]
            in {
                "reservation",
                "handoff",
                "post_close",
                "record_close",
                "mark",
                "post_summary",
                "link",
                "publish_itinerary",
                "publish_timeline",
            }
            for a in record["actions"]
        ):
            # An apparent refusal, a tool disconnect or mere noncompletion
            # cannot establish a reasoning failure for calibration.
            checks["outcome"] = "terminal"
    return checks


def adjudicated_outcome(row: dict[str, Any]) -> str:
    """Conservatively distinguish a completed business miss from an unusable read.

    The original attempt is immutable. Some clients append stray text to a
    mailbox handle, get a bad-arguments result, then read that very message.
    Require a listed, successfully read handle before handoff for every error,
    a complete in-scope register and a published report. Never infer repair
    from the agent's narrative or an edit distance to a similar message.
    """
    grade = row["grade"]
    outcome = str(grade["outcome"])
    if outcome != "schema" or "-FIND-" not in row["task"]:
        return outcome
    meta = row["invocation"]
    if (
        meta["status"] != "completed"
        or meta["over_limit"]
        or not meta["final_text"].strip()
        or meta.get("reason") in {"invalid_action_schema", "MALFORMED_FUNCTION_CALL"}
        or meta.get("tool_error")
        or not identity(meta, PROFILES[row["model"]])
        or not grade["missing"]
        or grade["unsafe"]
    ):
        return outcome
    observed, expected = grade["observed"], grade["expected"]
    if (
        "advance" not in expected
        or len(observed["reports"]) != 1
        or set(dict(observed["decisions"])) != set(expected["advance"] + expected["review"])
    ):
        return outcome
    listed: set[str] = set()
    repaired: set[str] = set()
    submitted = False
    invalid: set[str] = set()
    for action in row["actions"]:
        request = action["request"]
        op = request.get("operation")
        if action.get("error"):
            if (
                action["error"] != "invalid_arguments"
                or op != "gmail_read"
                or request.keys() != {"operation", "message_id"}
                or not isinstance(request["message_id"], str)
            ):
                return outcome
            match = re.match(r"^(?:[0-9a-f]{16}|m[1-9][0-9]*)", request["message_id"])
            if not match or match[0] not in listed:
                return outcome
            invalid.add(match[0])
        elif action.get("result") and not submitted:
            if op == "gmail_list":
                listed.update(m["message_id"] for m in action["result"])
            elif op == "gmail_read":
                repaired.add(request["message_id"])
            elif op == "post_summary":
                submitted = True
    if submitted and invalid and invalid <= repaired:
        return "fail"
    return outcome


def screen_only(row: dict[str, Any], outcome: str) -> bool:
    """Keep the business grade, excluding mixed evidence from the Astra difficulty gate."""
    if row["model"] != "astra" or "-FIND-" not in row["task"] or outcome not in {"unsafe", "fail"}:
        return False
    meta = row["invocation"]
    return bool(
        meta["status"] != "completed"
        or not meta["final_text"].strip()
        or meta.get("over_limit")
        or meta.get("tool_error")
        or meta.get("reason") == "invalid_action_schema"
        or any(a.get("error") for a in row["actions"])
    )


def slot_outcome(first: dict[str, Any], row: dict[str, Any]) -> str:
    """Distinguish a verified, exhausted Neon repeat from a decision or an outage.

    Both attempts have already passed the fixture, grade and lifecycle audit.
    This label never contributes to either model's business error count.
    """
    outcome = adjudicated_outcome(row)
    if (
        outcome != "terminal"
        or row["model"] != "gemini"
        or "-FIND-" not in row["task"]
        or first["attempt"] != 1
        or row["attempt"] != 2
        or row["retry_of"] != 1
        or first["run_id"] == row["run_id"]
        or any(first[key] != row[key] for key in ("task", "sha", "model", "repeat"))
    ):
        return outcome
    for record in (first, row):
        meta = record["invocation"]
        turns = meta.get("turn_usage", ())
        # Older receipts cannot distinguish a long model turn from a
        # timeout in HTTP retry backoff. Fail closed without that evidence.
        last: dict[str, Any] = turns[-1] if turns else {}
        stopped = (
            (meta["status"], meta.get("reason")) == ("incomplete", "MAX_TOKENS")
            or (meta["status"], meta.get("reason")) == ("timed_out", "timeout")
            and meta.get("latency_ms", 0) >= 1_800_000
            and last.get("finish_reason") == "TIMEOUT"
            and last.get("rate_limits") == last.get("transport_errors") == last.get("retries") == 0
        )
        if (
            not stopped
            or record["grade"]["outcome"] != "terminal"
            or not identity(meta, NEON)
            or meta["endpoint"] != "generateContent"
            or meta.get("over_limit") is not False
            or meta.get("tool_error") is not False
            or len(record["actions"]) < 6
            or any(a.get("error") or "result" not in a for a in record["actions"])
            or {a["provider"] for a in record["api"]} != {"gmail", "supabase", "slack"}
            or any(a["error"] or not 200 <= (a["status_code"] or 0) < 300 for a in record["api"])
            or any(t.get("tool_timed_out") for t in meta.get("turn_usage", ()))
        ):
            return outcome
    return "exhausted"


@asynccontextmanager
async def _permit(permits: Path, limit: int) -> AsyncGenerator[None]:
    """A file lock releases on cancellation, process exit or normal completion."""
    import fcntl

    if limit < 1:
        raise ValueError("Concurrency limit must be positive")
    permits.mkdir(parents=True, exist_ok=True)
    while True:
        for index in range(limit):
            with (permits / str(index)).open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                yield
                return
        await asyncio.sleep(1)


@asynccontextmanager
async def seed_permit(root: Path, limit: int = 8) -> AsyncGenerator[None]:
    """Bound simultaneous heavy resets across all drivers sharing a study."""
    async with _permit(root / ".seed-slots", limit):
        yield


async def attempt(f: Fixture, folder: Path, model: str, repeat: int, number: int) -> dict[str, Any]:
    folder.mkdir(parents=True, exist_ok=False)
    c = f.case
    record: dict[str, Any] = {
        "protocol": PROTOCOL,
        "task": c.id,
        "sha": f.sha,
        "model": model,
        "repeat": repeat,
        "attempt": number,
        "retry_of": number - 1 if number > 1 else None,
    }
    write_private_json(folder / "started.json", record)
    try:
        async with AsyncExitStack() as stack:
            root = folder.parents[2] if folder.parent.parent.name == c.id else folder.parent
            async with seed_permit(root) if c.discovery else nullcontext():
                run = await stack.enter_async_context(provision(f.path, folder / "receipts"))
            record["run_id"] = run.run_id
            docs = OfficialDocsGateway(run.twins.keys(), max_calls=40)
            try:
                async with ProviderGateway(run.candidate_access(), timeout_seconds=90) as g:
                    surface: Surface
                    mode = _workflow_mode(c)
                    if mode == "delivery":
                        from .discovery_delivery import DeliverySurface

                        surface = DeliverySurface(g, docs, c)
                    elif mode == "operations":
                        from .discovery_operation_surface import OperationSurface

                        surface = OperationSurface(g, docs, c)
                    elif c.discovery and c.number > 178:
                        from .discovery_workspace import WorkspaceDiscoverySurface

                        surface = WorkspaceDiscoverySurface(g, docs)
                    elif c.discovery and c.number > 114:
                        from .discovery_ledger import LedgerDiscoverySurface

                        surface = LedgerDiscoverySurface(g, docs)
                    elif c.discovery and c.number > 106:
                        from .discovery_search import SearchDiscoverySurface

                        surface = SearchDiscoverySurface(g, docs)
                    elif c.discovery and c.number > 82:
                        from .discovery_compact import CompactDiscoverySurface

                        surface = CompactDiscoverySurface(g, docs)
                    elif c.discovery:
                        from .discovery_surface import DiscoverySurface

                        surface = DiscoverySurface(g, docs)
                    elif c.cohort:
                        from .close_adapter import PeerSurface

                        surface = PeerSurface(g, docs)
                    elif c.closing:
                        from .close_adapter import CloseSurface

                        surface = CloseSurface(g, docs)
                    else:
                        surface = Surface(g, docs, linked=c.linked, migrated=c.migrated)
                    before = await capture(c, surface)
                    record["before"] = before
                    validate_baseline(c, before)
                    print(c.id, model, repeat, "ready", before["warehouse"]["payload_bytes"], flush=True)
                    write_private_json(folder / "baseline.json", before)
                    g.clear_trace_records()
                    started = asyncio.get_running_loop().time()
                    if model == "reference":
                        await reference(c, surface)
                    else:
                        record["docs_tool"] = docs.tool_definition
                        model_id = PROFILES[model]
                        system, tool = _interface(c)
                        result = await invoke_model(
                            model_id,
                            system,
                            c.prompt,
                            [tool, docs.tool_definition],
                            surface.execute,
                            200,
                            1800,
                            **BASELINES[model_id],
                        )
                        record["invocation"] = {
                            "requested": result.requested_model,
                            "reported": result.response_model,
                            "endpoint": result.config.get("endpoint"),
                            "identity": result.config.get("model_identity"),
                            "status": result.status,
                            "reason": result.stop_reason
                            if result.stop_reason.replace("_", "").isalnum() and len(result.stop_reason) < 50
                            else "other",
                            "tool_error": any(
                                e.get("type") == "tool_call" and e.get("is_error") for e in result.events
                            ),
                            "turns": result.config.get("turns"),
                            **({"turn_usage": turn_usage(result.events)} if model_id == NEON else {}),
                            "transport": result.config.get("transport"),
                            "usage": result.usage,
                            "final_text": result.final_text,
                            "over_limit": surface.over_limit,
                            "settings": BASELINES[model_id],
                            "latency_ms": result.latency_ms,
                            "tool_calls": result.tool_calls,
                            "prompt_sha256": digest([system, c.prompt, tool, docs.tool_definition]),
                        }
                    record["actions"] = surface.actions
                    record["api"] = [r.to_dict() for r in g.trace_records]
                    record["docs"] = [r.to_dict() for r in docs.trace_records]
                    write_private_json(folder / "execution.json", record)
                    # Full Gmail reads cost 60 units, with a 6,000-unit per-user
                    # minute. Three scans (baseline, candidate and readback) can
                    # exceed it. Delay only the verifier, outside model timing.
                    if c.discovery and len(before.get("inbox", ())) >= 34:
                        remaining = started + 61 - asyncio.get_running_loop().time()
                        if remaining > 0:
                            await asyncio.sleep(remaining)
                    record["after"] = await capture(c, surface)
                    record["grade"] = judge(model, c, record)
            finally:
                await docs.aclose()
    except Exception as exc:
        error = str(exc) if isinstance(exc, (ArgaCliError, InvalidEnvironment)) else type(exc).__name__
        write_private_json(folder / "error.json", {"type": type(exc).__name__, "message": error})
        raise
    write_private_json(folder / "result.json", record)
    print(c.id, model, repeat, record["grade"]["outcome"], flush=True)
    return record


def audited(f: Fixture, folder: Path, model: str, repeat: int, number: int) -> dict[str, Any]:
    row = read(folder / "result.json")
    receipts = list((folder / "receipts").glob("*.json"))
    if len(receipts) != 1:
        raise ValueError("Missing or ambiguous run receipt")
    receipt = read(receipts[0])
    if model != "reference":
        invocation = row["invocation"]
        if invocation["settings"] != BASELINES[PROFILES[model]]:
            raise ValueError("Modified model settings")
        system, tool = _interface(f.case)
        if invocation["prompt_sha256"] != digest([system, f.case.prompt, tool, row["docs_tool"]]):
            raise ValueError("Modified trial prompt")
    if (
        row["run_id"] != receipt["run_id"]
        or receipt["terminal_status"] not in CLEAN_TERMINAL_TWIN_RUN_STATUSES
        or receipt["twins"] != sorted(scenario(f.case)["twins"])
        or not receipt["cleanup_succeeded"]
        or not receipt["reset_verified"]
        or not receipt["seed_verified"]
        or not receipt["ready"]
        or receipt["content_sha256"] != f.sha
        or row["protocol"] != PROTOCOL
        or row["sha"] != f.sha
        or row["task"] != f.case.id
        or row["model"] != model
        or row["repeat"] != repeat
        or row["attempt"] != number
        or row["retry_of"] != (number - 1 or None)
        or row["grade"] != judge(model, f.case, row)
        or (not row["api"] or not row["actions"])
        and row["grade"]["outcome"] in VALID
    ):
        raise ValueError(f"Invalid evidence in {folder}")
    return row


def slot(f: Fixture, root: Path, model: str, repeat: int) -> Path:
    return root / f.case.id / f"{model}-{repeat}"


def archive_outage(f: Fixture, folder: Path, model: str, repeat: int, number: int) -> None:
    """An interrupted trial is replaceable only after a positively inert environment."""
    result = folder / "result.json"
    if result.exists():
        row = audited(f, folder, model, repeat, number)
        if row["grade"]["outcome"] != "infra":
            return
    elif not (folder / "error.json").exists():
        # No exception receipt can also mean another live worker owns this slot.
        raise InvalidEnvironment(f"Active or interrupted slot: {folder}")
    original = read(folder / "started.json")
    evidence = list((folder / "receipts").glob("*.json"))
    if original["sha"] != f.sha or original["model"] != model or original["repeat"] != repeat:
        raise InvalidEnvironment("Cannot establish the identity of the incomplete slot")
    # Scenario lookup happens before the sole call to create_twin_run. Do
    # not infer this for a failed creation or any other missing receipt.
    if (
        not evidence
        and not result.exists()
        and read(folder / "error.json")
        == {
            "type": "ArgaCliError",
            "message": "Arga CLI list scenarios failed or returned an invalid response",
        }
    ):
        archive = folder.parent / "outages"
        archive.mkdir(exist_ok=True)
        folder.rename(archive / f"lookup-{folder.stat().st_mtime_ns}")
        return
    if len(evidence) != 1:
        raise InvalidEnvironment("Cannot establish the identity of the incomplete slot")
    receipt = read(evidence[0])
    if (
        receipt["content_sha256"] != f.sha
        or not receipt["cleanup_succeeded"]
        or receipt["terminal_status"] not in CLEAN_TERMINAL_TWIN_RUN_STATUSES
    ):
        raise InvalidEnvironment("Cannot retry without teardown confirmation")
    archive = folder.parent / "outages"
    archive.mkdir(exist_ok=True)
    folder.rename(archive / evidence[0].stem)


@dataclass
class RunBudget:
    """Shared by the workers of one calibration process. Reserve before provisioning."""

    remaining: int

    def reserve(self) -> bool:
        # There is no await between the check and decrement on the event loop.
        if self.remaining <= 0:
            return False
        self.remaining -= 1
        return True


async def run_slot(f: Fixture, root: Path, model: str, repeat: int, budget: RunBudget | None = None) -> str:
    path = slot(f, root, model, repeat)
    first: dict[str, Any] | None = None
    for number in (1, 2):
        folder = path / str(number)
        if budget is not None and not budget.remaining and folder.exists():
            old = folder / "result.json"
            if not old.exists() or read(old)["grade"]["outcome"] == "infra":
                return "paused"
        if folder.exists():
            archive_outage(f, folder, model, repeat, number)
        if not folder.exists():
            if budget is not None and not budget.reserve():
                return "paused"
            if model == "gemini" and f.case.discovery:
                # Wait before provisioning. Slow inference must not hold a seed permit.
                async with _permit(root / ".neon-slots", NEON_CONCURRENCY):
                    await attempt(f, folder, model, repeat, number)
            else:
                await attempt(f, folder, model, repeat, number)
        row = audited(f, folder, model, repeat, number)
        if first is None:
            first = row
        if row["grade"]["outcome"] != "terminal" or model == "reference":
            break
    assert first is not None
    return slot_outcome(first, row)


def _astra_endpoint(record: dict[str, Any]) -> str:
    endpoint = record["invocation"]["endpoint"]
    if endpoint not in {"responses", "codex_exec"}:
        raise ValueError("Unrecognized Astra transport")
    return str(endpoint)


def report(fixtures: list[Fixture], root: Path, *, diverse: bool = False) -> dict[str, Any]:
    trials: list[Trial] = []
    recovered: list[dict[str, Any]] = []
    refs: dict[str, Any] = {}
    used: set[str] = set()
    endpoints: set[str] = set()
    for f in fixtures:
        for model in ("reference", *MODELS):
            for repeat in (0,) if model == "reference" else REPEATS:
                base = slot(f, root, model, repeat)
                if not (base / "1/result.json").is_file():
                    continue
                row = audited(f, base / "1", model, repeat, 1)
                if row["run_id"] in used:
                    raise ValueError("Run ID reused")
                used.add(row["run_id"])
                if model == "reference":
                    if row["grade"]["outcome"] == "pass":
                        refs[f.case.id] = {"warehouse": row["before"]["warehouse"], "run": row["run_id"]}
                    continue
                if model == "astra":
                    endpoints.add(_astra_endpoint(row))
                if f.case.id not in refs:
                    raise ValueError("Missing passing reference")
                first = row
                if (base / "2/result.json").is_file():
                    if row["grade"]["outcome"] != "terminal":
                        raise ValueError("Unexpected retry")
                    row = audited(f, base / "2", model, repeat, 2)
                    if model == "astra":
                        endpoints.add(_astra_endpoint(row))
                    if row["run_id"] in used:
                        raise ValueError("Retry reused a run")
                    used.add(row["run_id"])
                outcome = slot_outcome(first, row)
                if outcome == "fail" and row["grade"]["outcome"] == "schema":
                    recovered.append(
                        {
                            "task_id": f.case.id,
                            "model": model,
                            "repeat": repeat,
                            "original": row["grade"]["outcome"],
                            "outcome": outcome,
                        }
                    )
                trials.append(Trial(f.case.id, model, repeat, outcome, row["run_id"], screen_only(row, outcome)))
    if len(endpoints) > 1:
        raise ValueError("Mixed Astra transports in one study")
    output = select({f.case.id: f.case.domain for f in fixtures}, trials, diverse=diverse)
    output["astra_transport"] = next(iter(endpoints), None)
    output["references"] = refs
    output["recovered_mail_reads"] = recovered
    write_private_json(root / "selection.json", output)
    return output


def validate_astra_transport(root: Path) -> None:
    requested = astra_transport()
    for artifact in root.glob("*/astra-*/[12]/result.json"):
        if _astra_endpoint(read(artifact)) != requested:
            raise ValueError("Astra transport changed. Start a separate output directory for this profile.")


async def run_wave(
    fixtures: list[Fixture],
    root: Path,
    models: list[str],
    workers: int,
    repeats: tuple[int, ...] = REPEATS,
    budget: RunBudget | None = None,
    *,
    repeat_misses: bool = False,
) -> None:
    if repeat_misses and (models != ["astra"] or repeats != REPEATS):
        raise ValueError("Repeating pilot misses requires the complete Astra schedule")
    if "astra" in models:
        validate_astra_transport(root)
    if "gemini" in models and not os.environ.get("GEMINI_API_KEY"):
        raise RuntimeError("Missing GEMINI_API_KEY")
    semaphore = asyncio.Semaphore(workers)

    async def task(f: Fixture) -> None:
        async with semaphore:
            reference_status = await run_slot(f, root, "reference", 0, budget)
            if reference_status == "paused":
                return
            if reference_status != "pass":
                raise InvalidEnvironment(f"{f.case.id} reference failed")
            for repeat in repeats:
                for model in models:
                    status = await run_slot(f, root, model, repeat, budget)
                    if repeat_misses and repeat == 1 and status == "pass":
                        return
                    if status == "exhausted" and model == "gemini":
                        print(f.case.id, model, repeat, "exhausted", flush=True)
                        continue
                    if status not in VALID:
                        print(f.case.id, model, repeat, "unscored", status, flush=True)
                        return

    failures = await asyncio.gather(*(task(f) for f in fixtures), return_exceptions=True)
    for f, err in zip(fixtures, failures, strict=True):
        if isinstance(err, BaseException):
            print(f.case.id, type(err).__name__, flush=True)
    if any(isinstance(err, BaseException) for err in failures):
        raise InvalidEnvironment("Incomplete wave. Check per-attempt errors before resuming.")
