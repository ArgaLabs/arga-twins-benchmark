"""Gemini exhaustion records a completed attempt without supplying a business outcome."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest

from arga_twins_benchmark.v2.cases import PREFIX
from arga_twins_benchmark.v2.discovery_snapshot import snapshot
from arga_twins_benchmark.v2.selection import PER_DOMAIN, REPEATS, Trial, possible_panel, select

_PRIVATE = "/private/receipts/do-not-export"
_PASS = ("pass", "pass", "pass")
_MISS = ("fail", "fail", "fail")
_EMPTY = ("exhausted", "exhausted", "exhausted")
type Scores = tuple[str, str, str]


def _case(task: str, astra: Scores, gemini: Scores) -> list[Trial]:
    return [
        Trial(task, model, repeat, grade, f"{_PRIVATE}/{task}/{model}/{repeat}")
        for model, outcomes in (("astra", astra), ("gemini", gemini))
        for repeat, grade in zip(REPEATS, outcomes, strict=True)
    ]


def _panel(first: str, astra: Scores, gemini: Scores) -> tuple[dict[str, str], list[Trial]]:
    tasks = {f"{p}-FIND-{i:03}": d for d, p in PREFIX.items() for i in range(1, PER_DOMAIN + 1)}
    del tasks["IT-FIND-001"]
    trials = [t for task in tasks for t in _case(task, _MISS, _PASS)]
    tasks[first] = "it_support"
    return tasks, [*_case(first, astra, gemini), *trials]


def _report(tasks: dict[str, str], trials: list[Trial]) -> dict[str, Any]:
    summary = select(tasks, trials)
    summary["references"] = {
        task: {"run": _PRIVATE, "warehouse": {"subjects": 10, "records": 100, "payload_bytes": 1000}} for task in tasks
    }
    return summary


@pytest.mark.parametrize("miss", ["fail", "unsafe"])
def test_exhaustion_preserves_selection_only_on_proven_astra_misses(miss: str) -> None:
    task = "IT-FIND-001"
    tasks, trials = _panel(task, ("pass", miss, "pass"), _EMPTY)
    report = _report(tasks, trials)
    assert report["complete"] and not report["rejected"] and not report["unscored"]
    assert set(report["selected"]) == set(possible_panel(tasks, trials)) == tasks.keys()
    assert len(report["trials"]) == 240
    assert report["statistics"]["astra"]["majority_tasks"] == 40
    assert report["statistics"]["gemini"]["majority_tasks"] == 39
    assert report["statistics"]["gemini"]["majority_passed"] == 39
    assert report["statistics"]["gemini"]["majority_pass_rate"] == 1
    report["statistics"] = {"gemini": {"majority_tasks": _PRIVATE}}
    report["screening_statistics"] = {"gemini": {"repeats": _PRIVATE}}
    out = snapshot(report)
    assert _PRIVATE not in json.dumps(out, allow_nan=False)
    assert out["complete"] and out["counts"]["selected"] == out["counts"]["complete_screens"] == 40
    assert out["cases"][task]["grades"]["gemini"] == list(_EMPTY)
    assert out["selected_statistics"] == out["screening_statistics"]
    assert out["selected_statistics"]["gemini"]["majority_tasks"] == 39
    local = out["models"]["gemini"]["by_domain"]["it_support"]
    assert local["complete_repeats"]["tasks"] == 7
    assert local["valid_by_repeat"] == [7, 7, 7]
    assert local["misses_by_repeat"] == [0, 0, 0]
    assert local["all_trials"]["observed"] == 24 and local["all_trials"]["valid"] == 21
    assert local["all_trials"]["outcomes"] == {"pass": 21, "exhausted": 3}
    assert local["all_trials"]["pass_rate"] == 1


@pytest.mark.parametrize(
    "task,astra,gemini",
    [
        ("IT-CASE-001", _MISS, _EMPTY),
        ("IT-FIND-001", _PASS, _EMPTY),
        ("IT-FIND-001", _PASS, ("fail", "exhausted", "pass")),
        ("IT-FIND-001", ("fail", "exhausted", "pass"), _PASS),
        ("IT-FIND-001", ("fail", "infra", "unsafe"), _EMPTY),
        ("IT-FIND-001", _MISS, ("exhausted", "schema", "pass")),
        ("IT-FIND-001", _MISS, ("unsafe", "exhausted", "terminal")),
        ("IT-FIND-001", _MISS, ("infra", "exhausted", "exhausted")),
    ],
)
def test_no_other_unusable_outcomes_complete_a_panel(task: str, astra: Scores, gemini: Scores) -> None:
    tasks, trials = _panel(task, astra, gemini)
    out = select(tasks, trials)
    assert not out["complete"] and not out["rejected"] and task in out["unscored"]
    assert out["needed"]["it_support"] == 1 and out["screening_statistics"]["gemini"]["tasks"] == 39
    assert possible_panel(tasks, trials) == []


@pytest.mark.parametrize("model", ["astra", "gemini"])
def test_no_missing_slot_or_blank_evidence_can_substitute_for_a_trial(model: str) -> None:
    task = "IT-FIND-001"
    tasks, trials = _panel(task, _MISS, _EMPTY)
    missing = next(t for t in trials if t.task_id == task and t.model == model)
    trials.remove(missing)
    assert task in select(tasks, trials)["unscored"]
    trials.append(replace(missing, evidence="  "))
    report = _report(tasks, trials)
    assert task in report["unscored"] and not report["complete"]
    assert possible_panel(tasks, trials) == []
    with pytest.raises(ValueError):
        snapshot(report)


def test_exhaustion_does_not_relax_astra_cap_or_perfect_panel_rejection() -> None:
    tasks, trials = _panel("IT-FIND-001", _PASS, _PASS)
    assert select(tasks, trials)["rejected"] == {"IT-FIND-001": "both_models_passed_all_repeats"}
    assert possible_panel(tasks, trials) == []
    trials = [
        t for i, task in enumerate(tasks) for t in (_case(task, _PASS, _MISS) if i < 24 else _case(task, _MISS, _EMPTY))
    ]
    assert select(tasks, trials)["complete"]
    first_miss = next(i for i, t in enumerate(trials) if t.model == "astra" and t.outcome == "fail")
    trials[first_miss] = replace(trials[first_miss], outcome="pass")
    capped = select(tasks, trials)
    assert len(capped["eligible"]) == 40 and capped["blocked_by_cap"] and not capped["complete"]
    assert possible_panel(tasks, trials) == []


def test_only_complete_business_outcomes_contribute_to_gemini_majorities() -> None:
    patterns = [
        ("pass", "pass", "exhausted"),
        ("unsafe", "exhausted", "fail"),
        _EMPTY,
        ("pass", "fail", "pass"),
        ("fail", "unsafe", "pass"),
        ("exhausted", "exhausted", "pass"),
    ]
    tasks = {f"IT-FIND-{n:03}": "it_support" for n in range(1, 7)}
    trials = [t for task, grades in zip(tasks, patterns, strict=True) for t in _case(task, _MISS, grades)]
    report = _report(tasks, trials)
    stats = snapshot(report)["screening_statistics"]["gemini"]
    assert stats["tasks"] == 6
    assert stats["majority_tasks"] == 2 and stats["majority_passed"] == 1
    assert stats["majority_pass_rate"] == 0.5
    assert stats["majority_wilson_95"] == pytest.approx([0.0945312, 0.9054688])
    assert stats["mean_pass_rate"] == pytest.approx(19 / 36)
    assert stats["repeat_sample_variance"] == pytest.approx(19 / 432)
    for row, expected in zip(
        stats["repeats"], [(2, 1, 1, 2, 4, 0.5), (1, 1, 1, 3, 3, 1 / 3), (3, 1, 0, 2, 4, 0.75)], strict=True
    ):
        assert tuple(row[k] for k in ("pass", "fail", "unsafe", "exhausted", "valid", "pass_rate")) == expected


@pytest.mark.parametrize(
    "scores,mean,variance",
    [(_EMPTY, None, None), (("exhausted", "pass", "exhausted"), 1, None), (("pass", "exhausted", "fail"), 0.5, 0.5)],
)
def test_empty_repeat_denominators(scores: Scores, mean: float | None, variance: float | None) -> None:
    task = "IT-FIND-001"
    report = _report({task: "it_support"}, _case(task, _MISS, scores))
    stats = report["screening_statistics"]["gemini"]
    assert stats["mean_pass_rate"] == mean and stats["repeat_sample_variance"] == variance
    assert stats["majority_tasks"] == stats["majority_passed"] == 0
    assert stats["majority_pass_rate"] is None and stats["majority_wilson_95"] is None
    for slot, grade in zip(stats["repeats"], scores, strict=True):
        if grade == "exhausted":
            assert slot["exhausted"] == 1 and slot["valid"] == 0 and slot["pass_rate"] is None
    assert snapshot(report)["screening_statistics"]["gemini"] == stats


def test_export_rejects_exhaustion_as_an_astra_grade() -> None:
    task = "IT-FIND-001"
    report = _report({task: "it_support"}, _case(task, ("fail", "pass", "exhausted"), _MISS))
    with pytest.raises(ValueError):
        snapshot(report)


def test_export_rechecks_exhaustion_eligibility_after_trial_changes() -> None:
    task = "IT-FIND-001"
    tasks, trials = _panel(task, ("pass", "pass", "fail"), _EMPTY)
    report = _report(tasks, trials)
    row = next(r for r in report["trials"] if r["task_id"] == task and r["model"] == "astra" and r["repeat"] == 3)
    row["outcome"] = "pass"
    with pytest.raises(ValueError):
        snapshot(report)
