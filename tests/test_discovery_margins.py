"""Infer lost surge flags date by date, then independently audit daily service outcomes."""

from __future__ import annotations

import re
from collections import Counter
from itertools import combinations
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_margins import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Counts = dict[str, int]
type Pattern = frozenset[int]


class Shift(NamedTuple):
    office: str
    day: str
    stream: str
    amount: int


class Evidence(NamedTuple):
    shifts: dict[int, Shift]
    by_day: Counts
    by_office: Counts
    by_stream: Counts
    cycle: list[str]
    local: Counts
    extra: Counts
    limits: Counts
    original: Counts


def _read(w: World, domain: str, n: int) -> Evidence:
    title, _ = w.prompt.split(" · 15 December 2026.")
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Continuity audit | {title}"]
    [category] = re.findall(r"Review closed (.+?) records opened 7 through 12 December 2026 inclusive", policy)
    [sender] = re.findall(r"signed replacements from (\S+@\S+)\.", policy)
    [notice] = [m["body"] for m in w.mail if m["from"] == sender and m["subject"] == f"Signed replacements | {title}"]
    [(start, end)] = re.findall(r"journal for ([\d-]+) through ([\d-]+) inclusive", policy)
    assert (start, end) == ("2026-11-24", "2026-12-14")
    for clause in (
        "either zero or one surge per day",
        "ALL three controls",
        "latest remaining positive entry sets the workstream",
        "Carry unfinished work",
        "advance that starting point one place",
        "one unit of work at each office",
        "Repeat passes in the same order",
        "met in every possible pattern",
        "missed in every pattern",
        "uncertain if both outcomes are possible",
    ):
        assert clause in policy
    offices, dates, streams, duty = dict.fromkeys(re.findall(r"#([\w-]+)", policy))
    scope: set[tuple[str, str, str]] = set()
    local: Counts = {}
    by_office: Counts = {}
    for line in w.chat[offices]:
        pattern = r"^(.+?) / (.+?) / (.+?) — local capacity (\d+), surge days (\d+)\.$"
        [(firm, office, owner, work, days)] = re.findall(pattern, line)
        scope.add((firm, office, owner))
        local[office], by_office[office] = int(work), int(days)
    [order] = re.findall(r"Cycle in order — (.+?)\.", w.chat[duty][0])
    cycle = order.split(", ")
    assert set(cycle) == set(by_office) and len(cycle) == len(set(cycle)) == 6

    original: Counts = {}
    by_day: Counts = {}
    for line in w.chat[dates]:
        [(date, count, hours)] = re.findall(r"^([\d-]+) — surges (\d+), relief (\d+)\.$", line)
        original[date], by_day[date] = int(hours), int(count)
    assert set(by_day) == {f"2026-12-{i:02d}" for i in range(7, 13)}
    changes = {d: int(k) for d, k in re.findall(r"^([\d-]+) — relief (\d+)\.$", notice, re.M)}
    assert len(changes) == 2 and changes.keys() < original.keys()

    by_stream: Counts = {}
    extra: Counts = {}
    for line in w.chat[streams]:
        [(stream, volume, increment)] = re.findall(r"^(.+?) — surges (\d+), extra units per surge (\d+)\.$", line)
        by_stream[stream], extra[stream] = int(volume), int(increment)
    assert sum(by_stream.values()) == sum(by_office.values()) == sum(by_day.values())

    seed = 210000 + 10000 * DOMAINS.index(domain) + n
    shifts: dict[int, Shift] = {}
    for row in w.rows:
        if (row["organization"], row["branch"], row["owner"]) not in scope:
            continue
        if row["state"] != "closed" or row["category"] != category or row["opened"] not in by_day:
            continue
        sid = row["subject_id"]
        events = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert 0 < len(events) <= 40
        postings = {e["event_id"]: e for e in events if e["units"] > 0}
        for event in events:
            if event["units"] < 0:
                postings.pop(event["reverses_event_id"], None)
        last = max(postings.values(), key=lambda e: (e["occurred_on"], e["event_id"]))
        shifts[sid] = Shift(row["branch"], row["opened"], last["workstream"], row["amount"])
    assert len(shifts) == 36
    assert len({(s.office, s.day) for s in shifts.values()}) == 36
    assert {s.stream for s in shifts.values()} == by_stream.keys()
    return Evidence(shifts, by_day, by_office, by_stream, cycle, local, extra, original | changes, original)


