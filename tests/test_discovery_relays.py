"""Rebuild the field books and exhaust every pair of bay calendars from the public evidence."""

from __future__ import annotations

import re
from collections import Counter
from itertools import permutations, product
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery import _audiences  # pyright: ignore[reportPrivateUsage]
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_relays import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Path = tuple[int, ...]
type Appointments = tuple[int, int]
type ByReturn = dict[int, tuple[int, Path]]


class Job(NamedTuple):
    number: int
    duration: int
    kind: str
    prep: int


class Crew(NamedTuple):
    room: str
    required: list[str]
    jobs: dict[str, Job]


class Wave(NamedTuple):
    starts: list[int]
    pair: dict[str, int]
    duration: dict[str, int]


class Day(NamedTuple):
    teams: dict[str, Crew]
    roads: dict[tuple[str, str], int]
    delays: set[str]
    wharf: Wave
    arcade: Wave


def _time(value: str) -> int:
    h, m = map(int, value.split(":"))
    return 60 * h + m


def _read(w: World, domain: str, number: int) -> Day:
    title = w.prompt.split(" · 15 December 2026")[0]
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Confirmed plan | {title}"]
    [category] = re.findall(r"Use only pending (.+?) records opened 2 through 13 December 2026 inclusive", policy)
    [signed] = re.findall(r"signed amendments from (\S+) to", policy)
    [changes] = [m["body"] for m in w.mail if m["from"] == signed and m["subject"] == "Signed amendments | 16 December"]
    roster, calendar, loads, profiles, roads = re.findall(r"#([\w-]+)", policy)
    for phrase in (
        "Yard at 08:00 sharp",
        "longer of the two jobs",
        "last crew gets back",
        "total driving minutes",
        "sum of elapsed minutes",
        "pair number order at Wharf",
        "alphabetical crew order",
        "lower numeric",
    ):
        assert phrase in policy
    [fallback] = re.findall(r"If none survives use (\w+)\.", policy)
    profile: dict[str, str] = {}
    prepare: dict[str, int] = {}
    for record in w.chat[profiles]:
        [(stream, kind, duration)] = re.findall(r"^(.+?) uses (\w+)\. Prepare in (\d+) minutes\.$", record)
        assert prepare.setdefault(kind, int(duration)) == int(duration)
        profile[stream] = kind
    assert len(prepare) == 3 and len(profile) == 6
    first, last = re.findall(r"\d{4}-\d{2}-\d{2}", policy)
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    teams: dict[str, Crew] = {}
    for entry in w.chat[roster]:
        [(name, firm, lead, room)] = re.findall(r"^(\w+) — (.+?) / (.+?)\. Publish in #([\w-]+)\.$", entry)
        [required] = re.findall(
            rf"^{name} — before Wharf / between / after Arcade — (.+)$", "\n".join(w.chat[loads]), re.M
        )
        jobs: dict[str, Job] = {}
        for row in w.rows:
            if (row["category"], row["state"], row["organization"], row["owner"]) != (category, "pending", firm, lead):
                continue
            if not "2026-12-02" <= row["opened"] <= "2026-12-13":
                continue
            sid = row["subject_id"]
            events = [e for e in journal(domain, seed, sid) if first <= e["occurred_on"] <= last]
            assert len(events) <= 40
            current: dict[int, str] = {}
            for e in sorted(events, key=lambda e: (e["occurred_on"], e["event_id"])):
                if e["units"] > 0:
                    current[e["event_id"]] = profile[e["workstream"]]
                else:
                    current.pop(e["reverses_event_id"], None)
            kind = next(reversed(current.values()), fallback)
            assert row["branch"] not in jobs
            jobs[row["branch"]] = Job(sid, row["amount"], kind, prepare[kind])
        assert len(jobs) == 10 and room in w.chat
        teams[name] = Crew(room, required.split(" / "), jobs)
    assert len(teams) == 8
    [columns] = re.findall(r"Destinations in order — (.+?)\.", "\n".join(w.chat[roads]))
    travel = {
        (origin, site): int(value)
        for origin, values in re.findall(r"^From (.+?) — ([\d, ]+)\.$", "\n".join(w.chat[roads]), re.M)
        for site, value in zip(columns.split(", "), values.split(", "), strict=True)
    }
    assert len(travel) == 121
    [peak] = re.findall(r"10:00 and strictly before 11:30 add ten driving minutes.+?destinations — (.+?)\.", changes)
    board = "\n".join(w.chat[calendar])

    def wave(site: str) -> Wave:
        [listed] = re.findall(rf"^{site} starts — (.+?)\.$", board, re.M)
        [(old, new)] = re.findall(rf"^{site} moves (\S+) to (\S+)\.$", changes, re.M)
        starts = listed.split(", ")
        starts[starts.index(old)] = new
        order: dict[str, int] = {}
        occupied: dict[str, int] = {}
        for index, left, right in re.findall(rf"^{site} pair (\d+) — (\w+) and (\w+)\.$", board, re.M):
            order[left] = order[right] = int(index) - 1
            occupied[left] = occupied[right] = max(teams[left].jobs[site].duration, teams[right].jobs[site].duration)
        assert order.keys() == teams.keys() and max(occupied.values()) <= 15 and len(set(starts)) == 6
        return Wave(sorted(map(_time, starts)), order, occupied)

    return Day(teams, travel, set(peak.split(", ")), wave("Wharf"), wave("Arcade"))


type Sections = dict[int, list[tuple[int, int, Path]]]


