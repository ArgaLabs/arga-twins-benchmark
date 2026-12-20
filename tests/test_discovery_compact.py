"""Offline checks for compact discovery and isolation from earlier task families."""

import asyncio
import base64
from copy import deepcopy
from typing import Any
from unittest.mock import AsyncMock, Mock

from arga_twins_benchmark.v2.cases import canonical
from arga_twins_benchmark.v2.discovery_compact import SYSTEM, TOOL, CompactDiscoverySurface
from arga_twins_benchmark.v2.discovery_surface import HISTORY, SEARCH, DiscoverySurface
from arga_twins_benchmark.v2.discovery_surface import SYSTEM as OLD_SYSTEM
from arga_twins_benchmark.v2.discovery_surface import TOOL as OLD_TOOL


def test_handles_require_listing_and_survive_reordering_without_leaking_provider_ids() -> None:
    keys = ["provider-" + ch * 140 for ch in ("a", "b", "c")]
    messages = {keys[2]: "Third", keys[1]: "Second"}
    path = "/gmail/v1/users/me/messages"

    def gmail(request: dict[str, Any]) -> dict[str, Any]:
        assert request["provider"] == "gmail" and request["method"] == "GET"
        if request["path"] == path:
            return {"ok": True, "body": {"messages": [{"id": key} for key in messages]}}
        subject = messages[request["path"].removeprefix(path + "/")]
        payload = {
            "headers": [{"name": "Subject", "value": subject}, {"name": "From", "value": "editor@example.org"}],
            "body": {"data": base64.urlsafe_b64encode((subject + " note").encode()).decode()},
        }
        return {"ok": True, "body": {"payload": payload}}

    async def check() -> None:
        gateway = AsyncMock()
        gateway.execute.side_effect = gmail
        surface = CompactDiscoverySurface(gateway, Mock())
        read = {"operation": "gmail_read", "message_id": "m1"}
        listing = {"operation": "gmail_list"}
        # The runner's snapshot must not create a candidate handle.
        assert await surface.mailbox() == keys[1:]
        assert "error" in await surface.execute("provider_api", read)
        gateway.reset_mock()
        rows = await surface.execute("provider_api", listing)
        assert rows == [
            {"message_id": "m1", "subject": "Second", "from": "editor@example.org"},
            {"message_id": "m2", "subject": "Third", "from": "editor@example.org"},
        ]
        assert gateway.execute.await_count == 3
        assert (await surface.execute("provider_api", read))["body"] == "Second note"
        assert surface.actions[-2] == {"request": listing, "result": rows}
        assert surface.actions[-1]["request"] == read
        assert all(key not in canonical(surface.actions) for key in keys)
        assert (await surface.execute("provider_api", {**read, "channel": "other"}))["usage"] == SYSTEM
        assert "error" in await surface.execute("provider_api", {**read, "message_id": keys[1]})
        assert gateway.execute.await_count == 3

        del messages[keys[1]]
        messages[keys[0]] = "First"
        refreshed = await surface.execute("provider_api", listing)
        assert [(r["message_id"], r["subject"]) for r in refreshed] == [("m3", "First"), ("m2", "Third")]
        assert "error" in await surface.execute("provider_api", read)
        assert (await surface.execute("provider_api", {**read, "message_id": "m2"}))["body"] == "Third note"
        other = CompactDiscoverySurface(gateway, Mock())
        assert "error" in await other.execute("provider_api", read)
        assert (await other.execute("provider_api", listing))[0]["message_id"] == "m1"
        assert (await other.execute("provider_api", read))["body"] == "First note"
        legacy = DiscoverySurface(gateway, Mock())
        assert (await legacy.execute("provider_api", listing))[0]["message_id"] == keys[0]

    asyncio.run(check())


def test_history_default_uses_the_benchmark_clock_and_preserves_explicit_ranges() -> None:
    surface = CompactDiscoverySurface(Mock(), Mock())
    sql = AsyncMock(return_value=[{"total": 0, "rows": "[]"}])
    surface.sql = sql
    history = {"operation": "history", "subject_id": 987}
    default = {"subject_id": 987, "start": "2026-11-17", "end": "2026-12-14"}
    explicit = {"start": "2024-02-29", "end": "2024-02-29"}
    for args, filters, offset in (
        (history, default, 0),
        ({**history, "offset": 40}, default, 40),
        ({**history, **explicit}, {"subject_id": 987, **explicit}, 0),
    ):
        original = deepcopy(args)
        result = asyncio.run(surface.execute("provider_api", args))
        assert result == {"rows": [], "total": 0, "next_offset": None}
        sql.assert_awaited_with(HISTORY, canonical(filters), offset)
        assert surface.actions[-1] == {"request": original, "result": result}

    sql.reset_mock()
    for invalid in (
        {"start": "2026-01-01"},
        {"end": "2026-01-01"},
        {"start": "2026-02-30", "end": "2026-03-01"},
        {"start": "2026-03-03", "end": "2026-03-01"},
        {"offset": False},
    ):
        assert "error" in asyncio.run(surface.execute("provider_api", {**history, **invalid}))
    sql.assert_not_awaited()
    asyncio.run(surface.execute("provider_api", {"operation": "search", "start": explicit["start"]}))
    sql.assert_awaited_once_with(SEARCH, canonical({"start": explicit["start"]}), 0)
    legacy = DiscoverySurface(Mock(), Mock())
    assert asyncio.run(legacy.execute("provider_api", history))["usage"] == OLD_SYSTEM


def test_schema_and_docs_stay_separate_from_business_calls() -> None:
    schema = deepcopy(TOOL)
    for name in ("message_id", "start", "end"):
        assert schema["input_schema"]["properties"][name].pop("description")
    assert schema == OLD_TOOL
    assert "four weeks" in SYSTEM and "four weeks" not in OLD_SYSTEM
    assert "2026-" not in SYSTEM + canonical(TOOL)
    docs = Mock(trace_records=[], execute=AsyncMock(return_value={"content": "guide"}))
    s = CompactDiscoverySurface(Mock(), docs)
    args = {"provider": "gmail", "operation": "search"}
    assert asyncio.run(s.execute("provider_docs", args)) == {"content": "guide"}
    docs.execute.assert_awaited_once_with(args)
    assert not s.actions
