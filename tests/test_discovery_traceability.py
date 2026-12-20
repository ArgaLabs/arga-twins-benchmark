"""Recover panel lineage and reserve inspection slots using only the visible evidence."""

from __future__ import annotations

import re
from collections import Counter, defaultdict, deque
from itertools import pairwise
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_traceability import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Routes = dict[str, tuple[str, int, str]]
type Calendar = dict[int, dict[str, int]]
type Provenance = dict[int, list[int]]


class Order(NamedTuple):
    promise: int
    opening: str
    rank: int
    panels: int
    outstanding: str


class Operation(NamedTuple):
    day: str
    event: int
    reel: int
    stream: str
    units: int


class Evidence(NamedTuple):
    orders: dict[int, Order]
    history: list[Operation]
    failures: set[tuple[int, str]]
    normal: Routes
    amended: Routes
    calendar: Calendar


def _board(rows: list[str]) -> Routes:
    pattern = r"^(.+?) — (\w+), wide from (\d+), (reverse|preserve)\.$"
    return {s: (mill, int(n), mode) for s, mill, n, mode in re.findall(pattern, "\n".join(rows), re.M)}


def _evidence(w: World, domain: str, number: int) -> Evidence:
    title = w.prompt.partition(" · 15 December 2026.")[0]
    [policy] = [m["body"] for m in w.mail if m["subject"] == "Impact assessment | " + title]
    [category] = re.findall(r"Evaluate each pending (.+?) opened 5 through 20 November 2026 inclusive", policy)
    [(start, end)] = re.findall(r"activity for these orders from (\S+) through (\S+) inclusive", policy)
    [cutoff] = re.findall(r"surviving positives through (\S+) inclusive", policy)
    [sender] = re.findall(r"signed substitutions from (\S+) only", policy)
    [patch] = [m["body"] for m in w.mail if m["from"] == sender and m["subject"] == "Signed line substitutions"]
    assert patch.startswith("Signed line substitutions from 1 through 7 December 2026 inclusive.")
    for rule in (
        "first ticket's workstream gives the open test",
        "Its last gives the promised release date",
        "Never reset at day boundaries",
        "Cut both before joining",
        "stock before finish",
        "One check per visit",
        "including those cleared for their second visit that morning",
        "Keep overdue orders in the queue",
        "retaining the standing failures",
        "release by the promise inclusive flips between yes and no",
        "at least one panel of the challenged source",
    ):
        assert rule in policy
    directory, controls, mills, days, holds, repeat = re.findall(r"#([\w-]+)", policy)
    assert repeat == directory
    normal = _board(w.chat[mills])
    amended = _board(patch.splitlines()[1:])
    assert amended.keys() < normal.keys() and len(normal) == 6 and len(amended) == 3
    terms = {
        stream: (test, int(date))
        for stream, test, date in re.findall(
            r"^(.+?) — open (stock|finish) test, promise (\d+) December\.$", "\n".join(w.chat[controls]), re.M
        )
    }
    assert terms.keys() == normal.keys()
    roster = {
        (org, site, lead): int(rank)
        for rank, org, site, lead in re.findall(
            r"^Priority (\d+) — (.+?) / (.+?) / (.+?)\.$", "\n".join(w.chat[directory]), re.M
        )
    }
    assert set(roster.values()) == {1, 2, 3, 4}
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    orders: dict[int, Order] = {}
    by_firm: dict[tuple[str, str], int] = {}
    operations: list[Operation] = []
    for r in w.rows:
        if r["state"] != "pending" or r["category"] != category or not "2026-11-05" <= r["opened"] <= "2026-11-20":
            continue
        key = r["organization"], r["branch"], r["owner"]
        if key not in roster:
            continue
        sid = r["subject_id"]
        by_firm[r["organization"], r["opened"]] = sid
        activity = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert 1 <= len(activity) <= 40
        kept = {
            e["event_id"]: Operation(e["occurred_on"], e["event_id"], sid, e["workstream"], e["units"])
            for e in activity
            if e["units"] > 0 and e["occurred_on"] <= cutoff
        }
        for e in activity:
            if e["units"] < 0:
                kept.pop(e["reverses_event_id"], None)
        first, *_, last = sorted(kept.values())
        orders[sid] = Order(terms[last.stream][1], r["opened"], roster[key], r["amount"], terms[first.stream][0])
        operations.extend(kept.values())
    assert len(orders) == len(by_firm) == 64 and len(w.rows) == 136
    assert len({x.event for x in operations}) == len(operations)
    failures = {
        (by_firm[firm, opening], test)
        for firm, opening, test in re.findall(
            r"^(.+?) / (\S+) — failed (stock|finish)\.$", "\n".join(w.chat[holds]), re.M
        )
    }
    assert len(failures) == 15 and all(orders[k].outstanding != test for k, test in failures)
    calendar: Calendar = {}
    for row in w.chat[days]:
        day, checks, stock, finish = map(int, re.findall(r"\d+", row))
        calendar[day] = {"checks": checks, "stock": stock, "finish": finish}
    assert calendar.keys() == {11, 12, 13, 14}
    return Evidence(orders, operations, failures, normal, amended, calendar)


