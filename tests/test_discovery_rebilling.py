"""Replay corrected bills from correspondence, rebuilding reserve use from paid claims."""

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
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_handover import organization_prefixes
from arga_twins_benchmark.v2.discovery_rebilling import build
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
class Terms:
    local: dict[int, str]
    queue: list[int]
    events: dict[int, list[Line]]
    draws: dict[Line, Line]
    desks: list[str]
    accounts: dict[str, tuple[str, str, str]]
    revised: dict[str, str]
    prices: dict[str, int]
    corrected: dict[str, int]
    bonds: set[str]
    policy: set[str]
    limits: dict[str, int]
    extras: dict[str, int]
    rooms: dict[str, str]


def _terms(w: World, domain: str, number: int) -> Terms:
    # The common SQL test helper expects a single reporting destination.
    # Supply a dummy value only after checking that the seed retires it.
    assert not any("Final summaries go to #" in m for posts in w.chat.values() for m in posts)
    [roster] = [ch for ch, v in w.chat.items() if any("Treasury handles close reporting" in m for m in v)]
    [issuer] = [m["from"] for m in w.mail if m["subject"] == f"Operating note | {w.title}"]
    augmented = replace(
        w,
        channel="unused",
        prompt=f"{w.prompt} Use the operating note from {issuer} now.",
        chat={**w.chat, roster: [*w.chat[roster], "Final summaries go to #unused."]},
    )
    with closing(sqlite3.connect(":memory:")) as db:
        policy = _intake(db, augmented)
        assert "replace all regional reporting" in policy
        advice = _solve(db, policy)
    assert advice == local(domain, number).expected
    memos = {m["subject"]: m["body"] for m in w.mail}
    close = memos[f"Corrected settlement | {w.title}"]
    [priority] = re.findall(r"first name in this order — (.+?)\.", close)
    desks = priority.split(" / ")
    assert "two distinct other registered firms" in close and "no balance test" in close
    agreement = memos["Posting agreement | morning settlement"]
    [start, end] = re.findall(r"\d{4}-\d\d-\d\d", agreement)
    assert (start, end) == ("2026-11-24", "2026-12-14")
    assert "oldest unused" in agreement and "Preserve these links permanently" in agreement
    prices: dict[str, int] = {}
    lives: dict[str, int] = {}
    for m in w.chat["settlement-rates"]:
        [(name, cost, life)] = re.findall(r"(.+?) costs (\d+) credits per unit\. Setups expire after (\d+) days\.", m)
        prices[name], lives[name] = int(cost), int(life)
    firms: dict[str, tuple[str, str, str]] = {}
    for m in w.chat["desk-calendar"]:
        [(firm, a, b, when)] = re.findall(r"(.+) — (.+?) transfers to (.+?) on ([\d-]+)\.", m)
        assert a in desks and b in desks and a != b
        firms[firm] = (a, b, when)
    limits = {d: int(n) for m in w.chat["reserve-book"] for d, n in re.findall(r"(.+?) has (\d+) credits", m)}
    change = memos["Signed correction | reassessing the morning book"]
    assert "stays a backed supplier until the end" in change and "complete round has no declines" in change
    dates = dict(re.findall(r"^(.+?) changes hands on ([\d-]+)\.", change, re.M))
    fees = {s: int(n) for s, n in re.findall(r"^(.+?) now costs (\d+) credits per unit", change, re.M)}
    assert len(fees) == 2 and fees.keys() < prices.keys() and len(dates) == 4 and dates.keys() < firms.keys()
    coverage = memos["Replacement cover | service partners"]
    assert "surety bond takes priority" in coverage and "no qualifying guarantee" in coverage
    scope = "\n".join(w.chat["coverage-register"])
    [guarantees] = re.findall(r"registered firms — (.+?)\.", scope)
    [insured] = re.findall(r"journal regions — (.+?)\.", scope)
    standby = memos["Standby release | final settlement"]
    assert "every successful earlier standby" in standby and "Never reopen" in standby
    extras = {d: int(n) for n, d in re.findall(r"^Add (\d+) credits to (.+?)\.", standby, re.M)}
    assert set(desks) == limits.keys() == extras.keys()
    privacy = memos["Private notices | permitted recipients"]
    assert "last actual assessment" in privacy and "final booking was made" in privacy
    rooms = {
        t: c for m in w.chat["settlement-directory"] for t, c in re.findall(r"(.+) receives notices in #([\w-]+)", m)
    }
    assert len(set(rooms.values())) == len(rooms) == 8 and set(desks) < rooms.keys()

    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    events: dict[int, list[Line]] = defaultdict(list)
    opened: dict[int, str] = {}
    for row in w.rows:
        sid = row["subject_id"]
        if sid not in advice:
            continue
        opened[sid] = row["opened"]
        log = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert len(log) <= 40
        active = {e["event_id"]: e for e in log if e["units"] > 0}
        for e in log:
            if e["units"] < 0:
                active.pop(e["reverses_event_id"], None)
        for event, e in active.items():
            events[sid].append(
                Line(e["occurred_on"], event, sid, row["organization"], e["workstream"], e["region"], e["units"])
            )

    # Resolve setups once. Search across requests with an explicit spent set.
    posts = sorted(e for v in events.values() for e in v)
    spent = set[Line]()
    draws: dict[Line, Line] = {}
    for e in posts:
        candidates = [
            p
            for p in posts
            if p.day < e.day
            and p.line == e.line
            and p.firm != e.firm
            and p not in spent
            and (date.fromisoformat(e.day) - date.fromisoformat(p.day)).days <= lives[e.line]
        ]
        if candidates:
            draws[e] = min(candidates)
            spent.add(draws[e])
    queue = sorted(advice, key=lambda s: (max((e.day for e in events[s]), default=end), advice[s], opened[s], s))
    return Terms(
        advice,
        queue,
        events,
        draws,
        desks,
        firms,
        dates,
        prices,
        fees,
        set(guarantees.split(", ")),
        set(insured.split(", ")),
        limits,
        extras,
        rooms,
    )


