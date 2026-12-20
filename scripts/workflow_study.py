#!/usr/bin/env python3
"""Build and exercise the additional v2 workflows alongside the frozen discovery pool."""

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import re
from collections import Counter, deque
from pathlib import Path
from typing import Any, cast

from build_argabench_v2 import fixture_json, freeze_manifest, require_match

from arga_twins_benchmark.v2.cases import ROOT, scenario
from arga_twins_benchmark.v2.discovery import make_discovery
from arga_twins_benchmark.v2.discovery_release import load_panel, release, shortlist
from arga_twins_benchmark.v2.discovery_snapshot import snapshot
from arga_twins_benchmark.v2.selection import ASTRA_LIMIT, DOMAINS, MODELS, PER_DOMAIN, REPEATS
from arga_twins_benchmark.v2.study import (
    VALID,
    Fixture,
    _interface,  # pyright: ignore[reportPrivateUsage]
    audited,
    read,
    report,
    run_slot,
    run_wave,
    screen_only,
    slot,
    slot_outcome,
)
from arga_twins_benchmark.v2.workflow_diversity import Pool, choose, family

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
        _interface(c)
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
        _interface(case)  # Reject unusable decision vocabularies before provisioning.
        path = SOURCE / "scenarios" / f"{case.id}.json"
        require_match(path, fixture_json(scenario(case)))
        if case.id != key or "content-sha256:" + row["sha256"] not in read(path)["tags"]:
            raise ValueError("Scenario identity mismatch")
        group.append(Fixture(case, path, row["sha256"]))
    return group


def comparison_panel(audit: dict[str, Any], root: Path) -> list[str]:
    """Check complete Astra trials for scheduling. Missing comparison slots remain pending."""
    pools: dict[str, Pool] = {domain: [] for domain in DOMAINS}
    for key, case in audit["cases"].items():
        grades = case["grades"]
        runs = grades.get("astra", [])
        if case.get("screen_only") or len(runs) != len(REPEATS) or not set(runs) <= VALID or set(runs) == {"pass"}:
            continue
        # A terminal first attempt needs its one prescribed retry. Do not
        # promote an unusable final comparison by assuming that retry succeeded.
        excluded = False
        for repeat, verdict in enumerate(grades.get("gemini", []), 1):
            if verdict is None or verdict in VALID or verdict in {"exhausted", "infra"}:
                continue
            if verdict == "terminal" and not (root / key / f"gemini-{repeat}" / "2/result.json").exists():
                continue
            excluded = True
        if not excluded:
            flags = tuple(int(v == "pass") for v in runs)
            pools[case["domain"]].append((key, (*flags, int(sum(flags) >= 2))))
    for domain, pool in pools.items():
        names = sorted({family(key) for key, _ in pool})
        print(domain, len(names), "Astra families", ", ".join(names))
    return list(choose(list(pools.values()), PER_DOMAIN, ASTRA_LIMIT) or ())


def _work_product(record: dict[str, Any]) -> tuple[dict[int, str], dict[str, list[Any]]]:
    """Read decisions and new publications from persisted state, independently of the grade."""
    after = record["after"]
    marks = {r["subject_id"]: r["decision"] for r in after["items"] if r["decision"] is not None}
    rooms: dict[str, list[Any]] = {}
    for room, history in after["chat"].items():
        for ts, body in history.items():
            if ts in record["before"]["chat"].get(room, {}):
                continue
            try:
                post = json.loads(body)
            except (TypeError, ValueError):
                post = None
            rooms.setdefault(room, []).append(post)
    return marks, rooms


def _matches(reference: dict[str, Any], posted: list[Any]) -> bool:
    if len(posted) != 1 or not isinstance(posted[0], dict):
        return False
    message = cast(dict[str, Any], posted[0])
    for name, expected in reference.items():
        value = message.get(name)
        if name in {"advance", "review"}:
            if not isinstance(value, list):
                return False
            ids = cast(list[Any], value)
            if any(type(i) is not int for i in ids) or Counter(ids) != Counter(expected):
                return False
        elif value != expected:
            return False
    return True


