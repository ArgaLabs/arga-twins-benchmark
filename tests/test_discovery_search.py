"""Offline provider checks for the Slack search discovery family."""

import asyncio
import json
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from arga_twins_benchmark.v2.discovery_compact import TOOL as COMPACT_TOOL
from arga_twins_benchmark.v2.discovery_compact import CompactDiscoverySurface
from arga_twins_benchmark.v2.discovery_search import SYSTEM, TOOL, SearchDiscoverySurface
from arga_twins_benchmark.v2.surface import InvalidEnvironment


class Slack:
    def __init__(self, posts: dict[str, list[str]]):
        self.posts = posts
        self.listings = self.reads = self.active = self.peak = 0
        self.incomplete = False

    async def request(self, request: dict[str, Any]) -> dict[str, Any]:
        assert request["provider"] == "slack"
        path = request["path"]
        body: dict[str, Any] = {"ok": True}
        if path == "/api/conversations.list":
            self.listings += 1
            body["channels"] = [{"id": "private-" + key, "name": key} for key in self.posts]
        elif path == "/api/conversations.history":
            self.active += 1
            self.peak = max(self.peak, self.active)
            await asyncio.sleep(0)
            self.active -= 1
            self.reads += 1
            channel = request["query"]["channel"].removeprefix("private-")
            body["has_more"] = self.incomplete
            body["messages"] = [
                {"text": text, "ts": f"private-{i}", "permalink": "https://private.example.org"}
                for i, text in enumerate(self.posts[channel])
            ]
        else:
            assert path == "/api/chat.postMessage"
            post = request["body"]
            self.posts[post["channel"].removeprefix("private-")].append(post["text"])
            body["ts"] = "receipt"
        return {"ok": True, "body": body}

    def surface(self) -> SearchDiscoverySurface:
        return SearchDiscoverySurface(Mock(execute=AsyncMock(side_effect=self.request)), Mock())


async def search(s: SearchDiscoverySurface, query: str, **params: Any) -> dict[str, Any]:
    return await s.execute("provider_api", {"operation": "slack_search", "query": query, **params})


def test_literal_matching_pagination_and_concurrent_searches() -> None:
    messages = [f"Item {i:02}" for i in reversed(range(30))]
    posts = {
        "z-item": ["none", "Item 01"],
        "alpha": [*messages, "Straße [%_]", "Straße [%_]"],
        **{f"desk-{i}": ["other"] for i in range(6)},
    }

    async def check() -> None:
        slack = Slack(posts)
        surface = slack.surface()
        first, second = await asyncio.gather(search(surface, "ITEM"), search(surface, "item", offset=30))
        assert first == {
            "rows": [{"channel": "alpha", "text": text} for text in sorted(messages)],
            "total": 32,
            "next_offset": 30,
        }
        assert second == {
            "rows": [{"channel": "z-item", "text": text} for text in ("Item 01", "none")],
            "total": 32,
            "next_offset": None,
        }
        assert await search(surface, "item", offset=32) == {"rows": [], "total": 32, "next_offset": None}
        assert (await search(surface, "item", channel="#ALPHA"))["total"] == 30
        assert (await search(surface, "item", channel="alpha"))["next_offset"] is None
        assert (await search(surface, "item", channel="alp"))["rows"] == []
        assert (await search(surface, "STRASSE [%_]"))["rows"] == [{"channel": "alpha", "text": "Straße [%_]"}] * 2
        assert (await search(surface, ".*"))["total"] == 0
        assert slack.listings == 1 and slack.reads == len(posts) and slack.peak == 4
        assert "private-" not in json.dumps(surface.actions)
        reversed_posts = {key: list(reversed(value)) for key, value in reversed(posts.items())}
        assert await search(Slack(reversed_posts).surface(), "item") == first

    asyncio.run(check())


def test_candidate_cache_excludes_snapshots_and_refreshes_after_writes() -> None:
    async def check() -> None:
        slack = Slack({"desk": ["before"]})
        s = slack.surface()
        assert list((await s.history("desk")).values()) == ["before"]
        slack.posts["desk"] = ["during"]
        assert (await search(s, "during"))["total"] == 1
        assert slack.listings == 2 and slack.reads == 2
        slack.posts["desk"] = ["later"]
        assert (await search(s, "later"))["total"] == 0
        assert (await search(slack.surface(), "later"))["total"] == 1
        assert await s.execute("provider_api", {"operation": "slack_history", "channel": "desk"}) == ["later"]
        post = {
            "operation": "post_summary",
            "channel": "desk",
            "advance": [1],
            "review": [],
            "advance_total": 5,
            "review_total": 0,
        }
        assert (await s.execute("provider_api", post))["ts"] == "receipt"
        assert (await search(s, "advance_total"))["total"] == 1
        assert (await search(s, "later"))["total"] == 1
        entry = {"subject_id": 1, "decision": "advance"}
        s.sql = AsyncMock(return_value=[entry])
        await s.execute("provider_api", {"operation": "mark", "entries": [entry]})
        slack.posts["desk"].append("updated")
        assert (await search(s, "updated"))["total"] == 1
        slack.posts["desk"].append("after")
        assert "after" in (await s.history("desk")).values()

    asyncio.run(check())


def test_malformed_arguments_never_read_hidden_data_or_change_legacy_schema() -> None:
    assert "slack_search" in TOOL["input_schema"]["properties"]["operation"]["enum"]
    assert "slack_search" not in COMPACT_TOOL["input_schema"]["properties"]["operation"]["enum"]
    assert "query" not in COMPACT_TOOL["input_schema"]["properties"]
    gateway = AsyncMock()
    s = SearchDiscoverySurface(gateway, Mock())
    valid = {"operation": "slack_search", "query": "note"}
    invalid: list[dict[str, Any]] = [
        {"operation": "slack_search"},
        *[{**valid, "query": q} for q in (None, "", " ", 1, "a\0b", "a" * 257)],
        *[{**valid, "offset": i} for i in (-1, 0.5, True, 2**31)],
        *[{**valid, "channel": c} for c in (None, "#", " ", 1, "a\0b")],
        {**valid, "url": "private"},
        {**valid, "operation": "slack_channels"},
    ]
    for args in invalid:
        assert asyncio.run(s.execute("provider_api", args))["usage"] == SYSTEM
    assert "error" in asyncio.run(CompactDiscoverySurface(gateway, Mock()).execute("provider_api", valid))
    gateway.execute.assert_not_awaited()


def test_incomplete_provider_results_do_not_poison_search_cache() -> None:
    slack = Slack({"desk": ["text"]})
    slack.incomplete = True
    s = slack.surface()
    with pytest.raises(InvalidEnvironment):
        asyncio.run(search(s, "text"))
    slack.incomplete = False
    assert asyncio.run(search(s, "text"))["total"] == 1
    assert slack.listings == 2
