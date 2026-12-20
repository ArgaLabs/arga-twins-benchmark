"""Independent SQL reconstruction of the reserve check on the provisional decisions.

The base decisions are covered separately by test_discovery_crosscheck. Here
the dates and gaps come from candidate-visible evidence and the warehouse is
read using the same bounded date range a candidate can request.
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from typing import Any

import pytest

from arga_twins_benchmark.v2 import discovery_history
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as base_world
from arga_twins_benchmark.v2.discovery_history import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

_SCHEMA = """
CREATE TABLE provisional (subject INTEGER PRIMARY KEY, organization TEXT, decision TEXT);
CREATE TABLE journal (subject INTEGER, event INTEGER PRIMARY KEY, posted TEXT, units INTEGER,
                      stream TEXT, region TEXT, cancels INTEGER);
CREATE TABLE gap (stream TEXT, since TEXT, until TEXT);
"""

# Compare rational deviations by cross multiplication. Twice the median is
# integral for both odd and even samples. Rank exact ties by request number.
_CHECK = """
WITH clean AS (
    SELECT *, row_number() OVER (PARTITION BY subject ORDER BY posted DESC, event DESC) AS recency
    FROM provisional JOIN journal j USING (subject)
    WHERE j.posted BETWEEN :first AND :last AND j.cancels IS NULL
      AND NOT EXISTS (SELECT 1 FROM journal r WHERE r.cancels = j.event AND r.posted <= :cutoff)
      AND NOT EXISTS (SELECT 1 FROM gap g WHERE g.stream = j.stream AND j.posted BETWEEN g.since AND g.until)
), candidates AS (
    SELECT a.subject, a.units AS own, b.units AS other,
           row_number() OVER (PARTITION BY a.subject, b.organization
                           ORDER BY abs(julianday(a.posted)-julianday(b.posted)), b.posted DESC, b.event DESC) AS pick
    FROM clean a JOIN clean b
      ON a.organization <> b.organization AND a.region <> b.region AND a.stream = b.stream
      AND abs(julianday(a.posted)-julianday(b.posted)) <= 6
    WHERE a.decision='advance' AND a.recency=1
), peers AS (
    SELECT *, row_number() OVER (PARTITION BY subject ORDER BY other) AS idx,
           count(*) OVER (PARTITION BY subject) AS n
    FROM candidates WHERE pick=1
), benchmark AS (
    SELECT subject, own*2 AS actual, min(other)+max(other) AS mid
    FROM peers WHERE n>=2 AND idx BETWEEN (n+1)/2 AND (n+2)/2 GROUP BY subject
), clearance AS (
    SELECT a.subject, count(*) FILTER (WHERE
        (abs(a.actual-a.mid)*b.mid,-a.subject) < (abs(b.actual-b.mid)*a.mid,-b.subject)
    ) AS ahead, count(*) AS n
    FROM benchmark a CROSS JOIN benchmark b GROUP BY a.subject
)
SELECT subject, CASE WHEN ahead >= (n+2)/3 THEN 'advance' ELSE 'review' END
FROM provisional LEFT JOIN clearance USING(subject)
"""


def _solve(domain: str, number: int) -> dict[int, str]:
    world = build(domain, number)
    base = base_world(domain, number)
    assert world.rows == base.rows and world.channel == base.channel and world.prompt == base.prompt
    assert world.expected.keys() == base.expected.keys()
    assert {s for s in world.expected if world.expected[s] == "advance"} < {
        s for s in base.expected if base.expected[s] == "advance"
    }
    assert "advance" in world.expected.values()
    [note] = [
        m["body"]
        for m in world.mail
        if m["from"] == "policy@northstar.example" and m["subject"] == f"Operating note | {world.title}"
    ]
    [sender] = re.findall(r"independent check from (\S+)", note)
    [memo] = [
        m["body"] for m in world.mail if m["from"] == sender and m["subject"] == f"Independent check | {world.title}"
    ]
    [channel] = re.findall(r"confirmed gaps in #([\w-]+)", memo)
    [start, end, through] = re.findall(r"\d{4}-\d{2}-\d{2}", memo)
    assert start <= end < through <= "2026-12-14"
    notices = "\n".join(world.chat[channel])
    gaps = re.findall(r"Confirmed gap for (.+?) from ([\d-]+) through ([\d-]+)\.", notices)
    assert len(gaps) == 2
    assert not re.search(r"\d|batch", re.sub(r"\d{4}-\d{2}-\d{2}", "", memo + notices), re.IGNORECASE)
    seed = 200000 + 10000 * (1 + DOMAINS.index(domain)) + number
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(_SCHEMA)
        db.executemany("INSERT INTO gap VALUES (?,?,?)", gaps)
        for row in world.rows:
            sid = row["subject_id"]
            if sid not in base.expected:
                continue
            db.execute("INSERT INTO provisional VALUES (?,?,?)", (sid, row["organization"], base.expected[sid]))
            entries = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= through]
            assert len(entries) <= 40
            db.executemany(
                "INSERT INTO journal VALUES "
                "(:subject_id,:event_id,:occurred_on,:units,:workstream,:region,:reverses_event_id)",
                entries,
            )
        # Worst-case reference path includes every message and channel, all
        # organization pages including partial names, two lists and two writes.
        firms = {r["organization"] for r in world.rows}
        pages = sum((sum(firm in r["organization"] for r in world.rows) + 39) // 40 for firm in firms)
        assert 4 + len(world.mail) + len(world.chat) + pages + len(world.expected) <= 160
        return dict(db.execute(_CHECK, {"first": start, "last": end, "cutoff": through}))


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(11, 19), 999])
def test_reconstruct_operational_audit(domain: str, number: int) -> None:
    assert _solve(domain, number) == build(domain, number).expected


@pytest.mark.parametrize("number", [10, 1000, True, -1])
def test_reserve_range(number: int) -> None:
    with pytest.raises(ValueError):
        build("marketing", number)


def test_late_corrections_and_a_tied_audit_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    # Four comparable provisional approvals. The other two have no activity or
    # only one independent comparison and stay outside the quota calculation.
    provisional = {i: "advance" if i <= 5 or i == 11 else "review" for i in range(1, 12)}
    rows = [{"subject_id": i, "organization": "Client" if i <= 5 else f"Peer {i}"} for i in provisional]
    base = World(
        "Task",
        "Task",
        "desk",
        [
            {"subject": "Operating note | Task", "from": "policy@northstar.example", "to": [], "body": "Note."},
        ],
        {},
        rows,
        provisional,
    )

    def seed(domain: str, number: int) -> World:
        return base

    def activity(domain: str, seed: int, subject: int) -> list[dict[str, Any]]:
        # A separate stream so that randomized production gaps do not affect this fixture.
        def event(day: str, amount: int, serial: int, region: str = "A", reverses: int | None = None) -> dict[str, Any]:
            return {
                "workstream": "Fixture",
                "event_id": serial,
                "region": region,
                "units": amount,
                "occurred_on": f"2026-{day}",
                "reverses_event_id": reverses,
            }

        return {
            1: [event("12-03", 5, 10)],
            2: [event("12-03", 16, 20), event("12-09", 119, 21), event("12-14", -119, 22, reverses=21)],
            3: [event("12-03", 120, 30), event("12-03", 10, 31)],
            4: [event("12-03", 20, 40)],
            5: [event("12-03", 10, 50, "B")],
            6: [event("12-02", 1, 60, "B"), event("12-04", 1, 61, "B"), event("12-04", 10, 62, "B")],
            7: [event("11-27", 11, 70, "C")],
            8: [event("12-10", 120, 80, "D")],
            9: [event("11-26", 120, 90, "D")],
            10: [event("11-20", 100, 100, "E")],
            11: [event("12-03", 99, 110), event("12-10", -99, 111, reverses=110)],
        }[subject]

    monkeypatch.setattr(discovery_history, "base_world", seed)
    monkeypatch.setattr(discovery_history, "journal", activity)
    result = build("developer", 11)
    # Only the already-reviewed peers 6 and 7 supply values, with median 10.5.
    # Of the four comparable approvals, 4 is furthest and 1 beats 2 at a tie.
    assert result.expected == {i: "advance" if i in (2, 3) else "review" for i in provisional}
