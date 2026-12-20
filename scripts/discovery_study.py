#!/usr/bin/env python3
"""Freeze, exercise, and calibrate cross-twin discovery tasks."""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import json
from collections import Counter
from pathlib import Path
from typing import Any

from build_argabench_v2 import fixture_json, freeze_manifest, require_match
from run_argabench_v2 import pending, publish_summary

from arga_twins_benchmark.lifecycle import write_private_json
from arga_twins_benchmark.v2.cases import ROOT, digest, scenario
from arga_twins_benchmark.v2.discovery import make_discovery
from arga_twins_benchmark.v2.discovery_snapshot import snapshot
from arga_twins_benchmark.v2.selection import DOMAINS, MODELS, REPEATS, Trial, panel_statistics, possible_panel
from arga_twins_benchmark.v2.study import NEON_CONCURRENCY, Fixture, RunBudget, read, report, run_wave, slot

SOURCE = ROOT / "discovery"
FAMILY_ENDS = (10, *range(18, 267, 8))


def fixtures(source: Path, build: int | None = None) -> list[Fixture]:
    manifest = source / "pool.json"
    n = build if build is not None else int(read(manifest)["per_domain"])
    if not 1 <= n <= 999:
        raise ValueError("Invalid pool size")
    if build is not None:
        if manifest.is_file():
            if n < read(manifest)["per_domain"]:
                raise ValueError("Discovery pools may only grow")
            fixtures(source)
        (source / "scenarios").mkdir(parents=True, exist_ok=True)
    cases = [make_discovery(d, i) for i in range(1, n + 1) for d in DOMAINS]
    tasks = [
        "# ArgaBench v2 discovery candidates",
        "",
        "These are frozen candidates. Only the audited selection qualifies for the benchmark.",
        "",
    ]
    for c in cases:
        path = source / "scenarios" / (c.id + ".json")
        text = fixture_json(scenario(c))
        if build is not None and not path.exists():
            path.write_text(text, encoding="utf-8")
        require_match(path, text)
        tasks.extend([f"## {c.id} · {c.title}", "", c.prompt, ""])
    for p, body in [(manifest, freeze_manifest(cases)), (source / "TASKS.md", "\n".join(tasks))]:
        if build is not None:
            p.write_text(body, encoding="utf-8")
        require_match(p, body)
    return [
        Fixture(c, source / "scenarios" / (c.id + ".json"), entry["sha256"])
        for c, entry in zip(cases, read(manifest)["candidates"], strict=True)
    ]


def next_wave(
    scope: list[Fixture], summary: dict[str, Any], models: list[str], workers: int, root: Path | None = None
) -> tuple[list[Fixture], str, int]:
    """Discover hard cases with Astra first, and limit Neon to feasible panels."""
    lookup = {f.case.id: f for f in scope}
    # An outage leaves a pending slot. A terminal first attempt also needs
    # its one retry if interrupted before the second result was recorded.
    # run_slot independently audits cleanup and archives any outage on resume.
    trials: list[Trial] = []
    for entry in summary["trials"]:
        if entry["task_id"] not in lookup or entry["outcome"] == "infra":
            continue
        t = Trial(**entry)
        if root is not None and t.outcome == "terminal":
            retry = slot(lookup[t.task_id], root, t.model, t.repeat) / "2/result.json"
            if not retry.exists():
                continue
        trials.append(t)
    observed = {(t.task_id, t.model, t.repeat): t.outcome for t in trials}
    attempted = Counter(t.task_id for t in trials)
    # Prefer reusing existing observations. No outcome-based ordering is
    # needed. The cap and joint saturation are handled by the selector.
    ranked = sorted(
        scope,
        key=lambda f: (
            -attempted[f.case.id],
            sum(f.case.number <= n for n in FAMILY_ENDS),
        ),
    )
    viable = possible_panel({f.case.id: f.case.domain for f in ranked}, trials)
    if not viable:
        return [], "", 0
    ids = set(viable)
    for model in MODELS:
        for repeat in REPEATS:
            remaining = [f for f in ranked if f.case.id in ids and (f.case.id, model, repeat) not in observed]
            if remaining:
                if model not in models:
                    return [], model, repeat
                limit = 1 if model == "gemini" else workers
                return remaining[:limit], model, repeat
    return [], "", 0


