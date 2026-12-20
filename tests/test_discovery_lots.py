"""Rebuild physical component paths and trace each individual fault to its removal."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery import _audiences  # pyright: ignore[reportPrivateUsage]
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_lots import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Installation = tuple[int, str, int]  # Assembly, component name, service position (zero at intake).
type Alert = tuple[str, str, str]


class Route(NamedTuple):
    bench: str
    delivery: str
    first: str
    second: str
    limit: int
    source: str
    output: str
    service: str


class Repair(NamedTuple):
    day: str
    event: int
    sid: int
    stream: str
    units: int


class Record(NamedTuple):
    parts: tuple[str, ...]
    initial: dict[int, tuple[str, str, str]]
    jobs: list[Repair]
    voided: set[int]
    alerts: set[Alert]
    corrected: set[Alert]
    lines: dict[str, Route]
    override: dict[str, Route]
    warnings: dict[tuple[str, str], tuple[str, str]]
    rooms: dict[str, str]


def _routes(lines: list[str]) -> dict[str, Route]:
    routes: dict[str, Route] = {}
    for line in lines:
        match = re.fullmatch(
            r"(.+?) — (\w+) to (\w+)\. Replace (\w+), add (\w+) from (\d+) units\. "
            r"Draw (\w+), return (\w+), (fit|calibrate|rebuild)\.",
            line,
        )
        assert match
        stream, bench, delivery, first, second, limit, source, output, treatment = match.groups()
        routes[stream] = Route(bench, delivery, first, second, int(limit), source, output, treatment)
    return routes


def _read(w: World, domain: str, number: int) -> Record:
    title = w.prompt.split(" · ")[0]
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Recall order | {title}"]
    book, alerts, lines, warnings, directory = re.findall(r"#([\w-]+)", policy)
    [quality] = re.findall(r"signed corrections from (\S+) before", policy)
    [repairs] = re.findall(r"temporary service order from (\S+@\w+\.\w+)\.", policy)
    mail = {(m["from"], m["subject"]): m["body"] for m in w.mail}
    edits = mail[quality, "Signed corrections | factory alerts"]
    temporary = mail[repairs, "Temporary service order"]
    assert "2026-12-01 through 2026-12-08" in temporary
    [category] = re.findall(r"pending (.+?) opened 10 through 23 November 2026", policy)
    [parts] = re.findall(r"containing a (\w+), a (\w+) and a (\w+)\.", policy)
    start, end = re.findall(r"activity from ([\d-]+) through ([\d-]+)", policy)[0]
    assert (start, end) == ("2026-11-24", "2026-12-14")
    sites = {
        (firm, branch, owner): (home, plant)
        for firm, branch, owner, home, plant in re.findall(
            r"^(.+?) / (.+?) — lead (.+?), site (\w+), plant (\w+)\.$", "\n".join(w.chat[book]), re.M
        )
    }
    initial: dict[int, tuple[str, str, str]] = {}
    jobs: list[Repair] = []
    voided: set[int] = set()
    for row in w.rows:
        key = row["organization"], row["branch"], row["owner"]
        if (
            key in sites
            and row["category"] == category
            and row["state"] == "pending"
            and "2026-11-10" <= row["opened"] <= "2026-11-23"
        ):
            sid = row["subject_id"]
            home, plant = sites[key]
            initial[sid] = home, plant, "first" if row["opened"] <= "2026-11-16" else "second"
            seed = 210000 + 10000 * DOMAINS.index(domain) + number
            events = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
            assert len(events) <= 40
            for e in events:
                if e["units"] < 0:
                    voided.add(e["reverses_event_id"])
                else:
                    jobs.append(Repair(e["occurred_on"], e["event_id"], sid, e["workstream"], e["units"]))
    assert len(sites) == 18 and len(initial) == 72
    posted: set[Alert] = set()
    for alert in w.chat[alerts]:
        plant, week, part = alert.split(" / ")
        posted.add((plant, week, part))
    corrected = posted.copy()
    for text in edits.splitlines()[1:]:
        action, terms = text.split(" — ")
        plant, week, part = terms.split(" / ")
        if action == "Clear":
            corrected.remove((plant, week, part))
        else:
            assert action == "Add" and (plant, week, part) not in posted
            corrected.add((plant, week, part))
    issues = {
        (bench, part): (first, last)
        for bench, part, first, last in re.findall(
            r"^(\w+) / (\w+) — ([\d-]+) through ([\d-]+)\.$", "\n".join(w.chat[warnings]), re.M
        )
    }
    rooms = dict(re.findall(r"^(\w+) receives notices in #([\w-]+)\.$", "\n".join(w.chat[directory]), re.M))
    assert len(rooms) == len(set(rooms.values())) == 8 and set(rooms.values()) <= set(w.chat)
    return Record(
        parts,
        initial,
        sorted(jobs),
        voided,
        posted,
        corrected,
        _routes(w.chat[lines]),
        _routes(temporary.splitlines()[1:]),
        issues,
        rooms,
    )


def _reconstruct(record: Record, omit: str = "") -> tuple[set[int], dict[str, tuple[int, ...]], int]:
    # Each installation is a distinct vertex. Pair prior removals with later
    # draws in a separate pass, without assigning faults to the moving stock.
    installed: dict[tuple[int, str], Installation] = {}
    scans: dict[Installation, set[str]] = defaultdict(set)
    returns: dict[tuple[str, str], list[tuple[int, Installation]]] = defaultdict(list)
    draws: dict[tuple[str, str], list[Installation]] = defaultdict(list)
    service: dict[Installation, str] = {}
    defects: list[tuple[Installation, str]] = []
    alerts = record.alerts if omit == "corrections" else record.corrected
    for sid, (site, plant, week) in record.initial.items():
        for part in record.parts:
            vertex = sid, part, 0
            installed[sid, part] = vertex
            scans[vertex].add(site)
            if (plant, week, part) in alerts:
                defects.append((vertex, "factory"))
    for step, job in enumerate(record.jobs, 1):
        if job.event in record.voided and omit != "reversals":
            continue
        route = record.lines[job.stream]
        if "2026-12-01" <= job.day <= "2026-12-08" and omit != "temporary":
            route = record.override.get(job.stream, route)
        for part in record.parts:
            current = installed[job.sid, part]
            scans[current].add(route.bench)
            if part == route.first or (part == route.second and job.units >= route.limit):
                returns[route.output, part].append((step, current))
                current = job.sid, part, step
                installed[job.sid, part] = current
                draws[route.source, part].append(current)
                service[current] = route.service
                warning = record.warnings.get((route.bench, part))
                if warning and warning[0] <= job.day <= warning[1] and omit != "warnings":
                    defects.append((current, "calibration"))
            scans[current].update((route.bench, route.delivery))
    successor: dict[Installation, Installation] = {}
    for bucket, receivers in draws.items():
        removals = returns[bucket]
        i = 0
        for destination in receivers:
            if i < len(removals) and removals[i][0] < destination[2]:
                successor[removals[i][1]] = destination
                i += 1
    assert len(successor) == len(set(successor.values()))
    final = set(installed.values())
    assert not final.intersection(successor)

    # Follow each confirmed fault forward to the first effective repair.
    # For an unbroken fault at close, notify all visited sites of the final ID.
    held: set[int] = set()
    historical: set[tuple[str, int]] = set()
    current_notices: set[tuple[str, int]] = set()
    for origin, kind in defects:
        node = origin
        trail: set[str] = set()
        while True:
            trail.update(scans[node])
            historical.update((site, node[0]) for site in scans[node])
            if node not in successor:
                break
            target = successor[node]
            if omit != "repairs" and (
                service[target] == "rebuild" or (kind == "calibration" and service[target] == "calibrate")
            ):
                break
            node = target
        if node in final:
            held.add(node[0])
            current_notices.update((site, node[0]) for site in trail)
    all_notices = historical | current_notices
    return (
        held,
        {room: tuple(sorted(i for s, i in all_notices if s == site)) for site, room in record.rooms.items()},
        len(all_notices - historical),
    )


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(443, 451))
def test_physical_recall(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not w.choices and not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    record = _read(w, domain, number)
    held, notices, additional = _reconstruct(record)
    answers = {i: "review" if i in held else "advance" for i in record.initial}
    assert answers == w.expected and notices == w.distribution
    assert additional >= 18 and sum(map(len, notices.values())) >= 215
    for shortcut in ("corrections", "temporary", "warnings", "reversals", "repairs"):
        wrong, other, _ = _reconstruct(record, shortcut)
        assert wrong != held and other != notices, shortcut
    amounts = {r["subject_id"]: r["amount"] for r in w.rows}
    summaries = _audiences(w)
    assert summaries.keys() == notices.keys()
    for room, ids in notices.items():
        for label in ("advance", "review"):
            selected = [i for i in ids if answers[i] == label]
            assert summaries[room][label] == selected
            assert summaries[room][label + "_total"] == sum(amounts[i] for i in selected)
    pages = sum(ceil(n / 40) for n in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 3 + len(w.mail) + len(w.chat) + pages + len(answers) + len(notices) < 120


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(555, 563))
def test_diversion(domain: str, number: int) -> None:
    w = build(domain, number)
    e = _read(w, domain, number)
    assert w.distribution is None
    assert any("both happen" in m["body"] for m in w.mail)
    original = _reconstruct(e)[0]
    expected: dict[int, str] = {}
    for sid in e.initial:
        trial = _reconstruct(e._replace(jobs=[job for job in e.jobs if job.sid != sid]))[0]
        effects = {(i in trial) for i in e.initial if i != sid and (i in trial) != (i in original)}
        expected[sid] = (
            "tradeoff"
            if len(effects) == 2
            else "retain"
            if True in effects
            else "divert"
            if False in effects
            else "neutral"
        )
    assert w.expected == expected
    assert len(set(expected.values())) >= 3


@pytest.mark.parametrize("number", (442, 451))
def test_lots_range(number: int) -> None:
    with pytest.raises(ValueError, match="Parts recall cases"):
        build(DOMAINS[0], number)
