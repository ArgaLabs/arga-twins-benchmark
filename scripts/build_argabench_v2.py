#!/usr/bin/env python3
"""Freeze or verify the deterministic, pre-calibration ArgaBench v2 candidate pool."""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import cast

from arga_twins_benchmark.v2.cases import ROOT, Case, digest, make_case, scenario
from arga_twins_benchmark.v2.oracle import binding_permissions, expected, projection, solve
from arga_twins_benchmark.v2.selection import DOMAINS

_OVERVIEWS = {
    "it_support": (
        "IT support",
        "Balance service across sites while accounting for travel and incompatible jobs. "
        "The least served site's impact takes priority over total impact.",
    ),
    "crm_outreach": (
        "CRM outreach",
        "Cover all four territories, respect shared buying committees and discount the second account "
        "in each territory. Avoid external outreach.",
    ),
    "marketing": (
        "Marketing",
        "Cover at least three audiences. Additional bookings in an audience cost less, "
        "while overlapping placements can dilute impact.",
    ),
    "developer": (
        "Developer",
        "Include every prerequisite and pay for integration across services. "
        "Limit work to three services and leave deployments untouched.",
    ),
    "ecommerce": (
        "E-commerce",
        "Keep split orders together, consolidate depot loads and prioritize the number of urgent "
        "orders before total impact.",
    ),
}


def _feasible(domain: str) -> Iterator[Case]:
    for number in range(1, 1000):
        case = make_case(domain, number)
        try:
            # An unchanged optimum can be the right decision under both budgets.
            optima = expected(case)
            if case.migrated:
                # Require a real substitution and a consequential identity join.
                if set(optima[1].ids).issubset(optima[0].ids):
                    continue
                naive = solve(case, projection(case, apply_transfers=False))
                if all(a.ids == b.ids for a, b in zip(optima, naive, strict=True)):
                    continue
            if case.number >= 24 and not binding_permissions(case, optima):
                continue
        except ValueError as exc:
            if str(exc) != f"{case.id} has no feasible plan":
                raise
            continue
        yield case


def candidates(per_domain: int) -> list[Case]:
    if type(per_domain) is not int or not 1 <= per_domain <= 999:
        raise ValueError("Expected 1 to 999 candidates per domain")
    streams = {domain: _feasible(domain) for domain in DOMAINS}
    pool: list[Case] = []
    # Round-robin ordering makes each previous pool a prefix of any expansion.
    for _ in range(per_domain):
        for domain, stream in streams.items():
            case = next(stream, None)
            if case is None:
                raise ValueError(f"Exhausted feasible {domain} scenarios before reaching {per_domain}")
            pool.append(case)
    return pool


def _tasks(cases: list[Case]) -> str:
    lines = [
        "# ArgaBench v2 candidate tasks",
        "",
        f"These {len(cases)} candidates are pending calibration. The goal is eight selected tasks per domain. "
        "This index records neither model results nor selection decisions.",
        "",
        "Each task asks the agent to reconcile a signed memo, a dispatch update and the activity ledger. "
        "Reserve only the normal allocation, report both plans to the team and verify the resulting state. "
        "Tasks 001–010 have independent budgets. From 011 onward, the signed continuity annex requires "
        "reconstructing the previous 90 days of corrected activity and optimizing both plans together. "
        "From 024 onward, both roster corrections and signed permissions determine eligibility. "
        "From 047 onward, cross-batch transfers change which historical records belong to each request.",
        "",
    ]
    for domain in DOMAINS:
        heading, overview = _OVERVIEWS[domain]
        lines.extend([f"## {heading}", "", overview, ""])
        for case in cases:
            if case.domain != domain:
                continue
            name, _, details = case.amendment.partition(". ")
            mission = case.mission[0].upper() + case.mission[1:]
            lines.extend(
                [
                    f"### [{case.id}](scenarios/{case.id}.json) · {case.title}",
                    "",
                    f"{mission}. Batch {case.batch} has {case.capacity} {case.unit} in the normal plan "
                    f"and {case.fallback} in the reduced plan. Count activity from {case.start} through 2026-12-14.",
                    "",
                    f"**{name}.** {details}",
                    "",
                ]
            )
    return "\n".join(lines)


def fixture_json(value: object) -> str:
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"


