#!/usr/bin/env python3
"""Audit the decision study, freeze a panel, or run it without any reselection."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from build_argabench_v2 import fixture_json
from discovery_study import replay_statistics
from workflow_study import diagnostics, fixtures, validate_panel, workflow_matrix

from arga_twins_benchmark.lifecycle import write_private_json
from arga_twins_benchmark.v2.cases import ROOT, digest
from arga_twins_benchmark.v2.decision_panel import RETAINED, Pool, cause, replay_summary, select_panel, summarize
from arga_twins_benchmark.v2.discovery import world
from arga_twins_benchmark.v2.discovery_evidence import ORDERED
from arga_twins_benchmark.v2.discovery_release import load_panel, shortlist
from arga_twins_benchmark.v2.discovery_snapshot import snapshot, warehouse_ranges
from arga_twins_benchmark.v2.selection import MODELS, REPEATS, Trial, panel_statistics
from arga_twins_benchmark.v2.study import Fixture, audited, read, report, run_wave, slot, slot_outcome
from arga_twins_benchmark.v2.workflow_diversity import family

RESULTS = ROOT.parents[1] / "reports"
STEM = "argabench-v2-decisions"
PANEL = "decisions.json"


def annotate(group: list[Fixture], root: Path, summary: dict[str, Any]) -> Pool:
    """Export only verified grades, case metadata and the attributed type of miss."""
    cases: Pool = snapshot(summary)["cases"]
    for f in group:
        key = f.case.id
        if key not in cases:
            continue
        case = cases[key]
        # The standard selector in report() does not choose this release.
        case.pop("status")
        w = world(f.case)
        case["work"] = "plan" if w.choices in ORDERED else "register" if w.choices else "summary"
        case["family"] = family(key)
        case["decisions"] = 0 if w.choices in ORDERED else len(w.expected)
        if not (grades := case["grades"].get("astra")):
            continue
        ref = audited(f, slot(f, root, "reference", 0) / "1", "reference", 0, 1)
        causes: list[str | None] = []
        for repeat, grade in zip(REPEATS, grades, strict=True):
            if grade is None:
                causes.append(None)
                continue
            base = slot(f, root, "astra", repeat)
            first = audited(f, base / "1", "astra", repeat, 1)
            row = audited(f, base / "2", "astra", repeat, 2) if (base / "2/result.json").exists() else first
            if slot_outcome(first, row) != grade:
                raise ValueError("Trial changed during attribution")
            causes.append(cause(ref, row, grade))
        case["astra_causes"] = causes
    return cases


def results(summary: dict[str, Any], cases: Pool, keys: tuple[str, ...], *, joint: bool) -> dict[str, Any]:
    baseline = tuple(t["id"] for t in read(ROOT / "workflows.json")["tasks"])
    trials = [Trial(**row) for row in summary["trials"] if row["task_id"] in keys]
    statistics = panel_statistics({k: cases[k]["domain"] for k in keys}, trials, MODELS if joint else ("astra",))
    return {
        "protocol": "argabench-v2-decisions/1",
        "joint": joint,
        "baseline": summarize(cases, baseline, historical=True),
        "panel": summarize(cases, keys, historical=True),
        "statistics": statistics,
        "warehouse": warehouse_ranges({k: summary["references"][k] for k in keys}),
        "selected": list(keys),
        "cases": cases,
    }


def lock_comparison(root: Path, source: Path) -> None:
    """Declare the comparison pool and freeze the Astra choice before measuring it independently."""
    if (root / "panel.json").exists() or (root / "retained.json").exists():
        raise ValueError("Use a separate calibration directory")
    listed: list[str] = read(source)["comparison"]
    if not listed or len(set(listed)) != len(listed) or not set(RETAINED).issubset(listed):
        raise ValueError("Provide distinct comparison labels including every retained case")
    group = fixtures(sorted(listed))
    summary = report(group, root)
    cases = annotate(group, root, summary)
    selected = select_panel(cases, joint=False)
    if set(cases) != set(listed) or not selected:
        raise ValueError("The comparison needs complete references and an eligible Astra panel")
    panel = [f for f in group if f.case.id in selected]
    candidate, _ = shortlist(summary, panel)
    manifest = candidate["manifest"]
    validate_panel(manifest, panel)
    frozen = {
        "manifest": manifest,
        "comparison_candidates": sorted(set(listed) - set(RETAINED)),
        "metrics": summarize(cases, selected, historical=True),
    }
    lock = root / "comparison-lock.json"
    if lock.exists():
        previous = read(lock)
        previous["comparison_candidates"] = sorted(previous["comparison_candidates"])
        if previous != frozen:
            raise ValueError("The existing comparison lock differs. Use a separate calibration directory")
    else:
        write_private_json(lock, frozen)
    print("Locked comparison", len(listed), digest(manifest))


def audit(root: Path, *, export: bool) -> None:
    lock = root / "comparison-lock.json"
    if export and not lock.is_file():
        raise ValueError("Run lock with the comparison pool before exporting the decision panel")
    keys = sorted(p.name for p in root.glob("*-FIND-*") if p.is_dir())
    if (root / "panel.json").exists():
        raise ValueError("Use a separate calibration directory")
    group = fixtures(keys)
    summary = report(group, root)
    cases = annotate(group, root, summary)
    (root / "causes.json").write_text(fixture_json(cases))
    print("Prior panel", summarize(cases, tuple(t["id"] for t in read(ROOT / "workflows.json")["tasks"])))
    selected = select_panel(cases, joint=export)
    if not selected:
        raise SystemExit("No complete panel meets the decision and coverage constraints")
    if export and set(keys) != set(cases):
        raise SystemExit("Missing reference checks")
    panel = [f for f in group if f.case.id in selected]
    candidate, briefs = shortlist(summary, panel)
    manifest = candidate["manifest"]
    validate_panel(manifest, panel)
    detail = results(summary, cases, selected, joint=export)
    if export:
        frozen = read(lock)
        if frozen["manifest"] != manifest or frozen["metrics"] != detail["panel"]:
            raise ValueError("The joint export differs from the panel locked before replay")
        comparison = sorted(set(RETAINED) | set(frozen["comparison_candidates"]))
        if select_panel({k: cases[k] for k in comparison}, joint=False) != selected:
            raise ValueError("The locked Astra comparison cannot be reproduced")
        detail["comparison"] = comparison
        detail["panel_sha256"] = digest(manifest)
    print("Decision panel", detail["panel"])
    print("Replacements", sorted(set(selected) - set(RETAINED)))
    (root / "decisions-audit.json").write_text(fixture_json(detail))
    (root / PANEL).write_text(fixture_json(manifest))
    if not export:
        return
    # Use the runner's validated public manifest and its exact briefs.
    ordered = load_panel(manifest, panel)
    components = diagnostics(ordered, root, detail)
    _, _, entries = briefs.partition("## IT support")
    if not entries:
        raise ValueError("Missing task list")
    lines = [
        "# ArgaBench v2 decisions",
        "",
        "[Runner manifest](decisions.json) · [Report](../../reports/argabench-v2-decisions.md)",
        "",
        "The per-task Astra results below are calibration trials. Screening favored initial misses and "
        "followed up some initial successes. "
        "The [independent replay](../../reports/argabench-v2-decisions-confirmation.csv) "
        "includes every task regardless of the first result.",
        "",
        workflow_matrix(manifest).rstrip(),
        "",
        "## IT support" + entries.replace("Astra outcomes were ", "Astra calibration outcomes were "),
    ]
    (ROOT / PANEL).write_text(fixture_json(manifest))
    (ROOT / "DECISIONS.md").write_text("\n".join(lines), encoding="utf-8")
    (RESULTS / f"{STEM}.json").write_text(fixture_json(detail))
    (RESULTS / f"{STEM}.csv").write_text(components, encoding="utf-8")


def retained_group(root: Path) -> list[Fixture]:
    """Lock the retained cases before launching any independent measurements."""
    retained = fixtures(list(RETAINED))
    marker = root / "retained.json"
    signature = {f.case.id: f.sha for f in retained}
    if marker.exists():
        if read(marker) != signature:
            raise ValueError("The retained panel changed")
    elif any(root.iterdir()):
        raise ValueError("Use a separate clean confirmation directory")
    else:
        write_private_json(marker, signature)
    return retained


def extend_replay(root: Path, manifest: dict[str, Any], group: list[Fixture]) -> None:
    """Accept an early fixed subset only if the final manifest still includes it verbatim."""
    if not (root / "retained.json").is_file() or (root / "panel.json").exists():
        return
    expected = {f.case.id: f.sha for f in group}
    retained = retained_group(root)
    if any(expected.get(f.case.id) != f.sha for f in retained):
        raise ValueError("A precommitted case was replaced")
    if {p.name for p in root.glob("*-FIND-*")} - set(RETAINED):
        raise ValueError("Unexpected confirmation cases")
    write_private_json(root / "panel.json", {"protocol": "argabench-v2-replay/1", "panel_sha256": digest(manifest)})


def confirmation(root: Path, calibration: Path) -> None:
    """Recheck independent Astra results against the frozen manifest before publication."""
    manifest = read(ROOT / PANEL)
    expected = {"protocol": "argabench-v2-replay/1", "panel_sha256": digest(manifest)}
    if read(root / "panel.json") != expected or read(calibration / PANEL) != manifest:
        raise ValueError("Confirmation and calibration must use the same frozen panel")
    keys = tuple(t["id"] for t in manifest["tasks"])
    group = fixtures(list(keys))
    validate_panel(manifest, group)
    if {p.name for p in root.glob("*-FIND-*")} != set(keys):
        raise ValueError("Unexpected or missing confirmation cases")

    # Check the actual selected calibration slots, not just the copied manifest.
    calibrated = read(calibration / "decisions-audit.json")
    if not calibrated["joint"] or set(calibrated["selected"]) != set(keys):
        raise ValueError("Missing joint calibration")
    diagnostics(group, calibration, calibrated)

    # Include both attempts of retried slots, including references, in the separation check.
    def run_ids(path: Path) -> set[str]:
        return {read(p)["run_id"] for p in path.glob("*-FIND-*/*-[0-3]/[12]/result.json")}

    if run_ids(calibration) & run_ids(root):
        raise ValueError("Calibration and confirmation share evidence")
    summary = report(group, root)
    cases = annotate(group, root, summary)
    statistics = replay_statistics(summary, ("astra",), root, report_gaps=True)
    measured = read(root / "replay.json")
    if measured["panel_sha256"] != expected["panel_sha256"] or measured["statistics"]["astra"] != statistics["astra"]:
        raise ValueError("Confirmation statistics changed")
    result = {
        "protocol": "argabench-v2-confirmation/1",
        "panel_sha256": expected["panel_sha256"],
        "panel": replay_summary(cases, keys),
        "statistics": statistics,
        "warehouse": warehouse_ranges({k: summary["references"][k] for k in keys}),
        "cases": cases,
    }
    table = diagnostics(group, root, result, models=("astra",))
    (RESULTS / f"{STEM}-confirmation.csv").write_text(table, encoding="utf-8")
    (RESULTS / f"{STEM}-confirmation.json").write_text(fixture_json(result))
    print("Confirmation", result["panel"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["audit", "lock", "export", "retained", "replay", "confirmation"])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--comparison", type=Path, help="JSON file listing comparison labels for lock")
    parser.add_argument("--calibration", type=Path, default=Path("runs/decisions"))
    parser.add_argument("--model", choices=["astra", "gemini", "both"], default="astra")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("Choose a positive worker count")
    if args.action == "lock":
        if not args.comparison:
            parser.error("lock requires --comparison")
        lock_comparison(args.output or Path("runs/decisions"), args.comparison)
    elif args.action == "confirmation":
        confirmation(args.output or Path("runs/decision-replay"), args.calibration)
    elif args.action == "retained":
        if args.model != "astra":
            parser.error("The early confirmation cohort is Astra-only")
        root = args.output or Path("runs/decision-replay")
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        asyncio.run(run_wave(retained_group(root), root, ["astra"], args.workers))
    elif args.action == "replay":
        from discovery_study import replay

        root = args.output or Path("runs/decision-replay")
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        manifest = read(ROOT / PANEL)
        group = fixtures([t["id"] for t in manifest["tasks"]])
        validate_panel(manifest, group)
        extend_replay(root, manifest, group)
        models: list[str] = list(MODELS) if args.model == "both" else [args.model]
        asyncio.run(replay(group, root, models, args.workers, filename=PANEL, report_gaps=True))
        print(json.dumps(read(root / "replay.json")["statistics"], indent=2))
    else:
        audit(args.output or Path("runs/decisions"), export=args.action == "export")


if __name__ == "__main__":
    main()
