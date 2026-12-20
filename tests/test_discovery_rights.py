"""Independently recover title, licenses, audit reservations and credit notices."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from contextlib import closing
from math import ceil

import pytest

from arga_twins_benchmark.v2.discovery import _audiences  # pyright: ignore[reportPrivateUsage]
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_rights import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

_SCHEMA = """
CREATE TABLE edition(sid INTEGER PRIMARY KEY, purpose TEXT, copies INTEGER);
CREATE TABLE entry(sid INTEGER, event INTEGER PRIMARY KEY, day TEXT, units INTEGER, stream TEXT, reverses INTEGER);
CREATE TABLE component(stream TEXT, part TEXT, minimum INTEGER, PRIMARY KEY(stream,part));
CREATE TABLE deed(stream TEXT, part TEXT, version INTEGER, step INTEGER, effective TEXT, holder TEXT, form TEXT,
                  PRIMARY KEY(stream,part,version,step));
CREATE TABLE clause(form TEXT, purpose TEXT, treatment TEXT, audit TEXT, PRIMARY KEY(form,purpose));
CREATE TABLE charter(desk TEXT, purpose TEXT, capacity INTEGER, PRIMARY KEY(desk,purpose));
CREATE TABLE waiver(creator TEXT PRIMARY KEY, purpose TEXT);
"""


def _deeds(db: sqlite3.Connection, rows: list[str], version: int) -> None:
    pattern = (
        r"^(.+?) / (.+?) — created by (\w+)\. ([\d-]+) to (\w+) under (\w+) "
        r"then ([\d-]+) to (\w+) under (\w+)\.$"
    )
    for text in rows:
        match = re.fullmatch(pattern, text)
        assert match
        stream, part, creator, day, middle, form, later, final, closing_form = match.groups()
        assert day < later and len({creator, middle, final}) == 3
        chain = [("", creator, None), (day, middle, form), (later, final, closing_form)]
        for step, link in enumerate(chain):
            db.execute("INSERT INTO deed VALUES (?,?,?,?,?,?,?)", (stream, part, version, step, *link))


def _read(db: sqlite3.Connection, w: World, domain: str, number: int) -> dict[str, str]:
    title = w.prompt.split(" · ")[0]
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Clearance instructions | {title}"]
    directory, sources, titles, forms, desks = re.findall(r"#([\w-]+)", policy)
    [counsel] = re.findall(r"signed amendments from (\S+@\w+\.\w+)\.", policy)
    assert f"signed credit waivers from {counsel}" in policy
    signed = {m["subject"]: m["body"] for m in w.mail if m["from"] == counsel}
    [categories] = re.findall(r"eligible categories are these — (.+?)\.", policy)
    uses = {category: purpose for purpose, category in (s.split(" means ") for s in categories.split(", "))}
    assert tuple(uses.values()) == ("staff", "client", "public")
    main, companion = re.findall(r"its own (.+?) as the main part and may contribute (.+?) as the companion", policy)[0]
    assert "opened 1 through 14 December 2026" in policy
    start, end = re.findall(r"activity from ([\d-]+) through ([\d-]+)", policy)[0]
    assert (start, end) == ("2026-11-24", "2026-12-14")
    db.executescript(_SCHEMA)
    allowed: set[tuple[str, str, str]] = set()
    for text in w.chat[directory]:
        firm, a, b, editor = re.findall(r"^(.+?) — (.+?) and (.+?)\. Editor (.+?)\.$", text)[0]
        allowed.update(((firm, a, editor), (firm, b, editor)))
    for row in w.rows:
        if (
            (row["organization"], row["branch"], row["owner"]) in allowed
            and row["category"] in uses
            and row["state"] == "pending"
            and "2026-12-01" <= row["opened"] <= "2026-12-14"
        ):
            sid = row["subject_id"]
            db.execute("INSERT INTO edition VALUES (?,?,?)", (sid, uses[row["category"]], row["amount"]))
            seed = 210000 + 10000 * DOMAINS.index(domain) + number
            records = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
            assert len(records) <= 40
            db.executemany(
                "INSERT INTO entry VALUES (:subject_id,:event_id,:occurred_on,:units,:workstream,:reverses_event_id)",
                records,
            )
    for text in w.chat[sources]:
        stream, n = re.findall(r"^(.+?) — companion from (\d+) units\.$", text)[0]
        db.execute("INSERT INTO component VALUES (?,?,1),(?,?,?)", (stream, main, stream, companion, n))
    _deeds(db, w.chat[titles], 0)
    _deeds(db, signed["Signed amendments | title deeds"].splitlines()[1:], 1)
    assert db.execute("SELECT count(*) FROM deed").fetchone() == (51,)
    for text in w.chat[forms]:
        form, clauses = text.removesuffix(".").split(" — ")
        for purpose, clause in zip(uses.values(), clauses.split(" / "), strict=True):
            db.execute("INSERT INTO clause VALUES (?,?,?,?)", (form, purpose, *clause.split()))
    rooms: dict[str, str] = {}
    for text in w.chat[desks]:
        name, room, limits = re.findall(r"^(\w+) in #([\w-]+) — (.+?) copies\.$", text)[0]
        rooms[name] = room
        for purpose, capacity in zip(uses.values(), limits.split(" / "), strict=True):
            db.execute("INSERT INTO charter VALUES (?,?,?)", (name, purpose, capacity))
    db.executemany(
        "INSERT INTO waiver VALUES (?,?)",
        re.findall(r"^(\w+) waives (\w+) credit\.$", signed["Signed credit waivers"], re.M),
    )
    assert not db.execute("SELECT holder FROM deed EXCEPT SELECT desk FROM charter").fetchall()
    assert not db.execute("SELECT form FROM deed WHERE step>0 EXCEPT SELECT form FROM clause").fetchall()
    assert not db.execute("SELECT stream,part FROM component EXCEPT SELECT stream,part FROM deed").fetchall()
    assert len(rooms) == len(set(rooms.values())) == 9 and set(rooms.values()) <= set(w.chat)
    return rooms


# Select the last title event which actually decides the license. Audit
# reservations survive if no later release applies, regardless of licensing.
_QUERY = """
WITH imports AS (
    SELECT sid,stream,part,max(day) AS acquired
    FROM entry e JOIN component c USING(stream)
    WHERE units>=minimum AND NOT EXISTS (SELECT 1 FROM entry r WHERE r.reverses=e.event)
    GROUP BY sid,stream,part
), history AS (
    SELECT i.*,e.purpose,d.step,d.holder,h.capacity,
           lag(d.holder) OVER (PARTITION BY sid,stream,part ORDER BY step) AS outgoing,
           CASE WHEN d.effective<=acquired THEN 'issue' ELSE c.treatment END action,
           CASE WHEN d.effective>acquired THEN c.audit END audit
    FROM imports i JOIN edition e USING(sid) JOIN deed d USING(stream,part)
    JOIN charter h ON h.desk=d.holder AND h.purpose=e.purpose
    LEFT JOIN clause c ON c.form=d.form AND c.purpose=e.purpose
    WHERE d.version=CASE WHEN :omit='amendment' THEN 0 ELSE
        (SELECT max(x.version) FROM deed x WHERE x.stream=i.stream AND x.part=i.part) END
), governing AS (
    SELECT *, row_number() OVER (PARTITION BY sid,stream,part ORDER BY step DESC) AS priority
    FROM history WHERE action<>'carry'
), licenses AS (
    SELECT sid,holder,CASE WHEN action='cancel' THEN 0 ELSE capacity END allowed
    FROM governing WHERE priority=1
), verdict AS (
    SELECT sid,CASE WHEN min(allowed)>=copies THEN 'advance' ELSE 'review' END decision
    FROM edition LEFT JOIN licenses USING(sid) GROUP BY sid
), entitled AS (
    SELECT sid,holder FROM history WHERE step=2
    UNION SELECT sid,holder FROM licenses WHERE allowed>0 AND :omit<>'issuer'
    UNION SELECT sid,holder FROM history WHERE step=0 AND
        (:omit='waiver' OR (holder,purpose) NOT IN (SELECT creator,purpose FROM waiver))
    UNION SELECT sid,outgoing FROM history h WHERE audit='reserve' AND :omit<>'audit' AND NOT EXISTS (
        SELECT 1 FROM history t WHERE t.sid=h.sid AND t.stream=h.stream AND t.part=h.part
            AND t.step>h.step AND t.audit='release'
    )
)
SELECT sid,decision,holder FROM verdict LEFT JOIN entitled USING(sid) ORDER BY sid
"""


def _solve(
    db: sqlite3.Connection, rooms: dict[str, str], omit: str = ""
) -> tuple[dict[int, str], dict[str, tuple[int, ...]]]:
    decisions: dict[int, str] = {}
    reports: dict[str, list[int]] = {ch: [] for ch in rooms.values()}
    for sid, label, holder in db.execute(_QUERY, {"omit": omit}):
        decisions[sid] = label
        if holder:
            reports[rooms[holder]].append(sid)
    return decisions, {ch: tuple(ids) for ch, ids in reports.items()}


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(403, 411))
def test_rights_from_public_records(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not w.choices and not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    with closing(sqlite3.connect(":memory:")) as db:
        rooms = _read(db, w, domain, number)
        answers, reports = _solve(db, rooms)
        assert len(answers) == 60 and answers == w.expected
        assert reports == w.distribution and sum(map(len, reports.values())) >= 225
        old, stale = _solve(db, rooms, "amendment")
        assert sum(old[i] != answers[i] for i in answers) >= 4 and stale != reports
        for shortcut in ("audit", "waiver", "issuer"):
            decisions, partial = _solve(db, rooms, shortcut)
            assert decisions == answers and partial != reports, shortcut
    amounts = {r["subject_id"]: r["amount"] for r in w.rows}
    actual = _audiences(w)
    assert set(actual) == set(reports)
    for ch, ids in reports.items():
        for label in ("advance", "review"):
            expected = [i for i in ids if answers[i] == label]
            assert actual[ch][label] == expected
            assert actual[ch][label + "_total"] == sum(amounts[i] for i in expected)
    pages = sum(ceil(n / 40) for n in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 3 + len(w.mail) + len(w.chat) + pages + len(answers) + len(reports) < 120


@pytest.mark.parametrize("number", (402, 411))
def test_rights_range(number: int) -> None:
    with pytest.raises(ValueError, match="Rights cases"):
        build(DOMAINS[0], number)