def check_availability(work: list[Fixture], root: Path, model: str, repeats: tuple[int, ...]) -> None:
    for f in work:
        for repeat in repeats:
            path = slot(f, root, model, repeat)
            result = path / "2/result.json"
            if not result.exists():
                result = path / "1/result.json"
            if result.exists() and read(result)["grade"]["outcome"] == "infra":
                raise RuntimeError("Infrastructure error. Check availability before resuming.")


async def calibrate(
    group: list[Fixture],
    scope: list[Fixture],
    root: Path,
    models: list[str],
    workers: int,
    max_new_runs: int | None = None,
) -> int:
    """Bound spending by screening in rounds and stopping when the pool cannot qualify."""
    budget = None if max_new_runs is None else RunBudget(max_new_runs)
    while True:
        summary = report(group, root)
        if summary["complete"]:
            publish_summary(group, root)
            return 0
        work, model, repeat = next_wave(scope, summary, models, workers, root)
        if not work:
            if model:
                print("Waiting for", model, repeat)
            else:
                print("No feasible panel remains. More candidates are needed.")
            publish_summary(group, root)
            return 2
        if budget is not None and not budget.remaining:
            print("Reached the new-run limit. The study can be resumed.")
            publish_summary(group, root)
            return 2
        print(model, repeat, *[f.case.id for f in work], flush=True)
        await run_wave(work, root, [model], min(workers, len(work)), (repeat,), budget=budget)
        check_availability(work, root, model, (repeat,))


def astra_panel(candidates: list[Fixture], summary: dict[str, Any], root: Path) -> list[Fixture]:
    """Target a feasible comparison cohort before spending on the second model."""
    lookup = {f.case.id: f for f in candidates}
    trials: list[Trial] = []
    gemini: Counter[str] = Counter()
    astra: Counter[str] = Counter()
    misses: set[str] = set()
    for row in summary["trials"]:
        t = Trial(**row)
        if t.task_id not in lookup:
            continue
        if t.model == "astra":
            if not t.screen_only and t.outcome in {"pass", "fail", "unsafe"}:
                astra[t.task_id] += 1
                if t.outcome != "pass":
                    misses.add(t.task_id)
        else:
            if t.outcome == "infra":
                continue
            if (
                t.outcome == "terminal"
                and not (slot(lookup[t.task_id], root, "gemini", t.repeat) / "2/result.json").exists()
            ):
                continue
            gemini[t.task_id] += 1
        trials.append(t)

    # Reuse observations before adding new work. Prefer different business
    # briefs when multiple seeds have the same wording.
    ordered = sorted(
        (key for key in misses if astra[key] == len(REPEATS)),
        key=lambda key: (-gemini[key], key),
    )
    unique: dict[str, str] = {}
    for key in ordered:
        unique.setdefault(lookup[key].case.prompt, key)
    for pool in (list(unique.values()), ordered):
        domains = {key: lookup[key].case.domain for key in pool}
        ids = possible_panel(domains, [t for t in trials if t.task_id in domains])
        if ids:
            return [lookup[key] for key in ids]
    return []


