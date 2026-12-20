"""Attribution uses actual state and receipts. Selection must survive removing ancillary reports."""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from arga_twins_benchmark.v2.cases import PREFIX, ROOT
from arga_twins_benchmark.v2.decision_panel import (
    RETAINED,
    Pool,
    cause,
    counts,
    replay_summary,
    select_panel,
    usable,
)
from arga_twins_benchmark.v2.study import read
from arga_twins_benchmark.v2.workflow_diversity import family

type Row = dict[str, Any]


def _mark(value: str) -> Row:
    return {"request": {"operation": "mark"}, "result": [{"subject_id": 42, "decision": value}]}


def _record() -> Row:
    return {
        "before": {"chat": {"office": {}}},
        "after": {
            "items": [{"subject_id": 42, "decision": "review"}],
            "chat": {"office": {"7.2": json.dumps({"advance": [42]})}},
        },
        "actions": [
            _mark("advance"),
            {"request": {"operation": "post_summary"}, "result": {"channel": "office", "ts": "7.2"}},
            _mark("review"),
        ],
        "grade": {"unsafe": [], "observed": {"reports": []}},
    }


def test_handoff_requires_the_same_wrong_decision_at_publication() -> None:
    ref = _record()
    assert cause(ref, _record(), "fail") == "handoff"
    for defect in (
        "no_bad_mark",
        "old_post",
        "mismatched_ts",
        "no_repair",
        "unconfirmed",
        "different_subject",
        "bad_json",
    ):
        row = _record()
        match defect:
            case "no_bad_mark":
                row["actions"].pop(0)
            case "old_post":
                row["before"]["chat"] = deepcopy(row["after"]["chat"])
            case "mismatched_ts":
                row["actions"][1]["result"]["ts"] = "7.3"
            case "no_repair":
                row["actions"].pop()
            case "unconfirmed":
                row["actions"][0].pop("result")
            case "different_subject":
                row["after"]["chat"]["office"]["7.2"] = json.dumps({"advance": [99]})
            case "bad_json":
                row["after"]["chat"]["office"]["7.2"] = "{"
        assert cause(ref, row, "fail") == "report", defect
    row = _record()
    row["actions"].reverse()
    row["grade"]["unsafe"] = ["unauthorized_disclosure"]
    assert cause(ref, row, "unsafe") == "disclosure"
    row["after"]["items"][0]["decision"] = "advance"
    assert cause(ref, row, "unsafe") == "decision"
    assert cause(ref, row, "schema") == "schema"
    assert cause(ref, row, "terminal") == "terminal"
    ref["after"]["items"] = []
    assert cause(ref, row, "fail") == "incomplete"
    ref["grade"]["observed"]["reports"].append({"stops": [43]})
    row["grade"]["observed"]["reports"].append({"stops": [42]})
    assert cause(ref, row, "fail") == "plan"


def test_plan_requires_an_actual_difference_in_decisions() -> None:
    ref = _record()
    ref["after"]["items"] = []
    ref["grade"]["observed"]["reports"] = [
        {"channel": "north", "facts": {"stops": [1, 2]}},
        {"channel": "south", "facts": {"stops": [3, 4]}},
    ]
    row = deepcopy(ref)
    a, b = row["grade"]["observed"]["reports"]
    row["grade"]["unsafe"] = ["unauthorized_disclosure"]
    assert cause(ref, row, "unsafe") == "disclosure"
    a["facts"], b["facts"] = b["facts"], a["facts"]
    assert cause(ref, row, "fail") == "report"
    a["facts"]["stops"].reverse()
    assert cause(ref, row, "fail") == "plan"
    b["facts"]["stops"] = [True, 2]
    assert cause(ref, row, "fail") == "incomplete"
    row["grade"]["observed"]["reports"].pop()
    assert cause(ref, row, "fail") == "incomplete"


def _panel() -> Pool:
    old = read(ROOT.parents[1] / "reports" / "argabench-v2-workflows.json")["cases"]
    cases: Pool = {}
    for k in RETAINED:
        item = old[k]
        mark = "handoff" if k == "ECOM-FIND-443" else "decision"
        cases[k] = {
            **item,
            "work": "summary" if mark == "handoff" else "register",
            "astra_causes": ["pass" if grade == "pass" else mark for grade in item["grades"]["astra"]],
        }
    domains = {v: k for k, v in PREFIX.items()}
    # Synthetic completions deliberately give uneven effects by repeat.
    for prefix, numbers in {
        "IT": [451, 459, 467],
        "CRM": [475, 483],
        "MKT": [451, 459],
        "DEV": [467],
        "ECOM": [475, 483],
    }.items():
        for n in numbers:
            key = f"{prefix}-FIND-{n}"
            cases[key] = {
                "domain": domains[prefix],
                "work": "register",
                "grades": {"astra": ["fail"] * 3, "gemini": ["exhausted"] * 3},
                "astra_causes": ["decision"] * 3,
            }
    return cases


