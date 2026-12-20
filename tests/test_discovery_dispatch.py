"""Independently replay visible dispatch contracts by walking a timeline for each van."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_dispatch import build
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Ticket(NamedTuple):
    sid: int
    opened: str
    branch: str
    load: int
    ready: int
    due: int
    primary: str
    relief: str
    collect: bool


@dataclass
class Network:
    orders: list[Ticket]
    limits: dict[str, int]
    bays: dict[str, int]
    days: dict[tuple[str, str], int]
    capacity: dict[int, int]
    origin: dict[int, str]
    opening: int = 16


def _read(w: World, domain: str, number: int, *, amended: bool = True, undo: bool = True) -> Network:
    title = w.prompt.split(" · ")[0]
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Service policy | {title}"]
    [category] = re.findall(r"Use pending (.+?) records opened 1 September through 30 November 2026", policy)
    [signer] = re.findall(r"signed corrections from (.+?@northstar\.example)", policy)
    [signed] = [
        m["body"] for m in w.mail if m["subject"] == "Signed corrections | December service" and m["from"] == signer
    ]
    directory, depots, runs, routing, vans, distances = re.findall(r"#([\w-]+)", policy)
    first, last = re.findall(r"\d{4}-\d{2}-\d{2}", policy)
    for term in (
        "previous two days combined",
        "earliest delivery",
        "primary over relief",
        "oldest inspection",
        "reverse trip time",
        "one queued van per bay",
        "scoring BOTH schedules",
        "clear promise days",
        "overdue case-nights",
        "Tied branches abstain",
    ):
        assert term in policy

    def board(channel: str) -> str:
        return "\n".join(w.chat[channel]) + ("\n" + signed if amended else "")

    pairs = dict(re.findall(r"^(.+?) — (.+?)\.$", "\n".join(w.chat[directory]), re.M))
    limits: dict[str, int] = {}
    bays: dict[str, int] = {}
    for s, limit, rooms in re.findall(r"^(.+?) — rolling limit (\d+), cleaning bays (\d+)\.$", board(depots), re.M):
        limits[s] = int(limit)
        bays[s] = int(rooms)
    [start] = re.findall(r"Run every calendar day from (\d+) through 31 December inclusive", policy)
    short = 675 <= number <= 682
    compact = short or 651 <= number <= 658
    assert int(start) == (22 if short else 16)
    assert (len(pairs), len(limits)) == ((4, 4) if short else (8, 4) if compact else (13, 6))
    records = [
        r
        for r in w.rows
        if r["category"] == category
        and r["state"] == "pending"
        and r["branch"] in limits
        and pairs.get(r["organization"]) == r["owner"]
        and "2026-09-01" <= r["opened"] <= "2026-11-30"
    ]
    assert len({r["opened"] for r in records}) == len(records) == len(pairs) * len(limits)
    capacity: dict[int, int] = {}
    origin: dict[int, str] = {}
    for s, cap, check in re.findall(r"^(.+?) — capacity (\d+), inspected (\d+) November\.$", board(vans), re.M):
        assert int(check) not in capacity
        capacity[int(check)] = int(cap)
        origin[int(check)] = s
    assert len(capacity) == (8 if compact else 24)
    road = {(a, b): int(n) for a, b, n in re.findall(r"^(.+?) to (.+?) — (\d+)\.$", board(distances), re.M)}
    assert set(road) == {(a, b) for a in limits for b in limits}
    windows = {
        key: (int(ready), int(due))
        for key, ready, due in re.findall(r"^(.+?) — release (\d+), promise (\d+)\.$", board(runs), re.M)
    }
    assert len(windows) == len(records)
    routes = {
        key: (home, alt, mode == "return")
        for key, home, alt, mode in re.findall(
            r"^(.+?) — primary (.+?), relief (.+?), (drop|return)\.$", board(routing), re.M
        )
    }
    assert len(routes) == 6
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    tickets: list[Ticket] = []
    for row in records:
        sid = row["subject_id"]
        ledger = [e for e in journal(domain, seed, sid) if first <= e["occurred_on"] <= last]
        assert len(ledger) <= 40
        live = {r["event_id"]: r for r in ledger if r["units"] > 0}
        if undo:
            for r in ledger:
                if r["units"] < 0:
                    live.pop(r["reverses_event_id"], None)

        def score(stream: str) -> tuple[int, str, int]:
            active = [event for event in live.values() if event["workstream"] == stream]
            return (
                sum(r["units"] for r in active),
                max((r["occurred_on"] for r in active), default=""),
                -list(routes).index(stream),
            )

        primary, relief, collect = routes[sorted(routes, key=score)[-1]]
        ready, due = windows[f"{row['organization']} / {row['branch']}"]
        tickets.append(Ticket(sid, row["opened"], row["branch"], row["amount"], ready, due, primary, relief, collect))
    return Network(sorted(tickets, key=lambda t: (t.due, t.opened)), limits, bays, road, capacity, origin, int(start))


def _calendar(net: Network, skip: int, *, span: int = 3, reverse_trip: bool = True) -> dict[int, int]:
    # State by inspection date. A dirty vehicle is unavailable until its
    # next cleaning location and earliest cleaning date have both been met.
    position = net.origin.copy()
    dirty: dict[int, int] = {}
    room = net.limits.copy()
    refunds: dict[int, Counter[str]] = defaultdict(Counter)
    held = [j for j in net.orders if j.sid != skip]
    served: dict[int, int] = {}
    for today in range(net.opening, 32):
        for site, count in refunds[today].items():
            room[site] += count
        for job in held.copy():
            if job.ready > today:
                continue
            # Test each individual van, including service-window eligibility.
            eligible: dict[int, tuple[int, bool, int, int]] = {}
            for van, where in position.items():
                if van in dirty or net.capacity[van] < job.load or room[where] < job.load:
                    continue
                if where != job.primary and (
                    where != job.relief or net.days[job.primary, job.branch] <= job.due - today
                ):
                    continue
                delivery = max(job.due - 1, today + net.days[where, job.branch])
                eligible[van] = (delivery, where == job.relief, net.capacity[van], van)
            if not eligible:
                continue
            truck = min(eligible, key=eligible.__getitem__)
            start = position[truck]
            room[start] -= job.load
            refunds[today + span][start] += job.load
            assert room[start] >= 0
            held.remove(job)
            arrival = eligible[truck][0]
            if arrival <= 31:
                served[job.sid] = arrival
            if job.collect:
                road = (job.branch, start) if reverse_trip else (start, job.branch)
                dirty[truck] = arrival + net.days[road]
            else:
                dirty[truck] = arrival
                position[truck] = job.branch
        spaces = net.bays.copy()
        for truck in sorted(dirty, key=lambda v: (dirty[v], v)):
            depot = position[truck]
            if dirty[truck] <= today and spaces[depot]:
                spaces[depot] -= 1
                del dirty[truck]
    return served


def _branch(orders: list[Ticket], service: dict[int, int]) -> tuple[int, int, int]:
    clear = nights = 0
    for day in range(min(j.due for j in orders), 32):
        overdue = sum(j.load for j in orders if j.due <= day and service.get(j.sid, 32) > day)
        nights += overdue
        if not overdue and any(j.due == day for j in orders):
            clear += 1
    completed = sum(j.sid in service for j in orders)
    return clear, completed, -nights


def _solve(net: Network, *, span: int = 3, reverse_trip: bool = True) -> tuple[dict[int, str], list[int]]:
    original = _calendar(net, 0, span=span, reverse_trip=reverse_trip)
    results: dict[int, str] = {}
    impacts: list[int] = []
    for ticket in net.orders:
        held = ticket.sid
        alt = _calendar(net, held, span=span, reverse_trip=reverse_trip)
        impacts.append(sum(original.get(j.sid) != alt.get(j.sid) for j in net.orders if j.sid != held))
        yes = no = 0
        for site in net.limits:
            rest = [j for j in net.orders if j.branch == site and j.sid != held]
            old = _branch(rest, original)
            new = _branch(rest, alt)
            yes += new > old
            no += old > new
        if yes == no:
            results[held] = "split" if yes else "neutral"
        elif yes < no:
            results[held] = "retain"
        else:
            results[held] = "consult" if no else "release"
    return results, impacts


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(563, 571), *range(611, 619), *range(651, 659), *range(675, 683)])
def test_dispatch_handoffs(domain: str, number: int) -> None:
    world = build(domain, number)
    assert not re.search(r"[\d#@]|batch", world.prompt.replace("15 December 2026", ""))
    assert not world.distribution and world.channel == ""
    assert set(world.choices) == {"consult", "release", "retain", "split", "neutral"}
    net = _read(world, domain, number)
    answers, effects = _solve(net)
    assert answers == world.expected
    short = 675 <= number <= 682
    compact = 651 <= number <= 658
    if short:
        assert len(answers) == 16 and max(effects) >= 4
        assert "consult" in answers.values() and {"split", "retain"}.intersection(answers.values())
        assert all(net.opening <= j.ready < j.due <= 31 for j in net.orders)
        unlimited = replace(net, limits=dict.fromkeys(net.limits, sum(j.load for j in net.orders)))
        drops = replace(net, orders=[j._replace(collect=False) for j in net.orders])
        for simplified in (unlimited, drops):
            changed, _ = _solve(simplified)
            assert sum(changed[sid] != val for sid, val in answers.items()) >= 3
    elif compact:
        assert len(answers) == 32 and len(set(answers.values())) >= 3
        assert max(effects) >= 9 and sum(n >= 5 for n in effects) >= 7
    else:
        assert len(answers) == 78
        assert max(effects) >= 15 and sum(n >= 10 for n in effects) >= 5
    prefixes = Counter(r["organization"].split()[0] for r in world.rows)
    pages = sum(ceil(n / 40) for n in prefixes.values())
    operations = 2 + len(world.mail) + len(world.chat) + pages + len(net.orders) + 1
    assert operations < (35 if short else 55 if compact else 120)


@pytest.mark.parametrize(
    "domain,number",
    [
        ("other", 563),
        ("it_support", 562),
        ("ecommerce", 571),
        ("developer", 650),
        ("marketing", 659),
        ("it_support", 674),
        ("developer", 683),
    ],
)
def test_dispatch_unknown(domain: str, number: int) -> None:
    with pytest.raises(ValueError, match="Unknown carrier handoff"):
        build(domain, number)


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [563, 658])
def test_rolling_limits_returns_and_corrections_change_decisions(domain: str, number: int) -> None:
    world = build(domain, number)
    network = _read(world, domain, number)
    for wrong, _ in (
        _solve(network, span=1),
        _solve(network, reverse_trip=False),
        _solve(_read(world, domain, number, amended=False)),
        _solve(_read(world, domain, number, undo=False)),
    ):
        assert sum(wrong[sid] != expected for sid, expected in world.expected.items()) >= 10


def test_promise_day_backlog_and_cutoff() -> None:
    # The first job blocks both the 17th and the 18th, including the
    # second job's otherwise on-time day. The last has no December delivery.
    work = [
        Ticket(i, "", "East", size, 16, due, "East", "West", False)
        for i, size, due in ((1, 3, 17), (2, 1, 18), (3, 2, 19), (4, 4, 30))
    ]
    deliveries = {1: 19, 2: 18, 3: 19}
    assert _branch(work, deliveries) == (1, 3, -14)
    assert _branch(work[1:], deliveries) == (2, 2, -8)
    # A load still on the road at close counts as undelivered.
    late = Ticket(5, "", "East", 1, 29, 30, "West", "East", False)
    net = Network([late], {"East": 4, "West": 4}, {"East": 1, "West": 1}, {("West", "East"): 3}, {1: 1}, {1: "West"})
    assert _calendar(net, 0) == {}


def test_affected_minority_prevents_immediate_release() -> None:
    w = build("developer", 563)
    network = _read(w, "developer", 563)
    original = _calendar(network, 0)
    labels: list[str] = []
    for ticket in network.orders:
        previous = [j for j in network.orders if j.sid != ticket.sid]
        new = _calendar(network, ticket.sid)
        if sum(original.get(j.sid) != new.get(j.sid) for j in previous) != 17:
            continue
        opposed: list[str] = []
        supporting: list[str] = []
        for site in network.limits:
            rest = [j for j in previous if j.branch == site]
            a, b = _branch(rest, original), _branch(rest, new)
            if a > b:
                opposed.append(site)
            if a < b:
                supporting.append(site)
        if opposed == ["Grove Park"] and len(supporting) == 5:
            dissent = [j for j in previous if j.branch == "Grove Park"]
            assert _branch(dissent, original) == (3, 12, -38)
            assert _branch(dissent, new) == (3, 11, -38)
            labels.append(w.expected[ticket.sid])
    assert labels and set(labels) == {"consult"}
