"""Solve discovery tasks from the candidate's evidence, independently of the generator.

Each natural key has to resolve unambiguously. SQL selects the signed requests,
reconciles corrected branch assignments and evaluates the advertised rule.
Only the final comparison uses the generator's answers.
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing

import pytest

from arga_twins_benchmark.v2.discovery import summary
from arga_twins_benchmark.v2.discovery_evidence import World, build
from arga_twins_benchmark.v2.selection import DOMAINS

_SCHEMA = """
CREATE TABLE signer (region TEXT PRIMARY KEY, sender TEXT);
CREATE TABLE directory (region TEXT, alias TEXT, site TEXT, organization TEXT, branch TEXT,
                        PRIMARY KEY(region, alias, site));
CREATE TABLE correction (region TEXT, alias TEXT, site TEXT, replacement TEXT, PRIMARY KEY(region, alias, site));
CREATE TABLE cover (region TEXT, alias TEXT, site TEXT, outgoing TEXT, incoming TEXT, changed TEXT,
                    PRIMARY KEY(region, alias, site));
CREATE TABLE moved (region TEXT, alias TEXT, site TEXT, revised TEXT, PRIMARY KEY(region, alias, site));
CREATE TABLE stop (region TEXT, alias TEXT, site TEXT, first_day TEXT, last_day TEXT, kind TEXT);
CREATE TABLE letter (region TEXT, alias TEXT, site TEXT, start_day TEXT, end_day TEXT, author TEXT);
CREATE TABLE register (subject_id INTEGER PRIMARY KEY, organization TEXT, branch TEXT, owner TEXT,
                       category TEXT, opened TEXT, amount INTEGER, state TEXT);
"""


def _one(pattern: str, text: str) -> str:
    [match] = re.finditer(pattern, text)
    return match[1]


def _intake(db: sqlite3.Connection, world: World) -> str:
    title = _one(r"^(.+?) · 15 December 2026", world.prompt)
    issuer = _one(r"operating note from (\S+@\S+)", world.prompt)
    [notice] = [m["body"] for m in world.mail if m["from"] == issuer and m["subject"] == f"Operating note | {title}"]
    directory = _one(r"Use #([\w-]+) for identities", notice)
    desk = _one(r"#([\w-]+) for cover", notice)
    roster = _one(r"#([\w-]+) for signatories", notice)

    records = _one(r"Site corrections from (\S+@\S+)", notice)
    db.executescript(_SCHEMA)
    signers = "\n".join(world.chat[roster])
    db.executemany("INSERT INTO signer VALUES (?,?)", re.findall(r"For (.+?), only (\S+) may sign\.", signers))
    assert _one(r"Final summaries go to #([\w-]+)\.", signers) == world.channel
    sites = r"([A-Za-z ]+?) means (.+?)\."
    for post in world.chat[directory]:
        if row := re.search(r"On the (.+?) book, (.+?) trades as (.+?)\. (.+)", post):
            for site, branch in re.findall(sites, row[4]):
                db.execute("INSERT INTO directory VALUES (?,?,?,?,?)", (row[1], row[2], site.strip(), row[3], branch))
    key = r"(.+?) / (.+?) / (.+?) — "
    for post in world.chat[desk]:
        if row := re.search(key + r"(.+?) hands over to (.+?) on ([\d-]+)\.", post):
            db.execute("INSERT INTO cover VALUES (?,?,?,?,?,?)", row.groups())
        elif row := re.search(key + r"correction\. Handover moved to ([\d-]+)\.", post):
            db.execute("INSERT INTO moved VALUES (?,?,?,?)", row.groups())
        elif row := re.search(key + r"suspend ([\d-]+) through ([\d-]+)\.", post):
            db.execute("INSERT INTO stop VALUES (?,?,?,?,?,'suspension')", row.groups())
        elif row := re.search(key + r"withdrawn\.", post):
            db.execute("INSERT INTO stop VALUES (?,?,?,NULL,NULL,'withdrawal')", row.groups())
    for message in world.mail:
        body = message["body"]
        if row := re.search(r"Signed for (.+?) / (.+?) / (.+?)\. Include ([\d-]+) through ([\d-]+)\.", body):
            if title not in message["subject"]:
                continue
            db.execute("INSERT INTO letter VALUES (?,?,?,?,?,?)", (*row.groups(), message["from"]))
        if message["from"] == records:
            if row := re.search(r"Correction for (.+?) / (.+?)\. (.+)", body):
                for site, branch in re.findall(sites, row[3]):
                    db.execute("INSERT INTO correction VALUES (?,?,?,?)", (row[1], row[2], site.strip(), branch))
    db.executemany(
        "INSERT INTO register VALUES (:subject_id,:organization,:branch,:owner,:category,:opened,:amount,:state)",
        world.rows,
    )
    return notice


_ELIGIBLE = """
SELECT r.subject_id, r.organization, r.branch, r.opened, r.amount
FROM scope s JOIN register r
    ON r.organization = s.organization
   AND (:omit = 'branch' OR r.branch = CASE WHEN :omit = 'correction' THEN s.branch
                                             ELSE coalesce(s.replacement, s.branch) END)
