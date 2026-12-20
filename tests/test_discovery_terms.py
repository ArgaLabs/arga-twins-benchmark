"""Reconstruct agreements from mail, admission windows from Slack and witnesses with SQL."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import replace
from itertools import combinations
from typing import NamedTuple

import pytest
from test_discovery_crosscheck import _intake, _solve  # pyright: ignore[reportPrivateUsage]

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_handover import organization_prefixes
from arga_twins_benchmark.v2.discovery_terms import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Posting(NamedTuple):
    event: int
    file: int
    firm: str
    region: str
    line: str
    day: str
    units: int
    clear: bool


_SURVIVING = """
CREATE TABLE obs AS
SELECT j.event, j.file, r.organization AS firm, j.region, j.line, j.day, j.units,
       c.clear, r.branch, NOT EXISTS (
           SELECT 1 FROM log n WHERE n.file=j.file AND n.units<0
           AND n.day>=j.day AND (n.line=j.line OR NOT c.clear)
       ) AS permitted, NOT EXISTS (
           SELECT 1 FROM log n WHERE n.file=j.file AND n.units<0 AND n.day>=j.day
       ) AS uncorrected
FROM log j JOIN eligible r ON r.subject_id=j.file JOIN advice c USING(file)
WHERE j.units>0 AND NOT EXISTS (SELECT 1 FROM log n WHERE n.undo=j.event);
"""

_WITNESSES = """
SELECT x.event, w.event
FROM obs x JOIN limits l USING(firm,branch)
JOIN obs w ON w.firm!=x.firm AND w.region!=x.region AND w.line=x.line
WHERE (
    julianday(w.day)-julianday(x.day) BETWEEN -l.lead AND l.lag
    AND (:inclusive OR l.equal_before OR julianday(x.day)-julianday(w.day)!=l.lead)
    AND (:inclusive OR l.equal_after OR julianday(w.day)-julianday(x.day)!=l.lag)
)
AND (:unrestricted OR (w.permitted AND (w.uncorrected OR NOT :strict)))
AND (w.clear OR (:endorse AND EXISTS (
    SELECT 1 FROM obs t
    WHERE t.clear AND (:unrestricted OR (t.permitted AND (t.uncorrected OR NOT :strict)))
    AND t.firm NOT IN (x.firm,w.firm) AND t.line=w.line
    AND abs(julianday(w.day)-julianday(t.day))<=4
)))
"""


def _populate(db: sqlite3.Connection, w: World, domain: str, number: int) -> dict[int, str]:
    [issuer] = [m["from"] for m in w.mail if m["subject"] == f"Operating note | {w.title}"]
    policy = _intake(db, replace(w, prompt=f"{w.prompt} Use the operating note from {issuer} now."))
    assert "exact registered firm and branch" in policy
    decisions = _solve(db, policy)
    assert decisions == local(domain, number).expected
    signed = {m["subject"]: m["body"] for m in w.mail if m["from"] == "underwriting@northstar.example"}
    conditions = signed[f"General conditions | {w.title}"]
    [start, end] = re.findall(r"\d{4}-\d\d-\d\d", conditions)
    assert "third firm" in conditions and "within four days" in conditions and "including the same day" in conditions
    assert "On clear files only" in conditions and "even a reversal of an earlier period" in conditions
    agreements = {
        s.removeprefix("Signed agreement | "): m for s, m in signed.items() if s.startswith("Signed agreement | ")
    }
    assert len(agreements) == len({m.partition(".")[0] for m in agreements.values()}) == 16

    db.executescript("""
        CREATE TABLE advice (file INTEGER PRIMARY KEY, clear INTEGER);
        CREATE TABLE log (event INTEGER PRIMARY KEY, file INTEGER, line TEXT,
                          day TEXT, region TEXT, units INTEGER, undo INTEGER);
        CREATE TABLE limits (firm TEXT, branch TEXT, lead INTEGER, lag INTEGER,
                             equal_before INTEGER, equal_after INTEGER, PRIMARY KEY(firm,branch));
    """)
    periods = re.findall(
        r"^(.+?) / (.+?)\. Allow (at most|fewer than) (\d+) days before and (at most|fewer than) (\d+) days after\.$",
        "\n".join(m for room in w.chat.values() for m in room),
        re.M,
    )
    assert {f"{f} / {b}" for f, b, *_ in periods} == agreements.keys()
    db.executemany(
        "INSERT INTO limits VALUES (?,?,?,?,?,?)",
        (
            (f, b, int(lead), int(lag), left == "at most", right == "at most")
            for f, b, left, lead, right, lag in periods
        ),
    )
    db.executemany("INSERT INTO advice VALUES (?,?)", ((i, d == "advance") for i, d in decisions.items()))
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    for sid in decisions:
        data = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert len(data) <= 40
        db.executemany(
            "INSERT INTO log VALUES (:event_id,:subject_id,:workstream,:occurred_on,:region,:units,:reverses_event_id)",
            data,
        )
    db.executescript(_SURVIVING)
    return {
        i: agreements[f"{f} / {b}"] for i, f, b in db.execute("SELECT subject_id,organization,branch FROM eligible")
    }


def _decision(text: str, observations: list[Posting], peers: dict[Posting, list[Posting]]) -> bool:
    if not observations:
        return False
    first, last = observations[0], observations[-1]
    events = set(observations)
    firms: dict[str, set[Posting]] = defaultdict(set)
    regions: dict[str, set[Posting]] = defaultdict(set)
    accounts: dict[int, set[Posting]] = defaultdict(set)
    for e in observations:
        for p in peers[e]:
            firms[p.firm].add(e)
            regions[p.region].add(e)
            accounts[p.file].add(e)
    covered = {e for e in events if peers[e]}
    amounts = [int(n) for n in re.findall(r"\d+", text)]
    # Dispatch by the substantive wording, independently of the form labels.
    if "one firm that witnesses every" in text:
        allowed = int(first.clear and len(events) >= 3)
        return any(last in support and len(events - support) <= allowed for support in firms.values())
    if "from pair to pair" in text:
        pairs = {frozenset(pair) for v in firms.values() for pair in combinations(v, 2)}
        return events == covered and len(pairs) * 2 == len(events) * (len(events) - 1)
    if "one journal region" in text:
        direct_regions = {p.region for e in events for p in peers[e] if p.clear}
        return any(regions[r] == events for r in direct_regions)
    if "change sides" in text:
        rich = {e for e in events for p in peers[e] if e.units <= p.units}
        short = {e for e in events for p in peers[e] if p.units < e.units}
        return events in (rich, short)
    if "comparable witness" in text:
        limit, tighter = amounts
        regular = {e for e in events for p in peers[e] if p.clear and e.units - limit <= p.units <= e.units + limit}
        exceptional = {
            e for e in events for p in peers[e] if not p.clear and e.units - tighter < p.units < e.units + tighter
        }
        return events == regular | exceptional and (first.clear or bool(regular))
    if "separate objection" in text:
        loss, cure = amounts
        for e in events:
            disputes = {p.firm for p in peers[e] if abs(p.units - e.units) > loss}
            answers = {p.firm for p in peers[e] if p.clear and abs(p.units - e.units) <= cure}
            if any(not answers - {f} for f in disputes):
                return False
        return events == covered
    if "greatest units" in text:
        top = next(e for e in observations if e.units == max(x.units for x in events))
        for a, b in combinations(peers[top], 2):
            if a.firm == b.firm or not (a.clear or b.clear):
                continue
            if min(a.units, b.units) <= top.units < max(a.units, b.units):
                return True
        return False
    if "At inception" in text:
        double = {e for e in events if sum(e in v for v in firms.values()) > 1}
        direct = {e for e in events for p in peers[e] if p.clear}
        return first in double & direct and events == double | direct
    if "absolute difference" in text:
        [threshold] = amounts
        disqualified = {p.firm for e in events for p in peers[e] if abs(p.units - e.units) >= threshold}
        return bool({f for f, s in firms.items() if len(s) >= 2} - disqualified)
    if "rebut" in text:
        [gap] = amounts
        for e in events:
            for p in peers[e]:
                if not p.clear or e.units - p.units <= gap:
                    continue
                valid = [q.day for q in peers[e] if q.units >= e.units and q.firm != p.firm]
                if not valid or max(valid) <= p.day:
                    return False
        return covered == events
    if "some other observation" in text:
        direct = {p.firm for e in events for p in peers[e] if p.clear}
        # If a qualifying direct witness was to this same observation, it
        # already satisfies the first arm, so a file-wide set suffices.
        return all(any(p.firm in direct for p in peers[e]) for e in events)
    if "combined witnesses" in text:
        partial = [v for v in firms.values() if v != events]
        return any(a | b == events for a, b in combinations(partial, 2))
    if "intervening observations" in text:
        return (
            first in covered
            and last in covered
            and (min(p.day for p in peers[first]) <= first.day and max(p.day for p in peers[last]) >= last.day)
        )
    if "whole workstream" in text:
        lines = {e.line for e in events}
        ready = {e.line for e in events for p in peers[e] if p.units >= e.units}
        return bool(ready) and len(ready) + int(first.clear) >= len(lines)
    if "share a witnessing application" in text:
        return covered == events and any(len(v) > 1 for v in accounts.values())
    assert "nonempty" in text and "at least half" in text
    for e in events:
        groups: dict[bool, list[int]] = defaultdict(list)
        for p in peers[e]:
            groups[p.day >= e.day].append(p.units)
        if not groups or max(map(min, groups.values())) < (e.units + 1) // 2:
            return False
    return True


def _replay(
    db: sqlite3.Connection,
    letters: dict[int, str],
    *,
    inclusive: bool = False,
    endorse: bool = True,
    unrestricted: bool = False,
    strict: bool = False,
) -> set[int]:
    rows = db.execute("SELECT event,file,firm,region,line,day,units,clear FROM obs ORDER BY day,event")
    index = {row[0]: Posting(*row) for row in rows}
    files: dict[int, list[Posting]] = defaultdict(list)
    for entry in index.values():
        files[entry.file].append(entry)
    peers: dict[Posting, list[Posting]] = defaultdict(list)
    options = {"inclusive": inclusive, "endorse": endorse, "unrestricted": unrestricted, "strict": strict}
    for target, other in db.execute(_WITNESSES, options):
        peers[index[target]].append(index[other])
    return {i for i, contract in letters.items() if _decision(contract, files[i], peers)}


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(187, 195))
def test_signed_agreement_replay(domain: str, number: int) -> None:
    w = build(domain, number)
    with closing(sqlite3.connect(":memory:")) as db:
        clauses = _populate(db, w, domain, number)
        selected = _replay(db, clauses)
        assert w.expected == {i: "advance" if i in selected else "review" for i in clauses}
        assert len(selected ^ _replay(db, clauses, inclusive=True)) >= 2
        assert len(selected ^ _replay(db, clauses, endorse=False)) >= 2
        assert selected != _replay(db, clauses, unrestricted=True)
        assert selected != _replay(db, clauses, strict=True)
    office = {r["subject_id"]: (r["organization"], r["branch"]) for r in w.rows}
    assert len({office[i] for i in selected} & {office[i] for i in clauses.keys() - selected}) >= 6
    assert "batch" not in w.prompt.lower() and "@" not in w.prompt and w.channel not in w.prompt
    assert not re.search(r"\d", w.prompt.replace("15 December 2026", ""))
    pages = Counter(r["organization"].split()[0] for r in w.rows)
    assert set(organization_prefixes(w)) == pages.keys()
    assert 4 + len(w.mail) + len(w.chat) + sum((n + 39) // 40 for n in pages.values()) + len(clauses) < 140


@pytest.mark.parametrize("number", [186, 195, True])
def test_underwriting_range(number: int) -> None:
    with pytest.raises(ValueError, match="187 through 194"):
        build("developer", number)
