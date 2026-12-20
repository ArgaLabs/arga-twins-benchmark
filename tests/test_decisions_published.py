"""Reproduce difficulty, coverage and score bounds using the public grades."""

import csv
import re
from collections import Counter

import pytest

from arga_twins_benchmark.v2.cases import ROOT, digest
from arga_twins_benchmark.v2.decision_panel import RETAINED, replay_summary, select_panel, summarize
from arga_twins_benchmark.v2.discovery import make_discovery, world
from arga_twins_benchmark.v2.discovery_evidence import ORDERED
from arga_twins_benchmark.v2.discovery_release import load_panel
from arga_twins_benchmark.v2.selection import DOMAINS, MODELS, REPEATS, Trial, panel_statistics
from arga_twins_benchmark.v2.study import Fixture, read
from arga_twins_benchmark.v2.workflow_diversity import family

REPORTS = ROOT.parents[1] / "reports"
STEM = "argabench-v2-decisions"


def test_frozen_decisions_are_reproducible() -> None:
    release = read(ROOT / "decisions.json")
    calibration = read(REPORTS / f"{STEM}.json")
    cases = calibration["cases"]
    selected = select_panel(cases)
    assert calibration["joint"] and selected and list(selected) == calibration["selected"]
    assert set(RETAINED) <= set(selected) == {t["id"] for t in release["tasks"]}
    assert calibration["panel_sha256"] == digest(release)
    comparison = {k: cases[k] for k in calibration["comparison"]}
    assert set(RETAINED) <= comparison.keys() and len(comparison) == 48
    assert select_panel(comparison, joint=False) == selected
    original = tuple(t["id"] for t in read(ROOT / "workflows.json")["tasks"])
    assert calibration["baseline"] == summarize(cases, original, historical=True)
    assert len(set(selected) & set(original)) == 29
    panel = summarize(cases, selected, historical=True)
    assert panel == calibration["panel"] and panel["families"] >= 16
    assert panel["work"]["summary"] == 2
    assert set(panel["causes"]) <= {"pass", "decision", "plan", "handoff"}
    assert max(panel["passes_ignoring_summaries"]) <= 24
    assert Counter(cases[k]["domain"] for k in selected) == dict.fromkeys(DOMAINS, 8)
    assert len({(cases[k]["domain"], family(k)) for k in selected}) == 40
    source = ROOT / "discovery"
    index = {r["id"]: r for p in ["pool.json", "workflows.json"] for r in read(source / p)["candidates"]}
    group: list[Fixture] = []
    for k in selected:
        case = make_discovery(index[k]["domain"], index[k]["number"])
        group.append(Fixture(case, source / "scenarios" / f"{k}.json", index[k]["sha256"]))
        assert not re.search(r"\d|batch|-FIND-|#|https?://", case.prompt.replace("15 December 2026", ""), re.I)
        w = world(case)
        expected = "plan" if w.choices in ORDERED else "register" if w.choices else "summary"
        assert cases[k]["family"] == family(k) and cases[k]["work"] == expected
        if k not in RETAINED:
            assert expected in {"plan", "register"}
        if expected == "register":
            assert not w.channel and w.distribution is None
    assert len({f.case.prompt for f in load_panel(release, group)}) == 40


@pytest.mark.parametrize("confirmation", [False, True])
def test_published_decision_scores(confirmation: bool) -> None:
    stem = STEM + ("-confirmation" if confirmation else "")
    manifest = read(ROOT / "decisions.json")
    keys = tuple(t["id"] for t in manifest["tasks"])
    data = read(REPORTS / f"{stem}.json")
    cases = data["cases"]
    assert data["warehouse"]["payload_bytes"]["min"] >= 2**30
    if confirmation:
        assert set(cases) == set(keys)
        assert data["panel_sha256"] == digest(manifest)
        assert replay_summary(cases, keys) == data["panel"]
    models = ("astra",) if confirmation else MODELS
    trials = [
        Trial(k, m, n, grade, f"{k}/{m}/{n}", n in cases[k].get("screen_only", {}).get(m, []))
        for k in keys
        for m in models
        for n, grade in zip(REPEATS, cases[k]["grades"][m], strict=True)
    ]
    domains = {t["id"]: t["domain"] for t in manifest["tasks"]}
    assert panel_statistics(domains, trials, models, report_gaps=confirmation) == data["statistics"]
    grades = {(t.task_id, t.model, t.repeat): t.outcome for t in trials}
    with (REPORTS / f"{stem}.csv").open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            key, model, n = row["task"], row["model"], int(row["repeat"])
            assert grades.pop((key, model, n)) == row["outcome"]
            for field in ("decisions", "publications"):
                needed, correct = row["required_" + field], row["correct_" + field]
                if row["outcome"] in {"terminal", "schema", "exhausted"}:
                    assert needed == correct == ""
                else:
                    assert 0 <= int(correct) <= int(needed)
                    if row["outcome"] == "pass":
                        assert needed == correct
            if model == "astra" and cases[key]["astra_causes"][n - 1] == "decision":
                assert int(row["correct_decisions"]) < int(row["required_decisions"])
    assert not grades