def _patterns(e: Evidence) -> list[Pattern]:
    # Complete the most constrained dates first. At every step reject
    # residual counts incompatible with all remaining register entries.
    days = sorted(e.by_day, key=lambda d: min(e.by_day[d], 6 - e.by_day[d]))
    choices: list[list[tuple[Pattern, set[str], Counter[str]]]] = []
    for day in days:
        options: list[tuple[Pattern, set[str], Counter[str]]] = []
        available = [sid for sid, shift in e.shifts.items() if shift.day == day]
        for batch in combinations(available, e.by_day[day]):
            offices = {e.shifts[i].office for i in batch}
            streams = Counter(e.shifts[i].stream for i in batch)
            options.append((frozenset(batch), offices, streams))
        choices.append(options)
    remaining = [Counter(s.stream for s in e.shifts.values() if s.day in days[i:]) for i in range(len(days) + 1)]
    solutions: list[Pattern] = []

    def search(i: int, used: Pattern, sites: Counts, counts: Counts) -> None:
        if i == len(days):
            assert not any(sites.values()) and not any(counts.values())
            solutions.append(used)
            return
        due = {k for k, v in sites.items() if v == len(days) - i}
        done = {k for k, v in sites.items() if v == 0}
        for surges, sites_used, streams_used in choices[i]:
            if not due <= sites_used or done & sites_used:
                continue
            if not all(0 <= v - streams_used[k] <= remaining[i + 1][k] for k, v in counts.items()):
                continue
            search(
                i + 1,
                used | surges,
                {k: v - (k in sites_used) for k, v in sites.items()},
                {k: v - streams_used[k] for k, v in counts.items()},
            )

    search(0, frozenset(), e.by_office, e.by_stream)
    return solutions


def _classify(e: Evidence, histories: list[Pattern], *, stale: bool = False, reset: bool = False) -> dict[int, str]:
    shifts = {(s.day, s.office): sid for sid, s in e.shifts.items()}
    relief = e.original if stale else e.limits
    hits: Counter[int] = Counter()
    for h in histories:
        queue: Counter[str] = Counter()
        for step, day in enumerate(sorted(e.by_day)):
            if reset:
                queue.clear()
            order = e.cycle[step:] + e.cycle[:step]
            # Rank remaining units by pass number then position in the rotation.
            slots: list[tuple[int, int]] = []
            for place, office in enumerate(order):
                sid = shifts[day, office]
                packet = e.shifts[sid]
                queue[office] += packet.amount + (e.extra[packet.stream] if sid in h else 0)
                queue[office] -= min(e.local[office], queue[office])
                slots.extend((k, place) for k in range(queue[office]))
            for _, index in sorted(slots)[: relief[day]]:
                queue[order[index]] -= 1
            hits.update(shifts[day, office] for office in order if queue[office] == 0)
    return {sid: "met" if hits[sid] == len(histories) else "uncertain" if hits[sid] else "missed" for sid in e.shifts}


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(507, 515))
def test_backlog_audit_from_observable_counts(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"\d|#|batch|@", w.prompt.replace("15 December 2026", ""), re.I)
    assert not w.channel and w.distribution is None and set(w.choices) == {"met", "missed", "uncertain"}
    assert len({r["subject_id"] for r in w.rows}) == len(w.rows) == 90
    data = _read(w, domain, number)
    logs = _patterns(data)
    assert 8 <= len(logs) == len(set(logs)) <= 120
    varying = logs[0].union(*logs[1:]) - logs[0].intersection(*logs[1:])
    assert len(varying) >= 18
    labels = _classify(data, logs)
    assert labels == w.expected
    assert Counter(labels.values()) >= Counter(met=4, missed=4, uncertain=8)
    stale = _classify(data, logs, stale=True)
    reset = _classify(data, logs, reset=True)
    assert sum(stale[k] != labels[k] for k in labels) >= 2
    assert sum(reset[k] != labels[k] for k in labels) >= 4
    pages = sum(ceil(k / 40) for k in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 2 + len(w.chat) + len(w.mail) + pages + len(data.shifts) + 1 <= 55


@pytest.mark.parametrize("domain, number", [("it_support", 506), ("it_support", 515), ("old", 507)])
def test_backlog_range(domain: str, number: int) -> None:
    with pytest.raises(ValueError, match="Unknown surge review"):
        build(domain, number)
