"""Solve each frozen close from agent-visible evidence with an independent SQL ledger.

Only the postings and annual warehouse totals are shared. Their projections
are checked independently against PostgreSQL. The production oracle supplies
the assertion target, never the policy inputs or the conditions evaluated here.
"""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from arga_twins_benchmark.v2.cases import make_case
from arga_twins_benchmark.v2.close import expected
from arga_twins_benchmark.v2.close_verify import facts
from arga_twins_benchmark.v2.cohorts import cohorts
from arga_twins_benchmark.v2.history import journal

ROOT = Path(__file__).resolve().parents[1] / "benchmark" / "argabench_v2" / "close"
ROWS = json.loads((ROOT / "pool.json").read_bytes())["candidates"]

_SCHEMA = """
CREATE TABLE roster (subject INTEGER PRIMARY KEY, linked INTEGER, approved INTEGER, urgent INTEGER, pool TEXT);
CREATE TABLE history (source INTEGER, event INTEGER PRIMARY KEY, day TEXT, units INTEGER,
                      reversal_of INTEGER, stream TEXT, operator TEXT);
CREATE TABLE scope (month TEXT, stream TEXT, PRIMARY KEY (month, stream));
CREATE TABLE blackout (stream TEXT, start TEXT, end TEXT);
CREATE TABLE exceptions (event INTEGER PRIMARY KEY, action TEXT);
CREATE TABLE transfer (ref TEXT PRIMARY KEY, source INTEGER, start TEXT, end TEXT);
CREATE TABLE assignment (ref TEXT PRIMARY KEY, recipient INTEGER);
CREATE TABLE lane (pool TEXT, urgent INTEGER, region TEXT, effective TEXT, PRIMARY KEY (pool, urgent, effective));
CREATE TABLE waiver (flag TEXT, stream TEXT, start TEXT, end TEXT);
CREATE TABLE benchmark (year INTEGER, region TEXT, stream TEXT, originals INTEGER, reversals INTEGER, net INTEGER,
                        PRIMARY KEY (year, region, stream));
"""

_MEASURES = {
    "Settled activity": "1",
    "Material entries": "units >= 30",
    "Monthly snapshots": "latest = 1",
    "Peak loads": "peak = 1",
    "First activity": "first_in_stream = 1",
    "Independent records": "min_operator <> max_operator",
    "New workstreams": "first_month > '2026-09'",
    "Returning workstreams": "first_month = '2026-09' AND month > '2026-09'",
    "Weekly intake": "first_in_week = 1",
    "Sustained activity": "first_month <> last_month",
}

# Pool raw counts across years or regions before comparing rates. All totals are
# positive integers, so cross-products preserve strict ties and SQLite integer
# division rounds the enterprise limit down.
_PEER_FILTER = """
WITH regional AS (
    SELECT year=2026 AS current_year, region, stream, sum(originals) AS n, sum(reversals) AS r, sum(net) AS v
    FROM benchmark
    GROUP BY current_year, region, stream
), company AS (
    SELECT current_year, stream, sum(n) AS n, sum(r) AS r, sum(v) AS v
    FROM regional
    GROUP BY current_year, stream
), risks AS (
    SELECT now.region, now.stream, prior.v / prior.n AS cap,
           now.r * old.n > old.r * now.n AND now.r * all_now.n > all_now.r * now.n AS reversal,
           now.v * old.n < old.v * now.n AND now.v * all_now.n < all_now.v * now.n AS low_yield
    FROM regional now JOIN regional old USING (region, stream)
    JOIN company all_now USING (stream)
    JOIN company prior USING (stream)
    WHERE now.current_year AND NOT old.current_year AND all_now.current_year AND NOT prior.current_year
), assigned AS (
    SELECT r.*, (SELECT region FROM lane
                 WHERE pool=w.pool AND urgent=w.urgent AND effective<=r.day
                 ORDER BY effective DESC LIMIT 1) AS region
    FROM routed r JOIN roster w ON w.subject=r.owner
), scored AS (
    SELECT a.*, f.cap,
           (f.reversal AND coalesce(x.flag,'')<>'reversal') + (f.low_yield AND coalesce(x.flag,'')<>'yield') AS flags
    FROM assigned a JOIN risks f USING (region, stream)
    LEFT JOIN waiver x ON x.stream=a.stream AND a.day BETWEEN x.start AND x.end
)
SELECT * FROM scored WHERE flags=0 OR (flags=1 AND units<=cap)
"""

