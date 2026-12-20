"""Replay the published rota serially, without using the generator's matching routines.

Start with the ordinary eligibility and local recommendations checked by
test_discovery_crosscheck. Resolve a single proposal or eviction at a time,
starting from a different queue order than the generator's simultaneous waves.
"""

import re
from collections import Counter, deque
from datetime import date
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_handover import organization_prefixes
from arga_twins_benchmark.v2.discovery_matching import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Applicant(NamedTuple):
    organization: str
    region: str
    recommendation: str
    opened: str
    amount: int
    choices: list[str]
    units: dict[str, int]


class Instructions(NamedTuple):
    initial: dict[str, int]
    priority: dict[str, str]
    changes: dict[str, int]
    barred: set[tuple[str, str]]
    extra: list[str]
    routes: dict[str, list[str]]


def _read(w: World) -> Instructions:
    [note] = [m["body"] for m in w.mail if m["subject"] == f"Operating note | {w.title}"]
    [issuer] = re.findall(r"both signed by (\S+@[\w.]+)\.", note)
    notices = {m["subject"]: m["body"] for m in w.mail if m["from"] == issuer}
    agreement = notices[f"Matching agreement | {w.title}"]
    amendment = notices[f"Noon amendment | {w.title}"]
    assert "2026-11-24 through 2026-12-14" in agreement and "per registered organization" in agreement
    assert "lower numeric register ID" in agreement and "original first regular choice" in amendment
    [room] = re.findall(r"in #([\w-]+)\.", agreement)
    [relief] = re.findall(r"in #([\w-]+) to the noon limits", amendment)
    seats: dict[str, int] = {}
    ranks: dict[str, str] = {}
    changes: dict[str, int] = {}
    barred: set[tuple[str, str]] = set()
    for post in w.chat[room]:
        if post.startswith("December opening"):
            _, desk, places, ranking = post.split(" | ")
            assert desk not in seats
            seats[desk] = int(places.split()[0])
            ranks[desk] = ranking
        elif post.startswith("Final change"):
            _, desk, change = post.split(" | ")
            assert desk not in changes
            changes[desk] = int(change.split()[0])
        elif post.startswith("Final withdrawal"):
            _, regions, desks = post.removesuffix(".").split(" | ")
            for region in regions.removeprefix("Regions ").split(" and "):
                for desk in desks.removeprefix("Bar both from ").split(" / "):
                    barred.add((region, desk))
    assert len(seats) == len(barred) == 6 and sorted(changes.values()) == [-1, -1, 1, 1]
    assert set(ranks.values()) == {"Backlog", "Escalation", "Clearance"}
    routes: dict[str, list[str]] = {}
    extra: list[str] = []
    for post in w.chat[relief]:
        if post.startswith("December relief."):
            extra = post.split("each at ")[1].removesuffix(".").split(" / ")
        else:
            region, order = post.split(" relief order | ")
            routes[region] = order.split(" / ")
    assert len(extra) == 3
    return Instructions(seats, ranks, changes, barred, extra, routes)


def _applicants(base: World, domain: str, number: int) -> dict[int, Applicant]:
    seed = 200000 + (DOMAINS.index(domain) + 1) * 10000 + number
    applicants: dict[int, Applicant] = {}
    for row in base.rows:
        sid = row["subject_id"]
        if sid not in base.expected:
            continue
        events = [e for e in journal(domain, seed, sid) if "2026-11-24" <= e["occurred_on"] <= "2026-12-14"]
        [region] = {e["region"] for e in events}
        positive = {e["event_id"]: e for e in events if e["units"] > 0}
        for e in events:
            if e["units"] < 0:
                positive.pop(e["reverses_event_id"], None)
        units: dict[str, int] = {}
        recent: dict[str, int] = {}
        for e in positive.values():
            desk = e["workstream"]
            units[desk] = units.get(desk, 0) + e["units"]
            recent[desk] = max(recent.get(desk, 0), date.fromisoformat(e["occurred_on"]).toordinal())
        order = sorted(units, key=lambda d: (-units[d], -recent[d], d))
        applicants[sid] = Applicant(
            row["organization"], region, base.expected[sid], row["opened"], row["amount"], order, units
        )
    return applicants


