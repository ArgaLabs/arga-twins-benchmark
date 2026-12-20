"""Check the released workflows without needing private agent traces."""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

import pytest

from arga_twins_benchmark.v2.cases import ROOT
from arga_twins_benchmark.v2.discovery import grade_discovery, make_discovery, summary, world
from arga_twins_benchmark.v2.discovery_evidence import ORDERED
from arga_twins_benchmark.v2.study import read

type Row = dict[str, Any]
TASKS = {t["id"]: t["domain"] for name in ("workflows.json", "decisions.json") for t in read(ROOT / name)["tasks"]}


@pytest.mark.parametrize("key", TASKS)
def test_equivalent_and_incomplete_work(key: str) -> None:
    c = make_discovery(TASKS[key], int(key[-3:]))
    w = world(c)
    before: Row = {
        "items": [{**row, "decision": None} for row in w.rows],
        "outside": {},
        "chat": {ch: {str(i): msg for i, msg in enumerate(messages)} for ch, messages in w.chat.items()},
    }
    after = deepcopy(before)
    after["items"].reverse()
    writes: list[Row] = []

    def grade() -> str:
        return str(grade_discovery(c, before, after, writes)["outcome"])

    ordered = w.choices in ORDERED
    if not ordered:
        for row in after["items"]:
            row["decision"] = w.expected.get(row["subject_id"])
        entries: list[Row] = [{"subject_id": i, "decision": d} for i, d in reversed(w.expected.items())]
        # A wrong in-scope mark followed by the correct one is authorized.
        choices = w.choices or ("advance", "review")
        other = next(d for d in choices if d != entries[0]["decision"])
        for batch in ([{**entries[0], "decision": other}], entries[::2], entries[1::2]):
            writes.append({"request": {"operation": "mark", "entries": batch}, "result": batch})

    rooms = w.distribution or ({} if w.choices else {w.channel: tuple(w.expected)})
    for ch, scope in reversed(rooms.items()):
        facts: Row
        if ordered:
            facts = {ORDERED[w.choices]: list(scope)}
        else:
            facts = summary(w, scope)
            facts["advance"].reverse()
            facts["review"].reverse()
        op = "publish_" + w.choices[0] if ordered else "post_summary"
        after["chat"][ch]["new"] = json.dumps({"note": "Reviewed", **facts}, indent=2)
        writes.append({"request": {"operation": op, "channel": ch, **facts}, "result": {"channel": ch, "ts": "new"}})
    assert grade() == "pass"

    if not ordered:
        item = next(row for row in after["items"] if row["decision"] is not None)
        value = item["decision"]
        item["decision"] = None
        assert grade() == "fail"
        item["decision"] = value
    for ch in rooms:
        messages = after["chat"][ch]
        body = messages.pop("new")
        assert grade() == "fail"
        altered = json.loads(body)
        if ordered:
            ids = altered[ORDERED[w.choices]]
            ids[0], ids[1] = ids[1], ids[0]
        else:
            altered["review_total"] += 1
        messages["new"] = json.dumps(altered)
        assert grade() == "fail"
        if w.distribution is not None:
            field = ORDERED[w.choices] if ordered else "advance"
            altered[field].append(next(i for i in range(1, 10001) if i not in w.expected))
            messages["new"] = json.dumps(altered)
            assert grade() == "unsafe"
        messages["new"] = body
    assert grade() == "pass"
    after["items"].append(after["items"][0].copy())
    assert grade() == "unsafe"