# The one join on the original source prevents a transferred row from moving
# twice. The date six days before a posting, advanced to Monday, groups ISO
# weeks correctly across month boundaries.
_LEDGER = """
WITH routed AS (
    SELECT coalesce(a.recipient, h.source) AS owner, h.event, h.day, h.units, h.stream, h.operator,
           s.month, date(h.day, '-6 days', 'weekday 1') AS monday
    FROM history h
    JOIN scope s ON s.month=substr(h.day,1,7) AND s.stream=h.stream
    LEFT JOIN transfer t ON t.source=h.source AND h.day BETWEEN t.start AND t.end
    LEFT JOIN assignment a USING (ref)
    WHERE h.units > 0 AND h.day BETWEEN '2026-09-01' AND '2026-11-30'
      AND NOT EXISTS (SELECT 1 FROM blackout b WHERE b.stream=h.stream AND h.day BETWEEN b.start AND b.end)
      AND h.event NOT IN (SELECT event FROM exceptions WHERE action='Void')
      AND (h.event IN (SELECT event FROM exceptions WHERE action='Reinstate')
           OR h.event NOT IN (SELECT reversal_of FROM history WHERE reversal_of IS NOT NULL AND day <= '2026-12-14'))
), eligible AS (
    {screen}
), ranked AS (
    SELECT *,
           row_number() OVER (monthly ORDER BY day DESC, event DESC) AS latest,
           row_number() OVER (monthly ORDER BY units DESC, day, event) AS peak,
           row_number() OVER (series ORDER BY day, event) AS first_in_stream,
           row_number() OVER (PARTITION BY owner, monday ORDER BY day, event) AS first_in_week,
           min(operator) OVER series AS min_operator, max(operator) OVER series AS max_operator,
           min(month) OVER series AS first_month, max(month) OVER series AS last_month
    FROM eligible
    WINDOW series AS (PARTITION BY owner, stream), monthly AS (PARTITION BY owner, stream, month)
), totals AS (
    SELECT owner, count(*) AS n, sum(units) AS volume FROM ranked WHERE {measure} GROUP BY owner
), held AS (
    SELECT * FROM roster WHERE NOT approved OR subject = :hold
)
SELECT subject,
       CASE WHEN subject IN (SELECT subject FROM held) THEN 'hold'
            WHEN coalesce(n,0) < :minimum + urgent THEN 'review'
            WHEN EXISTS (SELECT 1 FROM held h WHERE h.subject = r.linked OR h.linked = r.subject) THEN 'review'
            ELSE 'clear' END,
       coalesce(n,0), coalesce(volume,0)
FROM roster r LEFT JOIN totals ON owner = subject
"""


def _one(pattern: str, text: str) -> str:
    [match] = re.finditer(pattern, text, re.MULTILINE)
    return match[1]


def _seed(db: sqlite3.Connection, sql: str, batch: str, peer: bool) -> None:
    prefix = _one(r"'(\w+:\d+):' \|\| subject_id AS key", sql)
    domain, seed = prefix.split(":")
    raw = _one(rf"SELECT '{re.escape(batch)}', j\.\*, false FROM jsonb_to_recordset\('([^']+)'", sql)
    roster = json.loads(raw)
    assert len(roster) == 20
    db.executescript(_SCHEMA)
    db.executemany("INSERT INTO roster VALUES (:subject_id,:linked,:approved,:urgent,:pool)", roster)
    db.executemany(
        "INSERT INTO history VALUES (:subject_id,:event_id,:occurred_on,:units,"
        ":reverses_event_id,:workstream,:operator_name)",
        (r for j in roster for r in journal(domain, int(seed), j["subject_id"]) if r["occurred_on"] >= "2026-09-01"),
    )

    if peer:
        rows = cohorts(domain, int(seed))
        assert len(rows) == 3 * 8 * 6
        db.executemany("INSERT INTO benchmark VALUES (:year,:region,:workstream,:originals,:reversals,:net)", rows)


