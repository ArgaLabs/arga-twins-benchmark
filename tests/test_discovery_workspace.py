"""The current workspace exposes search and short integer mail handles together."""

import asyncio
from unittest.mock import AsyncMock, Mock

from arga_twins_benchmark.v2.discovery_ledger import TOOL as LEDGER
from arga_twins_benchmark.v2.discovery_search import TOOL as SEARCH
from arga_twins_benchmark.v2.discovery_workspace import SYSTEM, TOOL, WorkspaceDiscoverySurface


def test_historical_descriptions_do_not_change() -> None:
    props = TOOL["input_schema"]["properties"]
    assert "slack_search" not in LEDGER["input_schema"]["properties"]["operation"]["enum"]
    assert "include_notes" not in SEARCH["input_schema"]["properties"]
    assert props["message_id"]["type"] == "integer"
    for operation in ("slack_search", "gmail_read", "history"):
        assert props["operation"]["enum"].count(operation) == 1
        assert operation + "(" in SYSTEM
    assert "include_notes" in SYSTEM and "integer message_id" in SYSTEM


def test_search_cache_and_other_operations_coexist() -> None:
    async def check() -> None:
        s = WorkspaceDiscoverySurface(Mock(), Mock())
        listing = AsyncMock(return_value={"desk": "desk"})
        s.channel_index = listing
        s.history = AsyncMock(return_value={"1": "Allocated in April"})
        s.mailbox = AsyncMock(return_value=["opaque-key"])
        s.email = AsyncMock(return_value={"subject": "Assignment", "body": "Read the log", "from": "a@example.org"})
        s.sql = AsyncMock(return_value=[{"total": 0, "rows": "[]"}])
        query = {"operation": "slack_search", "query": "APRIL"}
        assert (await s.execute("provider_api", query))["rows"] == [{"channel": "desk", "text": "Allocated in April"}]
        assert (await s.execute("provider_api", {"operation": "gmail_list"}))[0]["message_id"] == 1
        assert (await s.execute("provider_api", {"operation": "gmail_read", "message_id": 1}))["body"] == "Read the log"
        assert (await s.execute("provider_api", {"operation": "history", "subject_id": 123, "include_notes": True}))[
            "total"
        ] == 0
        assert (await s.execute("provider_api", query))["total"] == 1
        assert listing.await_count == 1
        s.sql = AsyncMock(return_value=[{"subject_id": 123, "decision": "review"}])
        await s.execute("provider_api", {"operation": "mark", "entries": [{"subject_id": 123, "decision": "review"}]})
        assert (await s.execute("provider_api", query))["total"] == 1
        assert listing.await_count == 2

    asyncio.run(check())
