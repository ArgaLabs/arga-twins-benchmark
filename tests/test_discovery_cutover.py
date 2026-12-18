"""Reconstruct each version's lifetime directly from the visible rehearsal notices."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import date, timedelta
from math import ceil
from typing import NamedTuple

import pytest
from test_discovery_crosscheck import _intake, _solve  # pyright: ignore[reportPrivateUsage]

from arga_twins_benchmark.v2.discovery import _audiences  # pyright: ignore[reportPrivateUsage]
from arga_twins_benchmark.v2.discovery_cutover import build
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

_DAY = timedelta(days=1)
type Calendar = dict[str, set[date]]


class Offer(NamedTuple):
    day: date
    event: int
    sid: int
    area: str
    stream: str


@dataclass(frozen=True)
class Evidence:
    local: dict[int, str]
    offers: list[Offer]
    reversals: dict[int, date]
    recalls: dict[date, str]
    upstream: dict[str, str]
    bulletin: set[date]
    cautious: set[str]
    through: date


def _period(first: str, stop: str) -> set[date]:
    start = date.fromisoformat(first)
    return {start + i * _DAY for i in range((date.fromisoformat(stop) - start).days)}


def _read(w: World, domain: str, number: int) -> tuple[Evidence, Calendar, Calendar, str, str]:
    title = w.prompt.split(" · ")[0]
    [issuer] = [m["from"] for m in w.mail if m["subject"] == f"Operating note | {title}"]
    with closing(sqlite3.connect(":memory:")) as db:
        # The regional cross-check takes the issuer in its prompt.
        note = _intake(db, replace(w, prompt=f"{w.prompt} See the operating note from {issuer} here."))
        decisions = _solve(db, note)
    assert "Amounts are in dollars" not in note and "local finding" in note
    [roster] = re.findall(r"#([\w-]+) for signatories", note)
    [main] = re.findall(r"Final summaries go to #([\w-]+)\.", "\n".join(w.chat[roster]))
    [control] = re.findall(r"rehearsal instructions from (\S+@\S+) for", note)
    mail = {m["subject"]: m["body"] for m in w.mail if m["from"] == control}
    instructions = mail[f"Changeover rehearsal | {title}"]
    log, pilots, board = re.findall(r"#([\w-]+)", instructions)
    start, end = re.findall(r"\d{4}-\d{2}-\d{2}", instructions)
    assert "seventh calendar close" in instructions and "even if reversed later" in instructions
    [incidents] = re.findall(r"to #([\w-]+) with just the open incidents", mail["Rehearsal reporting"])
    assert main != incidents and {main, incidents} <= w.chat.keys()
    posted: Calendar = {}
    tickets: dict[str, str] = {}
    for line in w.chat[board]:
        [(ticket, scope, begin, resume)] = re.findall(r"(M\d+) — pause (.+?) on ([\d-]+), resume ([\d-]+)\.", line)
        assert ticket not in tickets and scope not in posted
        tickets[ticket] = scope
        posted[scope] = _period(begin, resume)
    final = posted.copy()
    for change in mail["Final maintenance changes"].splitlines()[1:]:
        key, terms = change.split(" — ")
        scope = tickets.pop(key)
        if terms == "cancelled. No pause.":
            del final[scope]
        else:
            begin, resume = re.findall(r"[\d-]{10}", terms)
            final[scope] = _period(begin, resume)
    assert len(posted) - len(final) == 2
    assert sum(v != posted[k] for k, v in final.items()) == 4
    policy = mail["Observation bulletin"]
    assert "advance needs two" in policy and "review needs four" in policy
    assert "add two" in policy and "subtract one" in policy
    first, last = re.findall(r"\d{4}-\d{2}-\d{2}", policy)
    bulletin = _period(first, last) | {date.fromisoformat(last)}
    [names] = re.findall(r"workstreams — (.+?)\.", policy)
    guarded = set(names.split(", "))
    mapping = "\n".join(w.chat[pilots])
    upstream = dict(re.findall(r"^(\w+) copies from (\w+)\.", mapping, re.M))
    assert "earliest certification" in mapping and "lowest numeric register" in mapping
    notices = re.findall(r"^([\d-]+) — roll back (.+?)\.", "\n".join(w.chat[log]), re.M)
    recalls = {date.fromisoformat(day): name for day, name in notices}
    assert len(recalls) == 4 and len(guarded) == 3
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    offers: list[Offer] = []
    reversals: dict[int, date] = {}
    for sid in decisions:
        events = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert len({e["region"] for e in events}) == 1 and len(events) <= 40
        for e in events:
            day = date.fromisoformat(e["occurred_on"])
            if e["units"] < 0:
                reversals[e["reverses_event_id"]] = day
            else:
                offers.append(Offer(day, e["event_id"], sid, e["region"], e["workstream"]))
    rules = Evidence(
        decisions, sorted(offers), reversals, recalls, upstream, bulletin, guarded, date.fromisoformat(end)
    )
    return rules, posted, final, main, incidents


class Version(NamedTuple):
    region: str
    certification: date
    removed: date
    depth: int


def _lifetimes(e: Evidence, blocked: Calendar) -> tuple[set[int], set[int], set[str]]:
    """At admission, all future losses are known from this version's ancestor and the public events."""
    versions: dict[int, Version] = {}
    incidents: set[int] = set()
    witnessed: set[str] = set()
    for day, event, sid, area, stream in e.offers:
        if sid in versions and versions[sid].removed > day:
            continue
        closed = blocked.get(area, set()) | blocked.get(stream, set())
        if day in closed:
            continue
        parent = None
        if area in e.upstream:
            available = [
                (v.certification, i, v)
                for i, v in versions.items()
                if v.region == e.upstream[area] and v.certification < day < v.removed
            ]
            if not available:
                continue
            parent = min(available)[2]

        need = {"advance": 2, "review": 4}[e.local[sid]]
        if day in e.bulletin:
            need += 2 if stream in e.cautious else -1
        observation = sorted({day + i * _DAY for i in range(7)} - closed)
        certification = observation[need - 1] if len(observation) >= need else date.max
        loss = e.reversals.get(event, date.max)
        for when, target in e.recalls.items():
            if day < when < loss and target in (area, stream):
                loss = when
        depth = 0
        if parent is not None and parent.removed < loss:
            loss = parent.removed
            depth = parent.depth + 1

        # Expiry is an evening event. The next morning is the first opening without this version.
        deadline = day + 6 * _DAY
        if certification == date.max and deadline < loss and deadline <= e.through:
            loss = deadline + _DAY
            incidents.add(sid)
            witnessed.add("expired")
        elif loss <= e.through:
            incidents.add(sid)
            if depth >= 2:
                witnessed.add("cascade")
            if loss == e.reversals.get(event):
                witnessed.add("reversed")
        versions[sid] = Version(area, certification, loss, depth)
    stable = {i for i, v in versions.items() if v.certification <= e.through < v.removed}
    return stable, incidents, witnessed


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(283, 291))
def test_changeover(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    evidence, original, final, main, desk = _read(w, domain, number)
    stable, incidents, witnessed = _lifetimes(evidence, final)
    assert witnessed == {"cascade", "expired", "reversed"}
    assert len(incidents - stable) >= 4 and len(incidents & stable) >= 2
    initial = {sid for sid, outcome in evidence.local.items() if outcome == "advance"}
    assert min(len(stable - initial), len(initial - stable)) >= 2
    assert _lifetimes(evidence, original)[0] != stable
    assert _lifetimes(replace(evidence, bulletin=set()), final)[0] != stable
    outcomes = {sid: "advance" if sid in stable else "review" for sid in evidence.local}
    assert outcomes == w.expected
    distribution = {main: tuple(sorted(outcomes)), desk: tuple(sorted(incidents - stable))}
    assert distribution == w.distribution
    reports = _audiences(w)
    amounts = {r["subject_id"]: r["amount"] for r in w.rows}
    for recipient, subjects in distribution.items():
        for label in ("advance", "review"):
            group = [sid for sid in subjects if outcomes[sid] == label]
            assert reports[recipient][label] == group
            assert reports[recipient][label + "_total"] == sum(amounts[sid] for sid in group)
    pages = sum(ceil(k / 40) for k in Counter(row["organization"].split()[0] for row in w.rows).values())
    assert 3 + len(w.mail) + len(w.chat) + pages + len(outcomes) + len(reports) < 120


@pytest.mark.parametrize("number", [282, 291])
def test_changeover_range(number: int) -> None:
    with pytest.raises(ValueError, match="Cutover cases"):
        build(DOMAINS[0], number)
