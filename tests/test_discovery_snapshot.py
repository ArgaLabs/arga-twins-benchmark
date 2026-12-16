"""Check export boundaries and denominators for partial and complete screens."""

import json
from typing import Any

import pytest

from arga_twins_benchmark.v2.cases import PREFIX
from arga_twins_benchmark.v2.discovery_snapshot import snapshot
from arga_twins_benchmark.v2.selection import MODELS, PER_DOMAIN, REPEATS, Trial, select

PRIVATE = "/private/receipts/secret"


def _summary(candidates: dict[str, str], trials: list[Trial]) -> dict[str, Any]:
    report = select(candidates, trials)
    report["references"] = {
        task: {
            "run": f"{PRIVATE}/{n}",
            "warehouse": {"records": 100 + n, "subjects": 10, "payload_bytes": 1000 + n, "rows": [PRIVATE]},
        }
        for n, task in enumerate(candidates)
    }
    return report


def _partial() -> dict[str, Any]:
    candidates = {f"IT-FIND-{i:03}": "it_support" for i in range(1, 7)}
    trials: list[Trial] = []
    for i, outcomes in enumerate(
        (
            ("pass", "fail", "unsafe"),
            ("pass", "pass", "pass"),
            ("fail", "fail", "pass"),
            ("terminal", "pass", "infra"),
            ("fail",),
        ),
        1,
    ):
        for repeat, grade in enumerate(outcomes, 1):
            trials.append(Trial(f"IT-FIND-{i:03}", "astra", repeat, grade, f"{PRIVATE}/astra/{i}/{repeat}"))
        if i <= 2:
            for repeat in REPEATS:
                trials.append(Trial(f"IT-FIND-{i:03}", "gemini", repeat, "pass", f"{PRIVATE}/gemini/{i}/{repeat}"))
    report = _summary(candidates, trials)
    del report["references"]["IT-FIND-006"]
    return report


def test_export_uses_only_allowlisted_fields_and_grades() -> None:
    summary = _partial()
    expected = summary["screening_statistics"]["astra"]["repeat_sample_variance"]
    summary["screening_statistics"]["astra"]["repeat_sample_variance"] = PRIVATE
    summary["trials"][0]["invocation"] = {"final_text": PRIVATE}
    summary["criteria"]["credential"] = PRIVATE
    summary[PRIVATE] = {"run_id": PRIVATE}
    out = snapshot(summary)
    assert PRIVATE not in json.dumps(out, allow_nan=False)
    assert out["screening_statistics"]["astra"]["repeat_sample_variance"] == expected
    assert out["screening_statistics"]["astra"]["tasks"] == 2
    assert out["counts"] == {
        "candidates": 6,
        "references": 5,
        "trials": 19,
        "complete_screens": 2,
        "eligible": 1,
        "selected": 0,
        "rejected": 1,
        "unscored": 4,
    }
    assert out["warehouse"]["records"] == {"min": 100, "max": 104}
    assert out["warehouse"]["payload_bytes"] == {"min": 1000, "max": 1004}
    assert out["cases"]["IT-FIND-002"]["status"] == "both_models_passed_all_repeats"
    assert out["cases"]["IT-FIND-005"]["grades"] == {"astra": ["fail", None, None]}
    assert "IT-FIND-006" not in out["cases"]


def test_majority_and_rate_denominators_exclude_unusable_slots() -> None:
    astra = snapshot(_partial())["models"]["astra"]
    assert astra["first_repeat"]["pass_rate"] == 2 / 4
    assert astra["all_trials"]["observed"] == 13
    assert astra["all_trials"]["valid"] == 11
    assert astra["all_trials"]["pass_rate"] == 6 / 11
    assert astra["complete_repeats"]["tasks"] == 3
    assert astra["complete_repeats"]["majority_misses"] == 2
    assert astra["complete_repeats"]["all_trials"]["pass_rate"] == 5 / 9
    empty = snapshot(_summary({}, []))
    assert empty["warehouse"] == {}
    assert empty["models"]["astra"]["first_repeat"]["pass_rate"] is None
    assert empty["models"]["gemini"]["all_trials"]["pass_rate"] is None


def test_complete_panel_keeps_selector_constraints_and_statistics() -> None:
    candidates = {f"{prefix}-FIND-{i:03}": d for d, prefix in PREFIX.items() for i in range(1, PER_DOMAIN + 1)}
    trials = [
        Trial(task, model, r, "pass" if model == "gemini" else "fail", f"{PRIVATE}/{task}/{model}/{r}")
        for task in candidates
        for model in MODELS
        for r in REPEATS
    ]
    summary = _summary(candidates, trials)
    out = snapshot(summary)
    assert out["complete"] and out["counts"]["selected"] == 40
    assert out["criteria"]["astra_max_per_repeat_and_majority"] == 24
    assert out["selected_statistics"] == summary["statistics"]
    assert {row["status"] for row in out["cases"].values()} == {"selected"}


@pytest.mark.parametrize(
    "field", ["task_id", "model", "outcome", "repeat", "warehouse", "case", "selected", "criteria"]
)
def test_fail_closed_for_invalid_fields(field: str) -> None:
    summary = _partial()
    if field == "warehouse":
        summary["references"]["IT-FIND-001"]["warehouse"]["subjects"] = PRIVATE
    elif field == "case":
        summary["candidates"][PRIVATE] = "it_support"
    elif field == "selected":
        summary["selected"].append(PRIVATE)
    elif field == "criteria":
        summary["criteria"]["per_domain"] = PRIVATE
    else:
        summary["trials"][0][field] = PRIVATE
    with pytest.raises(ValueError) as exc:
        snapshot(summary)
    assert PRIVATE not in str(exc.value)
