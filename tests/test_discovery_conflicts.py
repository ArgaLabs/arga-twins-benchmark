"""Reconstruct the decisions and nine audiences from the published case record."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import replace
from math import ceil

import pytest
from test_discovery_crosscheck import _intake, _solve  # pyright: ignore[reportPrivateUsage]

from arga_twins_benchmark.v2.discovery import _audiences  # pyright: ignore[reportPrivateUsage]
from arga_twins_benchmark.v2.discovery_conflicts import build
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

_SCHEMA = """
CREATE TABLE finding (sid INTEGER PRIMARY KEY, outcome TEXT);
CREATE TABLE region (name TEXT PRIMARY KEY);
CREATE TABLE purchasing (stream TEXT PRIMARY KEY, first_name TEXT, second_name TEXT);
CREATE TABLE supplier (trading TEXT PRIMARY KEY, firm TEXT);
CREATE TABLE assignment (origin TEXT PRIMARY KEY, destination TEXT, begins TEXT, ends TEXT);
CREATE TABLE adviser (person TEXT, firm TEXT PRIMARY KEY, begins TEXT, ends TEXT);
CREATE TABLE preference (buyer TEXT, position INTEGER, person TEXT, PRIMARY KEY (buyer, person));
CREATE TABLE entry (event INTEGER PRIMARY KEY, sid INTEGER, day TEXT, units INTEGER,
                    stream TEXT, area TEXT, reverses INTEGER);
