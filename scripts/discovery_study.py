#!/usr/bin/env python3
"""Freeze, exercise, and calibrate cross-twin discovery tasks."""

from __future__ import annotations

import argparse
import asyncio
import fcntl
from pathlib import Path

from build_argabench_v2 import fixture_json, freeze_manifest, require_match
from run_argabench_v2 import pending, publish_summary

from arga_twins_benchmark.v2.cases import ROOT, scenario
from arga_twins_benchmark.v2.discovery import make_discovery
from arga_twins_benchmark.v2.selection import DOMAINS, MODELS, REPEATS
from arga_twins_benchmark.v2.study import Fixture, read, report, run_wave

SOURCE = ROOT / "discovery"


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


async def screen(group: list[Fixture], scope: list[Fixture], root: Path, models: list[str], workers: int) -> int:
    """Prefer cases that use the journal. Keep each independent repeat in its own fresh Twin Run."""
    ordered = sorted(scope, key=lambda f: sum(f.case.number <= n for n in (10, 18, 26, 34, 42, 50, 58, 66)))
    previous: list[str] = []
    while True:
        summary = report(group, root)
        if summary["complete"]:
            return 0
        work = pending(ordered, root, models, summary)[:workers]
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
        results = await asyncio.gather(
            *(run_wave(work, root, models, workers, (repeat,)) for repeat in REPEATS),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, BaseException):
                raise result


async def run(args: argparse.Namespace) -> int:
    group = fixtures(SOURCE, args.per_domain if args.action == "build" else None)
    print(len(group), "frozen discovery tasks", flush=True)
    if args.action in ("build", "validate"):
        return 0
    root: Path = args.output
    root.mkdir(exist_ok=True, parents=True)
    if args.action == "report":
        return 0 if publish_summary(group, root)["complete"] else 2
    models: list[str] = list(MODELS) if args.model == "both" else [str(args.model)]
    scope = [f for f in group if args.start <= f.case.number <= args.end]
    if not scope:
        raise ValueError("No matching candidates")
    if args.action == "reference":
        await run_wave(scope, root, [], args.workers, ())
    elif args.action == "pilot":
        await run_wave(scope, root, models, args.workers, (1,))
    else:
        return await screen(group, scope, root, models, args.workers)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "validate", "reference", "pilot", "screen", "report"))
    parser.add_argument(
        "--workers",
        type=int,
        default=5,
        help="Concurrent scenarios. Screen runs the three independent repeats in parallel per scenario.",
    )
    parser.add_argument("--model", choices=("astra", "gemini", "both"), default="both")
    parser.add_argument("--per-domain", type=int, default=74)
    parser.add_argument("--start", type=int, default=1)
    parser.add_argument("--end", type=int)
    parser.add_argument("--output", type=Path, default=Path("runs/discovery"))
    args = parser.parse_args()
    if args.end is None:
        args.end = args.start if args.action == "pilot" else 999
    if args.workers < 1:
        parser.error("workers must be positive")
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
