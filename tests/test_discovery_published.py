"""Check the published v2 artifacts together, offline and without private receipts."""

import re

from arga_twins_benchmark.v2.cases import ROOT
from arga_twins_benchmark.v2.discovery import make_discovery
from arga_twins_benchmark.v2.discovery_release import load_panel
from arga_twins_benchmark.v2.selection import MODELS, REPEATS, Trial, select
from arga_twins_benchmark.v2.study import Fixture, read


def test_frozen_discovery_release_matches_published_grades_and_pool() -> None:
    manifest = read(ROOT / "suite.json")
    screen = read(ROOT.parents[1] / "reports" / "argabench-v2-discovery.json")
    source = ROOT / "discovery"
    pool = {item["id"]: item for item in read(source / "pool.json")["candidates"]}
    cases = screen["cases"]
    selected = {key for key, row in cases.items() if row["status"] == "selected"}
    assert screen["complete"] and selected == {task["id"] for task in manifest["tasks"]}
    assert screen["counts"]["candidates"] == len(pool)
    assert screen["warehouse"]["payload_bytes"]["min"] >= 2**30

    fixtures: list[Fixture] = []
    for key in selected:
        item = pool[key]
        case = make_discovery(item["domain"], item["number"])
        fixtures.append(Fixture(case, source / "scenarios" / f"{key}.json", item["sha256"]))
        assert case.id == key and case.domain == cases[key]["domain"]
        assert not re.search(r"\d|batch|-FIND-|#|https?://", case.prompt.replace("15 December 2026", ""), re.I)
        assert set(cases[key]["grades"]) == set(MODELS)
        assert not cases[key].get("screen_only")
    assert len({f.case.prompt for f in load_panel(manifest, fixtures)}) == 40
    assert len({f.sha for f in fixtures}) == 40

    # The public report omits private run IDs. Reconstruct only selection and
    # statistics using each published slot's coordinates as its local key.
    trials = [
        Trial(key, model, repeat, grade, f"{key}/{model}/{repeat}", repeat in row.get("screen_only", {}).get(model, []))
        for key, row in cases.items()
        for model, grades in row["grades"].items()
        for repeat, grade in zip(REPEATS, grades, strict=True)
        if grade is not None
    ]
    result = select({key: item["domain"] for key, item in pool.items()}, trials)
    assert set(result["selected"]) == selected
    assert result["statistics"] == screen["selected_statistics"]
    assert len(result["rejected"]) == screen["counts"]["rejected"]
