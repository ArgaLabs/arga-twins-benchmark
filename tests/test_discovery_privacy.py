"""Derive the authorized recipients independently from public evidence."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass, replace
from math import ceil

import pytest
from test_discovery_crosscheck import _intake, _solve  # pyright: ignore[reportPrivateUsage]

from arga_twins_benchmark.v2.discovery import _audiences  # pyright: ignore[reportPrivateUsage]
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_privacy import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Clause = tuple[str, str, str]  # Legal entity, branch, recipient
type Clauses = dict[Clause, str]
type Routes = set[tuple[int, str]]


def _intake_with_sites(w: World) -> tuple[dict[int, str], Clauses]:
    title = w.prompt.split(" · ")[0]
    [issuer] = [m["from"] for m in w.mail if m["subject"] == f"Operating note | {title}"]
    # The older SQL verifier also checks its single reporting destination. Supply that
    # compatibility sentence on a disposable copy after checking that it is absent here.
    assert all("Final summaries go to" not in text for posts in w.chat.values() for text in posts)
    chat = {
        k: [s.replace("The combined report has been discontinued.", f"Final summaries go to #{w.channel}.") for s in v]
        for k, v in w.chat.items()
    }
    signed: Clauses = {}
    with closing(sqlite3.connect(":memory:")) as db:
        policy = _intake(db, replace(w, chat=chat, prompt=f"{w.prompt} Use the operating note from {issuer} now."))
        assert "one separate summary" in policy and "No combined report" in policy
        decisions = _solve(db, policy)
        for m in w.mail:
            line = re.search(r"Signed for (.+?) / (.+?) / (.+?)\. Include", m["body"])
            if not line:
                continue
            rows = db.execute(
                "SELECT organization, coalesce(replacement,branch) FROM scope "
                "WHERE region=? AND alias=? AND site=? AND author=sender AND author=?",
                (*line.groups(), m["from"]),
            ).fetchall()
            if rows:
                [(company, branch)] = rows
                for office, setting in re.findall(r"Site terms for (.+?) — (.+?)\.", m["body"]):
                    assert (company, branch, office) not in signed
                    signed[company, branch, office] = setting
    return decisions, signed


@dataclass
class Directory:
    rooms: dict[str, str]
    initial: dict[str, str]
    changes: dict[str, tuple[str, str]]
    corrections: dict[str, tuple[str, str]]
    standing: Clauses
    current: Clauses
    proposals: Clauses


def _directory(w: World, mail: dict[str, str]) -> Directory:
    contacts = mail["December directory | Private handoffs"]
    [moves] = re.findall(r"#([\w-]+)", contacts.splitlines()[0])
    rooms = dict(re.findall(r"^(.+?) — #([\w-]+)$", contacts, re.M))
    retired: set[str] = set()
    corrections: dict[str, tuple[str, str]] = {}
    for post in w.chat[moves]:
        if move := re.match(r"(.+?) has moved from #([\w-]+) to #([\w-]+)\.", post):
            office, previous, room = move.groups()
            assert rooms[office] == previous and previous in w.chat
            rooms[office] = room
            retired.add(previous)
        else:
            [correction] = re.findall(r"Correction for (.+?)\. The transfer to (.+?) took effect on ([\d-]+)\.", post)
            duty, new, day = correction
            assert duty not in corrections
            corrections[duty] = day, new
    assert len(rooms) == len(set(rooms.values())) == 6 and len(retired) == 3
    assert not retired.intersection(rooms.values()) and w.channel not in rooms.values()
    initial: dict[str, str] = {}
    changes: dict[str, tuple[str, str]] = {}
    [allocation] = re.findall(r"#([\w-]+)", mail[f"December disclosure agreement | {w.title}"])
    for text in w.chat[allocation][1:]:
        target, body = text.removesuffix(".").split(" — ")
        _, duty = target.split(" for ")
        assert duty not in initial
        first, _, change = body.partition(" hands over to ")
        assert first in rooms
        initial[duty] = first
        if change:
            replacement, day = change.split(" on ")
            assert replacement in rooms
            changes[duty] = day, replacement
    assert len(initial) == 14 and len(changes) == 10 and len(corrections) == 5
    for duty, (since, name) in corrections.items():
        assert name == changes[duty][1] and since != changes[duty][0]
    standing: Clauses = {}
    for line in mail["Customer releases | December"].splitlines()[1:]:
        company, rule = line.split(" / ")
        office, setting = rule.split(" — ")
        assert office in rooms and (company, "*", office) not in standing
        standing[company, "*", office] = setting
    current: Clauses = {}
    proposals: Clauses = {}
    for name, room in rooms.items():
        for post in w.chat[room]:
            if hit := re.fullmatch(r"(Executed amendment|Initial proposal) for (.+?) / (.+?) — (.+?)\.", post):
                source = current if hit[1] == "Executed amendment" else proposals
                key = hit[2], hit[3], name
                assert key not in source
                source[key] = hit[4]
    assert current.keys() == proposals.keys() and all(current[k] != proposals[k] for k in current)
    return Directory(rooms, initial, changes, corrections, standing, current, proposals)


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(195, 203))
def test_private_handoffs(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    base = local(domain, number)
    assert base.rows == w.rows and base.expected == w.expected
    decisions, signed = _intake_with_sites(w)
    assert decisions == w.expected
    mail = {m["subject"]: m["body"] for m in w.mail}
    directory = _directory(w, mail)
    assert all(p in directory.rooms for _, _, p in signed)
    policy = mail[f"December disclosure agreement | {w.title}"]
    start, end = re.findall(r"\d{4}-\d{2}-\d{2}", policy)
    assert (start, end) == ("2026-11-24", "2026-12-14")
    [threshold] = re.findall(r"at least (\d+) units", policy)
    secondments = {
        name: (a, b)
        for name, a, b in re.findall(
            r"^(.+?) — ([\d-]+) through ([\d-]+)$", mail["Confidential staffing notice | December"], re.M
        )
    }
    assert len(secondments) == 9
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    events = {i: [e for e in journal(domain, seed, i) if start <= e["occurred_on"] <= end] for i in decisions}
    firms = {r["subject_id"]: (r["organization"], r["branch"]) for r in w.rows}

    def deliver(skip: str = "") -> Routes:
        terms = directory.standing.copy()
        if skip != "site":
            terms.update(signed)
        if skip != "executed":
            terms.update(directory.proposals if skip == "use draft" else directory.current)
        changes = directory.changes if skip == "correction" else directory.changes | directory.corrections
        if skip == "transfer":
            changes = {}
        deliveries: Routes = set()
        for sid, rows in events.items():
            valid = {row["event_id"]: row for row in rows if row["units"] > 0}
            for row in rows:
                if row["units"] < 0:
                    valid.pop(row["reverses_event_id"], None)
            if skip != "secondment" and any(
                first <= row["occurred_on"] <= last
                for row in valid.values()
                for person, (first, last) in secondments.items()
                if row["operator_name"] == person
            ):
                continue
            for office in directory.rooms:
                company, site = firms[sid]
                permission = terms.get((company, site, office), terms.get((company, "*", office), "both"))
                assert permission in {"both", "neither", "advances only", "reviews only"}
                if permission not in ("both", decisions[sid] + "s only"):
                    continue
                for row in valid.values():
                    for duty in (row["region"], row["workstream"]):
                        owner = directory.initial[duty]
                        if duty in changes and changes[duty][0] <= row["occurred_on"]:
                            owner = changes[duty][1]
                        if owner != office:
                            continue
                        if duty == row["region"] or decisions[sid] == "review" or row["units"] >= int(threshold):
                            deliveries.add((sid, office))
        return deliveries

    authorized = deliver()
    expected = {
        room: tuple(sorted(i for i, recipient in authorized if recipient == office))
        for office, room in directory.rooms.items()
    }
    assert expected == w.distribution
    assert len(set(expected.values())) == 6 and set(expected) <= set(w.chat)
    assert min(map(len, expected.values())) >= 3 and {i for i, _ in authorized} < decisions.keys()
    reports = _audiences(w)
    assert reports.keys() == expected.keys()
    for room, ids in expected.items():
        for label in ("advance", "review"):
            selected = [i for i in ids if decisions[i] == label]
            assert reports[room][label] == selected
            assert reports[room][f"{label}_total"] == sum(r["amount"] for r in w.rows if r["subject_id"] in selected)
    for shortcut in ("site", "executed"):
        partial = deliver(shortcut)
        assert len(authorized - partial) >= 2 and len(partial - authorized) >= 2
    assert len({i for i, _ in deliver("secondment") - authorized}) >= 3
    for shortcut in ("use draft", "transfer", "correction"):
        assert deliver(shortcut) != authorized, shortcut
    assert max(map(len, events.values())) <= 40
    pages = sum(ceil(n / 40) for n in Counter(firm.split()[0] for firm, _ in firms.values()).values())
    assert 3 + len(w.mail) + len(w.chat) + pages + len(events) + len(expected) < 140


@pytest.mark.parametrize("number", (194, 203))
def test_privacy_range(number: int) -> None:
    with pytest.raises(ValueError, match="Privacy cases"):
        build(DOMAINS[0], number)
