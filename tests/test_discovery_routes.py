"""Check every complete route permutation from the published crew books and journal."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from itertools import permutations
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery import _audiences  # pyright: ignore[reportPrivateUsage]
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_routes import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Call(NamedTuple):
    number: int
    duration: int
    profile: str
    prep: int


@dataclass(frozen=True)
class Booking:
    calls: dict[str, Call]
    roads: dict[str, dict[str, int]]
    diversion: set[str]
    after: list[tuple[str, str]]
    access: dict[str, tuple[int, int]]


def _minutes(clock: str) -> int:
    hour, minute = map(int, clock.split(":"))
    return 60 * hour + minute


def _bookings(w: World, domain: str, number: int) -> dict[str, Booking]:
    title = w.prompt.split(" · 15 December 2026")[0]
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Confirmed routes | {title}"]
    [category] = re.findall(r"Include only pending (.+?) records opened 2 through 13 December", policy)
    [control] = re.findall(r"signed routing changes from (\S+) before", policy)
    [changes] = [
        m["body"] for m in w.mail if m["subject"] == "Signed routing changes | 16 December" and m["from"] == control
    ]
    crew, road, repeated, slots, field = re.findall(r"#([\w-]+)", policy)
    assert road == repeated and "Hub at 08:00 sharp" in policy
    assert "Time windows limit the start of service, both endpoints inclusive" in policy
    assert "No preparation on the first or return leg" in policy
    for criterion in ("earliest return", "fewest total driving minutes", "lower ID at the first difference"):
        assert criterion in policy
    roster: dict[str, tuple[str, str]] = {}
    rooms: dict[str, str] = {}
    for entry in w.chat[crew]:
        [(name, firm, lead, room)] = re.findall(
            r"^(\w+) takes (.+?) under (.+?)\. Itinerary goes to #([\w-]+)\.$", entry
        )
        roster[name] = (firm, lead)
        rooms[name] = room
    assert len(set(rooms.values())) == 4 and set(rooms.values()) <= w.chat.keys()
    times = "\n".join(w.chat[road])
    [columns] = re.findall(r"Destinations in order — (.+?)\.", times)
    places = columns.split(", ")
    assert len(places) == 8 and "Hub" in places
    roads = {
        start: dict(zip(places, map(int, values.split(", ")), strict=True))
        for start, values in re.findall(r"^From (.+?) — ([\d, ]+)\.$", times, re.M)
    }
    assert set(roads) == set(places)
    [delayed] = re.findall(r"09:30 and strictly before 11:00 — (.+?)\.", changes)
    diversion = set(delayed.split(", "))
    assert "Add 20 driving minutes" in changes and len(diversion) == 3
    exchanges = re.findall(r"^(\w+) and (\w+) exchange (.+?)\.$", changes, re.M)
    assert len(exchanges) == 5
    [fallback] = re.findall(r"If none survives use (\w+)\.", policy)
    labels: dict[str, str] = {}
    setup: dict[str, int] = {}
    for note in w.chat[field]:
        [(topic, profile, duration)] = re.findall(r"^(.+?) uses (\w+)\. Prepare in (\d+) minutes\.$", note)
        assert setup.setdefault(profile, int(duration)) == int(duration)
        labels[topic] = profile
    assert len(labels) == 6 and len(setup) == 3
    first, last = re.findall(r"\d{4}-\d{2}-\d{2}", policy)
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    visits: dict[tuple[str, str], Call] = {}
    for r in w.rows:
        if (
            (r["organization"], r["owner"]) in roster.values()
            and r["category"] == category
            and r["state"] == "pending"
            and "2026-12-02" <= r["opened"] <= "2026-12-13"
        ):
            sid = r["subject_id"]
            activity = [e for e in journal(domain, seed, sid) if first <= e["occurred_on"] <= last]
            assert len(activity) <= 40
            current: dict[int, str] = {}
            for e in sorted(activity, key=lambda e: (e["occurred_on"], e["event_id"])):
                if e["units"] > 0:
                    current[e["event_id"]] = labels[e["workstream"]]
                else:
                    current.pop(e["reverses_event_id"], None)
            kind = next(reversed(current.values()), fallback)
            address = (r["organization"], r["branch"])
            assert address not in visits
            visits[address] = Call(sid, r["amount"], kind, setup[kind])
    assert len(visits) == 28
    result: dict[str, Booking] = {}
    for notice in w.chat[slots]:
        [team] = re.findall(r"^(\w+) appointments$", notice, re.M)
        after = re.findall(r"^(.+?) before (.+?)\.$", notice, re.M)
        windows = re.findall(r"^(.+?) starts (\d\d:\d\d) through (\d\d:\d\d)\.$", notice, re.M)
        access = {place: (_minutes(a), _minutes(b)) for place, a, b in windows}
        assert len(after) == 2 and len(access) == 4
        calls: dict[str, Call] = {}
        for branch in places:
            if branch == "Hub":
                continue
            # Trace the final booking back to its original customer before resolving a register ID.
            owner = team
            for a, b, place in reversed(exchanges):
                if place == branch:
                    owner = {a: b, b: a}.get(owner, owner)
            calls[branch] = visits[roster[owner][0], branch]
        result[rooms[team]] = Booking(calls, roads, diversion, after, access)
    assert len(result) == 4
    return result


def _rank(plan: Booking, skip: str = "") -> list[tuple[int, int, tuple[int, ...]]]:
    options: list[tuple[int, int, tuple[int, ...]]] = []
    for path in permutations(plan.calls):
        if skip != "precedence" and any(path.index(a) > path.index(b) for a, b in plan.after):
            continue
        previous = "Hub"
        clock = 8 * 60
        driving = 0
        for dest in path:
            task = plan.calls[dest]
            if previous != "Hub" and plan.calls[previous].profile != task.profile and skip != "setup":
                clock += task.prep
            leg = plan.roads[previous][dest]
            if skip != "traffic" and dest in plan.diversion and 570 <= clock < 660:
                leg += 20
            driving += leg
            clock += leg
            if skip != "windows" and dest in plan.access:
                earliest, latest = plan.access[dest]
                if clock > latest:
                    break
                clock = max(earliest, clock)
            clock += task.duration
            previous = dest
        else:
            back = plan.roads[previous]["Hub"]
            options.append((clock + back, driving + back, tuple(plan.calls[p].number for p in path)))
    return sorted(options)


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(339, 347))
def test_itineraries(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    assert w.choices == ("itinerary",)
    solved: dict[str, tuple[int, ...]] = {}
    outstanding = {"traffic", "setup", "windows", "precedence"}
    tied = False
    for room, booking in _bookings(w, domain, number).items():
        ranked = _rank(booking)
        assert len(ranked) >= 10 and ranked[0] < ranked[1]
        tied |= ranked[0][:2] == ranked[1][:2]
        solved[room] = ranked[0][2]
        for rule in sorted(outstanding):
            other = _rank(booking, rule)
            if other and other[0][2] != solved[room]:
                outstanding.remove(rule)
    assert tied and not outstanding
    assert solved == w.distribution
    stops = [sid for trip in solved.values() for sid in trip]
    assert len(stops) == len(set(stops)) == 28
    assert w.expected == dict.fromkeys(stops, "stop")
    assert _audiences(w) == {room: {"stops": list(trip)} for room, trip in solved.items()}
    pages = sum(ceil(k / 40) for k in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 2 + len(w.mail) + len(w.chat) + pages + len(stops) + len(solved) < 80


@pytest.mark.parametrize("number", [338, 347])
def test_itinerary_range(number: int) -> None:
    with pytest.raises(ValueError, match="Unknown itinerary"):
        build(DOMAINS[0], number)
