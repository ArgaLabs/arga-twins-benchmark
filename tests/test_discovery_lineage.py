"""Prove the corrected public clocks, manifests and interviews force one timeline."""

from __future__ import annotations

import re
from collections import Counter
from graphlib import CycleError, TopologicalSorter
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_lineage import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Pulse = tuple[str, str, str]
type Relation = set[tuple[int, int]]
type Windows = dict[int, tuple[int, int]]


class Reading(NamedTuple):
    sid: int
    company: str
    shift: str
    clock: str
    minute: int
    source: str
    delay: int


def _read(w: World, domain: str, number: int, rules: str) -> dict[str, Reading]:
    [category, day] = re.findall(r"pending (.+?) record opened ([\d-]+) for", rules)[0]
    [roster] = re.findall(r"combinations in #([\w-]+)", rules)
    [limits] = re.findall(r"delay in #([\w-]+)", rules)
    [first, last] = re.findall(r"history from ([\d-]+) through ([\d-]+)", rules)[0]
    assert (first, last, day) == ("2026-11-24", "2026-12-14", "2026-12-14")
    stations: dict[tuple[str, str, str], tuple[str, str]] = {}
    for text in w.chat[roster]:
        row = re.fullmatch(r"(\w+) — (.+?) / (.+?)\. Early (.+?)\. Relief (.+?)\.", text)
        assert row
        clock, company, branch, early, relief = row.groups()
        stations[company, branch, early] = clock, "early"
        stations[company, branch, relief] = clock, "relief"
    delays = {k: int(n) for k, n in re.findall(r"^(.+?) — (\d+) min$", "\n".join(w.chat[limits]), re.M)}
    selected: dict[str, Reading] = {}
    for entry in w.rows:
        key = entry["organization"], entry["branch"], entry["owner"]
        if key in stations and entry["state"] == "pending" and entry["opened"] == day and entry["category"] == category:
            sid = entry["subject_id"]
            clock, shift = stations[key]
            seed = 210000 + DOMAINS.index(domain) * 10000 + number
            rows = [e for e in journal(domain, seed, sid) if first <= e["occurred_on"] <= last]
            assert len(rows) <= 40
            current = {e["event_id"]: e for e in rows if e["units"] > 0}
            for e in rows:
                if e["units"] < 0:
                    current.pop(e["reverses_event_id"], None)
            last_entry = max(current.values(), key=lambda e: (e["occurred_on"], e["event_id"]), default=None)
            source = last_entry["workstream"] if last_entry else "Manual intake"
            minute = entry["amount"]
            ref = f"{clock} {minute}"
            assert ref not in selected
            selected[ref] = Reading(sid, key[0], shift, clock, minute, source, delays[source])
    assert len(selected) == 48
    return selected


def _pulses(text: str) -> dict[Pulse, int]:
    pattern = r"^(\w+) pulse — (\w+) (\d+) with (\w+) (\d+)$"
    return {(shift, a, b): int(y) - int(x) for shift, a, x, b, y in re.findall(pattern, text, re.M)}


def _windows(rules: str, readings: dict[str, Reading], tests: dict[Pulse, int]) -> Windows:
    offsets = {key: 0 for key in re.findall(r"(early|relief) reference (\w+)", rules)}
    assert len(offsets) == 2
    while len(offsets) < 16:
        before = len(offsets)
        for (shift, a, b), difference in tests.items():
            if (shift, a) in offsets:
                offsets[shift, b] = offsets[shift, a] + difference
            if (shift, b) in offsets:
                offsets[shift, a] = offsets[shift, b] - difference
        assert len(offsets) > before
    windows: Windows = {}
    for event in readings.values():
        latest = event.minute - offsets[event.shift, event.clock]
        windows[event.sid] = latest - event.delay, latest
    return windows


