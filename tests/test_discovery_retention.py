"""Independently reconstruct every protected calendar day from signed notices."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from contextlib import closing
from math import ceil

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_retention import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

_SCHEMA = """
CREATE TABLE scope(company TEXT, branch TEXT, grouping TEXT, lead TEXT, deputy TEXT, PRIMARY KEY(company,branch));
CREATE TABLE packet(sid INTEGER PRIMARY KEY, company TEXT, branch TEXT, owner TEXT, opened TEXT, amount INTEGER);
CREATE TABLE entry(event INTEGER PRIMARY KEY, sid INTEGER, day TEXT, stream TEXT, units INTEGER, reverses INTEGER);
CREATE TABLE assignment(stream TEXT PRIMARY KEY, matter TEXT UNIQUE, minimum INTEGER);
CREATE TABLE linkage(first_matter TEXT, second_matter TEXT);
CREATE TABLE notice(matter TEXT, begins TEXT, ends TEXT, revision INTEGER, PRIMARY KEY(matter,begins,revision));
CREATE TABLE exemption(company TEXT PRIMARY KEY, matter TEXT);
"""


def _notices(db: sqlite3.Connection, posts: list[str], revision: int) -> None:
    for text in posts:
        matter, clauses = text.split(" — ")
        for clause in clauses.split(" / "):
            match = re.fullmatch(r"issued ([\d-]+), (?:released ([\d-]+)|still open)", clause)
            assert match
            db.execute("INSERT INTO notice VALUES (?,?,?,?)", (matter, *match.groups(), revision))


def _read(db: sqlite3.Connection, w: World, domain: str, number: int) -> dict[str, str | int]:
    title = w.prompt.split(" · ")[0]
    [policy] = [m["body"] for m in w.mail if m["subject"] == "Retention schedule | " + title]
    [authority] = re.findall(r"signed corrections and exemptions from (\S+@\w+\.\w+)\.", policy)
    letters = {m["subject"]: m["body"] for m in w.mail if m["from"] == authority}
    filing, index, links, holds = re.findall(r"#([\w-]+)", policy)
    db.executescript(_SCHEMA)
    for text in w.chat[filing]:
        match = re.fullmatch(r"(.+?) — (.+?)\. Sequence by (company|branch)\. Full copies by (.+?) and (.+?)\.", text)
        assert match
        company, branches, grouping, lead, deputy = match.groups()
        for branch in branches.split(", "):
            db.execute("INSERT INTO scope VALUES (?,?,?,?,?)", (company, branch, grouping, lead, deputy))
    db.executemany(
        "INSERT INTO assignment VALUES (?,?,?)",
        re.findall(r"^(.+?) — (.+?), minimum (\d+) units\.$", "\n".join(w.chat[index]), re.M),
    )
    db.executemany(
        "INSERT INTO linkage VALUES (?,?)",
        re.findall(r"^(.+?) also covers (.+?)\.$", "\n".join(w.chat[links]), re.M),
    )
    _notices(db, w.chat[holds], 0)
    _notices(db, letters["Signed corrections | legal holds"].splitlines()[1:], 1)
    db.executemany(
        "INSERT INTO exemption VALUES (?,?)",
        re.findall(r"^(.+?) exempt from (.+?)\.$", letters["Signed exemptions | legal holds"], re.M),
    )
    assert db.execute("SELECT count(*) FROM scope").fetchone() == (18,)
    assert db.execute("SELECT count(*) FROM assignment").fetchone() == (6,)
    assert db.execute("SELECT count(*) FROM linkage").fetchone() == (3,)
    assert db.execute("SELECT count(*) FROM notice").fetchone() == (18,)
    assert not db.execute("SELECT company FROM scope EXCEPT SELECT company FROM exemption").fetchall()
    [category, first, last] = re.findall(r"pending (.+?) records opened ([\d-]+) through ([\d-]+)", policy)[0]
    [start, end] = re.findall(r"activity from ([\d-]+) through ([\d-]+)", policy)[0]
    assert (start, end) == ("2026-11-24", "2026-12-14")
    scope = set(db.execute("SELECT company,branch FROM scope"))
    for row in w.rows:
        if (
            row["state"] == "pending"
            and row["category"] == category
            and first <= row["opened"] <= last
            and (row["organization"], row["branch"]) in scope
        ):
            db.execute("INSERT INTO packet VALUES (:subject_id,:organization,:branch,:owner,:opened,:amount)", row)
            seed = 210000 + DOMAINS.index(domain) * 10000 + number
            events = [e for e in journal(domain, seed, row["subject_id"]) if start <= e["occurred_on"] <= end]
            assert len(events) <= 40
            db.executemany(
                "INSERT INTO entry VALUES (:event_id,:subject_id,:occurred_on,:workstream,:units,:reverses_event_id)",
                events,
            )
    assert not db.execute("SELECT stream FROM entry EXCEPT SELECT stream FROM assignment").fetchall()
    [days, large] = re.findall(
        r"minimum is (\d+) counted days\. Add three days if the amount is at least (\d+)", policy
    )[0]
    return {"start": start, "end": end, "minimum": int(days), "large": int(large)}


# Every packet has a row for each possible day. Walk the two independent
# relations (linked matters and required bases) before counting free days.
_QUERY = """
WITH RECURSIVE
calendar(day) AS (
    SELECT :start UNION ALL SELECT date(day,'+1 day') FROM calendar WHERE day<:end
), series AS (
    SELECT sid, CASE WHEN owner NOT IN (lead, deputy) AND :omit<>'bases' THEN
        lag(sid) OVER (PARTITION BY company,CASE WHEN grouping='branch' THEN branch END ORDER BY opened,sid)
        END base
    FROM packet JOIN scope USING(company,branch)
), needs(dependent,sid,depth) AS (
    SELECT sid,sid,0 FROM series
    UNION ALL
    SELECT n.dependent,s.base,n.depth+1 FROM needs n JOIN series s USING(sid) WHERE s.base IS NOT NULL
), attachment(sid,matter,since) AS (
    SELECT e.sid,a.matter,max(e.day,p.opened)
    FROM entry e JOIN assignment a USING(stream) JOIN packet p USING(sid)
    WHERE e.units>=a.minimum AND NOT EXISTS(SELECT 1 FROM entry r WHERE r.reverses=e.event)
    UNION
    SELECT x.sid,l.second_matter,x.since FROM attachment x JOIN linkage l ON x.matter=l.first_matter
    WHERE :omit<>'links'
), valid AS (
    SELECT * FROM notice n WHERE revision = CASE WHEN :omit='corrections' THEN 0 ELSE
        (SELECT max(revision) FROM notice r WHERE r.matter=n.matter) END
), protected AS (
    SELECT DISTINCT a.sid,c.day
    FROM attachment a JOIN valid v USING(matter) JOIN packet p USING(sid)
    JOIN calendar c ON c.day>=a.since AND c.day>=v.begins AND (v.ends IS NULL OR c.day<v.ends)
    WHERE :omit='exemptions' OR (p.company,a.matter) NOT IN (SELECT company,matter FROM exemption)
), paused AS (
    SELECT DISTINCT n.sid,p.day FROM protected p JOIN needs n ON p.sid=n.dependent
), local_status AS (
    SELECT p.sid, CASE
        WHEN (p.sid,:end) IN (SELECT sid,day FROM protected) THEN 'hold'
        WHEN (p.sid,:end) IN (SELECT sid,day FROM paused) THEN 'support'
        WHEN count(*) FILTER (WHERE :omit='pauses' OR q.day IS NULL) <
            :minimum+3*(p.amount>=:large) THEN 'retain'
    END status FROM packet p JOIN calendar c ON c.day>p.opened
    LEFT JOIN paused q ON q.sid=p.sid AND c.day=q.day GROUP BY p.sid
)
SELECT x.sid,coalesce(x.status,
    CASE WHEN EXISTS(SELECT 1 FROM needs n JOIN local_status d ON n.dependent=d.sid
         WHERE n.sid=x.sid AND n.depth>0 AND d.status IS NOT NULL) THEN 'defer' ELSE 'expiry' END)
FROM local_status x
"""


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(315, 323))
def test_retention_from_signed_material(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not w.channel and w.distribution is None
    assert not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    with closing(sqlite3.connect(":memory:")) as db:
        settings = _read(db, w, domain, number)
        outcomes = dict(db.execute(_QUERY, {**settings, "omit": ""}))
        assert len(outcomes) == 54
        assert outcomes == w.expected
        assert set(outcomes.values()) == set(w.choices) == {"hold", "support", "retain", "defer", "expiry"}
        for omission, minimum in (("corrections", 4), ("links", 4), ("exemptions", 2), ("pauses", 4), ("bases", 7)):
            other = dict(db.execute(_QUERY, {**settings, "omit": omission}))
            assert sum(outcomes[i] != other[i] for i in outcomes) >= minimum, omission
    pages = sum(ceil(k / 40) for k in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 3 + len(w.mail) + len(w.chat) + pages + len(outcomes) < 100


@pytest.mark.parametrize("number", (314, 323))
def test_retention_range(number: int) -> None:
    with pytest.raises(ValueError, match="Retention cases"):
        build(DOMAINS[0], number)
