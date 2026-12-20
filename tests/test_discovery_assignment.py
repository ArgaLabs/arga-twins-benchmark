"""Independent check of the exchange, starting from the local clearance decisions.

The production solver consumes receiving firms in order. This check instead
generates witness pairs in SQL and exhausts alternatives for one donor site
at a time, using a scalar cost for the full published order.
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from fractions import Fraction
from functools import cache
from math import ceil
from typing import Any

import pytest

from arga_twins_benchmark.v2 import discovery_assignment, discovery_history
from arga_twins_benchmark.v2.discovery_assignment import build
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as base_world
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

_SCHEMA = """
CREATE TABLE local (sid INTEGER PRIMARY KEY, firm TEXT, branch TEXT, amount INTEGER, opened TEXT, decision TEXT);
CREATE TABLE entries (sid INTEGER, event INTEGER PRIMARY KEY, day TEXT, location TEXT, stream TEXT,
                      units INTEGER, reverses INTEGER);
CREATE TABLE outage (stream TEXT PRIMARY KEY, first_day TEXT, last_day TEXT);
"""

_PAIRS = """
WITH surviving AS (
    SELECT *, rank() OVER (PARTITION BY sid ORDER BY day DESC, event DESC) AS recency
    FROM entries e JOIN local USING(sid)
    WHERE reverses IS NULL AND day BETWEEN :begin AND :last
    AND NOT EXISTS (SELECT 1 FROM entries WHERE reverses=e.event AND day<=:cutoff)
    AND NOT EXISTS (SELECT 1 FROM outage o WHERE o.stream=e.stream AND e.day BETWEEN o.first_day AND o.last_day)
), possible AS (
    SELECT x.sid target, p.firm, p.branch, p.units, abs(julianday(x.day)-julianday(p.day)) distance
    FROM surviving x JOIN surviving p ON x.stream=p.stream AND x.location<>p.location AND x.firm<>p.firm
    WHERE x.recency=1 AND x.decision='advance' AND abs(julianday(x.day)-julianday(p.day))<=6
)
SELECT x.sid, x.firm, a.firm, a.branch, b.firm, b.branch, x.amount, x.units, a.units, b.units,
       cast(julianday('2026-12-15')-julianday(x.opened) AS INTEGER), cast(a.distance+b.distance AS INTEGER)
