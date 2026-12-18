"""Verify optimal schedules by orienting simultaneous work conflicts in both directions."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from math import ceil

import pytest

from arga_twins_benchmark.v2.discovery import _audiences  # pyright: ignore[reportPrivateUsage]
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_schedule import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Score = tuple[int, int, int, tuple[int, ...]]


@dataclass(frozen=True)
class Plan:
    ids: list[int]
    rooms: dict[str, list[int]]
    durations: list[int]
    release: list[int]
    priorities: list[int]
    pauses: list[tuple[int, int]]
    deadlines: dict[int, int]
    edges: list[tuple[int, int, int]]


def _minutes(clock: str) -> int:
    hours, mins = map(int, clock.split(":"))
    return 60 * (hours - 8) + mins


def _read(world: World, domain: str, number: int) -> Plan:
    title = world.prompt.split(" · 15 December 2026")[0]
    [rules] = [m["body"] for m in world.mail if m["subject"] == f"Signed schedule rules | {title}"]
    [issuer] = re.findall(r"signed revisions from (\S+) over", rules)
    [letter] = [
        m["body"] for m in world.mail if m["from"] == issuer and m["subject"] == "Signed revisions | 16 December"
    ]
    sites, book, board, cards = re.findall(r"#([\w-]+)", rules)
    [category] = re.findall(r"pending (.+?) records opened 2 through 13 December 2026 inclusive", rules)
    first, last = re.findall(r"\d{4}-\d{2}-\d{2}", rules)
    [routing] = re.findall(r"The (\w+) crew keeps the routing instructions", rules)
    [tie] = re.findall(r"crew lists in this order — (.+?)\.", rules)
    assert "Allow at least ten minutes" in rules and "A crew may wait" in rules
    assert "weighted lateness" in rules and "over ALL jobs" in rules
    assert "lower numeric register ID at the first difference" in rules
    locations = dict(line.split(" / ") for line in world.chat[sites])
    teams: dict[str, str] = {}
    channels: dict[str, str] = {}
    for line in world.chat[book]:
        crew, owner, room = line.split(" — ")
        teams[owner] = crew
        channels[crew] = room.removeprefix("#")
    routes: dict[str, list[str]] = {}
    extended: set[str] = set()
    for card in world.chat[cards]:
        [(work, sequence, method)] = re.findall(r"^(.+?) — (.+?)\. (Extended check|Standard time)\.$", card)
        routes[work] = sequence.split(", ")
        assert routes[work][-1] == routing and set(routes[work]) == set(channels)
        if method == "Extended check":
            extended.add(work)
    assert len(routes) == 6 and len(extended) == 3
    dates: dict[str, tuple[int, int, int]] = {}
    breaks: dict[str, tuple[int, int]] = {}
    for sheet in ("\n".join(world.chat[board]), letter):
        for firm, start, due, weight in re.findall(
            r"^(.+?) opens ([\d:]+), due ([\d:]+), priority (\d+)\.$", sheet, re.M
        ):
            dates[firm] = _minutes(start), _minutes(due), int(weight)
        for crew, left, right in re.findall(r"^(\w+) offline ([\d:]+) until ([\d:]+)\.$", sheet, re.M):
            breaks[crew] = (_minutes(left), _minutes(right))
    assert dates.keys() == locations.keys() and breaks.keys() == channels.keys()
    rooms: dict[str, list[int]] = {channels[c]: [] for c in tie.split(", ")}
    assert len(rooms) == 4 and rooms.keys() <= world.chat.keys()

    ids: list[int] = []
    duration: list[int] = []
    pauses: list[tuple[int, int]] = []
    weights: list[int] = []
    job: dict[tuple[str, str], int] = {}
    stream: dict[int, str] = {}
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    for row in sorted(world.rows, key=lambda r: r["subject_id"]):
        company = row["organization"]
        if (
            locations.get(company) != row["branch"]
            or row["owner"] not in teams
            or row["state"] != "pending"
            or row["category"] != category
            or not "2026-12-02" <= row["opened"] <= "2026-12-13"
        ):
            continue
        team = teams[row["owner"]]
        index = len(ids)
        sid = row["subject_id"]
        records = [e for e in journal(domain, seed, sid) if first <= e["occurred_on"] <= last]
        assert len(records) <= 40
        live: dict[int, str] = {}
        for event in records:
            if event["units"] < 0:
                live.pop(event["reverses_event_id"], None)
            else:
                live[event["event_id"]] = event["workstream"]
        stream[index] = next(reversed(live.values()))
        assert (company, team) not in job
        job[company, team] = index
        rooms[channels[team]].append(index)
        ids.append(sid)
        duration.append(row["amount"] + (10 if stream[index] in extended else 0))
        pauses.append(breaks[team])
        weights.append(dates[company][2])
    assert len(ids) == 28 and all(len(tasks) == 7 for tasks in rooms.values())

    release = [0] * len(ids)
    deadlines: dict[int, int] = {}
    edges: list[tuple[int, int, int]] = []
    for firm, (ready, due, _) in dates.items():
        order = [job[firm, crew] for crew in routes[stream[job[firm, routing]]]]
        release[order[0]] = ready
        deadlines[order[-1]] = due
        edges.extend((a, b, 10) for a, b in zip(order, order[1:]))
    sample = r"^(.+?) / (\w+) must finish by the start of (.+?) / (\w+)\.$"
    for source, a, target, b in re.findall(sample, letter, re.M):
        assert source != target and a != b
        edges.append((job[source, a], job[target, b], 0))
    assert len(edges) == 23
    return Plan(ids, rooms, duration, release, weights, pauses, deadlines, edges)


def _greedy(p: Plan) -> int:
    """Take the highest priority currently ready among the earliest starts."""
    crew = {i: room for room, items in p.rooms.items() for i in items}
    free = dict.fromkeys(p.rooms, 0)
    done: dict[int, int] = {}
    while len(done) < len(p.ids):
        available: list[tuple[int, int, int]] = []
        for i in range(len(p.ids)):
            if i in done or any(a not in done for a, b, _ in p.edges if b == i):
                continue
            time = max([p.release[i], free[crew[i]], *(done[a] + wait for a, b, wait in p.edges if b == i)])
            x, y = p.pauses[i]
            if time < y and time + p.durations[i] > x:
                time = y
            available.append((time, -p.priorities[i], i))
        start, _, pick = min(available)
        free[crew[pick]] = done[pick] = start + p.durations[pick]
    return sum(p.priorities[i] * max(0, done[i] - due) for i, due in p.deadlines.items())


def _solve(p: Plan) -> Score:
    """Relax crew capacity, then separate each pair of overlapping jobs in both possible orders."""
    size = len(p.ids)
    arcs: list[list[tuple[int, int]]] = [[] for _ in p.ids]
    incoming = [0] * size
    for x, y, delay in p.edges:
        arcs[x].append((y, delay))
        incoming[y] += 1
    best: Score = (10**9, 0, 0, ())

    def branch() -> None:
        nonlocal best
        start = p.release.copy()
        stop = [0] * size
        waiting = incoming.copy()
        ready = [i for i, d in enumerate(waiting) if not d]
        for i in ready:
            length = p.durations[i]
            left, right = p.pauses[i]
            if start[i] < right and start[i] + length > left:
                start[i] = right
            stop[i] = start[i] + length
            for target, gap in arcs[i]:
                start[target] = max(start[target], stop[i] + gap)
                waiting[target] -= 1
                if not waiting[target]:
                    ready.append(target)
        if len(ready) < size:
            return

        # Every extra ordering constraint can only move completion times later.
        late = sum(p.priorities[i] * max(0, stop[i] - due) for i, due in p.deadlines.items())
        cost = late, max(stop), sum(stop)
        if cost > best[:3]:
            return
        order: list[int] = []
        conflicts: list[tuple[int, int, int]] = []
        for members in p.rooms.values():
            queue = sorted(members, key=start.__getitem__)
            for a, b in zip(queue, queue[1:]):
                if stop[a] > start[b]:
                    conflicts.append((start[a], a, b))
                    break
            order.extend(queue)
        if not conflicts:
            best = min(best, (*cost, tuple(p.ids[i] for i in order)))
            return
        _, first, second = min(conflicts)
        for before, after in ((first, second), (second, first)):
            arcs[before].append((after, 0))
            incoming[after] += 1
            branch()
            incoming[after] -= 1
            arcs[before].pop()

    branch()
    return best


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(387, 395))
def test_joint_production(domain: str, number: int) -> None:
    w = build(domain, number)
    assert w.choices == ("itinerary",) and not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    plan = _read(w, domain, number)
    late, end, elapsed, sequence = _solve(plan)
    assert 0 < late < _greedy(plan)
    assert 0 < end < elapsed
    assert len(sequence) == len(set(sequence)) == len(plan.ids)
    assignments = {room: sequence[7 * i : 7 * i + 7] for i, room in enumerate(plan.rooms)}
    assert assignments == w.distribution
    assert dict.fromkeys(plan.ids, "stop") == w.expected
    assert _audiences(w) == {room: {"stops": list(items)} for room, items in assignments.items()}
    companies = {row["subject_id"]: row["organization"] for row in w.rows}
    assert len({tuple(companies[sid] for sid in items) for items in assignments.values()}) >= 3
    pages = sum(ceil(v / 40) for v in Counter(row["organization"].split()[0] for row in w.rows).values())
    assert 2 + len(w.mail) + len(w.chat) + len(plan.ids) + pages + len(plan.rooms) < 80


@pytest.mark.parametrize("number", [386, 395])
def test_production_range(number: int) -> None:
    with pytest.raises(ValueError, match="Unknown production"):
        build(DOMAINS[0], number)