def _unique(windows: Windows, links: Relation) -> tuple[int, ...] | None:
    graph: TopologicalSorter[int] = TopologicalSorter()
    for sid, (first, _) in windows.items():
        graph.add(sid, *(i for i, (_, last) in windows.items() if last < first))
    for earlier, later in links:
        graph.add(later, earlier)
    try:
        graph.prepare()
    except CycleError:
        return None
    order: list[int] = []
    minute = 0
    while graph.is_active():
        ready = graph.get_ready()
        if len(ready) != 1:
            return None
        [next_event] = ready
        first, last = windows[next_event]
        minute = max(first, minute)
        assert minute <= last
        order.append(next_event)
        graph.done(next_event)
    return tuple(order)


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(347, 355))
def test_unique_timeline_from_public_evidence(domain: str, number: int) -> None:
    w = build(domain, number)
    assert w.choices == ("timeline",)
    assert not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    title = w.prompt.split(" · ")[0]
    [rules] = [m["body"] for m in w.mail if m["subject"] == f"Investigation order | {title}"]
    [auditor] = re.findall(r"signed findings from (\S+@\w+\.\w+)\.", rules)
    [changes] = [m["body"] for m in w.mail if m["from"] == auditor and m["subject"] == f"Signed findings | {title}"]
    readings = _read(w, domain, number, rules)
    [sync] = re.findall(r"Each #([\w-]+) pulse", rules)
    pulses = _pulses("\n".join(w.chat[sync]))
    corrected = _pulses(changes)
    assert len(pulses) == 14 and len(corrected) == 2 and corrected.keys() < pulses.keys()
    windows = _windows(rules, readings, pulses | corrected)

    [outgoing, incoming] = re.findall(r"Match #([\w-]+) and #([\w-]+) by", rules)[0]
    [statements] = re.findall(r"All #([\w-]+) observations", rules)
    sent = dict(re.findall(r"^(T\d+) sent at (.+)$", "\n".join(w.chat[outgoing]), re.M))
    before = dict(re.findall(r"^(T\d+) received at (.+)$", "\n".join(w.chat[incoming]), re.M))
    revised = dict(re.findall(r"^(T\d+) received at (.+)$", changes, re.M))
    assert sent.keys() == before.keys() and len(revised) == 4 and revised.keys() < before.keys()
    old = {(readings[src].sid, readings[before[tag]].sid) for tag, src in sent.items()}
    received = before | revised
    transfers = {(readings[src].sid, readings[received[tag]].sid) for tag, src in sent.items()}
    witnesses = {
        (readings[a].sid, readings[b].sid)
        for a, b in re.findall(r"^I saw (.+?) before (.+?)\.$", "\n".join(w.chat[statements]), re.M)
    }
    order = _unique(windows, transfers | witnesses)
    assert order and len(order) == len(set(order)) == 48
    assert _unique(windows, witnesses) is None and _unique(windows, transfers) is None
    assert _unique(windows, old | witnesses) is None
    assert _unique(_windows(rules, readings, pulses), transfers | witnesses) != order
    assert sum(windows[a][1] > windows[b][1] for a, b in zip(order, order[1:], strict=False)) >= 4

    command, desk, exchange = re.findall(r"^#([\w-]+) receives", rules, re.M)
    [one, two] = re.findall(r"receives all events from (.+?) or (.+?) and the senders", rules)[0]
    relevant = {e.sid for e in readings.values() if e.source in (one, two)}
    included = relevant | {a for a, b in transfers if b in relevant}
    firms = {e.sid: e.company for e in readings.values()}
    across = {sid for a, b in transfers if firms[a] != firms[b] for sid in (a, b)}
    assert w.expected == dict.fromkeys(order, "event")
    assert w.distribution is not None
    assert w.distribution == {
        command: order,
        desk: tuple(i for i in order if i in included),
        exchange: tuple(i for i in order if i in across),
    }
    assert set(w.distribution) <= set(w.chat) and len(set(w.distribution.values())) == 3
    pages = sum(ceil(k / 40) for k in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 2 + len(w.mail) + len(w.chat) + pages + len(order) + len(w.distribution) <= 100


@pytest.mark.parametrize("number", (346, 355))
def test_lineage_range(number: int) -> None:
    with pytest.raises(ValueError, match="Chronology cases"):
        build(DOMAINS[0], number)