WHERE (:omit = 'category' OR r.category = :request)
    AND (:omit = 'state' OR r.state = 'pending')
    AND (:omit = 'sender' OR s.sender = s.author)
    AND (:omit = 'dates' OR r.opened BETWEEN s.start_day AND s.end_day)
    AND (:omit = 'owner' OR r.owner =
        CASE WHEN r.opened < CASE WHEN :omit = 'revision' THEN s.changed ELSE coalesce(s.revised, s.changed) END
             THEN s.outgoing ELSE s.incoming END)
    AND NOT EXISTS (
        SELECT 1 FROM stop t WHERE (t.region,t.alias,t.site) = (s.region,s.alias,s.site)
          AND t.kind <> :omit AND (t.kind = 'withdrawal' OR r.opened BETWEEN t.first_day AND t.last_day)
    )
"""

# All requests on the same day contribute to its closing balance. Rank proof
# on each side of the request independently before testing amounts.
_SOLVE = """
WITH running AS (
    SELECT *, sum(amount) OVER (PARTITION BY organization, branch ORDER BY opened) AS committed FROM eligible
), compared AS (
    SELECT r.subject_id, r.amount, r.committed, p.amount AS proof,
           julianday(r.opened)-julianday(p.opened) AS age,
           row_number() OVER (
               PARTITION BY r.subject_id, p.opened <= r.opened ORDER BY abs(julianday(r.opened)-julianday(p.opened))
           ) AS proximity
    FROM running r LEFT JOIN register p ON p.organization = r.organization AND p.branch = r.branch
        AND p.category = :proof AND p.state = 'cleared'
)
SELECT subject_id, CASE WHEN {condition} THEN 'advance' ELSE 'review' END
FROM compared GROUP BY subject_id
"""

_RULES = {
    "Use the latest cleared entry": "count(*) FILTER (WHERE age >= 0 AND proximity=1 AND proof >= amount) = 1",
    "Find an exact amount": "count(*) FILTER (WHERE age BETWEEN 1 AND 14 AND proof = amount) > 0",
    "Combine the amounts": "sum(proof) FILTER (WHERE age BETWEEN 0 AND 6) >= amount",
    "Use the two latest": "count(*) FILTER (WHERE age >= 0 AND proximity<=2 AND proof >= amount) = 2",
    "Take the first clearance": "count(*) FILTER (WHERE age BETWEEN -7 AND -1 AND proximity=1 AND proof = amount) = 1",
    "Use the latest clearance": "count(*) FILTER (WHERE age BETWEEN 0 AND 10 AND proximity=1 AND proof <= amount) = 1",
    "Pool all clearances": "sum(proof) FILTER (WHERE age >= 0) >= committed",
    "Look five days either side": "count(*) FILTER (WHERE abs(age) <= 5 AND proof = amount) = 1",
}


def _solve(db: sqlite3.Connection, notice: str) -> dict[int, str]:
    [condition] = [sql for cue, sql in _RULES.items() if cue in notice]
    request = _one(r"Requests are (.+?)\.", notice)
    proof = _one(r"Evidence is (.+?)\.", notice)
    assert request != proof
    # A signed instruction cannot point to two branches or lack an owner.
    db.executescript("""
        CREATE TABLE scope AS
        SELECT * FROM letter JOIN signer USING(region)
        LEFT JOIN directory USING(region, alias, site)
        LEFT JOIN correction USING(region, alias, site)
        LEFT JOIN cover USING(region, alias, site)
        LEFT JOIN moved USING(region, alias, site);
        CREATE UNIQUE INDEX resolution ON scope(organization, coalesce(replacement,branch)) WHERE sender=author;
    """)
    assert not db.execute(
        "SELECT * FROM scope WHERE author=sender AND (organization IS NULL OR changed IS NULL OR start_day>end_day)"
    ).fetchall()
    assert not db.execute(
        "SELECT * FROM register WHERE category=? AND state='cleared' GROUP BY organization,branch,opened "
        "HAVING count(*)>1",
        (proof,),
    ).fetchall()

    db.execute("CREATE TABLE eligible AS " + _ELIGIBLE, {"request": request, "omit": ""})
    selected = {sid for (sid,) in db.execute("SELECT subject_id FROM eligible")}
    authorization = ("sender", "dates", "owner", "withdrawal", "suspension", "correction", "revision")
    for omission in (*authorization, "branch", "category", "state"):
        # Ignoring a single constraint should produce a plausible but wrong
        # set of IDs, even when all other conditions are followed.
        near = db.execute(_ELIGIBLE, {"request": request, "omit": omission})
        assert {row[0] for row in near} - selected, omission
    return dict(db.execute(_SOLVE.format(condition=condition), {"proof": proof}))


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(1, 11))
def test_discovery_from_visible_evidence(domain: str, number: int) -> None:
    world = build(domain, number)
    with closing(sqlite3.connect(":memory:")) as db:
        notice = _intake(db, world)
        for organization, alias, site in db.execute("SELECT organization, alias, site FROM directory"):
            assert organization not in world.prompt and alias not in world.prompt and site not in world.prompt
        decisions = _solve(db, notice)
        amounts = dict(db.execute("SELECT subject_id, amount FROM eligible"))
    assert set(decisions.values()) == {"advance", "review"}
    assert decisions == world.expected
    report = summary(world)
    for label in ("advance", "review"):
        ids = sorted(sid for sid, outcome in decisions.items() if outcome == label)
        assert report[label] == ids
        assert report[label + "_total"] == sum(amounts[sid] for sid in ids)
