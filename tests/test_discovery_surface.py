"""Exercise candidate discovery through the provider gateway and optional disposable PostgreSQL."""

import asyncio
import base64
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from arga_twins_benchmark.providers import ProviderGateway
from arga_twins_benchmark.v2.cases import canonical
from arga_twins_benchmark.v2.discovery_surface import HISTORY, MARK, SEARCH, SYSTEM, TOOL, DiscoverySurface
from arga_twins_benchmark.v2.surface import QUERY_PATH, InvalidEnvironment

SUMMARY = {"channel": "#desk", "advance": [10000, 1], "review": [], "advance_total": 7, "review_total": 0}


def test_company_reads_and_summary_use_provider_endpoints() -> None:
    phase = "baseline"
    inbox = "/gmail/v1/users/me/messages"
    expected_text = canonical({"advance": [1, 10000], "review": [], "advance_total": 7, "review_total": 0})

    def respond(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == inbox:
            return httpx.Response(200, json={"messages": [{"id": "b"}, {"id": "a"}]})
        if path in (inbox + "/a", inbox + "/b"):
            payload = {
                "headers": [{"name": "From", "value": "desk@example.org"}, {"name": "Subject", "value": path[-1]}],
                "body": {"data": base64.urlsafe_b64encode(phase.encode()).decode()},
            }
            return httpx.Response(200, json={"payload": payload})
        if path == "/api/conversations.list":
            return httpx.Response(200, json={"ok": True, "channels": [{"name": "desk", "id": "D"}]})
        if path == "/api/conversations.history":
            assert request.url.params["channel"] == "D"
            return httpx.Response(200, json={"ok": True, "messages": [{"ts": "earlier", "text": "memo"}]})
        assert path == "/api/chat.postMessage" and request.method == "POST"
        assert json.loads(request.content) == {
            "channel": "D",
            "text": expected_text,
            "unfurl_media": False,
            "unfurl_links": False,
        }
        return httpx.Response(200, json={"ok": True, "ts": "receipt"})

    async def check() -> None:
        nonlocal phase
        access = {name: {"base_url": f"https://{name}.example.org"} for name in ("gmail", "slack")}
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            gateway = ProviderGateway(access, client=client)
            surface = DiscoverySurface(gateway, Mock())
            assert (await surface.email("a"))["body"] == "baseline"
            gateway.clear_trace_records()
            phase = "candidate"
            assert await surface.execute("provider_api", {"operation": "gmail_list"}) == [
                {"message_id": key, "from": "desk@example.org", "subject": key} for key in ("a", "b")
            ]
            assert len(gateway.trace_records) == 3
            message = await surface.execute("provider_api", {"operation": "gmail_read", "message_id": "a"})
            assert message["body"] == "candidate" and len(gateway.trace_records) == 3
            phase = "after"
            assert (await surface.email("a"))["body"] == "after"
            assert await surface.execute("provider_api", {"operation": "slack_channels"}) == ["desk"]
            assert await surface.execute("provider_api", {"operation": "slack_history", "channel": "desk"}) == ["memo"]
            action = {"operation": "post_summary", **SUMMARY}
            result = await surface.execute("provider_api", action)
            assert result == {"channel": "desk", "ts": "receipt"}
            assert surface.actions[-1] == {"request": action, "result": result}

    asyncio.run(check())


def test_register_queries_are_bound_and_writes_are_confirmed() -> None:
    filters = {"organization": "50%_'s", "start": "2026-10-01"}
    dates = {"start": "2026-10-01", "end": "2026-10-01"}
    changes = [{"subject_id": 1, "decision": "advance"}, {"subject_id": 10000, "decision": None}]
    events = [{"subject_id": 1, "occurred_on": "2026-10-01", "event_id": 5}]
    records = [{"subject_id": i} for i in range(1, 42)]

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if request.url.path == QUERY_PATH:
            assert body == {"query": MARK, "parameters": [canonical(changes)]}
            return httpx.Response(200, json=changes[::-1])
        assert request.url.path == QUERY_PATH + "/read-only"
        params, offset = body["parameters"]
        if body["query"] == SEARCH:
            assert json.loads(params) == filters
            rows = records
        else:
            assert body["query"] == HISTORY and json.loads(params) == {**dates, "subject_id": 1}
            rows = events
        return httpx.Response(200, json=[{"total": len(rows), "rows": canonical(rows[offset : offset + 40])}])

    async def check() -> None:
        access = {"supabase": {"base_url": "https://supabase.example.org"}}
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            s = DiscoverySurface(ProviderGateway(access, client=client), Mock())
            first = await s.execute("provider_api", {"operation": "search", **filters})
            assert first == {"rows": records[:40], "total": 41, "next_offset": 40}
            for offset in (first["next_offset"], 50):
                page = await s.execute("provider_api", {"operation": "search", **filters, "offset": offset})
                assert page == {"rows": records[offset:], "total": 41, "next_offset": None}
            history = await s.execute("provider_api", {"operation": "history", "subject_id": 1, **dates})
            assert history == {"rows": events, "total": 1, "next_offset": None}
            args = {"operation": "mark", "entries": [{"subject_id": 10000, "decision": "clear"}, changes[0]]}
            assert await s.execute("provider_api", args) == changes
            assert s.actions[-1] == {"request": args, "result": changes}

    asyncio.run(check())


def test_reject_invalid_operations_and_malformed_provider_responses() -> None:
    gateway = AsyncMock()
    s = DiscoverySurface(gateway, Mock())
    entry = {"subject_id": 5, "decision": "review"}
    assert "batch" not in SYSTEM + canonical(TOOL)
    invalid: list[dict[str, Any]] = [
        {"operation": "search", "query": "SELECT * FROM register"},
        {"operation": "register", "batch": "any"},
        {"operation": "search", "subject_id": 1},
        {"operation": "search", "offset": True},
        {"operation": "search", "start": "2026-02-29"},
        {"operation": "search", "end": "2026-02-20", "start": "2026-02-21"},
        {"operation": "history", "subject_id": 1},
        {"operation": "history", "subject_id": 0, "start": "2026-02-21", "end": "2026-02-21"},
        {"operation": "mark", "entries": []},
        {"operation": "mark", "entries": [entry, entry]},
        {"operation": "mark", "entries": [{**entry, "subject_id": True}]},
        {"operation": "mark", "entries": [{**entry, "subject_id": 10001}]},
        {"operation": "mark", "entries": [{**entry, "state": "done"}]},
        {"operation": "mark", "entries": [{**entry, "decision": None}]},
        {"operation": "post_summary", **SUMMARY, "advance_total": 1.5},
        {"operation": "post_summary", **SUMMARY, "review": [False]},
        {"operation": "post_summary", **SUMMARY, "text": "free text"},
    ]
    for args in invalid:
        assert asyncio.run(s.execute("provider_api", args))["usage"] == SYSTEM
    gateway.execute.assert_not_awaited()
    assert all(a["error"] == "invalid_arguments" and "result" not in a for a in s.actions)

    s.sql = AsyncMock(return_value=[{"total": 1, "rows": "[]"}])
    with pytest.raises(InvalidEnvironment):
        asyncio.run(s.execute("provider_api", {"operation": "search"}))
    s.sql = AsyncMock(return_value=[{**entry, "decision": "advance"}])
    with pytest.raises(InvalidEnvironment):
        asyncio.run(s.execute("provider_api", {"operation": "mark", "entries": [entry]}))
    assert "result" not in s.actions[-1]


@pytest.mark.skipif(not os.getenv("ARGABENCH_POSTGRES_BIN"), reason="requires disposable PostgreSQL")
def test_discovery_sql() -> None:
    binaries = Path(os.environ["ARGABENCH_POSTGRES_BIN"]).resolve()

    def run(command: str, *args: str, sql: str = "") -> str:
        return subprocess.run(
            [str(binaries / command), *args],
            input=sql,
            text=True,
            stdout=subprocess.PIPE,
            check=True,
            env={k: v for k, v in os.environ.items() if not k.startswith("PG")},
        ).stdout

    filters: dict[str, Any] = {
        "organization": "c%_",
        "branch": "EST",
        "owner": "AY",
        "category": "SK",
        "state": "pen",
        "start": "2026-01-01",
        "end": "2026-01-02",
    }
    sql = f"""
    CREATE TABLE register(subject_id int PRIMARY KEY, organization text, branch text, owner text,
        category text, opened date, amount int, state text, decision text);
    INSERT INTO register
        SELECT i, CASE WHEN i = 42 THEN 'ACME' ELSE 'AC%_ME' END, 'West', 'Jay', 'Task',
            DATE '2026-01-01' + (i % 2), i, 'Open', NULL FROM generate_series(1,42) i;
    CREATE TABLE history(subject_id int, occurred_on date, kind text, units int, event_id bigint,
        reverses_event_id bigint, workstream text, region text, operator_name text, reference text, narrative text);
    INSERT INTO history(subject_id, occurred_on, event_id) VALUES
        (1,'2026-01-01',2),(1,'2026-01-01',1),(2,'2026-01-01',3),(1,'2026-01-03',4);
    PREPARE lookup(jsonb,int) AS SELECT row_to_json(x) FROM ({SEARCH}) x;
    PREPARE log(jsonb,int) AS SELECT row_to_json(x) FROM ({HISTORY}) x;
    PREPARE mark(jsonb) AS WITH changed AS ({MARK}) SELECT json_agg(changed) FROM changed;
    EXECUTE lookup('{{}}', 0);
    EXECUTE lookup('{canonical(filters)}', 40);
    EXECUTE lookup('{canonical(filters)}', 41);
    EXECUTE lookup('{canonical({**filters, "branch": "East"})}', 0);
    EXECUTE log('{{"subject_id":1,"start":"2026-01-01","end":"2026-01-01"}}', 0);
    EXECUTE mark('[{{"subject_id":1,"decision":"review"}}]');
    EXECUTE mark('[{{"subject_id":1,"decision":null}}]');
    """
    with tempfile.TemporaryDirectory(prefix="discovery-", dir="/tmp") as socket:
        data = str(Path(socket) / "data")
        run("initdb", "--no-sync", "--no-locale", "--encoding=UTF8", "-D", data)
        run("pg_ctl", "-D", data, "-o", f"-c listen_addresses='' -k {socket}", "-l", socket + "/log", "-w", "start")
        try:
            output = run("psql", "-X", "-Aqt", "-h", socket, "-d", "postgres", "-v", "ON_ERROR_STOP=1", sql=sql)
        finally:
            run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")
    first, last, past, empty, events, changed, cleared = [json.loads(line) for line in output.splitlines()]
    assert first["total"] == 42 and [r["subject_id"] for r in json.loads(first["rows"])] == list(range(1, 41))
    assert last["total"] == 41 and [r["subject_id"] for r in json.loads(last["rows"])] == [41]
    assert past == {"total": 41, "rows": "[]"} and empty == {"total": 0, "rows": "[]"}
    assert [r["event_id"] for r in json.loads(events["rows"])] == [1, 2]
    assert changed == [{"subject_id": 1, "decision": "review"}]
    assert cleared == [{"subject_id": 1, "decision": None}]
