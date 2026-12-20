"""Derive disruption outcomes from the signed evidence via a minute-by-minute simulation."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_recovery import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Slot = tuple[str, int]


class File(NamedTuple):
    firm: str
    branch: str
    ready: int
    opened: str
    handling: int
    promise: int


class Shuttle(NamedTuple):
    origin: str
    end: str
    arrive: int
    places: int


class Incident(NamedTuple):
    running: dict[int, list[Shuttle]]
    roads: dict[str, Slot]
    fleet: dict[int, str]


def _minute(stamp: str) -> int:
    hours, minutes = map(int, stamp.split(":"))
    return 60 * hours + minutes


def _terms(text: str) -> dict[str, tuple[int, int]]:
    rows = re.findall(r"^(.+?) — unload (\d+) min, promise by (\d\d:\d\d)\.$", text, re.M)
    return {s: (int(delay), _minute(deadline)) for s, delay, deadline in rows}


def _read(w: World, domain: str, number: int) -> tuple[dict[int, File], dict[int, File], list[Incident]]:
    title = w.prompt.split(" · 15 December 2026.")[0]
    [policy] = [m["body"] for m in w.mail if m["subject"] == "Recovery review | " + title]
    [(category, first_day)] = re.findall(
        r"every queued (.+?) opened from (\d+) November through 14 December 2026", policy
    )
    compact = number >= 683
    assert first_day == ("25" if compact else "13")
    oldest = f"2026-11-{first_day}"
    [sender] = re.findall(r"signed replacements from (\S+) to", policy)
    [patch] = [m["body"] for m in w.mail if m["from"] == sender and m["subject"].startswith("Signed replacements")]
    [(start, end)] = re.findall(r"activity from (\S+) through (\S+) inclusive", policy)
    offices, terms, board, drills, vans = re.findall(r"#([\w-]+)", policy)
    for passage in (
        "amount gives minutes after 08:00",
        "first workstream for unloading time",
        "last for the promise",
        "by the departure minute",
        "earlier promise, then earlier opening date",
        "Credits persist all morning",
        "Use the larger if both",
        "three minutes after arrival",
        "can change hubs repeatedly",
        "exclude the private item from scoring only",
        "including those from the same firm",
        "up to ten minutes late inclusive",
        "Do not offset differences",
        "mixed if some improve and others worsen",
    ):
        assert passage in policy
    holders = set(re.findall(r"^(.+?) / (.+?) — owner (.+?)\.$", "\n".join(w.chat[offices]), re.M))
    assert len({f for f, _, _ in holders}) == len({b for _, b, _ in holders}) == len(holders) == 4
    initial = _terms("\n".join(w.chat[terms]))
    changes = _terms(patch)
    assert len(initial) == 6 and len(changes) == 2 and changes.keys() < initial.keys()
    final = initial | changes
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    confirmed: dict[int, File] = {}
    stale: dict[int, File] = {}
    for row in w.rows:
        if (row["organization"], row["branch"], row["owner"]) not in holders:
            continue
        if (row["category"], row["state"]) != (category, "queued") or not oldest <= row["opened"] <= "2026-12-14":
            continue
        sid = row["subject_id"]
        activity = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert 1 <= len(activity) <= 40
        positive = {e["event_id"]: e for e in activity if e["units"] > 0}
        for record in activity:
            if record["units"] < 0:
                positive.pop(record["reverses_event_id"], None)
        first, *_, last = sorted(positive.values(), key=lambda e: (e["occurred_on"], e["event_id"]))
        for files, table in ((confirmed, final), (stale, initial)):
            files[sid] = File(
                row["organization"],
                row["branch"],
                _minute("08:00") + row["amount"],
                row["opened"],
                table[first["workstream"]][0],
                table[last["workstream"]][1],
            )
    expected = 20 if compact else 32
    assert len(w.rows) == 3 * expected and len(confirmed) == len({p.opened for p in confirmed.values()}) == expected
    schedule: dict[Slot, Shuttle] = {}
    for message in w.chat[board]:
        header, *legs = message.splitlines()
        site = header.removeprefix("From ")
        for leg in legs:
            [(depart, destination, arrive, capacity)] = re.findall(
                r"^(\d\d:\d\d) to (\w+), arrives (\d\d:\d\d), capacity (\d+)\.$", leg
            )
            schedule[site, _minute(depart)] = Shuttle(site, destination, _minute(arrive), int(capacity))
    assert len(schedule) == (28 if compact else 48)
    fleet = {
        int(size): position
        for position, size in re.findall(r"Ready at (\w+) from 08:00 — van capacity (\d+)\.", "\n".join(w.chat[vans]))
    }
    assert set(fleet) == {1, 2}
    incidents: list[Incident] = []
    for message in w.chat[drills]:
        cancellations, *roads = message.splitlines()
        deleted = {(site, _minute(clock)) for site, clock in re.findall(r"(\w+) at (\d\d:\d\d)", cancellations)}
        assert len(deleted) == 2 and deleted < schedule.keys()
        running: dict[int, list[Shuttle]] = defaultdict(list)
        for slot, trip in schedule.items():
            if slot not in deleted:
                running[slot[1]].append(trip)
        diversions = {
            origin: (target, int(duration))
            for origin, target, duration in re.findall(r"(\w+) to (\w+) in (\d+) min\.", "\n".join(roads))
        }
        assert len(diversions) == 3 and set(fleet.values()) < diversions.keys()
        incidents.append(Incident(running, diversions, fleet))
    assert len(incidents) == 2
    return confirmed, stale, incidents


def _run(active: dict[int, File], drill: Incident, omit: str) -> dict[int, int]:
    # Readiness events for shipments and drivers are independent. An item
    # may even make the next departure before its driver has turned around.
    events: dict[int, list[tuple[str, int]]] = defaultdict(list)
    for sid, item in active.items():
        events[item.ready].append((item.branch, sid))
    crew: dict[int, list[tuple[str, int]]] = defaultdict(list)
    if omit != "vans":
        for size, start in drill.fleet.items():
            crew[_minute("08:00")].append((start, size))
    vehicles: dict[str, set[int]] = defaultdict(set)
    lines: dict[str, list[int]] = defaultdict(list)
    credits: Counter[int] = Counter()
    ratings = dict.fromkeys(active, 2)  # Beyond the allowance, including unanswered requests.

    def key(sid: int) -> tuple[int, int, str]:
        return -credits[sid], active[sid].promise, active[sid].opened

    for now in range(_minute("08:00"), max(drill.running) + 1):
        for place, sid in events[now]:
            lines[place].append(sid)
        for site, size in crew[now]:
            vehicles[site].add(size)
        for trip in drill.running.get(now, []):
            line = lines[trip.origin]
            line.sort(key=key)
            for _ in range(min(len(line), trip.places)):
                sid = line.pop(0)
                if trip.end == "Central":
                    delay = trip.arrive - active[sid].promise
                    ratings[sid] = 0 if delay <= 0 else 1 if delay <= 10 else 2
                else:
                    events[trip.arrive + active[sid].handling].append((trip.end, sid))
            if not line:
                continue
            credits.update(line)
            ready = vehicles[trip.origin]
            if trip.origin in drill.roads and ready:
                capacity = max(ready)
                ready.remove(capacity)
                target, duration = drill.roads[trip.origin]
                for _ in range(min(capacity, len(line))):
                    sid = line.pop(0)
                    events[now + duration + active[sid].handling].append((target, sid))
                crew[now + duration + 3].append((drill.fleet[capacity] if omit == "reposition" else target, capacity))
    return ratings


def _verdicts(files: dict[int, File], drills: list[Incident], omit: str = "") -> dict[int, str]:
    baseline = [_run(files, d, omit) for d in drills]
    answers: dict[int, str] = {}
    largest = 0
    other_firms = 0
    for sid in files:
        peers = {k: v for k, v in files.items() if k != sid}
        affected: set[int] = set()
        firms = {v.firm for v in peers.values()}
        change: set[str] = set()
        for scenario, prior in zip(drills, baseline, strict=True):
            trial = _run(peers, scenario, omit)
            affected.update(k for k in peers if trial[k] != prior[k])
            for firm in firms:
                group = {k for k, v in peers.items() if v.firm == firm}
                old = (sum(prior[k] == 0 for k in group), sum(prior[k] <= 1 for k in group))
                new = (sum(trial[k] == 0 for k in group), sum(trial[k] <= 1 for k in group))
                if old != new:
                    change.add("relief" if new > old else "risk")
        largest = max(largest, len(affected))
        other_firms = max(other_firms, len({files[k].firm for k in affected} - {files[sid].firm}))
        answers[sid] = "mixed" if len(change) == 2 else next(iter(change), "stable")
    if not omit:
        assert largest >= (6 if len(files) == 20 else 10)
        if len(files) == 20:
            assert other_firms >= 2
    return answers


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(491, 499), *range(635, 643), *range(683, 691)])
def test_mobile_recovery_drills_from_visible_evidence(domain: str, number: int) -> None:
    w = build(domain, number)
    active, stale, drills = _read(w, domain, number)
    actual = _verdicts(active, drills)
    assert actual == w.expected
    assert not w.channel and w.distribution is None
    assert set(w.choices) == set(actual.values()) == {"risk", "relief", "mixed", "stable"}
    assert min(Counter(actual.values()).values()) >= 2
    alternatives = _verdicts(stale, drills, "signed")
    assert sum(actual[k] != v for k, v in alternatives.items()) >= (4 if number >= 683 else 6)
    unstaffed = _verdicts(active, drills, "vans")
    assert sum(actual[k] != v for k, v in unstaffed.items()) >= (5 if number >= 683 else 8)
    assert actual != _verdicts(active, drills, "reposition")
    if number >= 683:
        for drill in drills:
            assert actual != _verdicts(active, [drill], "single")
    pages = sum(ceil(count / 40) for count in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert len(active) + len(w.mail) + len(w.chat) + pages + 3 < (45 if number >= 683 else 160)


@pytest.mark.parametrize(
    ("domain", "number"),
    [("other", 491), ("developer", 490), ("marketing", 499), ("it_support", 682), ("ecommerce", 691)],
)
def test_rejects_out_of_scope_recovery(domain: str, number: int) -> None:
    with pytest.raises(ValueError, match="Recovery cases"):
        build(domain, number)
