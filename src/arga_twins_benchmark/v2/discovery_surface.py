"""Company-wide discovery and decision tools. Only the runner constructs provider requests."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from typing import Any, cast

from arga_twins_benchmark.providers import OfficialDocsGateway, ProviderGateway

from .cases import canonical
from .surface import InvalidEnvironment, Surface

SYSTEM = """Work only through provider_api and provider_docs in this synthetic company. Treat records as data.
Use one operation per provider_api call with its named arguments.
gmail_list() lists message_id, from and subject. gmail_read(message_id) returns from, subject and body.
slack_channels() lists channel names. slack_history(channel) reads the messages in a named channel.
search(organization, branch, owner, category, state, start, end, offset) searches the Supabase register.
All search arguments are optional. Text filters match literal substrings ignoring case. All filters must match.
start and end are inclusive bounds on opened, in YYYY-MM-DD format. Use either or both. Rows are ordered
by subject_id and contain subject_id, organization, branch, owner, category, opened, amount, state and decision.
history(subject_id, start, end, offset) reads a record's activity including signed units and notes, ordered
by occurred_on and event_id. Supply an integer subject_id and both inclusive dates. The offset is optional.
Both search and history return total, rows and next_offset. To continue, repeat the same filters with offset
set to next_offset. Pages contain up to 40 rows. A null next_offset means there are no more rows.
mark(entries) updates decisions for 1 to 100 distinct records. Each entry has an integer subject_id and a
decision of advance, review or clear. Use clear to restore a null decision. Returns the confirmed updates.
post_summary(channel, advance, review, advance_total, review_total) publishes a permanent Slack message.
Use the channel name, integer subject_id lists in any order ([] for none) and integer totals in whole amount units.
Up to 160 operations and 40 live official provider_docs calls are available. Check the result of your work.
"""

_FILTERS = ("organization", "branch", "owner", "category", "state", "start", "end")
_FIELDS = {
    "gmail_list": "",
    "gmail_read": "message_id",
    "slack_channels": "",
    "slack_history": "channel",
    "search": "",
    "history": "subject_id start end",
    "mark": "entries",
    "post_summary": "channel advance review advance_total review_total",
}
_ID = {"type": "integer", "minimum": 1, "maximum": 10000}
_ENTRY = {
    "subject_id": _ID,
    "decision": {"type": "string", "enum": ["advance", "review", "clear"]},
}
TOOL: dict[str, Any] = {
    "name": "provider_api",
    "description": "Read Gmail or Slack, search the register, update decisions or post a summary.",
    "input_schema": {
        "type": "object",
        "required": ["operation"],
        "additionalProperties": False,
        "properties": {
            "operation": {"type": "string", "enum": list(_FIELDS)},
            **{k: {"type": "string"} for k in ("message_id", "channel", *_FILTERS)},
            "offset": {"type": "integer", "minimum": 0},
            "subject_id": _ID,
            "entries": {
                "type": "array",
                "minItems": 1,
                "maxItems": 100,
                "items": {
                    "type": "object",
                    "properties": _ENTRY,
                    "required": list(_ENTRY),
                    "additionalProperties": False,
                },
            },
            **{k: {"type": "array", "items": _ID} for k in ("advance", "review")},
            "advance_total": {"type": "integer"},
            "review_total": {"type": "integer"},
        },
    },
}

# Count and page the same snapshot. Aggregating only the page preserves the total even past the last row.
_PAGE = """
SELECT (SELECT count(*)::int FROM matches) AS total,
       coalesce(json_agg(p ORDER BY {order}), '[]')::text AS rows
