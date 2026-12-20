#!/usr/bin/env python3
"""Resume v2 references, screening, or a strictly audited offline report."""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

from build_argabench_v2 import process
from preflight_argabench_v2 import preflight

from arga_twins_benchmark.agents.v2 import astra_transport
from arga_twins_benchmark.lifecycle import write_private_json
from arga_twins_benchmark.v2.cases import ROOT
from arga_twins_benchmark.v2.diagnostics import describe
from arga_twins_benchmark.v2.selection import DOMAINS, MODELS, REPEATS
from arga_twins_benchmark.v2.study import PROFILES, Fixture, pool, read, report, run_wave, slot

FAMILIES = ("cohort", "close", "migration", "permissions", "continuity", "independent")


def pilot(group: list[Fixture], family: str, count: int) -> list[Fixture]:
    """Return the first count cases in each domain, independent of prior grades."""
    if family == "mixed":
        # Reproduce the development waves, including both settled and weekly close.
        return [
            *pilot(group, "independent", 2),
            *pilot(group, "continuity", 2),
            *pilot(group, "permissions", 1),
            *pilot(group, "migration", 1),
            *pilot(group, "close", 1),
            *pilot(group, "close", 9)[-len(DOMAINS) :],
        ]
    groups = [[f for f in group if f.case.domain == d and f.case.family == family][:count] for d in DOMAINS]
    if any(len(items) < count for items in groups):
        raise ValueError(f"Need {count} {family} cases per domain. Expand the frozen pool first.")
    return [f for row in zip(*groups, strict=True) for f in row]


def pending(group: list[Fixture], root: Path, models: list[str], summary: dict[str, Any]) -> list[Fixture]:
    """Prioritize linked work over simpler development screens, with stable order within a family."""
    missing: dict[str, int] = summary["needed"].copy()
    if summary["blocked_by_cap"]:
        missing = {d: 1 for d in DOMAINS}
    chosen: list[Fixture] = []
    for f in sorted(group, key=lambda x: -1 if x.case.discovery else FAMILIES.index(x.case.family)):
        if not missing[f.case.domain]:
            continue
        if f.case.id in summary["rejected"] or f.case.id in summary["eligible"]:
            continue
        slots = summary["unscored"][f.case.id]
        if any(v not in {"missing_trial", "terminal", "infra"} for v in slots.values()):
            continue
        if any(
            (slot(f, root, k, r) / "2/result.json").exists() and reason == "terminal"
            for k in MODELS
            for r in REPEATS
            if (reason := slots.get(f"{k}/{r}"))
        ):
            continue
        if not any(f"{k}/{r}" in slots for k in models for r in REPEATS):
            # Await the missing profile instead of spending on more candidates.
            missing[f.case.domain] -= 1
            continue
        missing[f.case.domain] -= 1
        chosen.append(f)
    return chosen


def _withdraw(root: Path) -> None:
    # Retain the last export for diagnosis without making a failed audit look current.
    if (root / "suite.json").is_file():
        (root / "suite.json").rename(root / f"superseded-{time.time_ns()}.json")


def _pool_for_audit(root: Path) -> list[Fixture]:
    try:
        return pool()
    except Exception:
        _withdraw(root)
        raise


def publish_summary(group: list[Fixture], root: Path) -> dict[str, Any]:
    try:
        return _publish(group, root)
    except Exception:
        _withdraw(root)
        raise


def _publish(group: list[Fixture], root: Path) -> dict[str, Any]:
    summary = report(group, root)
    (root / "CALIBRATION.md").write_text(describe(group, root, summary), encoding="utf-8")
    print(
        json.dumps(
            {
                "references": len(summary["references"]),
                "selected": len(summary["selected"]),
                "saturated": len(summary["rejected"]),
                "eligible": len(summary["eligible"]),
                "trials": dict(Counter(t["model"] + "/" + t["outcome"] for t in summary["trials"])),
                "needed": summary["needed"],
                "blocked_by_cap": summary["blocked_by_cap"],
            }
        ),
        flush=True,
    )
    if not summary["complete"]:
        _withdraw(root)
    else:
        lookup = {f.case.id: f for f in group}
        write_private_json(
            root / "suite.json",
            {
                "protocol": "argabench-v2-calibrated/1",
                "criteria": summary["criteria"],
                "statistics": summary["statistics"],
                "tasks": [
                    {
                        "id": i,
                        "domain": lookup[i].case.domain,
                        "sha256": lookup[i].sha,
                        "scenario": str(lookup[i].path.relative_to(ROOT)),
                    }
                    for i in summary["selected"]
                ],
            },
        )
    return summary


async def run(args: argparse.Namespace) -> int:
    root: Path = args.output
    group = _pool_for_audit(root)
    summary = publish_summary(group, root)
    if args.action == "report" or summary["complete"]:
        return 0 if summary["complete"] else 2
    if args.action == "reference":
        try:
            await run_wave(group[: args.limit], root, [], args.workers)
        finally:
            publish_summary(group, root)
        return 0
    models: list[str] = [*MODELS] if args.model == "both" else [args.model]
    if "astra" in models and summary["astra_transport"] not in (None, astra_transport()):
        raise ValueError("Astra transport changed. Use a separate output directory for this profile.")
    checks = [await preflight(PROFILES[key]) for key in models]
    write_private_json(root / f"preflight-{args.model}.json", {"results": checks})
    if not all(row["passed"] for row in checks):
        print(json.dumps(checks))
        return 2
    if args.action == "pilot":
        selected = pilot(group, args.family, args.per_domain)
        try:
            await run_wave(selected, root, models, args.workers, (1,))
        finally:
            summary = publish_summary(group, root)
        for f in selected:
            issues = summary["unscored"].get(f.case.id, {})
            if any(f"{model}/1" in issues for model in models):
                return 2
        return 0
    while not summary["complete"]:
        work = pending(group, root, models, summary)
        if not work:
            if args.model != "both":
                return 2
            size = read(ROOT / "close" / "pool.json")["per_domain"]
            if size >= args.max_per_domain:
                print("Candidate limit reached. No qualifying suite.")
                return 2
            process(ROOT / "close", build=True, per_domain=size + 1, closing=True)
            group = _pool_for_audit(root)
            summary = publish_summary(group, root)
            continue
        batch = work[: args.workers]
        try:
            await run_wave(batch, root, models, args.workers)
        finally:
            summary = publish_summary(group, root)
        if any(t["outcome"] == "infra" for t in summary["trials"] if t["task_id"] in {f.case.id for f in batch}):
            print("Unscored service error. Review the evidence before continuing.")
            return 2
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["reference", "pilot", "screen", "report"])
    parser.add_argument("--output", type=Path, default=Path("runs/v2/calibration"))
    parser.add_argument("--model", choices=[*MODELS, "both"], default="both")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--limit", type=int, default=40, help="Maximum reference candidates in manifest order")
    parser.add_argument(
        "--max-per-domain", type=int, default=499, help="Maximum operational close cases per domain for expansion"
    )
    parser.add_argument("--family", choices=[*FAMILIES, "mixed"], default="close", help="Pilot family")
    parser.add_argument(
        "--per-domain",
        type=int,
        default=1,
        help="Pilot cases per domain, first repeat only. Mixed uses exactly eight per domain.",
    )
    args = parser.parse_args()
    if min(args.limit, args.workers, args.max_per_domain, args.per_domain) < 1:
        parser.error("Limits and concurrency must be positive")
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
