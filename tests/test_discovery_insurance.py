"""Reconstruct the mutual's two statements exclusively from the visible records."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import NamedTuple

import pytest
from test_discovery_crosscheck import _intake, _solve  # pyright: ignore[reportPrivateUsage]

from arga_twins_benchmark.v2.discovery import summary
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_handover import organization_prefixes
from arga_twins_benchmark.v2.discovery_insurance import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Posting(NamedTuple):
    day: str
    eid: int
    subject: int
    firm: str
    service: str
    area: str
    units: int


class Underwriting(NamedTuple):
    primary: int
    excess: int
    lead: str
    partner: str
    specialist: str
    excluded: str


class Rebate(NamedTuple):
    date: str
    amount: int
    services: tuple[str, str]
    start: str
    end: str
    regions: list[str]


@dataclass
class Schedules:
    firms: dict[str, str]
    policies: dict[str, Underwriting]
    base: dict[str, int]
    amended: dict[str, tuple[str, int]]
    moves: dict[str, tuple[str, str]]
    relief: dict[str, list[str]]
    from_day: str
    to_day: str
    rebates: list[Rebate]


@dataclass
class File:
    local: dict[int, str]
    events: list[Posting]
    cancellations: dict[int, str]
    cutoff: str
    end: str
    order: list[str]
    minimum: int
    rooms: dict[str, str]
    original: Schedules
    corrected: Schedules
    proposed: list[Rebate]


def _documents(w: World, domain: str, number: int) -> File:
    # Restore the obsolete, unused destination only for the independent regional SQL solver.
    assert not any("Final summaries go to #" in p for posts in w.chat.values() for p in posts)
    [roster] = [k for k, posts in w.chat.items() if any("The mutual manages reporting." in p for p in posts)]
    [issuer] = [m["from"] for m in w.mail if m["subject"] == f"Operating note | {w.title}"]
    check = replace(
        w,
        channel="unused",
        prompt=f"{w.prompt} Use the operating note from {issuer} now.",
        chat={**w.chat, roster: [*w.chat[roster], "Final summaries go to #unused."]},
    )
    with closing(sqlite3.connect(":memory:")) as db:
        policy = _intake(db, check)
        labels = _solve(db, policy)
    [sender] = re.findall(r"The (\S+@\S+) letters govern", policy)
    letters = {m["subject"]: m["body"] for m in w.mail if m["from"] == sender}
    assert len(letters) == 9
    main = letters[f"Amended billing | {w.title}"]
    start, cutoff, again, end = re.findall(r"\d{4}-\d\d-\d\d", main)
    assert start == again == "2026-11-24" and cutoff == "2026-12-07" and end == "2026-12-14"
    assert "No supplier recoveries or endorsements" in main and "reversed by that run's cutoff" in main
    co = letters["Co-insurance agreement | both invoices"]
    assert re.findall(r"\d+", co) == ["100", "210", "60", "20", "25", "50"]
    assert "lower numeric event ID first" in co and "once per file across all pools and weeks" in co
    decision = letters["Refunds due | branch authority"]
    assert re.findall(r"\d+", decision) == ["555", "425"]
    assert "New work after the cutoff cannot offset" in decision and "including equality" in decision
    scope = letters["Limited disclosure | billing close"]
    [tie] = re.findall(r"this order — (.*?)\.", scope)
    members = tie.split(" / ")
    [minimum] = re.findall(r"at least (\d+) credits", scope)
    assert len(set(members)) == 4 and "same member's charges" in scope
    samples = letters["Limited disclosure | audit samples"]
    assert "strictly earlier date" in samples and "first matching line that got nothing" in samples

    terms = "\n".join(w.chat["mutual-book"])
    firms = dict(re.findall(r"^(.+) belongs to (.+), both branches\.", terms, re.M))
    panels: dict[str, Underwriting] = {}
    for pool, a, b, c, skip, limit, more, prior in re.findall(
        r"^(.+) \| Lead (.+), partner (.+), excess member (.+)\. Excludes (.+)\. "
        r"Primary (\d+), excess (\d+), prior use (\d+) credits\.",
        terms,
        re.M,
    ):
        assert {a, b, c} < set(members) and int(prior) < int(limit)
        panels[pool] = Underwriting(int(limit) - int(prior), int(more), a, b, c, skip)
    rates = {
        s: int(n) for s, n in re.findall(r"^(.+) was booked at (\d+) credits", "\n".join(w.chat["loss-rates"]), re.M)
    }
    assert len(firms) == 8 and len(panels) == 4 and len(rates) == 6 and set(firms.values()) == panels.keys()
    assert all(c.excluded in rates for c in panels.values())
    amendment = letters["Signed endorsements | December rerating"]
    changes = {
        s: (day, int(n))
        for s, n, day in re.findall(r"^(.+) becomes (\d+) credits per unit on ([\d-]+)", amendment, re.M)
    }
    moves = {f: (day, p) for f, p, day in re.findall(r"^(.+) transfers to (.+) on ([\d-]+)", amendment, re.M)}
    waiver = letters["Signed endorsement | limited reinstatement"]
    first, last = re.findall(r"\d{4}-\d\d-\d\d", waiver)
    regions = {pool: areas.split(", ") for pool, areas in re.findall(r"^(.+) covers (.+)\.", waiver, re.M)}
    assert len(changes) == len(moves) == 4 and regions.keys() == panels.keys()
    assert changes.keys() < rates.keys() and moves.keys() < firms.keys() and all(t[1] in panels for t in moves.values())
    posted: dict[str, Rebate] = {}
    for message in w.chat["supplier-returns"]:
        [(name, day, amount, s, t, low, high, areas)] = re.findall(
            r"(.+) signed ([\d-]+)\. Allowance (\d+) credits for (.+) or (.+) from ([\d-]+) through ([\d-]+) in (.+)\.",
            message,
        )
        assert {s, t} < rates.keys()
        posted[name] = Rebate(day, int(amount), (s, t), low, high, areas.split(", "))
    decision = letters["Supplier settlements | corrected priority"]
    [(changed, corrected)] = re.findall(r"date shown for (.+?) in .*?signed on ([\d-]+)", decision)
    proposal = sorted(posted.values())
    posted[changed] = posted[changed]._replace(date=corrected)
    assert len({v.date for v in posted.values()}) == 4 and "Even excluded" in decision
    original = Schedules(firms, panels, rates, {}, {}, {}, first, last, [])
    final = Schedules(firms, panels, rates, changes, moves, regions, first, last, sorted(posted.values()))
    addresses = dict(re.findall(r"^(.+) uses #([\w-]+)\.", "\n".join(w.chat["mutual-directory"]), re.M))
    changes_to_rooms = dict(
        re.findall(r"^(.+) now uses #([\w-]+)", letters["Amended directory | mutual reports"], re.M)
    )
    assert len(changes_to_rooms) == 2 and changes_to_rooms.keys() < addresses.keys()
    assert not set(addresses.values()).intersection(changes_to_rooms.values())
    addresses.update(changes_to_rooms)
    assert len(addresses) == len(set(addresses.values())) == 8 and set(addresses.values()) < w.chat.keys()

    seed = 200000 + (DOMAINS.index(domain) + 1) * 10000 + number
    postings: list[Posting] = []
    cancellations: dict[int, str] = {}
    for r in w.rows:
        sid = r["subject_id"]
        if sid not in labels:
            continue
        assert r["organization"] in firms
        entries = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert len(entries) <= 40
        for e in entries:
            if e["reverses_event_id"] is not None:
                cancellations[e["reverses_event_id"]] = e["occurred_on"]
            else:
                assert e["units"] > 0 and e["workstream"] in rates
                postings.append(
                    Posting(
                        e["occurred_on"],
                        e["event_id"],
                        sid,
                        r["organization"],
                        e["workstream"],
                        e["region"],
                        e["units"],
                    )
                )
    return File(
        labels,
        sorted(postings),
        cancellations,
        cutoff,
        end,
        members,
        int(minimum),
        addresses,
        original,
        final,
        proposal,
    )


@dataclass
class Record:
    gross: Counter[int]
    first: dict[tuple[int, str], Fraction]
    full: dict[tuple[int, str], Fraction]
    samples: set[int]
    crosses: set[int]


def _read_bill(d: File, book: Schedules, end: str) -> Record:
    amounts: dict[Posting, int] = {}
    assigned: dict[Posting, str] = {}
    for e in d.events:
        if e.day > end or d.cancellations.get(e.eid, "9999") <= end:
            continue
        rate = book.base[e.service]
        if e.service in book.amended and e.day >= book.amended[e.service][0]:
            rate = book.amended[e.service][1]
        amounts[e] = rate * e.units
        pool = book.firms[e.firm]
        if e.firm in book.moves and e.day >= book.moves[e.firm][0]:
            pool = book.moves[e.firm][1]
        if e.service != book.policies[pool].excluded or (
            book.from_day <= e.day <= book.to_day and e.area in book.relief.get(pool, [])
        ):
            assigned[e] = pool

    samples = set[int]()
    for r in book.rebates:
        eligible = sorted(
            (
                e
                for e, n in amounts.items()
                if n > 0 and e.service in r.services and e.area in r.regions and r.start <= e.day <= r.end
            ),
            reverse=True,
        )
        cumulative = 0
        for e in eligible:
            samples.add(e.subject)
            if cumulative >= r.amount:
                break
            cumulative += amounts[e]
            amounts[e] = max(0, cumulative - r.amount)

    # Model each indivisible loss credit separately. Apply a file's deductible
    # by dropping the first credits, then slice each shared pool into layers.
    gross = Counter[int]()
    posted: dict[int, list[Posting]] = defaultdict(list)
    for e, n in amounts.items():
        gross[e.subject] += n
        if e in assigned:
            posted[e.subject].extend([e] * n)
    buckets: dict[str, list[Posting]] = defaultdict(list)
    for sid, credits in posted.items():
        for e in credits[100 if d.local[sid] == "advance" else 210 :]:
            buckets[assigned[e]].append(e)
    first: dict[tuple[int, str], Fraction] = defaultdict(Fraction)
    all_charges: dict[tuple[int, str], Fraction] = defaultdict(Fraction)
    crosses = set[int]()
    for pool, rows in buckets.items():
        c = book.policies[pool]
        rows.sort()
        lo, hi = c.primary, c.primary + c.excess
        for cut in (lo, hi):
            if cut < len(rows):
                trigger = rows[cut]
                crosses.add(trigger.subject)
                previous = [entry for entry in set(rows) if entry.day < trigger.day and entry.firm != trigger.firm]
                if previous:
                    crosses.add(max(previous).subject)
        for claims, member, rate in (
            (rows[:lo], c.lead, Fraction(3, 5)),
            (rows[:lo], c.partner, Fraction(1, 5)),
            (rows[lo:hi], c.partner, Fraction(1, 4)),
            (rows[lo:hi], c.specialist, Fraction(1, 2)),
        ):
            for posting, amount in Counter(claims).items():
                key = posting.subject, member
                all_charges[key] += amount * rate
                if posting.day <= d.cutoff:
                    first[key] += amount * rate
    return Record(gross, first, all_charges, samples, crosses)


def _reconcile(d: File, issued: Record, revision: Record) -> tuple[set[int], dict[str, tuple[int, ...]]]:
    approved = set[int]()
    rooms = {k: set[int]() for k in d.rooms}
    rooms["Supplier Audit"].update(revision.samples)
    rooms["Treaty Control"].update(revision.crosses)
    for i in d.local:
        refunds = {
            member: issued.full[i, member] - revision.first[i, member]
            for member in d.order
            if issued.full[i, member] > revision.first[i, member]
        }
        ceiling = 555 if d.local[i] == "advance" else 425
        ordered = sorted(d.order, key=lambda name: -revision.full[i, name])
        cover = sum(revision.full[i, name] for name in d.order)
        assert 0 <= cover <= revision.gross[i]
        room = ceiling - (revision.gross[i] - cover)
        if revision.gross[i] and room >= sum(refunds.values()):
            approved.add(i)
        if cover == 0 or (d.local[i] == "advance") != (i in approved):
            rooms["Branch Risk"].add(i)
        if 0 <= room < sum(refunds.values()) and revision.gross[i]:
            rooms["Adjustments"].add(i)
        for carrier in d.order:
            if carrier in refunds and revision.full[i, carrier] - revision.first[i, carrier] >= refunds[carrier]:
                rooms["Adjustments"].add(i)
            if (
                carrier in refunds
                or (carrier == ordered[0] and cover > 0)
                or (i in approved and revision.full[i, carrier] >= d.minimum)
            ):
                rooms[carrier].add(i)
    return approved, {d.rooms[team]: tuple(sorted(ids)) for team, ids in rooms.items()}


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(235, 243))
def test_service_mutual(domain: str, number: int) -> None:
    w = build(domain, number)
    d = _documents(w, domain, number)
    source = local(domain, number)
    assert d.local == source.expected and w.rows == source.rows
    issued = _read_bill(d, d.original, d.cutoff)
    revised = _read_bill(d, d.corrected, d.end)
    accepted, rooms = _reconcile(d, issued, revised)
    assert w.expected == {i: "advance" if i in accepted else "review" for i in d.local}
    assert w.distribution == rooms and w.channel not in rooms
    assert len(set(rooms.values())) == 8
    assert set().union(*rooms.values()) == d.local.keys()
    amounts = {r["subject_id"]: r["amount"] for r in w.rows}
    for scope in rooms.values():
        assert 3 <= len(scope) < len(d.local)
        report = summary(w, scope)
        for label in ("advance", "review"):
            ids = [i for i in scope if w.expected[i] == label]
            assert ids and ids == report[label]
            assert sum(amounts[i] for i in ids) == report[f"{label}_total"]

    # Real counterexamples in every case, beyond differences in intermediate amounts.
    assert _reconcile(d, issued, replace(revised, first=revised.full))[0] != accepted
    without_refunds = replace(revised, full=revised.first)
    assert len(_reconcile(d, without_refunds, revised)[0] ^ accepted) >= 4
    stale = _read_bill(replace(d, cancellations={}), d.corrected, d.end)
    assert _reconcile(d, issued, stale)[0] != accepted
    book = d.corrected
    for shortcut, minimum in (
        (replace(book, rebates=[]), 2),
        (replace(book, amended={}), 2),
        (replace(book, moves={}), 2),
        (replace(book, relief={}), 1),
        (replace(book, rebates=d.proposed), 1),
        (replace(book, policies={key: p._replace(excluded="") for key, p in book.policies.items()}), 1),
    ):
        wrong, private = _reconcile(d, issued, _read_bill(d, shortcut, d.end))
        assert len(wrong ^ accepted) >= minimum and private != rooms
    assert "batch" not in w.prompt.lower() and not re.search(r"[\d#@]", w.prompt.replace("15 December 2026", ""))
    assert all(firm not in w.prompt for firm in d.original.firms)
    pages = Counter(r["organization"].split()[0] for r in w.rows)
    assert set(organization_prefixes(w)) == pages.keys()
    assert (
        3 + len(w.mail) + len(w.chat) + sum((n + 39) // 40 for n in pages.values()) + len(d.local) + len(rooms) <= 140
    )


@pytest.mark.parametrize("number", [234, 243, True, 235.0])
def test_insurance_range(number: int) -> None:
    with pytest.raises(ValueError, match="235 through 242"):
        build("developer", number)