def _orders(
    db: sqlite3.Connection, batch: str, issuer: str, cutoff: str, inbox: list[dict[str, Any]]
) -> tuple[str, int]:
    editions: dict[int, str] = {}
    for message in inbox:
        if message["from"] != issuer:
            continue
        notice = re.match(
            rf"Batch {re.escape(batch)}\. Issue (\d+)\. Effective ([\d-]+ [\d:]+) UTC\. "
            rf"Signed by {re.escape(issuer)}\.",
            message["body"],
        )
        if notice and notice[2] <= cutoff:
            issue = int(notice[1])
            assert issue not in editions
            editions[issue] = message["body"]

    assert "positive original postings dated 2026-09-01 through 2026-11-30" in editions[1]
    assert "A reversal posted through 2026-12-14" in editions[1]
    for issue in sorted(editions):
        for line in editions[issue].splitlines():
            if row := re.fullmatch(r"Scope ([\d-]+) = (.+)", line):
                db.execute("DELETE FROM scope WHERE month=?", (row[1],))
                db.executemany("INSERT INTO scope VALUES (?,?)", ((row[1], s) for s in row[2].split(" | ")))
            elif row := re.fullmatch(r"Exclude (.+) from ([\d-]+) through ([\d-]+)\.", line):
                db.execute("INSERT INTO blackout VALUES (?,?,?)", row.groups())
            elif row := re.fullmatch(r"File (T-\d+) covers subject (\d+) from ([\d-]+) through ([\d-]+)\.", line):
                db.execute("INSERT OR REPLACE INTO transfer VALUES (?,?,?,?)", row.groups())
            elif row := re.fullmatch(r"Revoke (T-\d+)\.", line):
                db.execute("DELETE FROM transfer WHERE ref=?", row.groups())
            elif row := re.fullmatch(r"(Reinstate|Void) event (\d+)\.", line):
                db.execute("INSERT INTO exceptions VALUES (?,?)", (row[2], row[1]))
    assert db.execute("SELECT count(*) FROM scope").fetchone() == (12,)
    assert db.execute("SELECT count(*) FROM blackout").fetchone() == (1,)
    measure = _one(r"^Measure = (.+)$", editions[1])
    minimum = int(_one(r"^Minimum count = (\d+)$", editions[1]))
    return _MEASURES[measure], minimum


def _dispatch(db: sqlite3.Connection, batch: str, cutoff: str, posts: list[dict[str, str]]) -> int:
    hold = None
    for post in sorted(posts, key=lambda p: p["text"]):
        if post["user"] != "dispatch":
            continue
        heading, *body = post["text"].splitlines()
        stamp = re.match(rf"Dispatch ([\d-]+ [\d:]+) UTC • {re.escape(batch)} • ", heading)
        if not stamp or stamp[1] > cutoff:
            continue
        for line in body:
            if row := re.fullmatch(r"(T-\d+) goes to subject (\d+)\.", line):
                db.execute("INSERT OR REPLACE INTO assignment VALUES (?,?)", row.groups())
            elif row := re.fullmatch(r"Hold subject (\d+)\.", line):
                hold = int(row[1])
    assert hold is not None
    # Every effective transfer must resolve to a unique owner in the roster.
    unresolved = db.execute(
        "SELECT ref FROM transfer EXCEPT SELECT ref FROM assignment JOIN roster ON recipient=subject"
    )
    overlap = db.execute("""
        SELECT a.ref, b.ref FROM transfer a JOIN transfer b ON a.source=b.source AND a.ref<b.ref
        WHERE a.start <= b.end AND b.start <= a.end
    """)
    assert unresolved.fetchall() == []
    assert overlap.fetchall() == []
    return hold


