"""Offline checks for ledger discovery and its compact-surface compatibility."""

import asyncio
from copy import deepcopy
from typing import Any
from unittest.mock import AsyncMock, Mock

from arga_twins_benchmark.v2.cases import canonical
from arga_twins_benchmark.v2.discovery_compact import TOOL as COMPACT_TOOL
from arga_twins_benchmark.v2.discovery_compact import CompactDiscoverySurface
from arga_twins_benchmark.v2.discovery_ledger import SYSTEM, TOOL, LedgerDiscoverySurface
from arga_twins_benchmark.v2.discovery_surface import HISTORY


def test_integers_reuse_session_handles_without_touching_snapshot_reads() -> None:
    async def check() -> None:
        s = LedgerDiscoverySurface(Mock(), Mock())
        inbox = AsyncMock(return_value=["opaque-a", "opaque-b"])
        first = {"from": "team@example.org", "subject": "First", "body": "One"}
        second = {**first, "subject": "Second", "body": "Two"}
        messages = {"opaque-a": first, "opaque-b": second}
        mail = AsyncMock(side_effect=messages.__getitem__)
        s.mailbox, s.email = inbox, mail
        listing = {"operation": "gmail_list"}
        read = {"operation": "gmail_read", "message_id": 2}
        assert await s.email("opaque-b") == second
        assert "error" in await s.execute("provider_api", read)
        mail.reset_mock()
        rows = await s.execute("provider_api", listing)
        assert rows == [
            {"message_id": 1, "from": first["from"], "subject": "First"},
            {"message_id": 2, "from": second["from"], "subject": "Second"},
        ]
        assert all(type(row["message_id"]) is int for row in rows)
        assert await s.execute("provider_api", read) == second
        assert s.actions[-2:] == [{"request": listing, "result": rows}, {"request": read, "result": second}]
        assert "opaque-" not in canonical(s.actions)
        inbox.return_value = ["opaque-b"]
        assert await s.execute("provider_api", listing) == rows[1:]
        for bad in (1, "m2", "2", True, 2.0, -1, 0, 3, None):
            assert (await s.execute("provider_api", {**read, "message_id": bad}))["usage"] == SYSTEM
        assert mail.await_count == 2
        messages["opaque-b"] = {**second, "body": "After"}
        assert (await s.email("opaque-b"))["body"] == "After"
        assert await s.execute("provider_api", read) == second

    asyncio.run(check())


def test_history_view_preserves_all_fields_except_optional_narrative() -> None:
    event: dict[str, Any] = {
        "subject_id": 83,
        "event_id": 83001,
        "occurred_on": "2026-11-21",
        "kind": "reversal",
        "units": -14,
        "reverses_event_id": 83000,
        "workstream": "Printing",
        "region": "East",
        "operator_name": "Sam Diaz",
        "reference": "ticket",
    }
    full = {**event, "narrative": "The local ledger was corrected."}
    raw = [{"total": 41, "rows": canonical([full])}]
    s = LedgerDiscoverySurface(Mock(), Mock())
    sql = AsyncMock(return_value=deepcopy(raw))
    s.sql = sql
    args = {"operation": "history", "subject_id": 83, "offset": 40}
    dates = {"start": "2026-11-17", "end": "2026-12-14"}
    for option in ({}, {"include_notes": False}, {"include_notes": True}):
        request = {**args, **option}
        original = deepcopy(request)
        result = asyncio.run(s.execute("provider_api", request))
        expected = {"total": 41, "next_offset": None, "rows": [full if option.get("include_notes") else event]}
        assert result == expected
        assert s.actions[-1] == {"request": original, "result": expected}
        sql.assert_awaited_with(HISTORY, canonical({"subject_id": 83, **dates}), 40)
    assert sql.return_value == raw
    assert "narrative" not in canonical(s.actions[:2])
    explicit = {"start": "2026-11-21", "end": "2026-11-21"}
    asyncio.run(s.execute("provider_api", {**args, **explicit, "include_notes": True}))
    sql.assert_awaited_with(HISTORY, canonical({"subject_id": 83, **explicit}), 40)
    compact = CompactDiscoverySurface(Mock(), Mock())
    compact.sql = sql
    assert asyncio.run(compact.execute("provider_api", args))["rows"] == [full]


def test_ledger_schema_rejects_invalid_flags_and_leaves_compact_unchanged() -> None:
    fields = TOOL["input_schema"]["properties"]
    old = COMPACT_TOOL["input_schema"]["properties"]
    assert fields["message_id"]["type"] == "integer" and old["message_id"]["type"] == "string"
    assert fields["include_notes"]["type"] == "boolean" and "include_notes" not in old
    assert fields["operation"] == old["operation"]
    assert "integer message_id" in SYSTEM and "include_notes" in SYSTEM
    gateway = AsyncMock()
    s = LedgerDiscoverySurface(gateway, Mock())
    for bad in (1, 0, "false", "true", None):
        request = {"operation": "history", "subject_id": 1, "include_notes": bad}
        assert asyncio.run(s.execute("provider_api", request))["usage"] == SYSTEM
    for op in ("search", "gmail_list", "slack_channels"):
        assert "error" in asyncio.run(s.execute("provider_api", {"operation": op, "include_notes": False}))
    gateway.execute.assert_not_awaited()