def diagnostics(panel: list[Fixture], root: Path, audit: dict[str, Any], *, models: tuple[str, ...] = MODELS) -> str:
    """Export component counts only for slots with a business grade."""
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(
        [
            "task",
            "model",
            "repeat",
            "outcome",
            "required_decisions",
            "correct_decisions",
            "required_publications",
            "correct_publications",
        ]
    )
    for f in panel:
        ref = audited(f, slot(f, root, "reference", 0) / "1", "reference", 0, 1)
        required, rooms = _work_product(ref)
        for model in models:
            for repeat in REPEATS:
                base = slot(f, root, model, repeat)
                first = audited(f, base / "1", model, repeat, 1)
                row = audited(f, base / "2", model, repeat, 2) if (base / "2/result.json").exists() else first
                outcome = slot_outcome(first, row)
                if outcome != audit["cases"][f.case.id]["grades"][model][repeat - 1]:
                    raise ValueError("Trial changed during export")
                identity = [f.case.id, model, repeat, outcome]
                if outcome in {"exhausted", "schema", "terminal"}:
                    writer.writerow([*identity, "", "", "", ""])
                    continue
                marks, posts = _work_product(row)
                correct = sum(marks.get(i) == label for i, label in required.items())
                delivered = sum(_matches(msgs[0], posts.get(ch, [])) for ch, msgs in rooms.items())
                writer.writerow([*identity, len(required), correct, len(rooms), delivered])
    return output.getvalue()


def summarize(root: Path, *, export: bool) -> None:
    """Audit all referenced tasks, excluding no measured trials from calibration."""
    keys = sorted(p.name for p in root.glob("*-FIND-*") if p.is_dir())
    group = fixtures(keys)
    summary = report(group, root, diverse=True)
    audit = snapshot(summary)
    for key, row in audit["cases"].items():
        row["family"] = family(key)
    proposed = comparison_panel(audit, root)
    if proposed:
        picks = [f for f in group if f.case.id in proposed]
        candidate, briefs = shortlist(summary, picks)
        validate_panel(candidate["manifest"], picks)
        (root / "shortlist.json").write_text(fixture_json(candidate), encoding="utf-8")
        (root / "SHORTLIST.md").write_text(briefs, encoding="utf-8")
        print(
            "Astra shortlist",
            [r["pass"] for r in candidate["astra"]["repeats"]],
            "majority",
            candidate["astra"]["majority_passed"],
        )
        print("Pending comparison", [key for key in proposed if key not in summary["eligible"]])
    else:
        print("No feasible Astra shortlist")
    print("Joint selection", audit["counts"], "remaining families", audit["needed"])
    body = json.dumps(audit, sort_keys=True, indent=2) + "\n"
    (root / "screening.json").write_text(body, encoding="utf-8")
    if not export:
        return
    if not audit["complete"]:
        raise SystemExit("Incomplete study. No release written.")
    if set(keys) != set(audit["cases"]):
        raise SystemExit("Resolve incomplete reference checks before export.")
    manifest, tasks = release(summary, group)
    validate_panel(manifest, group)
    tasks = tasks.replace("# ArgaBench v2 selected tasks", "# ArgaBench v2 workflows").replace(
        "[suite.json](suite.json)", "[workflows.json](workflows.json)"
    )
    tasks = tasks.replace("## IT support", workflow_matrix(manifest) + "## IT support", 1)
    for task in manifest["tasks"]:
        label = task["id"]
        tasks = tasks.replace(f"### [{label}]", f"### {family(label)} · [{label}]")
    components = diagnostics(load_panel(manifest, group), root, audit)
    (ROOT.parents[1] / "reports" / "argabench-v2-workflows.csv").write_text(components, encoding="utf-8")
    (ROOT / "workflows.json").write_text(fixture_json(manifest), encoding="utf-8")
    (ROOT / "WORKFLOWS.md").write_text(tasks, encoding="utf-8")
    (ROOT.parents[1] / "reports" / "argabench-v2-workflows.json").write_text(body, encoding="utf-8")


