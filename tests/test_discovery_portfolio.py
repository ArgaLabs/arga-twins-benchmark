"""Check the exchange from journal fields and signed notices.

Independently enumerate feasible panel populations to check service capacity.
Exercise the remaining assignment priorities and ID
tie break with small exact cases as well.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import date
from fractions import Fraction
from itertools import combinations, product
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_portfolio import (
    Claim,
    _solve,  # pyright: ignore[reportPrivateUsage]
    before_appeals,
    build,
    history_subjects,
)
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Edge(NamedTuple):
    sid: int
    firm: str
    branch: str
    stream: str
    desk: int
    donors: tuple[int, int]
    bracket: int
    clear: int
    age: int
    amount: int
    distance: int
    error: int


class Sample(NamedTuple):
    sid: int
    day: date
    event: int
    region: str
    stream: str
    units: int


def _edges(domain: str, number: int) -> list[Edge]:
    local_plan = local(domain, number)
    public = build(domain, number)
    [note] = [m["body"] for m in public.mail if m["subject"] == f"Operating note | {public.title}"]
    [issuer] = re.findall(r"mutual assurance agreement from (\S+?)\. ", note)
    [terms] = [m["body"] for m in public.mail if m["from"] == issuer]
    [room] = re.findall(r"#([\w-]+)", terms)
    charter = "\n".join(public.chat[room])
    assert "at most three requests" in charter and "at most four approvals" in charter
    assert "A local review may advance only with corroboration" in terms
    assert not re.search(r"batch|\d", re.sub(r"\d{4}-\d{2}-\d{2}|15 December 2026", "", charter + terms))
    groups = re.findall(r"^(\w+) and (\w+) share one team\.", charter, re.M)
    desks = {region: i for i, pair in enumerate(groups) for region in pair}
    assert len(groups) == 4 and len(desks) == 8
    gaps = {s: (a, b) for s, a, b in re.findall(r"^(.+?) affected from ([\d-]+) through ([\d-]+)", charter, re.M)}
    assert len(gaps) == 2
    [start, last, deadline] = re.findall(r"\d{4}-\d{2}-\d{2}", terms)
    rows = {r["subject_id"]: r for r in public.rows if r["subject_id"] in local_plan.expected}
    assert rows.keys() == local_plan.expected.keys()
    seed = 200000 + (1 + DOMAINS.index(domain)) * 10000 + number
    readings: list[Sample] = []
    for sid in rows:
        records = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= deadline]
        assert len(records) <= 40
        # Remove linked withdrawals, including those posted after the activity window.
        active = {e["event_id"]: e for e in records if e["units"] > 0 and e["occurred_on"] <= last}
        for r in records:
            if r["units"] < 0:
                active.pop(r["reverses_event_id"], None)
        for event, row in active.items():
            day = row["occurred_on"]
            stream = row["workstream"]
            if stream in gaps and gaps[stream][0] <= day <= gaps[stream][1]:
                continue
            readings.append(Sample(sid, date.fromisoformat(day), event, row["region"], stream, row["units"]))

    edges: list[Edge] = []
    for sid in sorted({r.sid for r in readings}):
        target = max(x for x in readings if x.sid == sid)
        clear = int(local_plan.expected[sid] == "advance")
        pool = [
            x
            for x in readings
            if x.stream == target.stream and x.region != target.region and abs((target.day - x.day).days) <= 6
        ]
        for a, b in combinations(pool, 2):
            if len({rows[i]["organization"] for i in (sid, a.sid, b.sid)}) < 3:
                continue
            bracket = int((target.units - a.units) * (target.units - b.units) <= 0)
            if not bracket and not clear:
                continue
            distance = abs((a.day - target.day).days) + abs((b.day - target.day).days)
            ratio = Fraction(a.units + b.units, 2 * target.units)
            age = (date(2026, 12, 15) - date.fromisoformat(rows[sid]["opened"])).days
            edges.append(
                Edge(
                    sid,
                    rows[sid]["organization"],
                    rows[sid]["branch"],
                    target.stream,
                    desks[target.region],
                    (a.sid, b.sid),
                    bracket,
                    clear,
                    age,
                    rows[sid]["amount"],
                    distance,
                    ceil(100 * abs(ratio - 1)),
                )
            )
    return edges


type Load = tuple[int, int, int, int]


def _certify(edges: list[Edge], winners: set[int]) -> None:
    by_id = {e.sid: e for e in edges}
    assert winners <= by_id.keys()
    assert max(Counter(by_id[sid].desk for sid in winners).values()) <= 4
    panels: dict[str, dict[int, set[tuple[int, int]]]] = defaultdict(lambda: defaultdict(set))
    for e in edges:
        panels[e.stream][e.sid].add(e.donors)
    # All legal shortlists by stream. Keep a shortlist iff at least one
    # concrete witness choice has no repeated request in any of the roles.
    alternatives: list[set[Load]] = []
    for pool in panels.values():
        menu: set[Load] = set()
        certified = False
        for size in range(4):
            for ids in combinations(pool, size):
                if any(len(set(ids).union(*picks)) == 3 * size for picks in product(*(pool[i] for i in ids))):
                    certified |= set(ids) == winners.intersection(pool)
                    loads = [by_id[i].desk for i in ids]
                    menu.add((loads.count(0), loads.count(1), loads.count(2), loads.count(3)))
        assert certified
        alternatives.append(menu)
    # This reachability calculation counts no coverage or secondary points.
    feasible = {(0, 0, 0, 0)}
    for menu in alternatives:
        feasible = {
            (a + e, b + f, c + g, d + h)
            for (a, b, c, d), (e, f, g, h) in product(feasible, menu)
            if max(a + e, b + f, c + g, d + h) <= 4
        }
    assert len(winners) == max(map(sum, feasible))


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(51, 59), 999])
def test_frozen_exchange_and_public_path(domain: str, number: int) -> None:
    initial = before_appeals(domain, number)
    final = build(domain, number)
    assert history_subjects(domain, number) == sorted(local(domain, number).expected)
    approved = {i for i, s in initial.expected.items() if s == "advance"}
    _certify(_edges(domain, number), approved)
    assert final.prompt == initial.prompt and final.channel == initial.channel
    assert len(set(initial.expected) ^ final.expected.keys()) >= 24
    assert len([x for x in final.expected.values() if x == "advance"]) <= len(approved)
    assert len(final.rows) <= 500 and len(final.mail) <= 95 and len(json.dumps(final.mail).encode()) < 100_000
    pages = sum(
        (sum(f in r["organization"] for r in final.rows) + 39) // 40 for f in {r["organization"] for r in final.rows}
    )
    assert 4 + len(final.mail) + len(final.chat) + pages + len(initial.expected) <= 140


def test_coverage_and_cross_panel_conflicts() -> None:
    # The first three claims share the same firm. The fourth has a choice
    # between displacing another applicant and using an alternate donor.
    # An even more valuable applicant in the second panel competes for
    # the same regional allocation but may reuse the first panel's sources.
    bits = {i: 1 << (6 - i) for i in range(1, 7)}

    def claim(i: int, firm: int, site: int, value: int, x: int, y: int) -> Claim:
        return Claim(bits[i], 0, 1 << (16 + firm) | 1 << site, [(value * 64 + bits[i], 1 << x | 1 << y)])

    first = [
        claim(1, 0, 0, 30, 7, 8),
        claim(2, 0, 0, 30, 9, 10),
        claim(3, 0, 1, 5, 11, 12),
        claim(4, 1, 2, 15, 7, 9),
    ]
    first[-1].offers.append((10 * 64 + bits[4], 1 << 13 | 1 << 14))
    second = [claim(5, 2, 3, 40, 7, 8), claim(6, 3, 4, 50, 9, 10)]
    # Four available slots. Every firm must be served, even by using a
    # suboptimal pairing for 4. The equal choices 1 and 2 break on ID.
    assert _solve({"first": first, "second": second}, bits) == {1, 4, 5, 6}
    first[-1].offers.pop()
    assert _solve({"first": first, "second": second}, bits) == {3, 4, 5, 6}
    # Remove the fourth firm's applicant. Serving both branches of the
    # first firm takes precedence over its other, higher-value choice.
    assert _solve({"first": first[:3], "second": second}, bits) == {1, 3, 5, 6}


@pytest.mark.parametrize("number", [True, 50, 1000])
def test_invalid_portfolio(number: int) -> None:
    with pytest.raises(ValueError):
        build("developer", number)