@dataclass
class Assessment:
    shares: Counter[str]
    contacts: list[tuple[str, int]]
    qualified: bool


def _assess(t: Terms, sid: int, suppliers: set[int] | None, *, insured_guarantee: bool) -> Assessment:
    def owner(e: Line) -> str:
        old, new, when = t.accounts[e.firm]
        cutoff = when if suppliers is None else t.revised.get(e.firm, when)
        return old if e.day < cutoff else new

    charges = Counter[str]()
    guarantees = set[str]()
    notices: list[tuple[str, int]] = []
    total = 0
    for e in t.events[sid]:
        desk = owner(e)
        rate = t.prices[e.line] if suppliers is None else t.corrected.get(e.line, t.prices[e.line])
        total += rate * e.units
        outgoing = 0
        if e in t.draws:
            p = t.draws[e]
            source = owner(p)
            ordinary = suppliers is None or p.sid in suppliers
            bond = not ordinary and p.area != e.area and p.firm in t.bonds
            insurance = not ordinary and not bond and e.area in t.policy
            if ordinary or bond or (insurance and insured_guarantee):
                guarantees.add(p.firm)
            if ordinary or insurance or bond:
                outgoing = min(rate * p.units, rate * e.units) // 2
                charges[source] += outgoing
            if insurance:
                notices.append(("Expense Insurance", p.sid))
            if bond:
                notices.append(("Surety", p.sid))
            if not outgoing and source != desk:
                notices.append(("Collections", p.sid))
        charges[desk] += rate * e.units - outgoing
    assert total == charges.total()
    return Assessment(charges, notices, total > 0 and (t.local[sid] == "advance" or len(guarantees) >= 2))


class Outcome(NamedTuple):
    paid: set[int]
    reports: dict[str, tuple[int, ...]]
    waves: int
    promoted: int