def _replay(
    people: dict[int, Applicant], plan: Instructions, *, restart: bool = False, relief: bool = True
) -> set[int]:
    seats = plan.initial.copy()
    teams = {d: set[int]() for d in seats}
    locked: set[int] = set()
    tried = {s: set[str]() for s in people}

    def order(desk: str, sid: int) -> tuple[int, int, int]:
        r = people[sid]
        if plan.priority[desk] == "Backlog":
            return int(r.opened.replace("-", "")), -r.units.get(desk, 0), sid
        if plan.priority[desk] == "Clearance":
            return int(r.recommendation == "review"), -r.units.get(desk, 0), sid
        return int(r.recommendation == "advance"), -r.amount, sid

    def dispatch(options: dict[int, list[str]], blocked: set[tuple[str, str]]) -> None:
        pending = deque(sorted(people.keys() - set[int]().union(*teams.values()), reverse=True))
        while pending:
            sid = pending.popleft()
            for desk in options[sid]:
                if desk in tried[sid] or (people[sid].region, desk) in blocked:
                    continue
                tried[sid].add(desk)
                team = teams[desk]
                rivals = {other for other in team if people[other].organization == people[sid].organization}
                if rivals or len(team) == seats[desk]:
                    removable = (rivals or team) - locked
                    if not removable:
                        continue
                    displaced = max(removable, key=lambda x: order(desk, x))
                    if order(desk, displaced) < order(desk, sid):
                        continue
                    team.remove(displaced)
                    pending.append(displaced)
                team.add(sid)
                break

    regular = {sid: r.choices for sid, r in people.items()}
    if not restart:
        dispatch(regular, set())
    for desk, team in teams.items():
        team.difference_update({s for s in team if (people[s].region, desk) in plan.barred})
        seats[desk] += plan.changes.get(desk, 0)
        while len(team) > seats[desk]:
            team.remove(max(team, key=lambda x: order(desk, x)))
        locked.update(s for s in team if people[s].recommendation == "advance" and regular[s][0] == desk)
        if plan.changes.get(desk, 0) > 0:
            for sid in people.keys() - team:
                tried[sid].discard(desk)
    dispatch(regular, plan.barred)
    if relief:
        locked = set[int]().union(*teams.values())
        tried = {s: set[str]() for s in people}
        for desk in plan.extra:
            seats[desk] += 1
        dispatch({s: plan.routes[r.region] for s, r in people.items()}, plan.barred)
    result = {s for team in teams.values() for s in team}
    assert len(result) == sum(map(len, teams.values()))
    for d, team in teams.items():
        assert len({people[s].organization for s in team}) == len(team) <= seats[d]
        assert all((people[s].region, d) not in plan.barred for s in team)
    return result


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(139, 147))
def test_matching_from_published_terms(domain: str, number: int) -> None:
    w = build(domain, number)
    base = local(domain, number)
    assert w.rows == base.rows and w.channel == base.channel
    plan = _read(w)
    people = _applicants(base, domain, number)
    placed = _replay(people, plan)
    assert w.expected == {s: "advance" if s in placed else "review" for s in people}
    assert len(placed ^ _replay(people, plan, restart=True)) >= 2
    assert len(placed ^ _replay(people, plan._replace(barred=set()))) >= 4
    assert len(placed ^ _replay(people, plan._replace(changes={}))) >= 2
    assert len(placed - _replay(people, plan, relief=False)) >= 2
    assert placed != _replay({s: p._replace(recommendation="advance") for s, p in people.items()}, plan)

    text = "\n".join([w.prompt, *(m["body"] for m in w.mail), *(p for posts in w.chat.values() for p in posts)])
    assert "batch" not in text.lower() and w.channel not in w.prompt
    assert not re.search(r"\d", re.sub(r"15 December 2026|\d{4}-\d\d-\d\d|[+-]?\d seats?", "", text))
    pages = Counter(row["organization"].split()[0] for row in w.rows)
    assert set(organization_prefixes(w)) == pages.keys()
    assert len(w.mail) <= 40 and sum(map(len, w.chat.values())) <= 140
    assert 4 + len(w.mail) + len(w.chat) + sum((n + 39) // 40 for n in pages.values()) + len(people) <= 120


@pytest.mark.parametrize("number", [138, 147, True])
def test_matching_case_range(number: int) -> None:
    with pytest.raises(ValueError, match="139 through 146"):
        build("developer", number)
