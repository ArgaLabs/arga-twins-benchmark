"""Read the courier offer from user-visible sources and independently simulate each minute."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_transfers import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Slot = tuple[str, int]  # Origin and minute of departure.
type Desk = tuple[int, int]  # Unloading time and promise.


class Pickup(NamedTuple):
    branch: str
    minute: int
    opened: str
    unload: int
    due: int


class Schedule(NamedTuple):
    trips: dict[Slot, tuple[str, int, int]]
    outages: list[Slot]
    transfer: dict[str, str]


def _minutes(stamp: str) -> int:
    hour, minute = stamp.split(":")
    return 60 * int(hour) + int(minute)


def _table(text: str) -> dict[str, Desk]:
    pattern = r"^(.+?) — unload (\d+) min, promise by (\d\d:\d\d)\.$"
    return {stream: (int(wait), _minutes(due)) for stream, wait, due in re.findall(pattern, text, re.M)}


def _manifest(w: World, domain: str, number: int) -> tuple[dict[int, Pickup], dict[int, Pickup], Schedule]:
    title = w.prompt.split(" · 15 December 2026.")[0]
    [instructions] = [m["body"] for m in w.mail if m["subject"] == "Transfer rules | " + title]
    [category] = re.findall(r"Each queued (.*?) sends", instructions)
    [sender] = re.findall(r"signed replacements from (\S+) to", instructions)
    [patch] = [m for m in w.mail if m["from"] == sender and m["subject"].startswith("Signed replacements")]
    [start] = re.findall(r"minutes after (\d\d:\d\d)", instructions)
    [window] = re.findall(r"activity from (\S+) through (\S+) inclusive", instructions)
    directory, terms, timetable, incidents = re.findall(r"#([\w-]+)", instructions)
    for phrase in (
        "1 through 12 December 2026 inclusive",
        "Match lead to owner",
        "by date and then increasing event ID",
        "first workstream for hub unloading time",
        "the last for the Central promise",
        "deletes only its named departure",
        "more prior refusals, then earlier Central promise, then earlier opening date",
        "Carry every refusal",
        "exactly eight minutes",
        "up to ten minutes late inclusive",
        "Ignore the private item's own outcome",
        "Include every other item, even at the same firm",
        "No offsetting",
    ):
        assert phrase in instructions

    sites = set(re.findall(r"^(.+?) / (.+?) — lead (.+?)\.$", "\n".join(w.chat[directory]), re.M))
    original = _table("\n".join(w.chat[terms]))
    corrections = _table(patch["body"])
    assert len(sites) == 4 and len(original) == 6 and len(corrections) == 2
    assert corrections.keys() < original.keys()
    corrected = original | corrections

    pickups: dict[int, Pickup] = {}
    outdated: dict[int, Pickup] = {}
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    for row in w.rows:
        if row["state"] != "queued" or row["category"] != category or not "2026-12-01" <= row["opened"] <= "2026-12-12":
            continue
        if (row["organization"], row["branch"], row["owner"]) not in sites:
            continue
        sid = row["subject_id"]
        events = [e for e in journal(domain, seed, sid) if window[0] <= e["occurred_on"] <= window[1]]
        assert 1 <= len(events) <= 40
        positive = {e["event_id"]: (e["occurred_on"], e["event_id"], e["workstream"]) for e in events if e["units"] > 0}
        for e in events:
            if e["units"] < 0:
                positive.pop(e["reverses_event_id"], None)
        first = min(positive.values())[2]
        last = max(positive.values())[2]
        assert first != last
        for group, rules in ((pickups, corrected), (outdated, original)):
            group[sid] = Pickup(
                row["branch"], _minutes(start) + row["amount"], row["opened"], rules[first][0], rules[last][1]
            )
    assert len({p.opened for p in pickups.values()}) == len(pickups) == 12
    assert len(w.rows) == 60 and len({r["subject_id"] for r in w.rows}) == 60

    trips: dict[Slot, tuple[str, int, int]] = {}
    pattern = r"(\w+) (\d\d:\d\d) to (\w+) (\d\d:\d\d) — (\d+) places\."
    for origin, start_at, target, finish, count in re.findall(pattern, "\n".join(w.chat[timetable])):
        trips[origin, _minutes(start_at)] = target, _minutes(finish), int(count)
    cancellations = re.findall(r"Cancel the (\w+) departure at (\d\d:\d\d)\.", "\n".join(w.chat[incidents]))
    outages = [(site, _minutes(clock)) for site, clock in cancellations]
    assert len(outages) == 2 and set(outages) < trips.keys()
    assert len(trips) == len(w.chat[timetable]) == 22
    a, b = (site for site, _ in outages)
    assert a != b
    return pickups, outdated, Schedule(trips, outages, {a: b, b: a})


def _drill(plan: Schedule, clients: dict[int, Pickup], lost: Slot, omit: str) -> dict[int, int]:
    # Schedule arrivals, advance a shared clock and immediately remove the
    # highest-priority eligible item for each available place. Never read the oracle.
    arrivals: dict[int, list[tuple[str, int]]] = defaultdict(list)
    waiting: dict[str, set[int]] = defaultdict(set)
    refusals: Counter[int] = Counter()
    transferred: set[int] = set()
    for sid, item in clients.items():
        arrivals[item.minute].append((item.branch, sid))
    departures: dict[int, list[tuple[str, str, int, int]]] = defaultdict(list)
    for slot, (target, end, seats) in plan.trips.items():
        if slot != lost:
            departures[slot[1]].append((slot[0], target, end, seats))

    def key(sid: int) -> tuple[int, int, str]:
        return -refusals[sid], clients[sid].due, clients[sid].opened

    result = dict.fromkeys(clients, 2)  # Default to undelivered or over ten minutes late.
    for moment in range(min(arrivals), max(departures) + 1):
        for branch, sid in arrivals[moment]:
            waiting[branch].add(sid)
        for origin, dest, end, seats in departures[moment]:
            queue = waiting[origin]
            for _ in range(seats):
                if not queue:
                    break
                sid = min(queue, key=key)
                queue.remove(sid)
                if dest == "Central":
                    late = end - clients[sid].due
                    result[sid] = 0 if late <= 0 else 1 if late <= 10 else 2
                else:
                    arrivals[end + clients[sid].unload].append((dest, sid))
            for sid in tuple(queue):
                if omit != "credits":
                    refusals[sid] += 1
                if origin in plan.transfer and sid not in transferred and omit != "divert":
                    transferred.add(sid)
                    queue.remove(sid)
                    arrivals[moment + 8].append((plan.transfer[origin], sid))
    return result


def _solve(plan: Schedule, clients: dict[int, Pickup], omit: str = "") -> dict[int, str]:
    baseline = {outage: _drill(plan, clients, outage, omit) for outage in plan.outages}
    answers: dict[int, str] = {}
    largest = 0
    for sid in clients:
        others = {key: item for key, item in clients.items() if key != sid}
        differences: list[int] = []
        for cancellation, original in baseline.items():
            comparison = _drill(plan, others, cancellation, omit)
            differences.extend(original[key] - comparison[key] for key in others)
        largest = max(largest, sum(change != 0 for change in differences))
        best, worst = max(differences), min(differences)
        if best > 0 and worst < 0:
            answers[sid] = "mixed"
        elif best > 0:
            answers[sid] = "relief"
        elif worst < 0:
            answers[sid] = "risk"
        else:
            answers[sid] = "stable"
    if not omit:
        assert largest >= 6
    return answers


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(451, 459))
def test_transfer_decisions_from_visible_evidence(domain: str, number: int) -> None:
    w = build(domain, number)
    pickups, outdated, plan = _manifest(w, domain, number)
    actual = _solve(plan, pickups)
    assert actual == w.expected
    assert set(actual.values()) == set(w.choices) == {"mixed", "relief", "risk", "stable"}
    assert w.channel == "" and w.distribution is None
    assert actual != _solve(plan, outdated, "corrections")
    assert actual != _solve(plan, pickups, "credits")
    pages = sum(ceil(n / 40) for n in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert len(pickups) + 3 + len(w.chat) + len(w.mail) + pages < 160


@pytest.mark.parametrize("domain", DOMAINS)
def test_road_diversions_change_grades_across_the_domain(domain: str) -> None:
    # Different arrival times can still fall within the same service band.
    affected = 0
    for number in range(451, 459):
        w = build(domain, number)
        pickups, _, plan = _manifest(w, domain, number)
        affected += _solve(plan, pickups, "divert") != w.expected
    assert affected >= 7


@pytest.mark.parametrize(("domain", "number"), [("other", 451), ("marketing", 450), ("developer", 459)])
def test_rejects_unknown_transfer_templates(domain: str, number: int) -> None:
    with pytest.raises(ValueError, match="Transfer cases"):
        build(domain, number)