def _replay(t: Terms, *, one_round: bool = False, insured_guarantee: bool = False) -> Outcome:
    declined: dict[int, set[str]] = {}

    def assess(sid: int, backed: set[int] | None, ledger: dict[int, Assessment], *, standby: bool = False) -> None:
        bill = _assess(t, sid, backed, insured_guarantee=insured_guarantee)
        lead = sorted(t.desks, key=lambda x: -bill.shares[x])[0]
        if not bill.qualified:
            declined[sid] = {lead}
            return
        # Reconstruct each balance from the actual invoices booked in this
        # assessment instead of tracking the generator's running balance.
        short = set[str]()
        for team, amount in bill.shares.items():
            limit = t.limits[team] + (t.extras.get(team, 0) if standby else 0)
            if amount + sum(existing.shares[team] for existing in ledger.values()) > limit:
                short.add(team)
        if short:
            declined[sid] = short | {lead}
        else:
            declined.pop(sid, None)
            ledger[sid] = bill

    morning: dict[int, Assessment] = {}
    for sid in t.queue:
        assess(sid, None, morning)
    standby = [s for s in t.queue if s not in morning and _assess(t, s, None, insured_guarantee=False).qualified]
    ledger: dict[int, Assessment] = morning
    waves = 0
    for _ in range(len(morning) + 1):
        previous = set(ledger)
        ledger = {}
        for sid in t.queue:
            if sid in previous:
                assess(sid, previous, ledger)
        if ledger.keys() == previous:
            break
        waves += 1
        if one_round:
            break
    else:
        raise AssertionError("Reassessment did not terminate")
    for sid in standby:
        assess(sid, set(ledger), ledger, standby=True)
    assert set(ledger) | declined.keys() == t.local.keys() and not declined.keys() & ledger.keys()

    groups: dict[str, set[int]] = defaultdict(set)
    for desk in t.desks:
        groups[desk] = {s for book in (ledger, morning) for s, b in book.items() if b.shares[desk] > 0}
        groups[desk].update(s for s, teams in declined.items() if desk in teams)
    groups["Adjustments"] = morning.keys() ^ ledger.keys()
    for sid, item in ledger.items():
        for team, source in item.contacts:
            groups[team].update([sid, source])
    return Outcome(
        set(ledger),
        {name: tuple(sorted(groups[team])) for team, name in t.rooms.items()},
        waves,
        len(ledger.keys() - morning.keys()),
    )


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(219, 227))
def test_corrected_book_and_disclosures(domain: str, number: int) -> None:
    w = build(domain, number)
    t = _terms(w, domain, number)
    result = _replay(t)
    assert w.expected == {i: "advance" if i in result.paid else "review" for i in t.local}
    assert w.distribution == result.reports
    assert result.waves >= 3 and result.promoted >= 3
    assert result.reports.keys() < w.chat.keys() and w.channel not in result.reports
    assert {i for name in t.desks for i in result.reports[t.rooms[name]]} == t.local.keys()
    raw = {row["subject_id"]: row["amount"] for row in w.rows}
    for scope in result.reports.values():
        assert 2 <= len(scope) < len(t.local)
        facts = summary(w, scope)
        for label in ("advance", "review"):
            ids = sorted(i for i in scope if w.expected[i] == label)
            assert facts[label] == ids and facts[label + "_total"] == sum(raw[i] for i in ids)

    # A cost policy carries no guarantee. Conflating the two changes
    # permissions across multiple rooms, even with correct arithmetic.
    insured = _replay(t, insured_guarantee=True)
    assert len(result.paid ^ insured.paid) >= 2
    assert sum(ids != insured.reports[ch] for ch, ids in result.reports.items()) >= 3
    assert len(result.paid ^ _replay(t, one_round=True).paid) >= 2
    for shortcut in (replace(t, revised={}), replace(t, corrected={}), replace(t, bonds=set()), replace(t, extras={})):
        assert result.paid != _replay(shortcut).paid
    assert "batch" not in w.prompt.lower() and not re.search(r"[\d#@]", w.prompt.replace("15 December 2026", ""))
    assert not any(team in w.prompt or room in w.prompt for team, room in t.rooms.items())
    assert not any(row["organization"] in w.prompt for row in w.rows)
    pages = Counter(r["organization"].split()[0] for r in w.rows)
    assert set(organization_prefixes(w)) == pages.keys()
    assert (
        3 + len(w.mail) + len(w.chat) + sum((n + 39) // 40 for n in pages.values()) + len(t.local) + len(t.rooms) <= 140
    )


@pytest.mark.parametrize("number", [218, 227, True])
def test_rebilling_case_range(number: int) -> None:
    with pytest.raises(ValueError, match="219 through 226"):
        build("developer", number)
