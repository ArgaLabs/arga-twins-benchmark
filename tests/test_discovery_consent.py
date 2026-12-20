"""Derive each consent and disclosure directly from the published agreements and filings."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from contextlib import closing

import pytest

from arga_twins_benchmark.v2.discovery import _audiences  # pyright: ignore[reportPrivateUsage]
from arga_twins_benchmark.v2.discovery_consent import build
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.selection import DOMAINS

_SCHEMA = """
CREATE TABLE filing (sid INTEGER PRIMARY KEY, firm, site, author, purpose, opened, state);
CREATE TABLE staff (author PRIMARY KEY, team UNIQUE);
CREATE TABLE route (purpose, priority INT, team, PRIMARY KEY(purpose, priority));
CREATE TABLE checker (priority INT PRIMARY KEY, team);
CREATE TABLE customer (firm PRIMARY KEY, exclusion, onward INT);
CREATE TABLE site (firm, site, original, current_name, PRIMARY KEY(firm,site));
CREATE TABLE standing (firm, purpose, release INT, PRIMARY KEY(firm,purpose));
CREATE TABLE motion (firm, site, purpose, author, release INT, PRIMARY KEY(firm,site,purpose));
CREATE TABLE withdrawn (firm, site, purpose, PRIMARY KEY(firm,site,purpose));
CREATE TABLE endorsement (firm, site, purpose, official INT, PRIMARY KEY(firm,site,purpose,official));
"""


def _evidence(db: sqlite3.Connection, w: World) -> tuple[dict[str, str], dict[str, str]]:
    db.executescript(_SCHEMA)
    db.executemany(
        "INSERT INTO filing VALUES (:subject_id,:organization,:branch,:owner,:category,:opened,:state)", w.rows
    )
    title = w.prompt.split(" · ")[0]
    [letter] = [m for m in w.mail if m["subject"].startswith(f"December instructions | {title} for ")]
    policy = letter["body"]
    first, last = re.findall(r"\d{4}-\d{2}-\d{2}", policy)
    [restricted] = re.findall(r"Requests for (.+?) also require an independent checker", policy)
    authorities, cover, changes, staff = re.findall(r"#([\w-]+)", policy)
    assert "across its sites and purposes" in policy and "one summary per listed team" in policy
    prior = {"withhold": 0, "home only": 1, "cover allowed": 2}
    rooms: dict[str, str] = {}
    for text in w.chat[staff]:
        if m := re.fullmatch(r"(.+?) works in (.+?)\. Deliver to #([\w-]+)\.", text):
            db.execute("INSERT INTO staff VALUES (?,?)", (m[1], m[2]))
            rooms[m[2]] = m[3]
        else:
            team, room = text.removesuffix(".").split(" receives files in #")
            rooms[team] = room
    assert len(rooms) == len(set(rooms.values())) == 8
    assert set(rooms.values()) <= w.chat.keys() and w.channel not in rooms.values()
    for text in w.chat[cover][1:]:
        service, offices = text.split(" — ")
        for rank, name in enumerate(offices.split(", ")):
            assert name in rooms
            if service == "Independent checkers in order":
                db.execute("INSERT INTO checker VALUES (?,?)", (rank, name))
            else:
                db.execute("INSERT INTO route VALUES (?,?,?)", (service, rank, name))
    assert db.execute("SELECT count(*) FROM route").fetchone() == (9,)
    corrections = "\n".join(w.chat[changes])
    moves = re.findall(r"^(.+?) exchanged its two stewards\.", corrections, re.M)
    cancellations = re.findall(r"^(.+?) / (.+?) / (.+?) — petition withdrawn\.", corrections, re.M)
    assert len(moves) == 2 and len(cancellations) == 4
    db.executemany("INSERT INTO withdrawn VALUES (?,?,?)", cancellations)
    locations: dict[str, str] = {}
    for line in w.chat[authorities][1:]:
        company, director = line.split(" — ")
        [agreement] = [
            m["body"] for m in w.mail if m["subject"] == f"Signed agreement | {company}" and m["from"] == director
        ]
        [term] = re.findall(r"Exclude (.+?) from every duty\. Onward authority is (granted|refused)\.", agreement)
        ban, onward = term
        assert ban in rooms
        db.execute("INSERT INTO customer VALUES (?,?,?)", (company, ban, int(onward == "granted")))
        sites = re.findall(r"^(.+?) — (.+?) signs in #([\w-]+)\.$", agreement, re.M)
        assert len(sites) == 2
        for site, steward, room in sites:
            assert locations.setdefault(room, site) == site
            [other] = [name for location, name, _ in sites if location != site]
            db.execute(
                "INSERT INTO site VALUES (?,?,?,?)", (company, site, steward, other if company in moves else steward)
            )
        for rule in agreement.splitlines()[4:]:
            purpose, value = rule.split(" — ")
            db.execute("INSERT INTO standing VALUES (?,?,?)", (company, purpose, prior[value]))
        for message in w.mail:
            if message["subject"] == f"December amendments | {company}":
                for clause in message["body"].splitlines()[1:]:
                    site, purpose = clause.split(" / ")
                    db.execute(
                        "INSERT INTO endorsement VALUES (?,?,?,?)",
                        (company, site, purpose, int(message["from"] == director)),
                    )
    for room, site in locations.items():
        assert w.chat[room][0].startswith(f"Signed petitions from {site}.")
        for text in w.chat[room][1:]:
            [entry] = re.findall(r"^(.+?) — For (.+?), change (.+?) to (.+?)\.$", text)
            signer, company, purpose, value = entry
            db.execute("INSERT INTO motion VALUES (?,?,?,?,?)", (company, site, purpose, signer, prior[value]))
    assert db.execute("SELECT count(*) FROM motion").fetchone() == (20,)
    return rooms, {"first": first, "last": last, "special": restricted}


_REPLAY = """
WITH eligible AS (
    SELECT f.*,s.original,s.current_name,b.release AS baseline,c.exclusion,c.onward,t.team AS filing_team
    FROM filing f JOIN site s USING(firm,site)
    JOIN customer c USING(firm) JOIN standing b USING(firm,purpose)
    JOIN staff t USING(author)
    WHERE state='pending' AND opened BETWEEN :first AND :last
        AND purpose IN (SELECT purpose FROM route)
), resolutions AS (
    SELECT e.*,CASE WHEN
        m.author=CASE WHEN :omit='move' THEN original ELSE current_name END
        AND (:omit='withdrawal' OR w.firm IS NULL)
        AND ((:omit<>'tightening' AND m.release<baseline) OR EXISTS (
            SELECT 1 FROM endorsement a
            WHERE (a.firm,a.site,a.purpose)=(e.firm,e.site,e.purpose)
              AND (a.official=1 OR :omit='signer') AND :omit<>'expansion'
        )) THEN m.release ELSE baseline END AS permitted
    FROM eligible e LEFT JOIN motion m USING(firm,site,purpose)
    LEFT JOIN withdrawn w USING(firm,site,purpose)
), excluded AS (
    SELECT e.sid,x.filing_team AS team FROM eligible e JOIN eligible x USING(firm,opened)
    WHERE :omit<>'peer' OR e.sid=x.sid
    UNION SELECT sid,exclusion FROM eligible WHERE :omit<>'veto'
), possibilities AS (
    SELECT e.sid,r.team,r.priority,row_number() OVER (PARTITION BY e.sid ORDER BY r.priority) AS place
    FROM resolutions e JOIN route r USING(purpose)
    WHERE (e.sid,r.team) NOT IN excluded AND e.permitted>0
        AND (r.priority=0 OR (e.permitted=2 AND (r.priority=1 OR e.onward=1 OR :omit='onward')))
), duties AS (
    SELECT e.sid,p.team AS lead,p.priority,e.purpose=:special AS needs_check,
        (SELECT c.team FROM checker c WHERE c.team<>p.team AND (e.sid,c.team) NOT IN excluded
         ORDER BY c.priority LIMIT 1) AS verifier
    FROM resolutions e LEFT JOIN possibilities p ON p.sid=e.sid AND p.place=1
), verdict AS (
    SELECT *,lead IS NOT NULL AND (NOT needs_check OR verifier IS NOT NULL) AS ok FROM duties
)
SELECT sid,ok,lead FROM verdict WHERE ok
UNION SELECT sid,ok,verifier FROM verdict WHERE ok AND needs_check
UNION SELECT sid,ok,'Privacy' FROM verdict WHERE NOT ok
UNION SELECT sid,ok,'Assurance' FROM verdict WHERE (ok AND priority>0) OR (NOT ok AND lead IS NOT NULL)
"""


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(267, 275))
def test_disclosure_authority(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"[#@\d]|batch", w.prompt.replace("15 December 2026", ""))
    assert w.title.split(" for ")[-1] not in w.prompt
    assert len({r["subject_id"] for r in w.rows}) == len(w.rows)
    assert all(
        r.keys() == {"subject_id", "organization", "branch", "owner", "category", "opened", "amount", "state"}
        for r in w.rows
    )
    with closing(sqlite3.connect(":memory:")) as db:
        rooms, args = _evidence(db, w)
        observed = db.execute(_REPLAY, {**args, "omit": ""}).fetchall()
        for skip in ("move", "withdrawal", "signer", "expansion", "tightening", "peer", "veto", "onward"):
            assert set(db.execute(_REPLAY, {**args, "omit": skip})) != set(observed), skip
    decisions = {sid: "advance" if ok else "review" for sid, ok, _ in observed}
    assert decisions == w.expected and len(decisions) == 24
    assert min(Counter(decisions.values()).values()) >= 5
    audiences = {room: tuple(sorted(sid for sid, _, p in observed if p == team)) for team, room in rooms.items()}
    assert w.distribution == audiences and len(set(audiences.values())) == 8 and all(audiences.values())
    assert set(audiences[rooms["Privacy"]]).intersection(audiences[rooms["Assurance"]])
    amounts = {r["subject_id"]: r["amount"] for r in w.rows}
    reports = _audiences(w)
    assert reports.keys() == audiences.keys()
    for channel, ids in audiences.items():
        for label in ("advance", "review"):
            expected = [i for i in ids if decisions[i] == label]
            assert reports[channel][label] == expected
            assert reports[channel][label + "_total"] == sum(amounts[i] for i in expected)
    # One page per organization prefix. All evidence needed by the policy is in these three sources.
    pages = Counter(r["organization"].split()[0] for r in w.rows)
    assert len(pages) == 2 and max(pages.values()) <= 40
    assert 3 + len(w.mail) + len(w.chat) + len(pages) + len(reports) <= 40


@pytest.mark.parametrize("number", (266, 275))
def test_consent_range(number: int) -> None:
    with pytest.raises(ValueError, match="Consent cases"):
        build(DOMAINS[0], number)