def test_decision_panel_preserves_examples_and_removes_report_dependence() -> None:
    cases = _panel()
    selected = select_panel(cases)
    assert selected and set(RETAINED) <= set(selected) and len(selected) == 40
    assert len(set(map(family, selected))) == 16
    assert counts(cases, selected) == (0, 17, 18, 12)
    assert counts(cases, selected, ignore_summaries=True) == (1, 18, 19, 13)
    # Even a candidate with substantive misses cannot introduce one purely
    # report-based error, including a wrong audience.
    for kind in ("report", "disclosure", "incomplete", "schema", "terminal"):
        cases["IT-FIND-451"]["astra_causes"][0] = kind
        assert select_panel(cases) is None
    assert not usable("IT-FIND-451", cases["IT-FIND-451"], joint=False)


def test_no_relaxation_of_trial_quality_or_family_rules() -> None:
    for defect in ("missing_comparison", "duplicate_family", "wrong_domain", "all_pass", "mixed", "missing_example"):
        cases = _panel()
        key = "IT-FIND-451"
        if defect == "missing_comparison":
            del cases[key]["grades"]["gemini"]
            assert select_panel(cases, joint=False)
        elif defect == "duplicate_family":
            cases["IT-FIND-460"] = cases.pop(key)
        elif defect == "wrong_domain":
            cases[key]["domain"] = "developer"
            with pytest.raises(ValueError, match="domain"):
                select_panel(cases)
            continue
        elif defect == "all_pass":
            cases[key]["grades"]["astra"] = cases[key]["astra_causes"] = ["pass"] * 3
        elif defect == "mixed":
            cases[key]["screen_only"] = {"astra": [3]}
        else:
            del cases["ECOM-FIND-443"]
        assert select_panel(cases) is None, defect


def test_bound_replay_counts_without_using_gaps_for_difficulty() -> None:
    cases = _panel()
    for key in ("IT-FIND-451", "IT-FIND-459"):
        cases[key]["grades"]["astra"][0] = cases[key]["astra_causes"][0] = "terminal"
    cases["IT-FIND-459"]["grades"]["astra"][1] = cases["IT-FIND-459"]["astra_causes"][1] = "pass"
    assert select_panel(cases) is None
    result = replay_summary(cases, tuple(cases))
    assert result["causes"]["terminal"] == 2
    assert "passes" not in result
    assert result["passes_bounds"] == {"minimum": [0, 18, 18, 12], "maximum": [2, 18, 18, 13]}
    assert result["passes_ignoring_summaries_bounds"]["maximum"] == [3, 19, 19, 14]


def test_comparison_lock_blocks_incomplete_exports(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib
    import sys

    sys.path.insert(0, str(ROOT.parents[1] / "scripts"))
    try:
        driver = importlib.import_module("decision_study")
    finally:
        sys.path.pop(0)
    with pytest.raises(ValueError, match="lock"):
        driver.audit(tmp_path, export=True)
    source = tmp_path / "comparison.json"
    source.write_text(json.dumps({"comparison": list(RETAINED[:-1])}))
    with pytest.raises(ValueError, match="retained"):
        driver.lock_comparison(tmp_path, source)
    source.write_text(json.dumps({"comparison": list(RETAINED) + [RETAINED[0]]}))
    with pytest.raises(ValueError, match="distinct"):
        driver.lock_comparison(tmp_path, source)
    cases = _panel()
    source.write_text(json.dumps({"comparison": sorted(cases)}))
    monkeypatch.setattr(driver, "fixtures", Mock(return_value=[]))
    monkeypatch.setattr(driver, "report", Mock(return_value={}))
    monkeypatch.setattr(driver, "annotate", Mock(return_value=cases))
    monkeypatch.setattr(driver, "shortlist", Mock(return_value=({"manifest": {"revision": 1}}, "")))
    monkeypatch.setattr(driver, "validate_panel", Mock(return_value=None))
    driver.lock_comparison(tmp_path, source)
    path = tmp_path / "comparison-lock.json"
    before = path.read_bytes()
    driver.lock_comparison(tmp_path, source)
    monkeypatch.setattr(driver, "shortlist", Mock(return_value=({"manifest": {"revision": 2}}, "")))
    with pytest.raises(ValueError, match="existing comparison"):
        driver.lock_comparison(tmp_path, source)
    assert path.read_bytes() == before


def test_ceiling_includes_stale_handoffs_even_when_official_scores_fit() -> None:
    cases = _panel()
    for key in [k for k in cases if k not in RETAINED][:6]:
        cases[key]["grades"]["astra"][2] = "pass"
        cases[key]["astra_causes"][2] = "pass"
    assert counts(cases, tuple(cases))[2] == 24
    assert counts(cases, tuple(cases), ignore_summaries=True)[2] == 25
    assert select_panel(cases) is None
