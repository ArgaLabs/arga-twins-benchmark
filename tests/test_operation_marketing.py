"""Reconstruct conversion credit from regional registers and the raw campaign history."""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_operations import build
from arga_twins_benchmark.v2.history import journal

_SCHEMA = """
CREATE TABLE cohort(sid INTEGER PRIMARY KEY, company TEXT, branch TEXT, opened TEXT, signups INTEGER);
CREATE TABLE activity(event INTEGER PRIMARY KEY, sid INTEGER, day TEXT, units INTEGER, channel TEXT, reverses INTEGER);
CREATE INDEX by_original ON activity(reverses);
CREATE TABLE program(company TEXT, home INTEGER, sister INTEGER, assist INTEGER, method TEXT,
                     revision INTEGER, PRIMARY KEY(company, revision));
CREATE TABLE partnership(company TEXT PRIMARY KEY, partner TEXT);
CREATE TABLE joint(channel TEXT PRIMARY KEY);
CREATE TABLE used(event INTEGER PRIMARY KEY);
CREATE VIEW available AS
SELECT event,day,units,channel,company,branch
FROM activity JOIN cohort USING(sid)
WHERE units > 0 AND event NOT IN used
AND NOT EXISTS (SELECT 1 FROM activity a WHERE a.reverses=activity.event);
"""


def _terms(db: sqlite3.Connection, board: str, amendment: str) -> None:
    pattern = r"^(.+?) — limits in days for home (\d+), sister (\d+), assist (\d+)\. Apply (\w+) credit\.$"
    for revision, text in enumerate((board, amendment)):
        rows = re.findall(pattern, text, re.M)
        assert len(rows) == (6 if revision == 0 else 3)
        db.executemany("INSERT INTO program VALUES (?,?,?,?,?,?)", [(*row, revision) for row in rows])
    for a, b in re.findall(r"^Reciprocal partners — (.+?) / (.+?)\.$", board, re.M):
        db.executemany("INSERT INTO partnership VALUES (?,?)", [(a, b), (b, a)])
    [joint] = re.findall(r"^Joint campaigns — (.+?)\.$", board, re.M)
    db.executemany("INSERT INTO joint VALUES (?)", [(c,) for c in joint.split(", ")])
    assert db.execute("SELECT count(*) FROM partnership").fetchone() == (6,)
    assert db.execute("SELECT count(*) FROM joint").fetchone() == (3,)
    assert not db.execute("SELECT company FROM cohort EXCEPT SELECT company FROM partnership").fetchall()
    assert not db.execute("SELECT company FROM program EXCEPT SELECT company FROM cohort").fetchall()


_QUERY = """
WITH terms AS (
    SELECT * FROM cohort JOIN program USING(company) JOIN partnership USING(company)
    WHERE sid=:sid AND (revision=0 OR :skip<>'amendment') ORDER BY revision DESC LIMIT 1
), closing_touch AS (
    SELECT a.* FROM available a JOIN terms t USING(company)
    WHERE a.units >= t.signups AND a.day <= t.opened
      AND julianday(t.opened)-julianday(a.day) <=
          CASE WHEN a.branch=t.branch THEN t.home WHEN :skip='sisters' THEN -1 ELSE t.sister END
    ORDER BY a.day DESC, a.event DESC LIMIT 1
), assist AS (
    SELECT a.* FROM available a, closing_touch c, terms t
    WHERE a.units >= t.signups AND (a.day,a.event) < (c.day,c.event)
      AND julianday(c.day)-julianday(a.day) <= t.assist AND c.channel <> a.channel
      AND (a.company=t.company OR (:skip<>'partners' AND a.company=t.partner AND a.channel IN joint))
    ORDER BY a.day DESC, a.event DESC LIMIT 1
)
SELECT c.event, a.event,
    lower(coalesce(CASE WHEN t.method='origin' THEN a.channel END,c.channel,'direct'))
FROM terms t LEFT JOIN closing_touch c ON true LEFT JOIN assist a ON true
"""


def _solve(db: sqlite3.Connection, skip: str = "") -> dict[int, str]:
    db.execute("DELETE FROM used")
    results: dict[int, str] = {}
    for (sid,) in db.execute("SELECT sid FROM cohort ORDER BY opened,signups DESC,sid"):
        [(close, assist, channel)] = db.execute(_QUERY, {"sid": sid, "skip": skip})
        if skip != "consumption":
            db.executemany("INSERT INTO used VALUES (?)", [(i,) for i in (close, assist) if i is not None])
        results[sid] = channel
    return results


def _public(db: sqlite3.Connection, w: World, number: int) -> None:
    title = w.prompt.split(" · 15 December 2026")[0]
    [rules] = [m["body"] for m in w.mail if m["subject"] == f"Signed instructions | {title}"]
    [records] = re.findall(r"site corrections from (\S+) throughout", rules)
    [issuer] = re.findall(r"signed amendment from (\S+@\w+\.\w+)\.", rules)
    mail = {(m["from"], m["subject"]): m["body"] for m in w.mail}
    corrections = mail[records, "Signed site corrections"]
    amendment = mail[issuer, f"Signed amendment | {title}"]
    assert "Replace the board terms" in amendment
    sites, campaigns = re.findall(r"#([\w-]+)", rules)
    allowed: dict[str, set[str]] = {}
    for text in w.chat[sites]:
        firm, names = text.split(" — ")
        allowed[firm] = set(names.split(", "))
    for firm, old, new in re.findall(r"^(.+?) — replace (.+?) with (.+?)\.$", corrections, re.M):
        allowed[firm].remove(old)
        allowed[firm].add(new)
    assert "pending conversion opened 2 through 13 December 2026" in rules
    assert "24 November through 14 December 2026" in rules
    assert "even when only the close gets credit" in rules
    db.executescript(_SCHEMA)
    for row in w.rows:
        if (
            row["branch"] in allowed[row["organization"]]
            and row["state"] == "pending"
            and row["category"] == "conversion"
            and "2026-12-02" <= row["opened"] <= "2026-12-13"
        ):
            db.execute("INSERT INTO cohort VALUES (:subject_id,:organization,:branch,:opened,:amount)", row)
            postings = [
                e
                for e in journal("marketing", 230000 + number, row["subject_id"])
                if "2026-11-24" <= e["occurred_on"] <= "2026-12-14"
            ]
            assert len(postings) <= 40
            db.executemany(
                "INSERT INTO activity VALUES "
                "(:event_id,:subject_id,:occurred_on,:units,:workstream,:reverses_event_id)",
                postings,
            )
    _terms(db, "\n".join(w.chat[campaigns]), amendment)


@pytest.mark.parametrize("number", range(299, 307))
def test_conversion_attribution(number: int) -> None:
    w = build("marketing", number)
    assert w == build("marketing", number)
    assert w.distribution is None and not w.channel
    with closing(sqlite3.connect(":memory:")) as db:
        _public(db, w, number)
        results = _solve(db)
        assert len(results) == 54 and set(results.values()) == set(w.choices)
        assert results == w.expected
        for skip, minimum in (("amendment", 5), ("partners", 4), ("consumption", 5), ("sisters", 3)):
            other = _solve(db, skip)
            assert sum(results[sid] != other[sid] for sid in results) >= minimum, skip
