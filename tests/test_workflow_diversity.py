"""Regression tests for workflow-level calibration without private evidence."""

from collections import Counter

import pytest

from arga_twins_benchmark.v2.cases import PREFIX
from arga_twins_benchmark.v2.discovery_snapshot import snapshot
from arga_twins_benchmark.v2.selection import DOMAINS, MODELS, REPEATS, Trial, select
from arga_twins_benchmark.v2.workflow_diversity import Pool, choose, family


def _trial_set(numbers: list[int]) -> tuple[dict[str, str], list[Trial]]:
    keys = {f"{PREFIX[d]}-FIND-{n:03}": d for d in DOMAINS for n in numbers}
    return keys, [
        Trial(k, m, i, "fail" if m == "astra" else "pass", f"{k}/{m}/{i}")
        for k in keys
        for m in MODELS
        for i in REPEATS
    ]


def test_relabeling_a_variant_does_not_add_another_family() -> None:
    for variants in ([203, 210, 219, 226, 235, 242, 243, 266], [19, 43, 51, 59], [99, 115, 129, 214], [196, 268]):
        assert len({family(f"{p}-FIND-{n:03}") for p in PREFIX.values() for n in variants}) == 1
    with pytest.raises(ValueError):
        family("IT-FIND-999")
    assert len({family(f"{p}-FIND-299") for p in PREFIX.values()}) == 5


def test_same_grades_different_workflows() -> None:
    keys, trials = _trial_set([203, 204, 205, 206, 207, 208, 209, 210])
    assert select(keys, trials)["complete"]
    blocked = select(keys, trials, diverse=True)
    assert not blocked["complete"] and not blocked["blocked_by_cap"]
    assert blocked["needed"] == dict.fromkeys(DOMAINS, 7)
    keys, trials = _trial_set([203, 205, 219, 235, 243, 275, 283, 291, 299, 307, 315, 323])
    result = select(keys, trials, diverse=True)
    assert result["complete"]
    assert len({(keys[k], family(k)) for k in result["selected"]}) == 40
    assert max(Counter(map(family, result["selected"])).values()) <= 5
    assert len(set(map(family, result["selected"]))) == 12
    result["references"] = {
        k: {"warehouse": {"subjects": 10000, "records": 2000000, "payload_bytes": 2**30}} for k in keys
    }
    assert snapshot(result)["counts"]["selected"] == 40
    result["selected"][-1] = "IT-FIND-205"
    with pytest.raises(ValueError, match="disagrees"):
        snapshot(result)


def test_keep_alternatives_when_repeat_budgets_differ() -> None:
    a = (1, 0, 0, 0)
    b = (0, 1, 0, 0)
    zero = (0, 0, 0, 0)
    one: Pool = [("IT-FIND-299", a), ("IT-FIND-300", b), ("IT-FIND-275", zero)]
    two: Pool = [("CRM-FIND-291", a), ("CRM-FIND-283", zero)]
    result = choose([one, two], 2, 1)
    assert result and "IT-FIND-300" in result and "IT-FIND-299" not in result
    assert choose([one, two], 2, 0) is None


def test_maximize_procedures_across_domains_even_if_local_order_prefers_another() -> None:
    zero = (0, 0, 0, 0)
    first: Pool = [("IT-FIND-275", zero), ("IT-FIND-129", zero)]
    second: Pool = [("DEV-FIND-275", zero)]
    assert choose([first, second], 1, 0) == ("IT-FIND-129", "DEV-FIND-275")
    first[1] = ("IT-FIND-129", (1, 0, 0, 0))
    assert choose([first, second], 1, 0) == ("IT-FIND-275", "DEV-FIND-275")


def test_perfect_astra_case_cannot_fill_a_gap_in_the_diverse_release() -> None:
    keys, trials = _trial_set([203, 275, 283, 291, 299, 307, 315, 323])
    target = "DEV-FIND-315"
    trials = [
        Trial(target, t.model, t.repeat, "pass" if t.model == "astra" else "fail", t.evidence)
        if t.task_id == target
        else t
        for t in trials
    ]
    result = select(keys, trials, diverse=True)
    assert result["rejected"][target] == "astra_passed_all_repeats"
    assert not result["complete"] and result["needed"]["developer"] == 1