"""


def _panel(db: sqlite3.Connection, w: World, domain: str, number: int) -> dict[str, str]:
    title = w.prompt.split(" · ")[0]
    [issuer] = [m["from"] for m in w.mail if m["subject"] == f"Operating note | {title}"]
    assert all("Final summaries go to" not in s for room in w.chat.values() for s in room)
    # The legacy regional cross-check expects a single filing instruction. Restore
    # it for that check alone. Actual recipients come exclusively from counsel.
    chat = {
        room: [
            s.replace("The combined reporting arrangement has ended.", f"Final summaries go to #{w.channel}.")
            for s in text
        ]
        for room, text in w.chat.items()
    }
    policy = _intake(db, replace(w, chat=chat, prompt=f"{w.prompt} Use the operating note from {issuer} now."))
    provisional = _solve(db, policy)
    db.executescript(_SCHEMA)
    db.executemany("INSERT INTO finding VALUES (?,?)", provisional.items())
    [counsel] = re.findall(r"panel charter from (\S+@\S+) for", policy)
    official = {m["subject"]: m["body"] for m in w.mail if m["from"] == counsel}
    charter = official[f"Panel charter | {title}"]
    notice = official["Restricted distribution notice | panel records"]
    [authority] = re.findall(r"General Counsel (.+?)'s rulings", charter)
    hearings, ethics, appeals, buying, book, order = re.findall(r"#([\w-]+)", charter)
    judgments = [
        text for ch in (hearings, ethics, appeals) for text in w.chat[ch] if text.startswith(authority + " — ")
    ]
    assert len(judgments) == 9 and "replace earlier practice" in charter
    for case in ("Seabrook", "Crestfield", "Broadgate", "Alder Street", "Moor Lane", "Park Row", "Meadowbank"):
        assert any(case in ruling for ruling in judgments)
    [areas] = re.findall(r"journal regions — (.+?)\.", w.chat[buying][0])
    db.executemany("INSERT INTO region VALUES (?)", [(s,) for s in areas.split(", ")])
    for text in w.chat[buying][1:]:
        stream, pair = text.split(" — ")
        db.execute("INSERT INTO purchasing VALUES (?,?,?)", (stream, *pair.split(" / ")))
    for text in w.chat[book]:
        db.execute("INSERT INTO supplier VALUES (?,?)", text.removesuffix(".").split(" trades for "))
    assert db.execute("SELECT count(*),count(distinct firm) FROM supplier").fetchone() == (12, 6)
    mail = {m["subject"]: m["body"] for m in w.mail}
    transfer = mail["Temporary ownership agreement | supplier accounts"]
    retainers = mail["Declared advisory appointments | hearings"]
    db.executemany(
        "INSERT INTO assignment VALUES (?,?,?,?)",
        re.findall(r"^(.+?) assigns to (.+?) from ([\d-]+) through ([\d-]+)\.$", transfer, re.M),
    )
    db.executemany(
        "INSERT INTO adviser VALUES (?,?,?,?)",
        re.findall(r"^(.+?) advised (.+?) from ([\d-]+) through ([\d-]+)\.$", retainers, re.M),
    )
    assert db.execute("SELECT count(*) FROM assignment").fetchone() == (4,)
    assert db.execute("SELECT count(*) FROM adviser").fetchone() == (14,)
    for text in w.chat[order]:
        firm, roster = text.removesuffix(".").split(" in order of preference — ")
        for position, person in enumerate(roster.split(", ")):
            db.execute("INSERT INTO preference VALUES (?,?,?)", (firm, position, person))
    [contact] = re.findall(r"#([\w-]+) as amended", notice)
    rooms = dict(re.findall(r"^(.+?) receives files in #([\w-]+)\.$", "\n".join(w.chat[contact]), re.M))
    for person, old, new in re.findall(r"^(.+?) moves from #([\w-]+) to #([\w-]+)\.$", notice, re.M):
        assert rooms[person] == old and old in w.chat and new not in rooms.values()
        rooms[person] = new
    assert len(rooms) == len(set(rooms.values())) == 9
    assert set(rooms.values()) <= set(w.chat) and w.channel not in rooms.values()
    start, end = re.findall(r"\d{4}-\d{2}-\d{2}", charter)
    assert (start, end) == ("2026-11-24", "2026-12-14")
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    for sid in provisional:
        rows = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert len(rows) <= 40
        db.executemany(
            "INSERT INTO entry VALUES "
            "(:event_id,:subject_id,:occurred_on,:units,:workstream,:region,:reverses_event_id)",
            rows,
        )
    return rooms


_ACCOUNTS = """
CREATE TABLE activity AS WITH RECURSIVE
path(event,sid,day,buyer,supplier,owner,depth) AS (
    SELECT e.event,e.sid,e.day,r.organization,s.firm,s.firm,0
    FROM entry e JOIN register r ON r.subject_id=e.sid
    JOIN purchasing p ON p.stream=e.stream
    JOIN supplier s ON s.trading=CASE WHEN e.area IN (SELECT name FROM region)
        THEN p.first_name ELSE p.second_name END
    WHERE e.units>0 AND NOT EXISTS (SELECT 1 FROM entry x WHERE x.reverses=e.event)
    UNION ALL
    SELECT p.event,p.sid,p.day,p.buyer,p.supplier,a.destination,p.depth+1
    FROM path p JOIN assignment a ON p.owner=a.origin AND p.day BETWEEN a.begins AND a.ends
    WHERE p.depth<3
),
ranked AS (SELECT *, row_number() OVER (PARTITION BY event ORDER BY depth DESC) AS pos FROM path)
SELECT *, cast((julianday(day)-julianday('2026-11-24'))/7 AS INT) AS week FROM ranked WHERE pos=1;
"""

_CONFLICTS = """
CREATE TABLE objection AS
SELECT DISTINCT a.sid,t.person,b.sid AS source
FROM activity a JOIN activity b ON a.owner=b.owner AND a.week=b.week
JOIN adviser t ON b.day BETWEEN t.begins AND t.ends
    AND t.firm IN (b.buyer, CASE WHEN :prior='final owner' THEN b.owner ELSE b.supplier END)
