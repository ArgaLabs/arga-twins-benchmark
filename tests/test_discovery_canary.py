"""Verify staged monitoring independently by extracting complete alert intervals per desk."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery import summary
from arga_twins_benchmark.v2.discovery_canary import build
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Stamp = tuple[str, int]


class Sample(NamedTuple):
    time: Stamp
    sid: int
    desk: str
    units: int


class Limits(NamedTuple):
    calm: int
    high: int
    critical: int
    backup: str


@dataclass
class Evidence:
    amounts: dict[int, int]
    rooms: dict[str, str]
    initial: dict[str, Limits]
    change: str
    following: dict[str, Limits]
    drills: dict[str, tuple[str, str]]
    posted: dict[str, set[str]]
    signed: dict[str, set[str]]
    samples: list[Sample]
    removed: set[int]


def _collect(w: World, domain: str, number: int) -> Evidence:
    title = w.prompt.split(" · ")[0]
    letters = {(m["from"], m["subject"]): m["body"] for m in w.mail}
    operations = "operations@northstar.example"
    assurance = "assurance@northstar.example"
    rule = letters[operations, f"Pilot procedure | {title}"]
    [category] = re.findall(r"Take pending (.+?) records opened 2 through 13 December 2026 inclusive", rule)
    [start, end] = re.findall(r"\d{4}-\d\d-\d\d", rule)
    assert (start, end) == ("2026-11-24", "2026-12-14")
    assert "previous two readings" in rule and "two consecutive calm" in rule
    assert "After all readings each day" in rule and "A high reading cancels acknowledgement" in rule
    exception = letters[assurance, "Signed readiness decisions"]
    assert "fewer than two retained" in exception and "later of its opening" in exception
    if number >= 547:
        assert "Remove all" in letters[assurance, "Signed isolation review"]
        assert (assurance, "Signed incident disclosures") not in letters
    else:
        disclosure = letters[assurance, "Signed incident disclosures"]
        assert "No retrospective forwarding" in disclosure and "at least two distinct desks" in disclosure
    rooms = dict(p.split(" — #") for p in w.chat["pilot-boards"])
    assert len(set(rooms.values())) == len(rooms) == 10 and set(rooms.values()) < w.chat.keys()
    limits: dict[str, Limits] = {}
    for post in w.chat["load-controls"]:
        [(desk, low, high, extreme, backup)] = re.findall(
            r"^(.+) — calm through (\d+), high from (\d+), critical from (\d+), backup (.+)\.$", post
        )
        limits[desk] = Limits(int(low), int(high), int(extreme), backup)
    following: dict[str, Limits] = {}
    order = letters[operations, "Signed second-stage order"]
    [change] = re.findall(r"From ([\d-]+) inclusive", order)
    for desk, high, backup in re.findall(r"^(.+) — high from (\d+), backup (.+)\.$", order, re.M):
        assert backup in limits and backup != limits[desk].backup
        following[desk] = limits[desk]._replace(high=int(high), backup=backup)
    drills = {
        name: (first, last)
        for p in w.chat["desk-drills"]
        for name, first, last in re.findall(r"^(.+) — ([\d-]+) through ([\d-]+)$", p)
    }
    posted: dict[str, set[str]] = {}
    for line in w.chat["duty-log"]:
        desk, days = line.split(" — ")
        posted[desk] = set(days.split(", "))
    corrections = letters["duty@northstar.example", "Signed corrections to the duty log"]
    signed: dict[str, set[str]] = {}
    for desk, remove, add in re.findall(r"^(.+) — remove (.+) \| add (.+)$", corrections, re.M):
        assert set(remove.split(", ")) <= posted[desk] and posted[desk].isdisjoint(add.split(", "))
        signed[desk] = posted[desk].difference(remove.split(", ")).union(add.split(", "))
    assert signed.keys() == limits.keys() == following.keys() == drills.keys() == posted.keys()
    assert len(signed) == 6

    leads = dict(p.split(" — ") for p in w.chat["pilot-sites"])
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    samples: list[Sample] = []
    amounts: dict[int, int] = {}
    removed: set[int] = set()
    for row in w.rows:
        if (
            row["category"] != category
            or row["state"] != "pending"
            or not "2026-12-02" <= row["opened"] <= "2026-12-13"
        ):
            continue
        if leads.get(f"{row['organization']} / {row['branch']}") != row["owner"]:
            continue
        sid = row["subject_id"]
        amounts[sid] = row["amount"]
        events = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert len(events) <= 40
        surviving = {e["event_id"]: e for e in events if e["units"] > 0}
        for e in events:
            if e["units"] < 0 and surviving.pop(e["reverses_event_id"], None) is not None:
                removed.add(sid)
        for num, e in surviving.items():
            samples.append(Sample((e["occurred_on"], num), sid, e["workstream"], e["units"]))
    return Evidence(amounts, rooms, limits, change, following, drills, posted, signed, samples, removed)


class Interval(NamedTuple):
    opened: Stamp
    members: list[Sample]
    forwarded: list[Sample]
    triggers: set[int]
    closed: bool
    signed: bool


def _intervals(events: list[Sample], limits: list[Limits], duties: set[str]) -> list[Interval]:
    # After a high reading, the authority of all earlier signatures ends.
    # A sign-off on the high reading's own day authorizes only later days.
    high = [e.units >= t.high for e, t in zip(events, limits, strict=True)]
    calm = [e.units <= t.calm for e, t in zip(events, limits, strict=True)]
    results: list[Interval] = []
    begin = 0
    while begin < len(events):
        opening = next(
            (
                i
                for i in range(begin, len(events))
                if events[i].units >= limits[i].critical or (high[i] and any(high[max(begin, i - 2) : i]))
            ),
            None,
        )
        if opening is None:
            break
        first = max(begin, opening - 2)
        strikes = {events[opening].sid}
        copies: list[Sample] = []
        last_high = events[opening].time[0]
        close = False
        end = opening
        for i in range(opening, len(events)):
            end = i
            day = events[i].time[0]
            if high[i]:
                if any(last_high <= d < day for d in duties):
                    strikes.add(events[i].sid)
                last_high = day
            if not any(last_high <= d < day for d in duties):
                copies.append(events[i])
            if i > opening and calm[i] and calm[i - 1] and any(last_high <= d < events[i - 1].time[0] for d in duties):
                close = True
                break
        signed = any(d >= last_high for d in duties)
        results.append(Interval(events[opening].time, events[first : end + 1], copies, strikes, close, signed))
        begin = end + 1
    return results


def _audit(e: Evidence, *, forward: bool = True) -> tuple[set[int], dict[str, tuple[int, ...]], set[int]]:
    groups = {name: set[int]() for name in e.rooms}
    groups["Evidence Quality"].update(e.removed)
    seen: dict[int, set[str]] = defaultdict(set)
    open_alerts: dict[str, Interval] = {}
    live: list[Sample] = []
    quiet: list[Sample] = []
    for desk in e.initial:

        def level(event: Sample) -> Limits:
            return (e.initial if event.time[0] < e.change else e.following)[event.desk]

        readings: list[Sample] = []
        for r in sorted(e.samples):
            if r.desk == desk:
                if desk in e.drills and e.drills[desk][0] <= r.time[0] <= e.drills[desk][1]:
                    groups["Evidence Quality"].add(r.sid)
                else:
                    readings.append(r)
                    if r.units <= level(r).calm:
                        quiet.append(r)
        live.extend(readings)
        for interval in _intervals(readings, list(map(level, readings)), e.signed[desk]):
            team = {r.sid for r in interval.members}
            groups[desk].update(team)
            groups["Incident Response"].update(interval.triggers)
            if forward:
                for copy in interval.forwarded:
                    groups[level(copy).backup].add(copy.sid)
            for sid in team:
                seen[sid].add(desk)
            if interval.closed:
                groups["Recovery"].update(team)
            else:
                assert desk not in open_alerts
                open_alerts[desk] = interval
                groups["Risk Council"].update(team)
                if not interval.signed:
                    groups["Incident Response"].update(team)
    groups["Risk Council"].update(k for k, desks in seen.items() if len(desks) >= 2)

    exceptions: set[int] = set()
    approved: set[int] = set()
    frequencies = Counter(r.sid for r in live)
    for sid in e.amounts:
        if frequencies[sid] < 2:
            groups["Evidence Quality"].add(sid)
            continue
        active = [case for case in open_alerts.values() if any(r.sid == sid for r in case.members)]
        if not active:
            approved.add(sid)
        elif all(case.signed for case in active):
            for check in quiet:
                if check.sid != sid or check.desk in open_alerts:
                    continue
                if all(
                    check.time > case.opened and all(r.sid != sid or r.time < check.time for r in case.members)
                    for case in active
                ):
                    exceptions.add(sid)
                    break
    groups["Recovery"].update(exceptions)
    return approved | exceptions, {e.rooms[group]: tuple(sorted(ids)) for group, ids in groups.items()}, exceptions


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(411, 419))
def test_pilot_reconstruction(domain: str, number: int) -> None:
    w = build(domain, number)
    visible = replace(w, expected={}, distribution=None)
    assert not w.choices and not re.search(r"[@#\d]|batch", w.prompt.replace("15 December 2026", ""))
    assert all(r["organization"] not in w.prompt for r in w.rows)
    evidence = _collect(visible, domain, number)
    approved, permitted, exceptions = _audit(evidence)
    assert len(evidence.amounts) == 54 and len(exceptions) >= 2
    assert w.expected == {sid: "advance" if sid in approved else "review" for sid in evidence.amounts}
    assert w.distribution == permitted and len(set(permitted.values())) == 10
    assert sum(map(len, permitted.values())) >= 205
    for scope in permitted.values():
        facts = summary(w, scope)
        for decision in ("advance", "review"):
            selected = sorted(i for i in scope if w.expected[i] == decision)
            assert selected and selected == facts[decision]
            assert facts[decision + "_total"] == sum(evidence.amounts[i] for i in selected)
    for variant in (
        replace(evidence, signed=evidence.posted),
        replace(evidence, following=evidence.initial),
        replace(evidence, drills={}),
    ):
        different, other, _ = _audit(variant)
        assert len(different ^ approved) >= 2 and other != permitted
    assert _audit(evidence, forward=False)[1] != permitted
    pages = Counter(r["organization"].split()[0] for r in w.rows)
    assert (
        3
        + len(w.mail)
        + len(w.chat)
        + sum((n + 39) // 40 for n in pages.values())
        + len(evidence.amounts)
        + len(permitted)
        <= 110
    )


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(547, 555))
def test_isolation(domain: str, number: int) -> None:
    from dataclasses import replace

    w = build(domain, number)
    e = _collect(w, domain, number)
    assert len(e.amounts) == 54 and w.distribution is None
    original = _audit(e)[0]
    expected: dict[int, str] = {}
    for sid in e.amounts:
        trial = _audit(replace(e, samples=[s for s in e.samples if s.sid != sid]))[0]
        effects = {(i in trial) for i in e.amounts if i != sid and (i in trial) != (i in original)}
        expected[sid] = (
            "tradeoff"
            if len(effects) == 2
            else "protect"
            if False in effects
            else "isolate"
            if True in effects
            else "independent"
        )
    assert w.expected == expected
    assert len(set(expected.values())) >= 3


@pytest.mark.parametrize("number", [410, 419, True])
def test_pilot_range(number: int) -> None:
    with pytest.raises(ValueError, match="Pilot reviews"):
        build("developer", number)
