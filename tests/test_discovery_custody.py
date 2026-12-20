"""Recover the incident notices by walking copies backwards from the visible records."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import replace
from typing import NamedTuple

import pytest
from test_discovery_crosscheck import _ELIGIBLE, _intake  # pyright: ignore[reportPrivateUsage]

from arga_twins_benchmark.v2.discovery import summary
from arga_twins_benchmark.v2.discovery_custody import build
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


def _scope(w: World) -> dict[int, int]:
    # The regional cross-check expects a default reporting channel. Supply
    # a placeholder only to that parser after confirming none was advertised.
    title = w.prompt.split(" · ")[0]
    [issuer] = [m["from"] for m in w.mail if m["subject"] == f"Operating note | {title}"]
    assert not any("Final summaries go to #" in post for posts in w.chat.values() for post in posts)
    [roster] = [
        ch for ch, posts in w.chat.items() if any(f"Current December authority for {title}" in p for p in posts)
    ]
    inventory = replace(
        w,
        prompt=f"{w.prompt} Use the operating note from {issuer} now.",
        channel="unused",
        chat={**w.chat, roster: [*w.chat[roster], "Final summaries go to #unused."]},
    )
    with closing(sqlite3.connect(":memory:")) as db:
        note = _intake(db, inventory)
        assert "Only the incident teams receive reports" in note
        [request] = re.findall(r"Requests are (.+?)\.", note)
        db.execute("""
            CREATE VIEW scope AS
            SELECT * FROM letter JOIN signer USING(region)
            LEFT JOIN directory USING(region, alias, site)
            LEFT JOIN correction USING(region, alias, site)
            LEFT JOIN cover USING(region, alias, site)
            LEFT JOIN moved USING(region, alias, site)
        """)
        rows = db.execute(_ELIGIBLE, {"request": request, "omit": ""}).fetchall()
        amounts = {sid: n for sid, _, _, _, n in rows}
        assert len(amounts) == len(rows)
        return amounts


class Version(NamedTuple):
    date: str
    event: int
    sid: int
    stream: str
    region: str


type Node = tuple[Version, str]
type Inputs = dict[tuple[str, str], list[str]]


def _routes(lines: list[str]) -> Inputs:
    result: Inputs = {}
    for text in lines:
        [desk, part] = text.split(" — ")[0].split(" / ")
        sources = text.split(" — ")[1].removesuffix(".").split(" + ")
        assert (desk, part) not in result
        result[desk, part] = sources
    return result


def _audit(w: World, amounts: dict[int, int], seed: int, domain: str, *, omit: str = "") -> dict[str, set[int]]:
    mail = {m["subject"]: m["body"] for m in w.mail if m["from"] == "records@northstar.example"}
    rule = mail[f"Custody procedure | {w.prompt.split(' · ')[0]}"]
    assert "lower numeric event ID first" in rule and "frozen copies" in rule
    assert "both parts of that revision" in rule and "any defect or no revision remains" in rule
    [parts] = re.findall(r"two parts — (.+?) and (.+?)\.", rule)
    [start, end] = re.findall(r"\d{4}-\d\d-\d\d", rule)
    assert (start, end) == ("2026-11-24", "2026-12-14")
    base = _routes(w.chat["copy-desk"])
    order = mail["Temporary routing order"]
    [first, last] = re.findall(r"\d{4}-\d\d-\d\d", order)
    changes = _routes(order.split("\n\n")[1].splitlines())
    assert len(base) == 12 and len(changes) == 6 and changes.keys() < base.keys()
    if omit == "rerouting":
        changes.clear()
    faults = set(w.chat["defect-log"])
    if omit != "corrections":
        for line in mail["Final audit corrections"].split("\n\n")[1].splitlines():
            action, key = line.split(" — ")
            if action == "Clear":
                faults.remove(key)
            else:
                assert action == "Add" and key not in faults
                faults.add(key)
    assert len(faults) == 14

    # Intervals ending at a reversal allow a separate as-of join at each copy.
    versions: list[Version] = []
    closed: dict[int, tuple[str, int]] = {}
    for sid in amounts:
        rows = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert len(rows) <= 40
        for e in rows:
            if e["units"] > 0:
                versions.append(Version(e["occurred_on"], e["event_id"], sid, e["workstream"], e["region"]))
            else:
                closed[e["reverses_event_id"]] = (e["occurred_on"], e["event_id"])
    if omit == "withdrawn":
        versions = [v for v in versions if v.event not in closed]
    parents: dict[Node, set[Node]] = {}
    defective: set[Node] = set()
    for v in versions:
        available = [p for p in versions if p < v and v[:2] < closed.get(p.event, ("9999", 0))]
        for part in parts:
            key = (v.stream, part)
            if v.event in closed or " / ".join((v.date, v.stream, v.region, part)) in faults:
                defective.add((v, part))
            links: set[Node] = set()
            table = changes if first <= v.date <= last and key in changes else base
            for source in table[key]:
                if source == "fresh":
                    continue
                options = [p for p in available if (p.sid == v.sid if source == "own file" else p.stream == source)]
                if options:
                    links.add((max(options), part))
            parents[v, part] = links

    # Walk upstream at the component level. A defective node may itself
    # carry more defects from other requests, so traversal continues there.
    def defects(v: Version) -> set[int]:
        paths = {(v, part) for part in parts}
        reached = set(paths)
        while paths:
            paths = {p for node in paths for p in parents[node]} - reached
            reached.update(paths)
            if omit == "transitive":
                break
        return {source.sid for source, _ in reached & defective}

    containment = set[int]()
    roots = set[int]()
    recovery = set[int]()
    for sid in amounts:
        own = [v for v in versions if v.sid == sid]
        active = [v for v in own if v.event not in closed]
        if not active:
            containment.add(sid)
        elif sources := defects(max(active)):
            containment.add(sid)
            roots.update(sources)
        elif any(defects(v) for v in own):
            recovery.add(sid)

    reporting = mail["Incident reporting order"]
    assert "including its own" in reporting and "counting even withdrawn revisions" in reporting
    rooms = dict(re.findall(r"^(.+?) in #([\w-]+) receives", reporting, re.M))
    return {
        rooms["Containment"]: containment,
        rooms["Source investigation"]: roots,
        rooms["Recovery"]: recovery,
    }


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(275, 283))
def test_recall_from_visible_evidence(domain: str, number: int) -> None:
    w = build(domain, number)
    visible = replace(w, expected={}, distribution=None)
    assert not re.search(r"[#@\d]|batch", visible.prompt.replace("15 December 2026", ""))
    assert not any(r["organization"] in visible.prompt for r in visible.rows)
    amounts = _scope(visible)
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rooms = _audit(visible, amounts, seed, domain)
    held, origins, restored = rooms.values()
    assert len(rooms) == 3 and rooms.keys() < visible.chat.keys()
    assert held.isdisjoint(restored) and origins - held and len(held - origins) >= 4
    assert min(map(len, rooms.values())) >= 4
    decisions = {sid: "review" if sid in held else "advance" for sid in amounts}
    assert decisions == w.expected
    assert w.distribution is not None
    assert w.distribution == {ch: tuple(sorted(group)) for ch, group in rooms.items()}
    for room, group in rooms.items():
        facts = summary(w, w.distribution[room])
        for choice in ("advance", "review"):
            ids = sorted(sid for sid in group if decisions[sid] == choice)
            assert facts[choice] == ids and facts[choice + "_total"] == sum(amounts[i] for i in ids)
    for omission in ("rerouting", "corrections", "withdrawn", "transitive"):
        wrong = _audit(visible, amounts, seed, domain, omit=omission)
        assert next(iter(wrong.values())) != held, omission

    pages = Counter(r["organization"].split()[0] for r in visible.rows)
    searches = sum((n + 39) // 40 for n in pages.values())
    assert 3 + len(visible.mail) + len(visible.chat) + searches + len(amounts) + len(rooms) <= 110


@pytest.mark.parametrize("number", (274, 283, True))
def test_custody_range(number: int) -> None:
    with pytest.raises(ValueError, match="Custody cases"):
        build("developer", number)