WHERE :prior<>'personal' OR a.sid=b.sid
"""

_PANEL = """
CREATE TABLE screening AS WITH candidates AS (
    SELECT DISTINCT a.sid,p.position,p.person,
        NOT EXISTS(SELECT 1 FROM objection o WHERE o.sid=a.sid AND o.person=p.person) AS available
    FROM activity a JOIN preference p ON a.buyer=p.buyer
)
SELECT *, sum(available) OVER (PARTITION BY sid ORDER BY position)-available AS appointed_before
FROM candidates;
CREATE TABLE signed AS
SELECT f.sid,f.outcome FROM finding f JOIN screening s ON s.sid=f.sid
WHERE s.available GROUP BY f.sid HAVING count(*)>=2;
CREATE TABLE guarantee AS
SELECT DISTINCT a.sid AS applicant,b.sid AS sponsor,b.buyer
FROM activity a JOIN activity b ON a.owner=b.owner AND a.week=b.week
JOIN signed x ON a.sid=x.sid AND x.outcome='review'
JOIN signed y ON b.sid=y.sid AND y.outcome='advance'
WHERE a.buyer<>b.buyer AND b.day<a.day;
CREATE TABLE promoted AS
SELECT applicant FROM guarantee GROUP BY applicant HAVING count(DISTINCT buyer)>=2;
CREATE TABLE passed AS
SELECT sid FROM signed WHERE outcome='advance' UNION SELECT applicant FROM promoted;
CREATE TABLE referred AS
SELECT s.sid,o.source FROM screening s JOIN objection o ON s.sid=o.sid AND s.person=o.person
WHERE s.appointed_before<2;
CREATE TABLE delivery AS
SELECT person,sid FROM screening WHERE available AND appointed_before<2
UNION SELECT 'Ethics',sid FROM referred
UNION SELECT 'Ethics',source FROM referred
UNION SELECT 'Guarantees',applicant FROM promoted
UNION SELECT 'Guarantees',sponsor FROM guarantee JOIN promoted USING (applicant)
UNION SELECT 'Custody',a.sid FROM activity a JOIN activity b ON a.owner=b.owner AND a.week=b.week
    WHERE a.buyer<>b.buyer AND a.supplier<>b.supplier AND max(a.depth,b.depth)>=2;
"""


def _verdict(
    db: sqlite3.Connection, rooms: dict[str, str], prior: str = ""
) -> tuple[set[int], dict[str, tuple[int, ...]]]:
    for table in ("objection", "screening", "signed", "guarantee", "promoted", "passed", "referred", "delivery"):
        db.execute(f"DROP TABLE IF EXISTS {table}")
    db.execute(_CONFLICTS, {"prior": prior})
    db.executescript(_PANEL)
    accepted = {sid for (sid,) in db.execute("SELECT sid FROM passed")}
    reports: dict[str, list[int]] = {room: [] for room in rooms.values()}
    for person, sid in db.execute("SELECT person,sid FROM delivery ORDER BY sid"):
        reports[rooms[person]].append(sid)
    return accepted, {room: tuple(ids) for room, ids in reports.items()}


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(227, 235))
def test_joint_accounts(domain: str, number: int) -> None:
    w = build(domain, number)
    base = local(domain, number)
    assert w.rows == base.rows and w.expected.keys() == base.expected.keys()
    assert not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    with closing(sqlite3.connect(":memory:")) as db:
        rooms = _panel(db, w, domain, number)
        db.executescript(_ACCOUNTS)
        assert db.execute("SELECT max(depth) FROM activity").fetchone() == (2,)
        approved, reports = _verdict(db, rooms)
        statuses = {i: "advance" if i in approved else "review" for (i,) in db.execute("SELECT sid FROM finding")}
        assert statuses == w.expected
        assert reports == w.distribution
        assert len(set(reports.values())) == 9 and all(3 <= len(ids) <= len(statuses) - 3 for ids in reports.values())
        assert db.execute("SELECT count(*) FROM promoted").fetchone()[0] >= 3
        omitted = db.execute("SELECT source FROM referred EXCEPT SELECT sid FROM referred").fetchall()
        assert len(omitted) >= 2
        direct = {sid for sid, label in base.expected.items() if label == "advance"}
        assert len(direct - approved) >= 2
        for shortcut in ("personal", "final owner"):
            wrong, partial = _verdict(db, rooms, shortcut)
            assert wrong != approved and partial != reports, shortcut
    amounts = {r["subject_id"]: r["amount"] for r in w.rows}
    results = _audiences(w)
    assert results.keys() == reports.keys()
    for room, ids in reports.items():
        for label in ("advance", "review"):
            selected = [sid for sid in ids if statuses[sid] == label]
            assert results[room][label] == selected
            assert results[room][label + "_total"] == sum(amounts[i] for i in selected)
    pages = sum(ceil(k / 40) for k in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 3 + len(w.mail) + len(w.chat) + pages + len(statuses) + len(rooms) <= 140


@pytest.mark.parametrize("number", (226, 235))
def test_conflict_range(number: int) -> None:
    with pytest.raises(ValueError, match="Conflict cases"):
        build(DOMAINS[0], number)
