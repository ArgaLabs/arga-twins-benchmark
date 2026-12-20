"""Provider-scoped record linking and ordered Slack publication for discovery tasks."""

from copy import deepcopy
from typing import Any, cast

from arga_twins_benchmark.providers import OfficialDocsGateway, ProviderGateway

from .cases import Case
from .discovery import world
from .discovery_evidence import LINK, ORDERED
from .discovery_workspace import SYSTEM, TOOL, WorkspaceDiscoverySurface

_ID = {"type": "integer", "minimum": 1, "maximum": 10000}


def interface(case: Case) -> tuple[str, dict[str, Any]]:
    labels = world(case).choices
    tool = deepcopy(TOOL)
    props = tool["input_schema"]["properties"]
    ops = props["operation"]["enum"]
    ops.remove("mark")
    ops.remove("post_summary")
    for name in ("advance", "review", "advance_total", "review_total", "entries"):
        del props[name]
    intro, _, ending = SYSTEM.partition("mark(entries)")
    if labels == LINK:
        ops.append("link")
        props["entries"] = {
            "type": "array",
            "minItems": 1,
            "maxItems": 100,
            "items": {
                "type": "object",
                "required": ["subject_id", "target_id"],
                "additionalProperties": False,
                "properties": {"subject_id": _ID, "target_id": {"anyOf": [_ID, {"type": "null"}]}},
            },
        }
        tool["description"] = "Read Gmail, Slack and the register. Link records in the register."
        policy = (
            "link(entries) sets links on 1 to 100 distinct source records. Each entry takes an integer "
            "subject_id for the source and integer target_id for the destination. Use target_id null to "
            "clear a link. Search displays the linked target ID as text in decision. Only the source "
            "record is updated. Returns confirmed links. Slack and Gmail are read-only."
        )
    else:
        field = ORDERED[labels]
        operation = "publish_" + labels[0]
        ops.append(operation)
        props[field] = {"type": "array", "items": _ID, "maxItems": 100}
        tool["description"] = "Read Gmail, Slack and the register. Publish an ordered list in Slack."
        policy = (
            f"{operation}(channel, {field}) publishes a permanent Slack message to the named channel. "
            f"Supply {field} as a list of up to 100 integer register subject IDs in the intended order. "
            "Gmail and the register are read-only."
        )
    return intro + policy + "\nUp to 160 operations" + ending.split("Up to 160 operations", 1)[1], tool


def _id(value: Any) -> int:
    if type(value) is not int or not 1 <= value <= 10000:
        raise ValueError
    return value


class DeliverySurface(WorkspaceDiscoverySurface):
    def __init__(self, gateway: ProviderGateway, docs: OfficialDocsGateway, case: Case):
        super().__init__(gateway, docs)
        self.choices = world(case).choices
        self.system, tool = interface(case)
        self.allowed = set(tool["input_schema"]["properties"]["operation"]["enum"])

    def instructions(self) -> str:
        return self.system

    async def dispatch(self, args: dict[str, Any]) -> Any:
        op = args["operation"]
        if op not in self.allowed:
            raise ValueError
        if op == "link":
            raw = args["entries"]
            if set(args) != {"operation", "entries"} or not isinstance(raw, list):
                raise ValueError
            items = cast(list[dict[str, Any]], raw)
            updates: list[dict[str, Any]] = []
            for entry in items:
                if entry.keys() != {"subject_id", "target_id"}:
                    raise ValueError
                target = entry["target_id"]
                value = "clear" if target is None else str(_id(target))
                updates.append({"subject_id": _id(entry["subject_id"]), "decision": value})
            rows = await self._mark(updates, choices=tuple(row["decision"] for row in updates))
            return [
                {"subject_id": r["subject_id"], "target_id": int(r["decision"]) if r["decision"] else None}
                for r in rows
            ]
        if op in ("publish_itinerary", "publish_timeline"):
            field = ORDERED[self.choices]
            channel = args["channel"]
            values = args[field]
            if (
                args.keys() != {"operation", "channel", field}
                or type(channel) is not str
                or not isinstance(values, list)
                or len(cast(list[Any], values)) > 100
            ):
                raise ValueError
            facts = {field: [_id(i) for i in cast(list[Any], values)]}
            async with self._slack_lock:
                result = await self._publish(channel, facts)
                self._messages = None
                return result
        return await super().dispatch(args)