async def screen(group: list[Fixture], scope: list[Fixture], root: Path, models: list[str], workers: int) -> int:
    """Prefer cases that use the journal. Keep each independent repeat in its own fresh Twin Run."""
    ordered = sorted(
        scope,
        key=lambda f: sum(f.case.number <= n for n in FAMILY_ENDS),
    )
    previous: list[str] = []
    while True:
        summary = report(group, root)
        if summary["complete"]:
            return 0
        candidates = ordered
        if models == ["gemini"]:
            # The second profile can finish a screened task even when
            # there are fewer than forty candidates in the selected scope.
            measured = Counter(
                t["task_id"]
                for t in summary["trials"]
                if t["model"] == "astra" and t["outcome"] in {"pass", "fail", "unsafe"}
            )
            candidates = [f for f in ordered if measured[f.case.id] == len(REPEATS)]
        width = min(workers, NEON_CONCURRENCY) if "gemini" in models else workers
        panel = astra_panel(candidates, summary, root) if models == ["gemini"] else []
        if panel:
            work = [f for f in panel if f.case.id not in summary["eligible"]][:width]
        else:
            work = pending(candidates, root, models, summary)[:width]
        if not work:
            print("Awaiting the other profile or additional candidates.", flush=True)
            return 2
        ids = [f.case.id for f in work]
        if ids == previous:
            raise RuntimeError("No conclusive progress. Check infrastructure before resuming.")
        previous = ids
        print("Screening", *ids, flush=True)
        # Serialize reference creation across separate Astra and Gemini drivers.
        # A pre-verified task costs no new run. Never launch competitors inside
        # an active environment or suppress exceptions while other runs are live.
        missing = [f for f in work if f.case.id not in summary["references"]]
        if missing:
            with (root / ".references.lock").open("a") as lock:
                await asyncio.to_thread(fcntl.flock, lock, fcntl.LOCK_EX)
                await run_wave(missing, root, [], workers, ())
        if "gemini" in models:
            await run_wave(work, root, models, min(width, len(work)), REPEATS)
            for model in models:
                check_availability(work, root, model, REPEATS)
            continue
        results = await asyncio.gather(
            *(run_wave(work, root, models, workers, (repeat,)) for repeat in REPEATS),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, BaseException):
                raise result
        for model in models:
            check_availability(work, root, model, REPEATS)


def replay_statistics(
    summary: dict[str, Any], models: tuple[str, ...], root: Path, *, report_gaps: bool
) -> dict[str, Any]:
    """Include only audited, finished slots. A double terminal never earns a business grade."""
    trials = [Trial(**item) for item in summary["trials"]]
    if report_gaps:
        # report() has already checked run identity, provenance, reset, state and cleanup.
        for t in trials:
            if t.model not in models or t.outcome != "terminal":
                continue
            retry = root / t.task_id / f"{t.model}-{t.repeat}" / "2/result.json"
            if not retry.is_file() or read(retry)["run_id"] != t.evidence:
                raise ValueError("An unfinished retry cannot be reported as a gap")
    return panel_statistics(summary["candidates"], trials, models, report_gaps=report_gaps)


async def replay(
    group: list[Fixture],
    root: Path,
    models: list[str],
    workers: int,
    *,
    filename: str = "suite.json",
    report_gaps: bool = False,
) -> int:
    """Run the fixed release without screening or replacing solved tasks."""
    from arga_twins_benchmark.v2.discovery_release import load_panel

    manifest = read(ROOT / filename)
    work = load_panel(manifest, group)
    marker = root / "panel.json"
    signature = {"protocol": "argabench-v2-replay/1", "panel_sha256": digest(manifest)}
    if marker.is_file():
        if read(marker) != signature:
            raise ValueError("The replay panel changed")
    elif any(root.iterdir()):
        raise ValueError("Use an empty replay directory separate from calibration")
    else:
        write_private_json(marker, signature)
    for model in models:
        width = min(workers, NEON_CONCURRENCY) if model == "gemini" else workers
        for repeat in REPEATS:
            for start in range(0, len(work), width):
                wave = work[start : start + width]
                await run_wave(wave, root, [model], width, (repeat,))
                check_availability(wave, root, model, (repeat,))
    summary = report(work, root)
    if set(summary["references"]) != set(summary["candidates"]):
        raise ValueError("Missing replay references")
    statistics = replay_statistics(summary, tuple(models), root, report_gaps=report_gaps)
    write_private_json(root / "replay.json", {**signature, "statistics": statistics})
    print(json.dumps(statistics, indent=2), flush=True)
    return 0


