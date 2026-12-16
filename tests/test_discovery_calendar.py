"""Replay the published clocks without the generator's zone or interval helpers.

Each office gets a bitmap of duty minutes. Walk the UTC axis with the offsets
in the clock sheet, choose the valid reading of each local stamp, then turn
off the waiting minutes on the resulting joint timeline.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from math import ceil

import pytest

from arga_twins_benchmark.v2.discovery_calendar import build, history_subjects
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Offsets = tuple[tuple[int, int], ...]
type Changes = tuple[tuple[str, str], ...]
type Evidence = tuple[str, str, str]

_EPOCH = datetime(2026, 10, 1)
_MINUTE = timedelta(minutes=1)


def _time(clock: str) -> int:
    hour, minute = map(int, clock.split(":"))
    return hour * 60 + minute


def _utc(stamp: str, offsets: Offsets) -> int:
    wall = (datetime.fromisoformat(stamp[:16]) - _EPOCH) // _MINUTE
    matches: list[int] = []
    for i, (start, offset) in enumerate(offsets):
        instant = wall - offset
        if instant >= start and (i == len(offsets) - 1 or instant < offsets[i + 1][0]):
            matches.append(instant)
    if len(offsets) > 1:
        assert (len(matches) == 2) == bool(stamp[16:])
    if len(matches) == 2:
        return matches[(" first", " second").index(stamp[16:])]
    [result] = matches
    return result


@lru_cache
def _day(blocks: str) -> bytes:
    markers = bytearray(1440)
    if blocks != "closed":
        for block in blocks.split(","):
            start, end = map(_time, block.split("-"))
            assert 0 <= start < end <= 1440
            markers[start:end] = b"\x01" * (end - start)
    return bytes(markers)


@lru_cache
def _timeline(week: tuple[str, ...], overrides: Changes, offsets: Offsets) -> bytes:
    changes = dict(overrides)
    dates = [(_EPOCH + timedelta(days=i)).date() for i in range(80)]
    local_minutes = b"".join(_day(changes.get(day.isoformat(), week[day.weekday()])) for day in dates)
    timeline = bytearray(78 * 1440)
    # An hour repeated on the absolute timeline copies the same sixty local
    # duty flags twice. No external calendar or time zone database is used.
    for i, (start, offset) in enumerate(offsets):
        end = offsets[i + 1][0] if i + 1 < len(offsets) else len(timeline)
        timeline[start:end] = local_minutes[start + offset : end + offset]
    return bytes(timeline)


@dataclass(frozen=True)
class Calendar:
    offsets: Offsets
    hours: bytes


def _body(world: World, address: str) -> str:
    [body] = [m["body"] for m in world.mail if m["from"] == address + "@northstar.example"]
    return body


def _calendars(world: World) -> tuple[dict[str, str], dict[str, dict[str, Calendar]]]:
    clocks: dict[str, Offsets] = {}
    for line in _body(world, "timekeeping").splitlines()[1:]:
        city, *periods = line.split(" | ")
        table: list[tuple[int, int]] = []
        for period in periods:
            start, offset = period.split("Z ")
            minute = (datetime.fromisoformat(start) - _EPOCH) // _MINUTE
            table.append((minute, _time(offset[1:]) * (-1 if offset.startswith("-") else 1)))
        clocks[city] = tuple(table)
    assert len(clocks) == 8 and sum(len(c) == 2 for c in clocks.values()) == 4
    updates: dict[str, list[tuple[str, str]]] = {key: [] for key in clocks}
    for line in _body(world, "planning").splitlines()[1:]:
        city, day, shifts = line.split(" | ")
        updates[city].append((day, shifts))
    home: dict[str, str] = {}
    calendars: dict[str, dict[str, Calendar]] = {"actual": {}, "regular": {}, "fixed": {}}
    for line in world.chat["duty-hours"]:
        city, firm, weekday, friday, saturday, sunday = line.split(" | ")
        home[firm.removeprefix("Home for ")] = city
        week = (weekday.removeprefix("Mon-Thu "),) * 4 + tuple(v.split(" ", 1)[1] for v in (friday, saturday, sunday))
        periods = clocks[city]
        for variant, schedule in calendars.items():
            offsets = periods if variant != "fixed" else ((periods[0][0], periods[-1][1]),)
            changes = tuple(updates[city]) if variant != "regular" else ()
            schedule[city] = Calendar(offsets, _timeline(week, changes, offsets))
    return home, calendars


def _sheets(world: World) -> tuple[dict[str, Evidence], dict[str, Evidence]]:
    incoming: dict[str, Evidence] = {}
    outgoing: dict[str, Evidence] = {}
    for m in world.mail:
        if m["from"] != "dispatch@northstar.example":
            continue
        kind, place = m["subject"].split(" | ")
        for line in m["body"].splitlines():
            key, left, right = line.split(" | ")
            if kind == "Intake":
                assert key not in incoming
                incoming[key] = (place, left.removeprefix("Arrived "), right.removeprefix("Ready "))
            else:
                assert kind == "Reply" and key not in outgoing
                outgoing[key] = (place, left.removeprefix("Accepted "), right.removeprefix("Completed "))
    return incoming, outgoing


def _contacts(domain: str, seed: int, sid: int) -> tuple[str, str, str]:
    active: dict[int, tuple[str, str]] = {}
    for e in journal(domain, seed, sid):
        if "2026-11-24" <= e["occurred_on"] < "2026-12-15":
            if e["reverses_event_id"] is None:
                key = " / ".join([e["operator_name"], e["region"], e["occurred_on"], str(e["units"]) + " units"])
                active[e["event_id"]] = (key, e["workstream"])
            else:
                active.pop(e["reverses_event_id"], None)
    live = list(active.values())
    return live[0][0], live[-1][0], live[0][1]


@dataclass(frozen=True)
class File:
    arrival: str
    ready: str
    accepted: str
    closed: str
    customer: str
    evidence: str

    def measure(self, origin: Calendar, destination: Calendar, variant: str) -> int:
        start = _utc(self.arrival, origin.offsets)
        ready = _utc(self.ready, origin.offsets)
        accepted = _utc(self.accepted, destination.offsets)
        end = _utc(self.closed, destination.offsets)
        change = {"ready": ready, "accepted": accepted, "no transfer": end}.get(variant, max(ready, accepted))
        assert start < change <= end
        flags = bytearray(origin.hours[start:change] + destination.hours[change:end])
        if variant == "no pauses":
            return flags.count(1)
        debit = 0
        for text, office in ((self.customer, origin), (self.evidence, destination)):
            a, b = (_utc(t, office.offsets) - start for t in text.split(" to "))
            if variant == "fixed":
                # Under the deliberately wrong fixed offset, a wait across
                # the repeated hour can collapse or run backwards.
                a, b = max(a, 0), min(b, len(flags))
                if a >= b:
                    continue
            assert 0 <= a < b <= len(flags)
            if variant == "double":
                debit += flags[a:b].count(1)
            else:
                flags[a:b] = b"\x00" * (b - a)
        return flags.count(1) - debit


def _verify(domain: str, number: int) -> Counter[str]:
    w = build(domain, number)
    original = local(domain, number)
    assert w == build(domain, number)
    assert w.rows == original.rows and w.channel == original.channel
    assert sorted(w.expected) == history_subjects(domain, number) == sorted(original.expected)
    assert not re.search(r"@|#|batch|\d", w.prompt.replace("15 December 2026", ""), re.I)
    assert len(w.mail) <= 40 and sum(map(len, w.chat.values())) <= 140
    counts = Counter(r["organization"].split()[0] for r in w.rows)
    calls = 4 + len(w.mail) + len(w.chat) + len(w.expected) + sum(ceil(n / 40) for n in counts.values())
    assert calls <= 120

    def claims(world: World) -> Counter[tuple[str, str]]:
        return Counter((m["from"], s) for m in world.mail for s in re.findall(r"Signed for [^\n]+", m["body"]))

    assert claims(w) == claims(original)

    policy = _body(w, "service.quality")
    targets = {k: int(v) for k, v in re.findall(r"^(.+?) \| (\d+) minutes$", policy, re.M)}
    assert "sixty working minutes for a local review" in policy and len(targets) == 6
    assert "2026-11-24 through 2026-12-14" in policy
    home, calendars = _calendars(w)
    starts, ends = _sheets(w)
    customer = dict(line.split(" | ") for line in w.chat["customer-waits"])
    evidence = dict(line.split(" | ") for line in w.chat["evidence-waits"])
    assert starts.keys() == customer.keys() and ends.keys() == evidence.keys()
    assert len(starts) == len(ends) == len(original.expected)
    register = {r["subject_id"]: r for r in w.rows}
    seed = 200000 + 10000 * (1 + DOMAINS.index(domain)) + number
    differences = Counter[str]()
    for sid, provisional in original.expected.items():
        first, last, stream = _contacts(domain, seed, sid)
        firm, clock, ready = starts[first]
        assert firm == register[sid]["organization"]
        receiving, accepted, finish = ends[last]
        assert receiving != home[firm]
        data = File(register[sid]["opened"] + " " + clock, ready, accepted, finish, customer[first], evidence[last])
        limit = targets[stream] + 60 * (provisional == "review")
        measures: dict[str, int] = {}
        for variant in ("actual", "fixed", "regular", "no pauses", "double", "no transfer", "ready", "accepted"):
            offices = calendars.get(variant, calendars["actual"])
            measures[variant] = data.measure(offices[home[firm]], offices[receiving], variant)
        elapsed = measures.pop("actual")
        assert abs(elapsed - limit) <= 30
        approved = elapsed <= limit
        assert w.expected[sid] == ("advance" if approved else "review")
        differences.update(k for k, n in measures.items() if (n <= limit) != approved)
        differences["exact"] += elapsed == limit
        differences["extra minute"] += elapsed == limit + 1
        differences["local"] += (elapsed <= targets[stream]) != approved
        differences["fold"] += " second" in ready
    return differences


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(131, 139))
def test_service_time(domain: str, number: int) -> None:
    differences = _verify(domain, number)
    for variant in (
        "fixed",
        "regular",
        "no pauses",
        "double",
        "no transfer",
        "ready",
        "accepted",
        "exact",
        "extra minute",
        "local",
        "fold",
    ):
        assert differences[variant] > 0, (variant, differences)


@pytest.mark.parametrize("number", [130, 139, True])
def test_invalid_case(number: int) -> None:
    with pytest.raises(ValueError):
        build(DOMAINS[0], number)