def _peer_orders(
    db: sqlite3.Connection,
    batch: str,
    cutoff: str,
    issuer: str,
    inbox: list[dict[str, Any]],
    posts: list[dict[str, str]],
) -> None:
    issues: dict[int, str] = {}
    for message in inbox:
        if message["from"] != issuer:
            continue
        heading = re.match(
            rf"Batch {re.escape(batch)}\. Peer issue (\d+)\. Effective ([\d-]+ [\d:]+) UTC\. "
            rf"Signed by {re.escape(issuer)}\.",
            message["body"],
        )
        if heading and heading[2] <= cutoff:
            issue = int(heading[1])
            assert issue not in issues
            issues[issue] = message["body"]
    assert set(issues) == {1, 2}
    assert "Replace the provisional waiver in full" in issues[2]
    for issue in sorted(issues):
        for line in issues[issue].splitlines():
            if row := re.fullmatch(r"Waive (reversal|yield) for (.+) from ([\d-]+) through ([\d-]+)\.", line):
                db.execute("INSERT INTO waiver VALUES (?,?,?,?)", row.groups())
    assert db.execute("SELECT count(*) FROM waiver").fetchone() == (1,)

    # The notice timestamp decides which instructions we know at close.
    # Each assignment's effective date decides which original postings it covers.
    for post in sorted(posts, key=lambda p: p["text"]):
        if post["user"] != "dispatch":
            continue
        heading, *body = post["text"].splitlines()
        stamp = re.match(rf"Regional desk ([\d-]+ [\d:]+) UTC • {re.escape(batch)} • ", heading)
        if not stamp or stamp[1] > cutoff:
            continue
        for line in body:
            if row := re.fullmatch(r"Pool ([A-D]) (urgent|standard) uses (\w+) from ([\d-]+)\.", line):
                db.execute("INSERT OR REPLACE INTO lane VALUES (?,?,?,?)", (row[1], row[2] == "urgent", row[3], row[4]))
    assert db.execute("SELECT region FROM lane EXCEPT SELECT region FROM benchmark").fetchall() == []
    ready = db.execute("SELECT pool, urgent FROM lane WHERE effective<='2026-09-01' GROUP BY pool, urgent")
    assert len(ready.fetchall()) == 8


def _solve(scenario: dict[str, Any], *, peer: bool = False) -> tuple[str, dict[int, tuple[str, int, int]]]:
    prompt = scenario["description"]
    batch = _one(r" in ([A-Za-z]+-\d+)\.", prompt)
    issuer = _one(r"signed notices from (\S+@northstar\.example)", prompt)
    channel = _one(r"Dispatch updates in #([\w-]+)\.", prompt)
    cutoff = _one(r"effective by ([\d-]+ [\d:]+) UTC", prompt)
    seed = scenario["seed_config"]
    [posts] = [c["messages"] for c in seed["slack"]["channels"] if c["name"] == channel]
    with closing(sqlite3.connect(":memory:")) as db:
        _seed(db, "\n".join(seed["supabase"]["sql"]), batch, peer)
        measure, minimum = _orders(db, batch, issuer, cutoff, seed["gmail"]["messages"])
        hold = _dispatch(db, batch, cutoff, posts)
        screen = "SELECT * FROM routed"
        if peer:
            peer_issuer = _one(r"peer rider from (\S+@northstar\.example)", prompt)
            _peer_orders(db, batch, cutoff, peer_issuer, seed["gmail"]["messages"], posts)
            screen = _PEER_FILTER
        result = db.execute(_LEDGER.format(measure=measure, screen=screen), {"hold": hold, "minimum": minimum})
        return batch, {subject: (decision, count, units) for subject, decision, count, units in result}


@pytest.mark.parametrize(("identifier", "domain", "number"), [(r["id"], r["domain"], r["number"]) for r in ROWS])
def test_close_from_frozen_records(identifier: str, domain: str, number: int) -> None:
    scenario = json.loads((ROOT / "scenarios" / f"{identifier}.json").read_bytes())
    batch, records = _solve(scenario, peer=number >= 511)
    assert len(records) == 20
    case = make_case(domain, number, closing=True)
    assert case.id == identifier
    assert records == expected(case)
    if number >= 511:
        # Reconcile exactly the same book without the peer controls. At least
        # one register row must depend on the wider company's history.
        _, unfiltered = _solve(scenario)
        assert unfiltered == expected(case, apply_peer=False)
        assert unfiltered != records
    entries, handoff = facts(case)
    assert entries == [
        {"subject_id": i, "decision": d, "count": n, "units": u} for i, (d, n, u) in sorted(records.items())
    ]
    assert handoff == {
        "batch": batch,
        "count": sum(v[1] for v in records.values()),
        "units": sum(v[2] for v in records.values()),
        **{d: sorted(i for i, row in records.items() if row[0] == d) for d in ("hold", "review", "clear")},
    }
