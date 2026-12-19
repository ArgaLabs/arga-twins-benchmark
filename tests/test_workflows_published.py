"""Recheck the workflow release and calibration from public grades and checked-in Scenarios."""

import re
from collections import Counter

from arga_twins_benchmark.v2.cases import ROOT
from arga_twins_benchmark.v2.discovery import make_discovery
from arga_twins_benchmark.v2.discovery_release import load_panel
from arga_twins_benchmark.v2.selection import DOMAINS, MODELS, REPEATS, Trial, select
from arga_twins_benchmark.v2.study import Fixture, read
from arga_twins_benchmark.v2.workflow_diversity import family


def test_workflow_release_is_diverse_measured_and_reproducible() -> None:
    manifest = read(ROOT / "workflows.json")
    published = read(ROOT.parents[1] / "reports" / "argabench-v2-workflows.json")
    source = ROOT / "discovery"
    catalog = {
        item["id"]: item for index in ("pool.json", "workflows.json") for item in read(source / index)["candidates"]
    }
    cases = published["cases"]
    ids = {key for key, row in cases.items() if row["status"] == "selected"}
    assert published["complete"] and ids == {task["id"] for task in manifest["tasks"]}
    assert published["warehouse"]["payload_bytes"]["min"] >= 2**30
    assert published["criteria"]["per_family_per_domain"] == 1
    assert published["counts"]["candidates"] == published["counts"]["references"] == len(cases)
    assert all(row["family"] == family(key) and catalog[key]["domain"] == row["domain"] for key, row in cases.items())
    fixtures: list[Fixture] = []
    for key in ids:
        row = cases[key]
        item = catalog[key]
        case = make_discovery(item["domain"], item["number"])
        fixtures.append(Fixture(case, source / "scenarios" / f"{key}.json", item["sha256"]))
        assert set(row["grades"]) == set(MODELS)
        assert not row.get("screen_only")
        assert set(row["grades"]["astra"]) & {"fail", "unsafe"}
        assert not re.search(r"\d|batch|-FIND-|#|https?://", case.prompt.replace("15 December 2026", ""), re.I)
    fixed = load_panel(manifest, fixtures)
    assert len({f.case.prompt for f in fixed}) == len({f.sha for f in fixed}) == 40
    for domain in DOMAINS:
        assert len({family(f.case.id) for f in fixed if f.case.domain == domain}) == 8
    assert len(set(map(family, ids))) == 16
    assert max(Counter(map(family, ids)).values()) <= 5
    assert sum(family(k) == family("IT-FIND-203") for k in ids) == 1
    legacy = {task["id"] for task in read(ROOT / "suite.json")["tasks"]}
    assert len(legacy & ids) == 5
    assert sum(family(key) == family("IT-FIND-203") for key in legacy) == 35

    trials = [
        Trial(key, model, r, grade, f"{key}/{model}/{r}", r in row.get("screen_only", {}).get(model, []))
        for key, row in cases.items()
        for model, grades in row["grades"].items()
        for r, grade in zip(REPEATS, grades, strict=True)
        if grade is not None
    ]
    result = select({k: v["domain"] for k, v in cases.items()}, trials, diverse=True)
    assert result["complete"] and set(result["selected"]) == ids
    assert result["statistics"] == published["selected_statistics"]
    assert result["screening_statistics"] == published["screening_statistics"]
    assert result["statistics"]["astra"]["majority_passed"] <= 24
    assert all(r["valid"] == 40 and r["pass"] <= 24 for r in result["statistics"]["astra"]["repeats"])