async def run(args: argparse.Namespace) -> int:
    group = fixtures(SOURCE, args.per_domain if args.action == "build" else None)
    print(len(group), "frozen discovery tasks", flush=True)
    if args.action in ("build", "validate"):
        return 0
    root: Path = args.output
    root.mkdir(exist_ok=True, parents=True)
    if args.action != "replay" and (root / "panel.json").exists():
        raise ValueError("Use a separate study directory for calibration")
    if args.action in ("report", "export", "shortlist"):
        summary = publish_summary(group, root)
        body = json.dumps(snapshot(summary), sort_keys=True, indent=2) + "\n"
        (root / "screening.json").write_text(body, encoding="utf-8")
        if args.action == "shortlist":
            from arga_twins_benchmark.v2.discovery_release import shortlist

            panel = astra_panel(group, summary, root)
            if not panel:
                print("No feasible Astra panel")
                return 2
            manifest, tasks = shortlist(summary, panel)
            (ROOT / "shortlist.json").write_text(fixture_json(manifest), encoding="utf-8")
            (ROOT / "SHORTLIST.md").write_text(tasks, encoding="utf-8")
            print("Astra shortlist only", manifest["astra"])
            return 0
        if args.action == "export" and summary["complete"]:
            from arga_twins_benchmark.v2.discovery_release import release

            manifest, tasks = release(summary, group)
            (ROOT / "suite.json").write_text(fixture_json(manifest), encoding="utf-8")
            (ROOT / "SELECTED.md").write_text(tasks, encoding="utf-8")
        return 0 if summary["complete"] else 2
    models: list[str] = list(MODELS) if args.model == "both" else [str(args.model)]
    if args.action == "replay":
        return await replay(group, root, models, args.workers)
    scope = [f for f in group if args.start <= f.case.number <= args.end]
    if not scope:
        raise ValueError("No matching candidates")
    if args.action == "calibrate":
        return await calibrate(group, scope, root, models, args.workers, args.max_new_runs)
    if args.action == "reference":
        await run_wave(scope, root, [], args.workers, ())
    elif args.action == "pilot" and args.repeat_misses:
        # Sample every family before moving on to the next variant.
        ordered = sorted(
            scope,
            key=lambda f: (
                f.case.number - max((n for n in FAMILY_ENDS if n < f.case.number), default=0),
                DOMAINS.index(f.case.domain),
                f.case.number,
            ),
        )
        await run_wave(ordered, root, models, args.workers, repeat_misses=True)
    elif args.action == "pilot":
        await run_wave(scope, root, models, args.workers, (1,))
    else:
        return await screen(group, scope, root, models, args.workers)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=(
            "build",
            "validate",
            "reference",
            "pilot",
            "screen",
            "calibrate",
            "report",
            "export",
            "replay",
            "shortlist",
        ),
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=5,
        help="Concurrent scenarios. Gemini calibration runs serially.",
    )
    parser.add_argument("--model", choices=("astra", "gemini", "both"), default="both")
    parser.add_argument("--per-domain", type=int, default=274)
    parser.add_argument("--start", type=int, default=1)
    parser.add_argument("--end", type=int)
    parser.add_argument("--output", type=Path, default=Path("runs/discovery"))
    parser.add_argument(
        "--max-new-runs", type=int, help="Limit new calibration runs, including references and retries."
    )
    parser.add_argument(
        "--repeat-misses",
        action="store_true",
        help="On an Astra pilot, run repeats two and three after a first-repeat business miss.",
    )
    args = parser.parse_args()
    if args.repeat_misses and (args.action != "pilot" or args.model != "astra"):
        parser.error("--repeat-misses requires pilot --model astra")
    if args.max_new_runs is not None and (args.action != "calibrate" or args.max_new_runs < 0):
        parser.error("--max-new-runs requires calibrate and a nonnegative limit")
    if args.action == "replay" and (args.start != 1 or args.end is not None):
        parser.error("A replay always uses the entire saved panel")
    if args.end is None:
        args.end = args.start if args.action == "pilot" else 999
    if args.workers < 1:
        parser.error("workers must be positive")
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
