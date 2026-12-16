"""Search the Slack messages visible to a single discovery candidate."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from typing import Any

from arga_twins_benchmark.providers import OfficialDocsGateway, ProviderGateway

from .discovery_compact import SYSTEM as BASE_SYSTEM
from .discovery_compact import TOOL as BASE_TOOL
from .discovery_compact import CompactDiscoverySurface
from .surface import InvalidEnvironment

SYSTEM = (
    BASE_SYSTEM
    + """
slack_search(query, offset, channel) finds messages whose text or channel name contains the literal query,
ignoring case. Only query is required. Optionally restrict results to an exact channel name.
Returns total, rows of channel and text ordered by channel then text, and next_offset. Repeat the same
search with offset set to next_offset to continue. Pages hold up to 30 messages. Null means the last page.
"""
)
TOOL = deepcopy(BASE_TOOL)
_PROPERTIES = TOOL["input_schema"]["properties"]
_PROPERTIES["operation"]["enum"].append("slack_search")
_PROPERTIES["query"] = {
    "type": "string",
    "description": "For slack_search, a literal phrase of 1 to 256 characters in a message or channel name.",
}


class SearchDiscoverySurface(CompactDiscoverySurface):
    def __init__(self, gateway: ProviderGateway, docs: OfficialDocsGateway):
        super().__init__(gateway, docs)
        self._slack_lock = asyncio.Lock()
        self._messages: list[tuple[str, str]] | None = None

    def instructions(self) -> str:
        return SYSTEM

    async def _slack_messages(self) -> list[tuple[str, str]]:
        # Read the provider again even if a baseline snapshot populated self.channels.
        channels = await self.channel_index()
        gate = asyncio.Semaphore(4)

        async def collect(channel: str) -> list[tuple[str, str]]:
            async with gate:
                posts = await self.history(channel)
            if any(type(text) is not str for text in posts.values()):
                raise InvalidEnvironment("Invalid Slack message text")
            return [(channel, text) for text in posts.values()]

        groups = await asyncio.gather(*(collect(channel) for channel in channels))
        # Retain duplicate posts but never use timestamps, insertion order or opaque IDs for ranking.
        return sorted(row for group in groups for row in group)

    async def _slack_search(self, args: dict[str, Any]) -> dict[str, Any]:
        if args.keys() - {"operation", "query", "channel", "offset"}:
            raise ValueError
        query, offset = args["query"], args.get("offset", 0)
        if type(query) is not str or not query.strip() or len(query) > 256 or "\0" in query:
            raise ValueError
        if type(offset) is not int or not 0 <= offset <= 2**31 - 1:
            raise ValueError
        channel = None
        if "channel" in args:
            name = args["channel"]
            if type(name) is not str or not 1 <= len(name) <= 120 or "\0" in name:
                raise ValueError
            channel = name.removeprefix("#").casefold()
            if not channel.strip():
                raise ValueError

        async with self._slack_lock:
            if self._messages is None:
                self._messages = await self._slack_messages()
            needle = query.casefold()
            matches = [
                (name, text)
                for name, text in self._messages
                if (channel is None or channel == name.casefold())
                and (needle in name.casefold() or needle in text.casefold())
            ]
        end = offset + 30
        return {
            "rows": [{"channel": name, "text": text} for name, text in matches[offset:end]],
            "next_offset": end if end < len(matches) else None,
            "total": len(matches),
        }

    async def dispatch(self, args: dict[str, Any]) -> Any:
        op = args["operation"]
        if op == "slack_search":
            return await self._slack_search(args)
        if op in ("post_summary", "mark"):
            async with self._slack_lock:
                result = await super().dispatch(args)
                self._messages = None
                return result
        return await super().dispatch(args)
