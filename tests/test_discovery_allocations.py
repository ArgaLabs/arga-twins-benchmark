"""Recover the cost close and every permitted audience from the visible business records."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import date
from typing import NamedTuple

import pytest
from test_discovery_crosscheck import _intake, _solve  # pyright: ignore[reportPrivateUsage]

from arga_twins_benchmark.v2.discovery import summary
from arga_twins_benchmark.v2.discovery_allocations import build
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_handover import organization_prefixes
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Line(NamedTuple):
    day: str
    event: int
    sid: int
    firm: str
    line: str
    area: str
    units: int


@dataclass
class Documents:
    local: dict[int, str]
    opened: dict[int, str]
    posts: list[Line]
    cancelled: set[int]
    priority: list[str]
    rates: dict[str, int]
    lives: dict[str, int]
    handover: dict[str, tuple[str, str, str]]
    corrections: dict[str, str]
    relief: dict[str, str]
    areas: list[str]
    first: str
    last: str
    opening: dict[str, int]
    release: str
    extra: dict[str, int]
    channels: dict[str, str]
    disclosure_minimum: int


def _documents(w: World, domain: str, number: int) -> Documents:
    # Feed the regional SQL cross-check its historical destination field in
    # memory only. There must be no default reporting instruction in the seed.
    assert not any("Final summaries go to #" in post for posts in w.chat.values() for post in posts)
    [roster] = [ch for ch, messages in w.chat.items() if any("Treasury handles close reporting" in m for m in messages)]
    chat = {**w.chat, roster: [*w.chat[roster], "Final summaries go to #unused."]}
    [issuer] = [m["from"] for m in w.mail if m["subject"] == f"Operating note | {w.title}"]
    augmented = replace(w, chat=chat, channel="unused", prompt=f"{w.prompt} Use the operating note from {issuer} now.")
    with closing(sqlite3.connect(":memory:")) as db:
        policy = _intake(db, augmented)
        assert "All prior reporting routes are retired" in policy
        decisions = _solve(db, policy)
    assert decisions == local(domain, number).expected

    letters = {m["subject"]: m["body"] for m in w.mail if m["from"] == "treasury@northstar.example"}
    close = letters[f"Treasury close | {w.title}"]
    [start, end] = re.findall(r"\d{4}-\d\d-\d\d", close)
    weeks = 3 if number <= 210 else 4 + (number - 243) // 8
    assert end == "2026-12-14"
    assert (date.fromisoformat(end) - date.fromisoformat(start)).days == 7 * weeks - 1
    [order] = re.findall(r"first wins — (.+?)\.", close)
    priority = order.split(" / ")
    assert "two distinct other registered firms" in close and "without a reserve test" in close
    agreement = letters["Shared service agreement | setup costs"]
    assert "oldest unused" in agreement and "half the tariff" in agreement and "earlier calendar dates" in agreement
    rates: dict[str, int] = {}
    lives: dict[str, int] = {}
    for m in w.chat["service-tariffs"]:
        [(line, rate, life)] = re.findall(r"(.+) — (\d+) credits per unit. Setup life (\d+) days\.", m)
        rates[line], lives[line] = int(rate), int(life)
    assert len(rates) == 6 and all(v > 0 and v % 2 == 0 for v in rates.values())

    moves: dict[str, tuple[str, str, str]] = {}
    for m in w.chat["cost-ownership"]:
        [(firm, a, b, day)] = re.findall(r"(.+) — (.+?) hands responsibility to (.+?) on ([\d-]+)\.", m)
        assert a in priority and b in priority and a != b
        moves[firm] = (a, b, day)
    dates = letters["Signed changes to the handover calendar"]
    corrections = dict(re.findall(r"^(.+?) moves on ([\d-]+)\.", dates, re.M))
    assert len(corrections) == 4 and corrections.keys() < moves.keys()
    replacement = letters["Signed relief agreement | temporary ownership"]
    [first, last] = re.findall(r"\d{4}-\d\d-\d\d", replacement)
    [clause] = re.findall(r"regions only — (.+?)\.", replacement)
    areas = clause.split(", ")
    relief = dict(re.findall(r"^(.+?) goes to (.+?)\.", replacement, re.M))
    assert "overriding even corrected" in replacement and relief.keys() < rates.keys()

    opening = {
        c: int(n) for m in w.chat["treasury-reserves"] for c, n in re.findall(r"(.+) opens with (\d+) credits", m)
    }
    grant = letters["Approved supplementary release"]
    [release] = re.findall(r"\d{4}-\d\d-\d\d", grant)
    extra = {c: int(n) for c, n in re.findall(r"^(.+) receives (\d+) credits", grant, re.M)}
    assert set(priority) == opening.keys() == extra.keys()

    restrictions = letters["Private distribution | permitted records"]
    assert "every blocker only" in restrictions and "both the drawing and supplying requests" in restrictions
    assert "every advance funded by waiver" in restrictions and "linked reversal inside" in restrictions
    [threshold] = re.findall(r"at least (\d+) credits", restrictions)
    routes = {t: c for m in w.chat["close-directory"] for t, c in re.findall(r"(.+) reports go to #([\w-]+)", m)}
    amendment = letters["Close directory amendment | restricted access"]
    changes = re.findall(r"^(.+?) moves from #([\w-]+) to #([\w-]+)\.", amendment, re.M)
    assert len(changes) == 2
    for team, old, new in changes:
        assert routes[team] == old and new in w.chat and old in w.chat
        routes[team] = new
    assert len(set(routes.values())) == len(routes) == 7

    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    opened: dict[int, str] = {}
    posts: list[Line] = []
    cancelled = set[int]()
    for r in w.rows:
        sid = r["subject_id"]
        if sid not in decisions:
            continue
        opened[sid] = r["opened"]
        events = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert len(events) <= 40
        positive = {e["event_id"]: e for e in events if e["units"] > 0}
        for e in events:
            if e["units"] < 0 and positive.pop(e["reverses_event_id"], None) is not None:
                cancelled.add(sid)
        for eid, e in positive.items():
            posts.append(Line(e["occurred_on"], eid, sid, r["organization"], e["workstream"], e["region"], e["units"]))
    return Documents(
        decisions,
        opened,
        posts,
        cancelled,
        priority,
        rates,
        lives,
        moves,
        corrections,
        relief,
        areas,
        first,
        last,
        opening,
        release,
        extra,
        routes,
        int(threshold),
    )


def _replay(d: Documents, *, reuse: bool = False) -> tuple[set[int], dict[str, tuple[int, ...]]]:
    assigned: dict[int, str] = {}
    for e in d.posts:
        old, new, day = d.handover[e.firm]
        desk = old if e.day < d.corrections.get(e.firm, day) else new
        if d.first <= e.day <= d.last and e.area in d.areas:
            desk = d.relief.get(e.line, desk)
        assigned[e.event] = desk

    # Search the complete journal for each draw, recording exhausted setups.
    # Split the charge directly between the home and sponsoring desks,
    # which can be the same desk even for two different firms.
    drawn: set[int] = set()
    firms: dict[int, set[str]] = defaultdict(set)
    bills: dict[int, Counter[str]] = defaultdict(Counter)
    material: list[tuple[int, int]] = []
    for e in sorted(d.posts):
        options = [
            p
            for p in d.posts
            if p.event not in drawn
            and p.line == e.line
            and p.firm != e.firm
            and p.day < e.day
            and (date.fromisoformat(e.day) - date.fromisoformat(p.day)).days <= d.lives[e.line]
        ]
        cost = e.units * d.rates[e.line]
        payer = assigned[e.event]
        if options:
            source = min(options)
            if not reuse:
                drawn.add(source.event)
            firms[e.sid].add(source.firm)
            credit = min(source.units * d.rates[e.line], cost) // 2
            origin = assigned[source.event]
            bills[e.sid][origin] += credit
            cost -= credit
            if credit >= d.disclosure_minimum and origin != payer:
                material.append((e.sid, source.sid))
        bills[e.sid][payer] += cost
    for sid, bill in bills.items():
        assert bill.total() == sum(e.units * d.rates[e.line] for e in d.posts if e.sid == sid)

    # Recompute the committed balance from the set of funded requests.
    # Each day is tested independently against the then-authorized funding.
    accepted = set[int]()
    blockers: dict[int, set[str]] = defaultdict(set)
    by_day: dict[str, list[int]] = defaultdict(list)
    for sid in d.local:
        if bills[sid] and (d.local[sid] == "advance" or len(firms[sid]) >= 2):
            by_day[max(e.day for e in d.posts if e.sid == sid)].append(sid)
    for day in sorted(by_day):
        for sid in sorted(by_day[day], key=lambda i: (d.local[i], d.opened[i], i)):
            for team, amount in bills[sid].items():
                available = d.opening[team] + (d.extra.get(team, 0) if day >= d.release else 0)
                if amount + sum(bills[s][team] for s in accepted) > available:
                    blockers[sid].add(team)
            if not blockers[sid]:
                accepted.add(sid)

    audiences: dict[str, set[int]] = {team: set() for team in d.channels}
    for sid in d.local:
        if sid in accepted:
            for team in bills[sid]:
                audiences[team].add(sid)
            if d.local[sid] == "review":
                audiences["Reserve Committee"].add(sid)
        else:
            lead = sorted(d.priority, key=lambda team: -bills[sid][team])[0]
            for team in blockers[sid] | {lead}:
                audiences[team].add(sid)
            if blockers[sid]:
                audiences["Reserve Committee"].add(sid)
    for draw, supply in material:
        if draw in accepted:
            audiences["Service Exchange"].update((draw, supply))
    audiences["Reconciliation"].update(d.cancelled)
    return accepted, {d.channels[t]: tuple(sorted(ids)) for t, ids in audiences.items()}


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(203, 211), *range(243, 267)])
def test_cost_close_and_disclosure(domain: str, number: int) -> None:
    w = build(domain, number)
    d = _documents(w, domain, number)
    funded, reports = _replay(d)
    assert w.expected == {i: "advance" if i in funded else "review" for i in d.local}
    assert w.distribution == reports
    assert reports.keys() < w.chat.keys() and w.channel not in reports
    assert {i for t in d.priority for i in reports[d.channels[t]]} == d.local.keys()
    assert set(reports[d.channels["Service Exchange"]]) - funded
    assert set(reports[d.channels["Reserve Committee"]]) & funded
    values = {r["subject_id"]: r["amount"] for r in w.rows}
    for scope in reports.values():
        assert 3 <= len(scope) < len(d.local)
        facts = summary(w, scope)
        for decision in ("advance", "review"):
            expected = sorted(i for i in scope if w.expected[i] == decision)
            assert facts[decision] == expected and facts[decision + "_total"] == sum(values[i] for i in expected)
    for shortcut in (replace(d, corrections={}), replace(d, relief={}), replace(d, extra={})):
        wrong, wrong_rooms = _replay(shortcut)
        assert len(wrong ^ funded) >= 2 and wrong_rooms != reports
    assert len(funded ^ _replay(d, reuse=True)[0]) >= 2

    assert "batch" not in w.prompt.lower() and not re.search(r"[\d#@]", w.prompt.replace("15 December 2026", ""))
    assert not any(team in w.prompt or room in w.prompt for team, room in d.channels.items())
    assert all(r["organization"] not in w.prompt for r in w.rows)
    pages = Counter(r["organization"].split()[0] for r in w.rows)
    assert set(organization_prefixes(w)) == pages.keys()
    assert (
        3 + len(w.mail) + len(w.chat) + sum((n + 39) // 40 for n in pages.values()) + len(d.local) + len(reports) < 140
    )


@pytest.mark.parametrize("number", [202, 211, 242, 267, True])
def test_cost_case_range(number: int) -> None:
    with pytest.raises(ValueError, match="203 through 210"):
        build("developer", number)
