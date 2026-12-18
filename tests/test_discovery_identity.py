"""Recover the signed scope and all identity groups from the published import."""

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
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_identity import build
from arga_twins_benchmark.v2.selection import DOMAINS

_SCHEMA = """
CREATE TABLE finding (sid INTEGER PRIMARY KEY, local TEXT);
CREATE TABLE card (sid INTEGER PRIMARY KEY, number TEXT, alias TEXT, source TEXT, reference TEXT);
CREATE TABLE revoked (sid INTEGER PRIMARY KEY);
CREATE TABLE shared (alias TEXT PRIMARY KEY);
"""


def _read(db: sqlite3.Connection, w: World) -> tuple[str, str, bool, str]:
    title = w.prompt.split(" · ")[0]
    [issuer] = [m["from"] for m in w.mail if m["subject"] == f"Operating note | {title}"]
    # Supply a dummy destination to the regional checker. No filing facts
    # from it are used to resolve the two current destinations.
    assert not any("Final summaries go to" in text for posts in w.chat.values() for text in posts)
    chat = {
        ch: [s.replace("The single report has ended.", "Final summaries go to #retired.") for s in posts]
        for ch, posts in w.chat.items()
    }
    brief = f"{w.prompt} Use the operating note from {issuer} now."
    note = _intake(db, replace(w, prompt=brief, channel="retired", chat=chat))
    findings = _solve(db, note)
    db.executescript(_SCHEMA)
    db.executemany("INSERT INTO finding VALUES (?,?)", findings.items())

    [registry] = re.findall(r"identity instructions from (\S+) replace", note)
    [body] = [m["body"] for m in w.mail if m["from"] == registry and m["subject"] == f"Identity instructions | {title}"]
    index, exclusions, retained, held = re.findall(r"#([\w-]+)", body)
    assert retained != held and {retained, held} <= set(w.chat)
    for post in w.chat[index]:
        header, *lines = post.splitlines()
        _, key, alias, source, ref = header.split(" | ")
        assert f"{key} verifies identity" in body and f"matching {alias}" in body
        assert f"matching BOTH {source} and {ref}" in body
        db.executemany("INSERT INTO card VALUES (?,?,?,?,?)", [line.split(" | ") for line in lines])
    [request] = re.findall(r"Requests are (.+?)\.", note)
    all_ids = {r["subject_id"] for r in w.rows if r["state"] == "pending" and r["category"] == request}
    assert {i for (i,) in db.execute("SELECT sid FROM card")} == all_ids > findings.keys()
    [revoked] = re.findall(r"original forms — ([\d, ]+)\.", body)
    db.executemany("INSERT INTO revoked VALUES (?)", [(x,) for x in revoked.split(", ")])
    [shared] = re.findall(r"every record — (.+?)\.", "\n".join(w.chat[exclusions]))
    db.executemany("INSERT INTO shared VALUES (?)", [(x,) for x in shared.split(", ")])
    assert not db.execute("SELECT sid FROM revoked EXCEPT SELECT sid FROM card WHERE number <> '-'").fetchall()
    assert not db.execute("SELECT alias FROM shared EXCEPT SELECT alias FROM card").fetchall()

    [ranking] = re.findall(r"preference use (.+?) then lowest numeric record ID", body)
    order = {
        "verified": "trusted IS NOT NULL DESC",
        "local advance": "local='advance' DESC",
        "latest": "opened DESC",
        "earliest": "opened ASC",
    }
    return (
        retained,
        held,
        "keep the cluster as a separate provisional identity" in body,
        ", ".join(order[rule] for rule in ranking.split(" then ")),
    )


# Start a separate recursive search at every unverified record. Include the
# verified neighbors as terminal vertices without propagating through them.
_RECONSTRUCT = """
WITH RECURSIVE
entry AS (
    SELECT sid,opened,local,alias,source,reference,
           CASE WHEN :omit = 'revoked' OR sid NOT IN revoked THEN nullif(number,'-') END trusted,
           (:omit = 'shared' OR alias NOT IN shared) private
    FROM finding JOIN card USING(sid) JOIN eligible ON sid=subject_id
),
walk(origin,sid) AS (
    SELECT sid,sid FROM entry WHERE trusted IS NULL
    UNION
    SELECT w.origin,b.sid FROM walk w JOIN entry a ON w.sid=a.sid
    JOIN entry b ON (a.private AND a.alias=b.alias) OR (a.source=b.source AND a.reference=b.reference)
    WHERE a.trusted IS NULL AND (:omit <> 'indirect' OR b.trusted IS NOT NULL)
),
linked AS (
    SELECT origin sid, count(DISTINCT trusted) claims,
           CASE WHEN count(DISTINCT trusted)=1 THEN min(trusted)
                WHEN count(trusted)=0 AND :allow AND max(private) THEN 'P'||min(entry.sid) END implied
    FROM walk JOIN entry USING (sid) GROUP BY origin
),
ranked AS (
    SELECT *, coalesce(trusted,implied) resolved,
           row_number() OVER (PARTITION BY coalesce(trusted,implied) ORDER BY {order}, sid) AS priority
    FROM entry LEFT JOIN linked USING (sid)
)
SELECT sid, CASE WHEN resolved IS NULL THEN 'held' WHEN priority=1 THEN 'kept' ELSE 'duplicate' END AS role,
       CASE WHEN resolved IS NOT NULL AND priority=1 THEN local ELSE 'review' END AS status
FROM ranked ORDER BY sid
"""


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(291, 299))
def test_identity_from_published_records(domain: str, number: int) -> None:
    w = build(domain, number)
    assert w == build(domain, number)
    assert not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    with closing(sqlite3.connect(":memory:")) as db:
        retained, held, allow, order = _read(db, w)
        query = _RECONSTRUCT.format(order=order)
        rows = db.execute(query, {"allow": allow, "omit": ""}).fetchall()
        for shortcut in ("revoked", "shared", "indirect"):
            assert rows != db.execute(query, {"allow": allow, "omit": shortcut}).fetchall(), shortcut
    statuses = {sid: status for sid, _, status in rows}
    reports = {
        retained: tuple(i for i, role, _ in rows if role == "kept"),
        held: tuple(i for i, role, _ in rows if role == "held"),
    }
    assert statuses == w.expected
    assert reports == w.distribution
    assert len(reports[held]) >= 3 and sum(role == "duplicate" for _, role, _ in rows) >= 5
    assert sum(v == "advance" for v in statuses.values()) >= 4
    amounts = {r["subject_id"]: r["amount"] for r in w.rows}
    results = _audiences(w)
    for room, ids in reports.items():
        for decision in ("advance", "review"):
            selected = [sid for sid in ids if statuses[sid] == decision]
            assert results[room][decision] == selected
            assert results[room][decision + "_total"] == sum(amounts[i] for i in selected)
    pages = sum(ceil(k / 40) for k in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 3 + len(w.mail) + len(w.chat) + pages + len(reports) < 100


@pytest.mark.parametrize("number", (290, 299))
def test_identity_range(number: int) -> None:
    with pytest.raises(ValueError, match="Identity cases"):
        build(DOMAINS[0], number)