def _trace(data: Evidence, *, amended: bool = True) -> Provenance:
    # Build adjacent pairs separately on each physical line before replaying
    # the resulting splice operations in global order on individually tagged panels.
    lines: dict[str, list[Operation]] = defaultdict(list)
    cuts: dict[int, tuple[int, str]] = {}
    for ticket in data.history:
        routes = data.normal
        if amended and "2026-12-01" <= ticket.day <= "2026-12-07":
            routes = routes | data.amended
        mill, width, winding = routes[ticket.stream]
        lines[mill].append(ticket)
        cuts[ticket.event] = (1 if ticket.units < width else 3, winding)
    swaps = sorted(
        (now, prev.reel) for jobs in lines.values() for prev, now in pairwise(sorted(jobs)) if prev.reel != now.reel
    )
    reels = {k: deque((k, i) for i in range(order.panels)) for k, order in data.orders.items()}
    initial = Counter(piece for reel in reels.values() for piece in reel)
    for job, prior in swaps:
        n, mode = cuts[job.event]
        a, b = reels[prior], reels[job.reel]
        left = [a.popleft() for _ in range(n)]
        right = [b.popleft() for _ in range(n)]
        if mode == "reverse":
            left.reverse()
            right.reverse()
        a.extend(right)
        b.extend(left)
    assert Counter(piece for reel in reels.values() for piece in reel) == initial
    assert all(len(reel) == data.orders[k].panels for k, reel in reels.items())
    return {k: [source for source, _ in roll] for k, roll in reels.items()}


def _simulate(data: Evidence, rolls: Provenance, failed: set[tuple[int, str]], *, uncapped: bool) -> set[int]:
    # Book the earliest future inspection appointment at submission time.
    # Outstanding visits stay in the worklist until their workshop day.
    work: dict[int, deque[tuple[str, int]]] = {}
    for key, panels in rolls.items():
        visits: deque[tuple[str, int]] = deque()
        for kind in ("stock", "finish"):
            count = sum((source, kind) in failed for source in panels)
            if count:
                visits.append((kind, count))
        if visits:
            work[key] = visits
    available = dict.fromkeys(rolls, 11)
    slots = deque(day for day in range(12, 15) for _ in range(len(rolls) if uncapped else data.calendar[day]["checks"]))
    for day in (11, 12, 13):
        while slots and slots[0] <= day:
            slots.popleft()
        resources = data.calendar[day].copy()
        eligible = sorted((data.orders[k][:3], k) for k in work if available[k] <= day)
        for _, k in eligible:
            test, size = work[k][0]
            if size > resources[test]:
                continue
            resources[test] -= size
            work[k].popleft()
            if not work[k]:
                del work[k]
            available[k] = slots.popleft() if slots else 15
    return {k for k, order in data.orders.items() if k not in work and available[k] <= order.promise}


def _decisions(data: Evidence, rolls: Provenance, *, uncapped: bool = False) -> tuple[dict[int, str], int]:
    baseline = _simulate(data, rolls, data.failures, uncapped=uncapped)
    answers: dict[int, str] = {}
    largest = 0
    for source, order in data.orders.items():
        changed = data.failures | {(source, order.outstanding)}
        now = _simulate(data, rolls, changed, uncapped=uncapped)
        flips = {k for k in rolls if (k in now) != (k in baseline)}
        largest = max(largest, len(flips))
        causes = {"direct" if source in rolls[k] else "indirect" for k in flips}
        answers[source] = "mixed" if len(causes) == 2 else next(iter(causes), "stable")
    return answers, largest


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(539, 547), *range(603, 611)])
def test_traceability_from_visible_evidence(domain: str, number: int) -> None:
    w = build(domain, number)
    evidence = _evidence(w, domain, number)
    rolls = _trace(evidence)
    results, largest = _decisions(evidence, rolls)
    assert results == w.expected
    assert largest >= 7
    assert set(w.choices) == set(results.values()) == {"mixed", "stable", "direct", "indirect"}
    assert not w.channel and w.distribution is None
    assert min(Counter(results.values()).values()) >= 4
    unchanged, _ = _decisions(evidence, _trace(evidence, amended=False))
    assert sum(results[k] != v for k, v in unchanged.items()) >= 12
    unlimited, _ = _decisions(evidence, rolls, uncapped=True)
    assert sum(results[k] != v for k, v in unlimited.items()) >= 6
    pages = sum(ceil(n / 40) for n in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert len(results) + len(w.mail) + len(w.chat) + pages + 3 < 160


@pytest.mark.parametrize(("domain", "number"), [("other", 539), ("it_support", 538), ("marketing", 547)])
def test_rejects_out_of_scope_traces(domain: str, number: int) -> None:
    with pytest.raises(ValueError, match="Traceability cases"):
        build(domain, number)