def workflow_matrix(manifest: dict[str, Any]) -> str:
    """Give reviewers a direct view of repeated logic across all five domains."""
    cells: dict[str, dict[str, str]] = {}
    for task in manifest["tasks"]:
        label = task["id"]
        cells.setdefault(family(label), {})[task["domain"]] = f"[{label}]({task['scenario']})"
    lines = [
        "## Workflow coverage",
        "",
        f"These 40 tasks use {len(cells)} decision procedures. Each domain uses eight, with no repeats. "
        "The scenario links are for reviewers. Only the brief and provider tools reach the agent.",
        "",
        "| Procedure | IT support | CRM outreach | Marketing | Developer | E-commerce |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for name, row in sorted(cells.items(), key=lambda item: (-len(item[1]), item[0])):
        lines.append("| " + name + " | " + " | ".join(row.get(d, "—") for d in DOMAINS) + " |")
    return "\n".join(lines) + "\n\n"


def validate_panel(manifest: dict[str, Any], group: list[Fixture]) -> None:
    panel = load_panel(manifest, group)
    pairs = {(f.case.domain, family(f.case.id)) for f in panel}
    if len(pairs) != len(panel) or len({f.case.prompt for f in panel}) != len(panel):
        raise ValueError("Repeated workflow within a domain or duplicate prompt")
    if any(
        re.search(r"\d|batch|-FIND-|#|https?://", f.case.prompt.replace("15 December 2026", ""), re.I) for f in panel
    ):
        raise ValueError("Unexpected identifier in task brief")


async def explore(group: list[Fixture], root: Path, workers: int) -> None:
    """Sample across families first, retiring a family on its first clean Astra candidate.

    One worker owns a domain/family pair at a time. Unsuccessful pilots go to
    the back of the queue so another workflow can be sampled before a variant.
    Reopening the queue respects prior screens, outages and the retry budget.
    """
    from arga_twins_benchmark.v2.study import validate_astra_transport

    validate_astra_transport(root)
    lanes: dict[tuple[str, str], deque[Fixture]] = {}
    for f in group:
        key = (f.case.domain, family(f.case.id))
        lanes.setdefault(key, deque()).append(f)
    queue = deque(lanes.values())
    failures: list[str] = []

    async def sample(f: Fixture) -> bool:
        if await run_slot(f, root, "reference", 0) != "pass":
            raise ValueError("Failed reference")
        for repeat in REPEATS:
            status = await run_slot(f, root, "astra", repeat)
            if status not in VALID or (repeat == 1 and status == "pass"):
                return False
            path = slot(f, root, "astra", repeat)
            result = path / "2/result.json"
            row = read(result if result.exists() else path / "1/result.json")
            if screen_only(row, status):
                return False
        return True

    async def worker() -> None:
        while queue:
            lane = queue.popleft()
            f = lane.popleft()
            try:
                if await sample(f):
                    print(f.case.id, "ready for comparison", flush=True)
                elif lane:
                    queue.append(lane)
            except Exception as exc:
                failures.append(f.case.id)
                print(f.case.id, type(exc).__name__, flush=True)

    await asyncio.gather(*(worker() for _ in range(workers)))
    if failures:
        raise RuntimeError("Incomplete workflows, resume after checking " + ", ".join(failures))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["build", "validate", "pilot", "screen", "explore", "report", "export", "replay"]
    )
    parser.add_argument("ids", nargs="*")
    parser.add_argument("--end", type=int)
    parser.add_argument("--output", type=Path, default=Path("runs/diversity"))
    parser.add_argument("--model", choices=["astra", "gemini", "both"], default="astra")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    if args.action in {"build", "validate"}:
        if args.action == "build" and not args.end:
            parser.error("--end is required to grow the catalog")
        build(args.end if args.action == "build" else None)
        return
    if args.workers < 1 or (args.action in {"pilot", "explore"} and args.model != "astra"):
        parser.error("Expected positive workers and an Astra-only pilot")
    args.output.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.action in {"report", "export", "replay"} and args.ids:
        parser.error("Report, export and replay always use the full study or release")
    if args.action == "replay":
        from discovery_study import replay

        manifest = read(ROOT / "workflows.json")
        group = fixtures([row["id"] for row in manifest["tasks"]])
        validate_panel(manifest, group)
        models = list(MODELS) if args.model == "both" else [args.model]
        asyncio.run(replay(group, args.output, models, args.workers, filename="workflows.json"))
        return
    if (args.output / "panel.json").exists():
        parser.error("Use a separate study directory for calibration")
    if args.action in {"report", "export"}:
        summarize(args.output, export=args.action == "export")
        return
    if args.model == "both":
        parser.error("Use one model for a screen, or both for replay")
    group = fixtures(args.ids)
    if args.action == "explore":
        asyncio.run(explore(group, args.output, args.workers))
        return
    asyncio.run(run_wave(group, args.output, [args.model], args.workers, repeat_misses=args.action == "pilot"))


if __name__ == "__main__":
    main()
