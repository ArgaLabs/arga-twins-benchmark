from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace

import pytest

from arga_twins_benchmark.v2.selection import DOMAINS, Trial, select


def _candidates(per_domain: int = 8) -> dict[str, str]:
    return {f"{domain}-{i:03}": domain for domain in DOMAINS for i in range(per_domain)}


def _trials(tasks: dict[str, str], astra: dict[str, str], gemini: dict[str, str] | None = None) -> list[Trial]:
    return [
        Trial(task, model, r, "pass" if str(r) in passes.get(task, "") else "fail", f"{task}/{model}/{r}")
        for task in tasks
        for model, passes in (("astra", astra), ("gemini", gemini or {}))
        for r in (1, 2, 3)
    ]


def test_empty_and_unattempted_candidates_never_become_scores() -> None:
    report = select(_candidates(), [])
    assert not report["complete"]
    assert report["statistics"] == report["screening_statistics"] == {}
    assert report["eligible"] == report["selected"] == []
    assert report["rejected"] == {}
    assert report["needed"] == dict.fromkeys(DOMAINS, 8)
    assert len(report["unscored"]) == 40
    assert len(report["unscored"]["it_support-000"]) == 6


def test_balanced_cap_inclusive_and_all_evidence_retained() -> None:
    tasks = _candidates()
    trials = _trials(tasks, dict.fromkeys(list(tasks)[:24], "123"))
    trials[-1] = replace(trials[-1], outcome="unsafe")
    report = select(tasks, trials)
    assert report["complete"] and not report["blocked_by_cap"]
    assert len(set(report["selected"])) == 40
    assert Counter(tasks[t] for t in report["selected"]) == dict.fromkeys(DOMAINS, 8)
    assert len(report["trials"]) == 240
    assert json.loads(json.dumps(report, allow_nan=False)) == report
    stats = report["statistics"]["astra"]
    assert stats["ever_passed"] == stats["majority_passed"] == stats["all_repeats_passed"] == 24
    assert stats["mean_pass_rate"] == stats["majority_pass_rate"] == 0.6
    assert stats["repeat_sample_variance"] == 0
    low, high = stats["majority_wilson_95"]
    assert 0 < low < 0.6 < high < 1
    assert report["statistics"]["gemini"]["repeats"][2]["unsafe"] == 1


@pytest.mark.parametrize("patterns", [("1",), ("2",), ("3",), ("12", "23", "13")])
def test_over_cap_on_any_repeat_or_majority_blocks_selection(patterns: tuple[str, ...]) -> None:
    tasks = _candidates()
    astra = {task: patterns[i % len(patterns)] for i, task in enumerate(list(tasks)[:25])}
    report = select(tasks, _trials(tasks, astra))
    assert not report["complete"] and report["blocked_by_cap"]
    assert not any(report["needed"].values())
    assert report["selected"] == []
    assert report["statistics"] == {}
    assert report["screening_statistics"]["astra"]["ever_passed"] == 25


def test_balancing_can_revisit_an_early_domain_without_optimizing_scores() -> None:
    tasks = _candidates()
    ids = list(tasks)
    # The first 23 share all passes. Picking #24 consumes the last budget
    # on repeats 1 and 2. At least one of those is needed in the last domain.
    astra = dict.fromkeys(ids[:23], "123")
    astra[ids[23]] = "12"
    astra[ids[-1]] = "1"
    tasks["marketing-008"] = "marketing"
    tasks["marketing-009"] = "marketing"
    tasks["ecommerce-008"] = "ecommerce"
    astra["marketing-008"] = "3"
    astra["ecommerce-008"] = "2"
    trials = _trials(tasks, astra)
    report = select(tasks, trials)
    assert report["complete"]
    assert ids[23] not in report["selected"]
    assert "marketing-008" in report["selected"] and "marketing-009" not in report["selected"]
    assert ids[-1] in report["selected"] and "ecommerce-008" not in report["selected"]
    assert report == select(dict(reversed(tasks.items())), reversed(trials))
    stats = report["statistics"]["astra"]
    assert [r["pass"] for r in stats["repeats"]] == [24, 23, 24]
    assert stats["repeat_sample_variance"] > 0
    assert stats["majority_passed"] == 23 and stats["ever_passed"] == 25


def test_saturation_requires_two_perfect_models_and_replacement_in_same_domain() -> None:
    tasks = _candidates()
    first, second = list(tasks)[:2]
    tasks["developer-008"] = "developer"
    astra = {first: "123", second: "123"}
    gemini = {first: "123", second: "12"}
    report = select(tasks, _trials(tasks, astra, gemini))
    assert not report["complete"]
    assert report["rejected"] == {first: "both_models_passed_all_repeats"}
    assert second in report["eligible"]
    assert report["needed"]["it_support"] == 1
    tasks["it_support-008"] = "it_support"
    report = select(tasks, _trials(tasks, astra, gemini))
    assert report["complete"]
    assert first not in report["selected"] and second in report["selected"]
    assert report["screening_statistics"]["astra"]["tasks"] == 42
    assert report["statistics"]["astra"]["tasks"] == 40


@pytest.mark.parametrize("reason", ["terminal", "infra", "schema", "unrecognized", "missing_trial", "missing_evidence"])
def test_invalid_trial_excludes_whole_task_from_denominators(reason: str) -> None:
    tasks = _candidates()
    trials = _trials(tasks, {})
    if reason == "missing_trial":
        trials.pop(0)
    elif reason == "missing_evidence":
        trials[0] = replace(trials[0], evidence="  ")
    else:
        trials[0] = replace(trials[0], outcome=reason)
    report = select(tasks, trials)
    assert not report["complete"]
    assert not report["rejected"] and not report["blocked_by_cap"]
    assert report["unscored"] == {"it_support-000": {"astra/1": reason}}
    assert report["screening_statistics"]["astra"]["tasks"] == 39
    assert report["screening_statistics"]["gemini"]["tasks"] == 39


def test_ambiguous_trial_identities_cannot_be_selected() -> None:
    tasks = _candidates()
    trials = _trials(tasks, {})
    with pytest.raises(ValueError, match="Duplicate trial"):
        select(tasks, [*trials, trials[0]])
    with pytest.raises(ValueError, match="Reused evidence"):
        select(tasks, [trials[0], replace(trials[1], evidence=trials[0].evidence)])
    with pytest.raises(ValueError, match="Unknown task or baseline"):
        select(tasks, [replace(trials[0], model="older")])
    with pytest.raises(ValueError, match="Unknown task or baseline"):
        select(tasks, [replace(trials[0], task_id="elsewhere")])
    with pytest.raises(ValueError, match="Invalid repeat"):
        select(tasks, [replace(trials[0], repeat=4)])
    with pytest.raises(ValueError, match="Invalid candidate"):
        select({"candidate": "another_domain"}, [])


def test_large_surplus_with_identical_pass_patterns() -> None:
    tasks = _candidates(100)
    astra = {task: "123" for task in tasks if int(task[-3:]) < 92}
    report = select(tasks, _trials(tasks, astra))
    assert report["complete"]
    assert report["statistics"]["astra"]["ever_passed"] == 24
    assert set(report["selected"]) == {
        f"{domain}-{i:03}" for j, domain in enumerate(DOMAINS) for i in (range(8) if j < 3 else range(92, 100))
    }
