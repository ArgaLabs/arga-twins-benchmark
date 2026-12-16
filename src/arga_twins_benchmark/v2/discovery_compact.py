"""Short mailbox handles and an optional rolling history window for new discovery tasks."""

from __future__ import annotations

from copy import deepcopy
from datetime import timedelta
from typing import Any

from arga_twins_benchmark.providers import OfficialDocsGateway, ProviderGateway

from .cases import TODAY
from .discovery_surface import SYSTEM as BASE_SYSTEM
from .discovery_surface import TOOL as BASE_TOOL
from .discovery_surface import DiscoverySurface

SYSTEM = BASE_SYSTEM.replace(
    "gmail_list() lists message_id, from and subject.",
    "gmail_list() lists from, subject and a short message_id for each message in this session.\n"
    "Use a message_id from that list.",
).replace(
    "Supply an integer subject_id and both inclusive dates.",
    "Supply an integer subject_id. Provide both inclusive dates in YYYY-MM-DD format\n"
    "or omit both for the last four weeks through yesterday.",
)
TOOL = deepcopy(BASE_TOOL)
_PROPERTIES = TOOL["input_schema"]["properties"]
_PROPERTIES["message_id"]["description"] = "Short session handle returned by gmail_list."
for _key in ("start", "end"):
    _PROPERTIES[_key]["description"] = "Inclusive YYYY-MM-DD date. For history, supply both dates or omit both."


class CompactDiscoverySurface(DiscoverySurface):
    def __init__(self, gateway: ProviderGateway, docs: OfficialDocsGateway):
        super().__init__(gateway, docs)
        self._handles: dict[str, str] = {}
        self._listed: dict[str, str] = {}

    def instructions(self) -> str:
        return SYSTEM

    async def _inbox(self) -> list[dict[str, str]]:
        headers = await super()._inbox()
        # Keep handles stable on refresh. Never reassign a removed message's handle.
        listed: dict[str, str] = {}
        for row in headers:
            key = row["message_id"]
            handle = self._handles.setdefault(key, f"m{len(self._handles) + 1}")
            listed[handle] = key
            row["message_id"] = handle
        self._listed = listed
        return headers

    async def dispatch(self, args: dict[str, Any]) -> Any:
        if args["operation"] == "gmail_read":
            if args.keys() != {"operation", "message_id"}:
                raise ValueError
            return await self._message(self._listed[args["message_id"]])
        if args["operation"] == "history" and not {"start", "end"} & args.keys():
            # Preserve the original candidate request in Surface.actions.
            args = {
                **args,
                "start": (TODAY - timedelta(weeks=4)).isoformat(),
                "end": (TODAY - timedelta(days=1)).isoformat(),
            }
        return await super().dispatch(args)