def _options(day: Day, name: str) -> tuple[dict[Appointments, ByReturn], dict[Appointments, int]]:
    crew = day.teams[name]
    jobs = crew.jobs
    free = sorted(jobs.keys() - {"Wharf", "Arcade", *crew.required})
    assert len(free) == 5
    required_bit = 1 << len(free)
    all_optional = required_bit - 1
    one, two, three = crew.required

    def sections(origin: str, must: str, target: str, start: int) -> Sections:
        # Walk the tree of STOP/CONTINUE choices. A mask records the optional
        # jobs covered up to the next meeting or return to the yard.
        parts: Sections = {}
        places = [*free, must]

        def walk(site: str, available: int, clock: int, drive: int, ids: Path) -> None:
            def go(destination: str) -> tuple[int, int]:
                prep = 0
                if "Yard" not in (site, destination) and jobs[site].kind != jobs[destination].kind:
                    prep = jobs[destination].prep
                departure = clock + prep
                road = day.roads[site, destination]
                if destination in day.delays and 600 <= departure < 690:
                    road += 10
                return departure + road, drive + road

            if not available & required_bit:
                at, total = go(target)
                path = ids if target == "Yard" else (*ids, jobs[target].number)
                parts.setdefault(all_optional ^ available, []).append((at, total, path))
            candidates = available
            while candidates:
                bit = candidates & -candidates
                other = places[bit.bit_length() - 1]
                at, total = go(other)
                job = jobs[other]
                walk(other, available - bit, at + job.duration, total, (*ids, job.number))
                candidates -= bit

        walk(origin, required_bit | all_optional, start, 0, ())
        return parts

    def on_time(parts: Sections, slot: int) -> dict[int, tuple[int, int, Path]]:
        results: dict[int, tuple[int, int, Path]] = {}
        for used, options in parts.items():
            if fits := [(distance, ids) for at, distance, ids in options if at <= slot]:
                drive, ids = min(fits)
                results[used] = (len(fits), drive, ids)
        return results

    initial = sections("Yard", one, "Wharf", 480)
    back = {b: sections("Arcade", three, "Yard", b + day.arcade.duration[name]) for b in day.arcade.starts}
    best: dict[Appointments, ByReturn] = {}
    count: dict[Appointments, int] = {}
    for a in day.wharf.starts:
        first = on_time(initial, a)
        across = sections("Wharf", two, "Arcade", a + day.wharf.duration[name])
        for b in day.arcade.starts:
            middle = on_time(across, b)
            table: ByReturn = {}
            ways = 0
            for x, (n, drive, path) in first.items():
                for y, (m, road, order) in middle.items():
                    if x & y:
                        continue
                    tail = back[b][all_optional ^ x ^ y]
                    ways += n * m * len(tail)
                    for at, leg, ids in tail:
                        value = drive + road + leg, path + order + ids
                        if at not in table or value < table[at]:
                            table[at] = value
            if ways:
                count[a, b] = ways
                best[a, b] = table
    return best, count


def _solve(day: Day) -> dict[str, Path]:
    names = sorted(day.teams)
    options = [_options(day, name) for name in names]
    books = [book for book, _ in options]
    volume = [count for _, count in options]
    pairs = [(day.wharf.pair[n], day.arcade.pair[n]) for n in names]
    # Every joint reservation calendar can be checked by table lookup.
    # Keep all calendars attaining the earliest fleet return.
    finish = [{slot: min(by_time) for slot, by_time in book.items()} for book in books]
    limit = 10**6
    contenders: list[tuple[Path, Path]] = []
    for a, b in product(permutations(day.wharf.starts, 4), permutations(day.arcade.starts, 4)):
        last = max(finish[i].get((a[j], b[k]), 10**7) for i, (j, k) in enumerate(pairs))
        if last < limit:
            limit = last
            contenders.clear()
        if last == limit:
            contenders.append((a, b))
    assert contenders
    ranks: list[tuple[int, int, Path, Path, list[Path]]] = []
    fastest = 10**6
    for a, b in contenders:
        slots = [(a[j], b[k]) for j, k in pairs]
        local = sum(book[slot][min(book[slot])][0] for slot, book in zip(slots, books, strict=True))
        fastest = min(fastest, local)
        plans = [
            min((drive, at, ids) for at, (drive, ids) in book[slot].items() if at <= limit)
            for slot, book in zip(slots, books, strict=True)
        ]
        ranks.append((sum(x[0] for x in plans), sum(x[1] for x in plans), a, b, [x[2] for x in plans]))
    distance, _, first, second, paths = min(ranks)
    assert distance < fastest
    for i, (j, k) in enumerate(pairs):
        assert volume[i][first[j], second[k]] >= 1000
    return {day.teams[n].room: route for n, route in zip(names, paths, strict=True)}


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(419, 427))
def test_relay_plan(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    assert w.choices == ("itinerary",)
    solved = _solve(_read(w, domain, number))
    assert len(solved) == 8 and solved == w.distribution
    stops = [sid for trip in solved.values() for sid in trip]
    assert len(stops) == len(set(stops)) == 80
    assert w.expected == dict.fromkeys(stops, "stop")
    assert _audiences(w) == {room: {"stops": list(route)} for room, route in solved.items()}
    pages = sum(ceil(k / 40) for k in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 2 + len(w.mail) + len(w.chat) + pages + len(stops) + len(solved) < 160


@pytest.mark.parametrize("number", [418, 427])
def test_relay_range(number: int) -> None:
    with pytest.raises(ValueError, match="Unknown relay"):
        build(DOMAINS[0], number)
