"""Integer mailbox handles and optional activity narratives for ledger discovery."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .discovery_compact import SYSTEM as BASE_SYSTEM
from .discovery_compact import TOOL as BASE_TOOL
from .discovery_compact import CompactDiscoverySurface

SYSTEM = (
    BASE_SYSTEM.replace("a short message_id", "an integer message_id")
    .replace(
        "history(subject_id, start, end, offset) reads a record's activity including signed units and notes, ordered",
        "history(subject_id, start, end, offset, include_notes) reads a record's activity with signed units, ordered",
    )
    .replace(
        "The offset is optional.",
        "The offset is optional.\n"
        "Set include_notes to true to add the full narrative to each row. It defaults to false.",
    )
)
TOOL = deepcopy(BASE_TOOL)
_PROPERTIES = TOOL["input_schema"]["properties"]
_PROPERTIES["message_id"] = {"type": "integer", "minimum": 1, "description": "Session number returned by gmail_list."}
_PROPERTIES["include_notes"] = {
    "type": "boolean",
    "description": "Include each history row's narrative. Default false.",
}


class LedgerDiscoverySurface(CompactDiscoverySurface):
    def instructions(self) -> str:
        return SYSTEM

    async def dispatch(self, args: dict[str, Any]) -> Any:
        op = args["operation"]
        if op == "gmail_list":
            # Retain the compact surface's session mapping even when a refreshed list changes order.
            headers = await super().dispatch(args)
            return [{**row, "message_id": int(row["message_id"].removeprefix("m"))} for row in headers]
        if op == "gmail_read":
            handle = args["message_id"]
            if type(handle) is not int or handle < 1:
                raise ValueError
            return await super().dispatch({**args, "message_id": f"m{handle}"})
        if op == "history":
            request = args.copy()
            include_notes = request.pop("include_notes", False)
            if type(include_notes) is not bool:
                raise ValueError
            page = await super().dispatch(request)
            if include_notes:
                return page
            rows = [{k: v for k, v in row.items() if k != "narrative"} for row in page["rows"]]
            return {**page, "rows": rows}
        return await super().dispatch(args)
