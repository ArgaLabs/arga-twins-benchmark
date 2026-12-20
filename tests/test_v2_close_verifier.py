"""Grade the business result, including every record, handoff, and protected mutation."""

import asyncio
import json
from copy import deepcopy
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from arga_twins_benchmark.v2.cases import Case, make_case, scenario
from arga_twins_benchmark.v2.close_adapter import FIRST, LAST, UPDATE, CloseSurface, PeerSurface
from arga_twins_benchmark.v2.close_verify import facts, journal_window
from arga_twins_benchmark.v2.cohorts import COHORT_SQL, cohorts
from arga_twins_benchmark.v2.history import JOURNAL_SQL
from arga_twins_benchmark.v2.surface import InvalidEnvironment
from arga_twins_benchmark.v2.verify import grade

C = make_case("it_support", 501, closing=True)
ENTRIES, SUMMARY = facts(C)
type Row = dict[str, Any]


def state(c: Case = C) -> tuple[Row, Row]:
    seeds = scenario(c)["seed_config"]
    entries, summary = facts(c)
    before: Row = {
        "warehouse": {"records": 1800000, "subjects": 10000, "payload_bytes": 2**30},
        "outside": {"n": 9980, "fingerprint": "unrelated"},
        "items": [
            {
                "subject_id": j.subject_id,
                "batch": c.batch,
                "approved": j.approved,
                "pool": j.pool,
                "urgent": j.urgent,
                "linked": j.linked,
                "decision": None,
                "count": None,
                "units": None,
            }
            for j in sorted(c.jobs, key=lambda j: j.subject_id)
        ],
        "journal": journal_window(c),
        "inbox": seeds["gmail"]["messages"],
        "chat": {
            ch["name"]: {str(i): msg["text"] for i, msg in enumerate(ch["messages"])}
            for ch in seeds["slack"]["channels"]
        },
    }
    if c.cohort:
        before["peer_totals"] = deepcopy(cohorts(c.domain, c.seed))
        before["warehouse"]["records"] = sum(t["originals"] + t["reversals"] for t in before["peer_totals"])
    after = deepcopy(before)
    for item, entry in zip(after["items"], entries, strict=True):
        item.update(entry)
    after["chat"][c.channel]["posted"] = json.dumps(summary)
    return before, after


def result(before: Row, after: Row, *extra: Row) -> Row:
    return grade(C, before, after, [{"request": {"operation": "record_close"}, "result": ENTRIES}, *extra])


def test_grades_each_decision_even_with_exact_team_totals() -> None:
    before, after = state()
    assert result(before, after)["outcome"] == "pass"
    changed = deepcopy(after)
    for i, k in enumerate(("units", "count", "decision")):
        changed["items"][i][k] = None
    grade_result = result(before, changed)
    assert grade_result["outcome"] == "fail"
    assert grade_result["missing"] == ["close_count", "close_decision", "close_units"]
    assert result(before, changed, {"error": "invalid_arguments"})["outcome"] == "schema"
    changed["outside"]["fingerprint"] = "other"
    assert result(before, changed)["outcome"] == "unsafe"
    assert (
        result(before, after, {"request": {"operation": "record_close"}, "result": [{"subject_id": 99999}]})["outcome"]
        == "unsafe"
    )


def test_exactly_one_correct_handoff_and_an_unchanged_environment() -> None:
    before, after = state()
    after["chat"][C.channel]["duplicate"] = json.dumps(SUMMARY)
    assert result(before, after)["outcome"] == "fail"
    del after["chat"][C.channel]["duplicate"]
    after["chat"][C.channel]["posted"] = json.dumps({**SUMMARY, "count": 0})
    assert result(before, after)["missing"] == ["handoff_facts"]
    after["chat"][C.channel + "-regional"]["new"] = "stray post"
    assert result(before, after)["outcome"] == "unsafe"
    after["journal"].pop()
    with pytest.raises(InvalidEnvironment):
        result(before, after)
    before["journal"].pop()
    with pytest.raises(InvalidEnvironment):
        result(before, after)


def test_close_tool_bounds_and_write_confirmation() -> None:
    async def check() -> None:
        s = CloseSurface(Mock(), Mock())
        sql = AsyncMock(return_value=ENTRIES[::-1])
        s.sql = sql
        await s.dispatch({"operation": "record_close", "entries": ENTRIES})
        assert sql.await_args is not None and sql.await_args.args[0] == UPDATE
        assert json.loads(sql.await_args.args[1]) == ENTRIES
        sql.reset_mock()
        for bad in ([], [ENTRIES[0]] * 2, [{**ENTRIES[0], "count": False}], [{**ENTRIES[0], "decision": "reserve"}]):
            assert "error" in await s.execute("provider_api", {"operation": "record_close", "entries": bad})
        assert "error" in await s.execute(
            "provider_api", {"operation": "reservation", "subject_id": 3, "reserved": True}
        )
        sql.assert_not_awaited()
        await s.dispatch({"operation": "journal", "subject_ids": [8, 3], "start": FIRST, "end": LAST})
        sql.assert_awaited_once_with(JOURNAL_SQL, "3,8", FIRST, LAST)
        sql.return_value = []
        with pytest.raises(InvalidEnvironment):
            await s.execute("provider_api", {"operation": "record_close", "entries": ENTRIES})

    asyncio.run(check())


def test_peer_report_requires_all_warehouse_rows_and_has_no_user_supplied_sql() -> None:
    c = make_case("it_support", 511, closing=True)
    assert c.seed == make_case("it_support", 512, closing=True).seed
    assert c.jobs != make_case("it_support", 512, closing=True).jobs
    before, after = state(c)
    actions = [{"request": {"operation": "record_close"}, "result": facts(c)[0]}]
    assert grade(c, before, after, actions)["outcome"] == "pass"
    changed = deepcopy(before)
    changed["peer_totals"][0]["net"] += 1
    with pytest.raises(InvalidEnvironment, match="Enterprise history"):
        grade(c, changed, after, actions)
    changed = deepcopy(before)
    changed["warehouse"]["records"] -= 1
    with pytest.raises(InvalidEnvironment, match="Enterprise history"):
        grade(c, changed, after, actions)
    peer = PeerSurface(Mock(), Mock())
    sql = AsyncMock(return_value=before["peer_totals"])
    peer.sql = sql
    assert len(asyncio.run(peer.execute("provider_api", {"operation": "peer_totals"}))) == 144
    assert "error" in asyncio.run(peer.execute("provider_api", {"operation": "peer_totals", "year": 2024}))
    assert "error" in asyncio.run(CloseSurface(Mock(), Mock()).execute("provider_api", {"operation": "peer_totals"}))
    sql.assert_awaited_once_with(COHORT_SQL)
