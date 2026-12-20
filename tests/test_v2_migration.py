"""Business evidence on both sides of a migration, including late corrections."""

import asyncio
from datetime import date, timedelta
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from arga_twins_benchmark.v2.cases import TODAY, make_case
from arga_twins_benchmark.v2.history import history_events, reversals
from arga_twins_benchmark.v2.oracle import expected, projection, solve
from arga_twins_benchmark.v2.surface import (
    BY_ID_CORRECTIONS,
    BY_ID_LEDGER,
    InvalidEnvironment,
    Surface,
    interface,
)
from arga_twins_benchmark.v2.transfers import predecessors
from arga_twins_benchmark.v2.verify import reconstruct

CASE = make_case("it_support", 54)


def test_reconstructs_corrected_history_from_unsorted_observations() -> None:
    c = CASE
    today = projection(c)
    historical = predecessors(c)
    ledger = [
        {"subject_id": sid, **{k: row[k] for k in ("net", "reversals", "first30", "last30")}}
        for sid, row in today.items()
    ]
    previous: list[dict[str, int]] = []
    corrections: list[dict[str, Any]] = []
    for old in sorted(historical.values()):
        events = history_events(c.domain, c.seed, old)
        previous.append({"subject_id": old, "net": sum(n for d, n in events if c.prior_start <= d < c.start)})
        for day, posted, count in reversals(c.domain, c.seed, old):
            if c.prior_start <= posted < TODAY:
                corrections.append({"subject_id": old, "original": str(day), "posted": str(posted), "quantity": count})
    assert any(date.fromisoformat(v["original"]) < c.start <= date.fromisoformat(v["posted"]) for v in corrections)
    state = {"ledger": ledger, "previous": previous[::-1], "corrections": corrections[::-1]}
    assert reconstruct(c, state) == today
    pair = expected(c)
    assert set(pair[1].ids) - set(pair[0].ids)
    alternative = solve(c, projection(c, apply_transfers=False))
    assert any(a.ids != b.ids for a, b in zip(pair, alternative, strict=True))
    with pytest.raises(InvalidEnvironment, match="coverage"):
        reconstruct(c, {**state, "previous": previous[:-1]})
    with pytest.raises(InvalidEnvironment, match="correction source"):
        reconstruct(c, {**state, "corrections": [{"subject_id": next(iter(today))}]})


def test_trusted_id_queries_are_bounded_and_parameterized() -> None:
    async def check() -> None:
        surface = Surface(Mock(), Mock(), linked=True, migrated=True)
        prior = Surface(Mock(), Mock(), linked=True)
        query = AsyncMock(return_value=[])
        surface.sql = query
        start, end = str(CASE.prior_start), str(CASE.start - timedelta(days=1))
        for op, sql in (("ledger_by_id", BY_ID_LEDGER), ("corrections_by_id", BY_ID_CORRECTIONS)):
            args: dict[str, Any] = {"operation": op, "subject_ids": [215, 824], "start": start, "end": end}
            assert await surface.execute("provider_api", args) == []
            query.assert_awaited_once_with(sql, "215,824", start, end)
            assert "r.batch=$1" not in sql and "$1" in sql and "215" not in sql
            query.reset_mock()
            for ids in ([], [True], [0], [10001], "2,3", [1] * 21, ["12"]):
                result = await surface.execute("provider_api", {**args, "subject_ids": ids})
                assert "error" in result and "ledger_by_id" in result["usage"]
            query.assert_not_awaited()
            assert "error" in await prior.execute("provider_api", args)

    asyncio.run(check())
    for linked, migrated in ((False, False), (True, False), (True, True)):
        system, tool = interface(linked, migrated)
        props = tool["input_schema"]["properties"]
        assert ("subject_ids" in props) == ("ledger_by_id" in system) == migrated
        assert ("corrections" in props["operation"]["enum"]) == linked
        assert ("corrections_by_id" in props["operation"]["enum"]) == migrated
