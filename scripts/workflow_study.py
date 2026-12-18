#!/usr/bin/env python3
"""Build and exercise the additional v2 workflows alongside the frozen discovery pool."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from build_argabench_v2 import fixture_json, freeze_manifest, require_match

from arga_twins_benchmark.v2.cases import ROOT, scenario
from arga_twins_benchmark.v2.discovery import make_discovery
from arga_twins_benchmark.v2.selection import DOMAINS
from arga_twins_benchmark.v2.study import Fixture, read, run_wave

SOURCE = ROOT / "discovery"
FIRST = 275


def build(end: int | None = None) -> None:
    index = SOURCE / "workflows.json"
    if end is None:
        end = int(read(index)["per_domain"]) + FIRST - 1
        writing = False
    else:
        writing = True
        if index.exists():
            if end < read(index)["per_domain"] + FIRST - 1:
                raise ValueError("Cannot remove frozen workflows")
            build()
    if end < FIRST or (end - FIRST + 1) % 8:
        raise ValueError("Build complete groups of eight")
    cases = [make_discovery(d, n) for n in range(FIRST, end + 1) for d in DOMAINS]
    for c in cases:
        path = SOURCE / "scenarios" / f"{c.id}.json"
        body = fixture_json(scenario(c))
        if writing and not path.exists():
            path.write_text(body, encoding="utf-8")
        require_match(path, body)
    body = freeze_manifest(cases)
    if writing:
        index.write_text(body, encoding="utf-8")
    require_match(index, body)
    print(len(cases), "verified additional scenarios")


def fixtures(ids: list[str]) -> list[Fixture]:
    if len(set(ids)) != len(ids) or not ids:
        raise ValueError("Supply distinct workflow labels")
    entries = read(SOURCE / "pool.json")["candidates"] + read(SOURCE / "workflows.json")["candidates"]
    index = {item["id"]: item for item in entries}
    if len(index) != len(entries):
        raise ValueError("Ambiguous scenario catalog")
    group: list[Fixture] = []
    for key in ids:
        row = index[key]
        case = make_discovery(row["domain"], row["number"])
        path = SOURCE / "scenarios" / f"{case.id}.json"
        require_match(path, fixture_json(scenario(case)))
        if case.id != key or "content-sha256:" + row["sha256"] not in read(path)["tags"]:
            raise ValueError("Scenario identity mismatch")
        group.append(Fixture(case, path, row["sha256"]))
    return group


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "validate", "pilot", "screen"])
    parser.add_argument("ids", nargs="*")
    parser.add_argument("--end", type=int)
    parser.add_argument("--output", type=Path, default=Path("runs/diversity"))
    parser.add_argument("--model", choices=["astra", "gemini"], default="astra")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    if args.action in {"build", "validate"}:
        if args.action == "build" and not args.end:
            parser.error("--end is required to grow the catalog")
        build(args.end if args.action == "build" else None)
        return
    if args.workers < 1 or (args.action == "pilot" and args.model != "astra"):
        parser.error("Expected positive workers and an Astra-only pilot")
    args.output.mkdir(mode=0o700, parents=True, exist_ok=True)
    group = fixtures(args.ids)
    asyncio.run(run_wave(group, args.output, [args.model], args.workers, repeat_misses=args.action == "pilot"))


if __name__ == "__main__":
    main()