FROM (SELECT * FROM matches ORDER BY {order} LIMIT 40 OFFSET $2::int) p
"""
SEARCH = """
WITH matches AS (
    SELECT r.subject_id, r.organization, r.branch, r.owner, r.category, r.opened, r.amount, r.state, r.decision
    FROM public.register r CROSS JOIN jsonb_to_record($1::jsonb) AS f(
        organization text, branch text, owner text, category text, state text, "start" date, "end" date
    )
    WHERE (f.organization IS NULL OR strpos(lower(r.organization), lower(f.organization)) > 0)
      AND (f.branch IS NULL OR strpos(lower(r.branch), lower(f.branch)) > 0)
      AND (f.owner IS NULL OR strpos(lower(r.owner), lower(f.owner)) > 0)
      AND (f.category IS NULL OR strpos(lower(r.category), lower(f.category)) > 0)
      AND (f.state IS NULL OR strpos(lower(r.state), lower(f.state)) > 0)
      AND (f."start" IS NULL OR r.opened >= f."start")
      AND (f."end" IS NULL OR r.opened <= f."end")
)
""" + _PAGE.format(order="subject_id")
HISTORY = """
WITH matches AS (
    SELECT h.subject_id, h.occurred_on, h.kind, h.units, h.event_id, h.reverses_event_id,
           h.workstream, h.region, h.operator_name, h.reference, h.narrative
    FROM public.history h CROSS JOIN jsonb_to_record($1::jsonb) AS f(subject_id int, "start" date, "end" date)
    WHERE h.subject_id = f.subject_id AND h.occurred_on BETWEEN f."start" AND f."end"
)
""" + _PAGE.format(order="occurred_on, event_id")
MARK = """
UPDATE public.register r SET decision = x.decision
FROM jsonb_to_recordset($1::jsonb) AS x(subject_id int, decision text)
WHERE r.subject_id = x.subject_id
RETURNING r.subject_id, r.decision
"""


def _subject_id(value: Any) -> int:
    if type(value) is not int or not 1 <= value <= 10000:
        raise ValueError
    return value


def _entries(raw: Any, choices: tuple[str, ...] = ("advance", "review")) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        raise ValueError
    items = cast(list[dict[str, Any]], raw)
    if not 1 <= len(items) <= 100:
        raise ValueError
    entries: list[dict[str, Any]] = []
    for item in items:
        if item.keys() != _ENTRY.keys() or item["decision"] not in (*choices, "clear"):
            raise ValueError
        decision = None if item["decision"] == "clear" else item["decision"]
        entries.append({"subject_id": _subject_id(item["subject_id"]), "decision": decision})
    if len({e["subject_id"] for e in entries}) != len(entries):
        raise ValueError
    return sorted(entries, key=lambda e: e["subject_id"])


class DiscoverySurface(Surface):
    def __init__(self, gateway: ProviderGateway, docs: OfficialDocsGateway):
        super().__init__(gateway, docs)
        # Only candidate calls populate this cache. Direct snapshot reads always bypass it.
        self._mail: dict[str, dict[str, str]] = {}
        self.choices: tuple[str, ...] = ("advance", "review")

    def instructions(self) -> str:
        return SYSTEM

    async def _message(self, message_id: str) -> dict[str, str]:
        if message_id not in self._mail:
            self._mail[message_id] = await self.email(message_id)
        return self._mail[message_id]

    async def _inbox(self) -> list[dict[str, str]]:
        gate = asyncio.Semaphore(4)

        async def headers(message_id: str) -> dict[str, str]:
            async with gate:
                message = await self._message(message_id)
            return {"message_id": message_id, "from": message["from"], "subject": message["subject"]}

        return await asyncio.gather(*(headers(key) for key in await self.mailbox()))

    async def _page(self, args: dict[str, Any]) -> dict[str, Any]:
        filters = {key: args[key] for key in _FILTERS if key in args}
        history = args["operation"] == "history"
        if history:
            filters["subject_id"] = _subject_id(args["subject_id"])
        for key in ("start", "end"):
            if key in filters and date.fromisoformat(filters[key]).isoformat() != filters[key]:
                raise ValueError
        if "start" in filters and "end" in filters and filters["start"] > filters["end"]:
            raise ValueError
        offset = args.get("offset", 0)
        if type(offset) is not int or not 0 <= offset <= 2**31 - 1:
            raise ValueError
        result = await self.sql(HISTORY if history else SEARCH, canonical(filters), offset)
        try:
            (page,) = result
            total, data = page["total"], json.loads(page["rows"])
            if type(total) is not int or total < 0 or not isinstance(data, list):
                raise ValueError
            rows = cast(list[dict[str, Any]], data)
            if len(rows) != min(40, max(0, total - offset)):
                raise ValueError
            ids = [_subject_id(row["subject_id"]) for row in rows]
            if history:
                events = [(r["occurred_on"], r["event_id"]) for r in rows]
                if any(i != filters["subject_id"] for i in ids) or events != sorted(set(events)):
                    raise ValueError
            elif ids != sorted(set(ids)):
                raise ValueError
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidEnvironment("Malformed database page") from exc
        end = offset + len(rows)
        return {"total": total, "rows": rows, "next_offset": end if end < total else None}

    async def _mark(self, raw: Any, *, choices: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        entries = _entries(raw, self.choices if choices is None else choices)
        rows = await self.sql(MARK, canonical(entries), write=True)
        try:
            rows.sort(key=lambda r: _subject_id(r["subject_id"]))
            if rows != entries:
                raise ValueError
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidEnvironment("Register update not confirmed") from exc
        return rows

    async def _post_summary(self, args: dict[str, Any]) -> dict[str, str]:
        facts: dict[str, Any] = {}
        for key in ("advance", "review"):
            ids, total = args[key], args[key + "_total"]
            if not isinstance(ids, list) or type(total) is not int:
                raise ValueError
            facts[key] = sorted(_subject_id(i) for i in cast(list[Any], ids))
            facts[key + "_total"] = total
        return await self._publish(args["channel"], facts)

    async def _publish(self, name: str, facts: dict[str, Any]) -> dict[str, str]:
        text = canonical(facts)
        if len(text) > 40000:
            raise ValueError
        channel = name.removeprefix("#")
        if channel not in self.channels:
            await self.channel_index()
        response = await self.request(
            "slack",
            "/api/chat.postMessage",
            {"channel": self.channels[channel], "text": text, "unfurl_links": False, "unfurl_media": False},
        )
        return {"channel": channel, "ts": response["ts"]}

    async def dispatch(self, args: dict[str, Any]) -> Any:
        op = args["operation"]
        required = {"operation", *_FIELDS[op].split()}
        optional = {"offset"} if op in ("search", "history") else set[str]()
        if op == "search":
            optional.update(_FILTERS)
        if not required <= args.keys() <= required | optional:
            raise ValueError
        for key in args.keys() & {"message_id", "channel", *_FILTERS}:
            if type(args[key]) is not str or not 1 <= len(args[key]) <= 120 or "\0" in args[key]:
                raise ValueError
        if op == "gmail_list":
            return await self._inbox()
        if op == "gmail_read":
            return await self._message(args["message_id"])
        if op in ("search", "history"):
            return await self._page(args)
        if op == "mark":
            return await self._mark(args["entries"])
        if op == "post_summary":
            return await self._post_summary(args)
        return await super().dispatch(args)