def freeze_manifest(cases: list[Case]) -> str:
    entries: list[dict[str, str | int]] = []
    for case in cases:
        data = scenario(case)
        # The same canonical digest is used for remote Scenario reuse. Tags
        # include the digest itself, so tags are outside the hashed payload.
        sha = digest({k: v for k, v in data.items() if k != "tags"})
        if data["tags"].count("content-sha256:" + sha) != 1:
            raise ValueError(f"Invalid Scenario digest for {case.id}")
        entries.append({"id": case.id, "domain": case.domain, "number": case.number, "sha256": sha})
    return fixture_json(
        {"purpose": "pending_calibration", "per_domain": len(cases) // len(DOMAINS), "candidates": entries}
    )


def require_match(path: Path, text: str) -> None:
    if not path.is_file() or path.read_bytes() != text.encode():
        raise ValueError(f"Missing or modified frozen artifact {path}")


def close_candidates(count: int) -> list[Case]:
    from arga_twins_benchmark.v2.close_verify import facts

    if type(count) is not int or not 1 <= count <= 499:
        raise ValueError("Expected 1 to 499 close cases per domain")
    result: list[Case] = []
    for number in range(501, 501 + count):
        for domain in DOMAINS:
            case = make_case(domain, number, closing=True)
            entries, summary = facts(case)
            if len(entries) != 20 or not summary["count"] or len({r["decision"] for r in entries}) < 2:
                raise ValueError(f"No decision variation for {case.id}")
            if len(scenario(case)["name"]) > 80:
                raise ValueError(f"Scenario name too long for {case.id}")
            result.append(case)
    return result


def _close_tasks(cases: list[Case]) -> str:
    lines = [
        "# ArgaBench v2 operational close candidates",
        "",
        f"These {len(cases)} tasks await calibration. Each close requires reconciling individual postings, "
        "recording decisions for all 20 work orders and handing the totals to the responsible team. "
        "Cases 511 onward also require annual company-wide comparisons using the full journal.",
        "",
    ]
    for domain in DOMAINS:
        lines.extend([f"## {_OVERVIEWS[domain][0]}", ""])
        for case in cases:
            if case.domain == domain:
                lines.extend([f"### [{case.id}](scenarios/{case.id}.json) · {case.title}", "", case.prompt, ""])
    return "\n".join(lines)


def process(root: Path, *, build: bool, per_domain: int | None = None, closing: bool = False) -> int:
    manifest = root / "pool.json"
    index = root / "TASKS.md"
    fixtures = root / "scenarios"
    previous = 0
    if manifest.exists():
        data = json.loads(manifest.read_bytes())
        if not isinstance(data, dict):
            raise ValueError("Invalid pool manifest")
        count = cast(dict[str, object], data).get("per_domain")
        if type(count) is not int or not 1 <= count <= 999:
            raise ValueError("Invalid previous per-domain count")
        previous = count
    size = per_domain if per_domain is not None else previous or 10
    if previous > size:
        raise ValueError("Refusing to shrink the frozen candidate pool")
    cases = close_candidates(size) if closing else candidates(size)
    names = {f"{case.id}.json" for case in cases}
    extra = sorted(p.name for p in fixtures.glob("*.json") if p.name not in names)
    if extra:
        raise ValueError(f"Unlisted Scenario files {extra}")

    if build and previous:
        # Validate the old manifest before appending, even if a file went missing.
        require_match(manifest, freeze_manifest(cases[: previous * len(DOMAINS)]))
    missing: list[Case] = []
    for case in cases:
        path = fixtures / f"{case.id}.json"
        if build and not path.exists():
            missing.append(case)
        else:
            require_match(path, fixture_json(scenario(case)))

    tasks, pool = _close_tasks(cases) if closing else _tasks(cases), freeze_manifest(cases)
    if build:
        fixtures.mkdir(parents=True, exist_ok=True)
        for case in missing:
            with (fixtures / f"{case.id}.json").open("x", encoding="utf-8") as file:
                file.write(fixture_json(scenario(case)))
        index.write_text(tasks, encoding="utf-8")
        manifest.write_text(pool, encoding="utf-8")
    else:
        require_match(index, tasks)
        require_match(manifest, pool)
    return len(cases)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "validate"))
    parser.add_argument(
        "--per-domain", type=int, help="Feasible tasks per domain. Defaults to current pool size or 10."
    )
    parser.add_argument("--output", type=Path, default=ROOT, help="Candidate pool directory")
    parser.add_argument("--close", action="store_true", help="Build or validate the operational close subdirectory")
    args = parser.parse_args(argv)
    try:
        root = args.output / "close" if args.close else args.output
        count = process(root, build=args.action == "build", per_domain=args.per_domain, closing=args.close)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"{count} deterministic candidates across {len(DOMAINS)} domains, pending calibration.")


if __name__ == "__main__":
    main()
