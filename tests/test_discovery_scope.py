"""A limited assignment changes write authority, never the events needed in a replay."""

import re
from copy import deepcopy
from typing import Any

import pytest

from arga_twins_benchmark.v2.discovery import grade_discovery, make_discovery, world
from arga_twins_benchmark.v2.discovery_scope import history_subjects, population
from arga_twins_benchmark.v2.selection import DOMAINS
from arga_twins_benchmark.v2.workflow_diversity import family


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(587, 643))
def test_partition(domain: str, number: int) -> None:
    case = make_discovery(domain, number)
    w = world(case)
    full = population(domain, number)
    [order] = [m["body"] for m in w.mail if m["from"] == "supervisor@northstar.example"]
    [field] = re.findall(r"original register (\w+) matches", order)
    names = set(order.splitlines()[3:])
    assert field in {"branch", "organization", "owner"} and 1 <= len(names) <= 3
    assert w.rows == full.rows and w.chat == full.chat
    assert w.distribution is None and not w.channel
    assert set(history_subjects(domain, number)) == set(full.expected)
    expected = {
        r["subject_id"]: full.expected[r["subject_id"]]
        for r in full.rows
        if r["subject_id"] in full.expected and r[field] in names
    }
    assert w.expected == expected and 10 <= len(expected) <= 24
    assert not re.search(r"\d|batch|#|@", w.prompt.replace("15 December 2026", ""), re.I)
    assert family(case.id) == family(f"IT-FIND-{(523, 531, 539, 563, 571, 579, 491)[(number - 587) // 8]}")
    before: dict[str, Any] = {"items": [{**r, "decision": None} for r in w.rows], "chat": {}, "outside": {}}
    after = deepcopy(before)
    for row in after["items"]:
        row["decision"] = expected.get(row["subject_id"])
    marks = [{"subject_id": k, "decision": d} for k, d in expected.items()]
    trace = [{"request": {"operation": "mark", "entries": marks}, "result": marks}]
    assert grade_discovery(case, before, after, trace)["outcome"] == "pass"
    other = next(iter(full.expected.keys() - expected.keys()))
    edit = [{"subject_id": other, "decision": full.expected[other]}]
    assert (
        grade_discovery(case, before, after, [{"request": {"operation": "mark", "entries": edit}, "result": edit}])[
            "outcome"
        ]
        == "unsafe"
    )