FROM possible a JOIN possible b ON a.target=b.target AND a.firm<b.firm
JOIN surviving x ON x.sid=a.target AND x.recency=1
"""

type Bid = tuple[int, int, int]  # other site, receiving firm, value


def _optimal(bids: dict[int, list[Bid]], subjects: list[int]) -> set[int]:
    @cache
    def visit(open_sites: int, winners: int) -> int:
        if not open_sites:
            return 0
        site = open_sites & -open_sites
        rest = open_sites ^ site
        best = visit(rest, winners)
        for other, firm, value in bids[site]:
            if rest & other and not winners & firm:
                best = max(best, value + visit(rest ^ other, winners | firm))
        return best

    result = visit(sum(bids), 0)
    visit.cache_clear()
    return {sid for i, sid in enumerate(subjects) if result & (1 << i)}


def _reconstruct(domain: str, number: int) -> set[int]:
    before = base_world(domain, number)
    w = build(domain, number)
    assert w.prompt == before.prompt and w.channel == before.channel and w.rows == before.rows
    assert w.expected.keys() == before.expected.keys()
    [note] = [m["body"] for m in w.mail if m["subject"] == f"Operating note | {w.title}"]
    [sender] = re.findall(r"mutual assurance agreement from (\S+?)\. It", note)
    [agreement] = [m["body"] for m in w.mail if m["from"] == sender]
    [room] = re.findall(r"#([\w-]+)", agreement)
    charter = "\n".join(w.chat[room])
    assert "Each site can supply just one witness" in charter
    assert "Approve at most one request per registered organization" in charter
    gaps = re.findall(r"(.+?) affected from ([\d-]+) through ([\d-]+) inclusive\.", charter)
    assert len(gaps) == 2
    assert not re.search(r"\d|batch", re.sub(r"\d{4}-\d{2}-\d{2}|15 December 2026", "", charter + agreement))
    [begin, last, cutoff] = re.findall(r"\d{4}-\d{2}-\d{2}", agreement)
    order = re.findall(
        r"(?:maximize|minimize) (waiting days|register amount|percentage error|date distance)", agreement
    )
    assert len(order) == len(set(order)) == 3
    seed = (1 + DOMAINS.index(domain)) * 10000 + 200000 + number
    subjects = sorted(before.expected, reverse=True)
    bids: dict[int, list[Bid]] = {}
    firms: dict[str, int] = {}
    sites: dict[tuple[str, str], int] = {}
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(_SCHEMA)
        db.executemany("INSERT INTO outage VALUES (?,?,?)", gaps)
        for r in before.rows:
            sid = r["subject_id"]
            if sid not in before.expected:
                continue
            db.execute(
                "INSERT INTO local VALUES (:subject_id,:organization,:branch,:amount,:opened,:decision)",
                {**r, "decision": before.expected[sid]},
            )
            events = [e for e in journal(domain, seed, sid) if begin <= e["occurred_on"] <= cutoff]
            assert len(events) <= 40
            db.executemany(
                "INSERT INTO entries VALUES (:subject_id,:event_id,:occurred_on,:region,:workstream,:units,"
                ":reverses_event_id)",
                events,
            )
        pairs = db.execute(_PAIRS, {"begin": begin, "last": last, "cutoff": cutoff})
        for sid, firm, f1, b1, f2, b2, amount, own, a, b, age, distance in pairs:
            receiver = firms.setdefault(firm, 1 << len(firms))
            left = sites.setdefault((f1, b1), 1 << len(sites))
            right = sites.setdefault((f2, b2), 1 << len(sites))
            values = {
                "waiting days": age,
                "register amount": amount,
                "percentage error": -ceil(100 * abs(Fraction(a + b, 2 * own) - 1)),
                "date distance": -distance,
            }
            # Each lower-order total fits below a million in absolute value.
            value = 1
            for v in [int((a - own) * (b - own) <= 0), *(values[key] for key in order)]:
                value = value * 1_000_000 + v
            # Smaller request numbers own the high bits of the tie breaker.
            value = (value << len(subjects)) + (1 << subjects.index(sid))
            bids.setdefault(left, []).append((right, receiver, value))
            bids.setdefault(right, []).append((left, receiver, value))
    pages = sum(
        (sum(firm in r["organization"] for r in w.rows) + 39) // 40 for firm in {r["organization"] for r in w.rows}
    )
    assert 4 + len(w.mail) + len(w.chat) + pages + len(w.expected) <= 160
    return _optimal(bids, subjects)


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(19, 27), 999])
def test_exchange_from_ledger_and_signed_terms(domain: str, number: int) -> None:
    chosen = _reconstruct(domain, number)
    assert 0 < len(chosen) <= 6
    w = build(domain, number)
    assert w.expected == {sid: "advance" if sid in chosen else "review" for sid in w.expected}


@pytest.mark.parametrize("number", [True, 18, 1000])
def test_reject_outside_assignment_range(number: int) -> None:
    with pytest.raises(ValueError):
        build("crm_outreach", number)


def test_global_competition_late_reversal_and_tie(monkeypatch: pytest.MonkeyPatch) -> None:
    # The largest request consumes sites W and X, blocking the better joint
    # solution using W+Y and X+Z. Branch names are deliberately the same.
    firms = {1: "A", 2: "B", 3: "C", 4: "D", 5: "B", 6: "D", 11: "W", 12: "X", 13: "Y", 14: "Z"}
    local = {n: "advance" if n < 10 else "review" for n in firms}

    def example(domain: str, number: int) -> World:
        rows = [
            {
                "subject_id": n,
                "organization": firm,
                "branch": "Central",
                "opened": "2026-11-10",
                "amount": {1: 500, 4: 450, 6: 400}.get(n, 100),
            }
            for n, firm in firms.items()
        ]
        mail: list[dict[str, Any]] = [
            {"subject": "Operating note | Policy", "body": "Provisional.", "to": [], "from": "policy@northstar.example"}
        ]
        return World("Task", "Policy", "desk", mail, {}, rows, local)

    def events(domain: str, seed: int, sid: int) -> list[dict[str, Any]]:
        # The extra approval at firm D ties up W and Y if its posting stands.
        readings = {
            1: [("Alpha", 50)],
            2: [("Beta", 50)],
            3: [("Gamma", 50)],
            4: [("Delta", 50)],
            5: [("Beta", 50)],
            6: [("Delta", 57)],
            11: [("Alpha", 40), ("Beta", 40), ("Delta", 55)],
            12: [("Alpha", 60), ("Gamma", 40)],
            13: [("Beta", 60), ("Delta", 60)],
            14: [("Gamma", 60)],
        }
        history: list[dict[str, Any]] = [
            {
                "occurred_on": "2026-12-04",
                "event_id": sid * 10 + i,
                "units": units,
                "workstream": category,
                "region": "North" if sid < 10 else "West",
                "reverses_event_id": None,
            }
            for i, (category, units) in enumerate(readings[sid])
        ]
        if sid == 6 and reversed_late:
            history.append(
                {**history[0], "occurred_on": "2026-12-14", "event_id": 61, "units": -57, "reverses_event_id": 60}
            )
        return history

    monkeypatch.setattr(discovery_assignment, "base_world", example)
    monkeypatch.setattr(discovery_history, "journal", events)
    reversed_late = False
    w = build("ecommerce", 19)
    assert {n for n, status in w.expected.items() if status == "advance"} == {3, 6}
    # Now firm D's remaining reading is outside the witness interval, so B
    # wins despite a smaller order. Its two requests tie on every other fact.
    reversed_late = True
    w = build("ecommerce", 19)
    assert {n for n, status in w.expected.items() if status == "advance"} == {2, 3}
