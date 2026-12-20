"""Reconstruct reserve decisions with worker-to-duty matching, including repeated duties."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from itertools import product
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_reserves import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Directory = dict[str, tuple[str, ...]]
type Eligible = list[tuple[str, ...]]


class Request(NamedTuple):
    owner: str
    morning: tuple[str, ...]
    afternoons: list[tuple[tuple[str, ...], str]]


def _directory(lines: list[str]) -> Directory:
    result: Directory = {}
    for line in lines:
        name, items = line.split(" | ")
        assert name not in result
        result[name] = tuple(items.split(", "))
    return result


def _read(w: World, domain: str, number: int) -> tuple[Directory, Directory, dict[int, Request]]:
    title, _ = w.prompt.split(" · 15 December 2026.")
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Capacity review | {title}"]
    [signer] = re.findall(r"signed replacements from (\S+) over", policy)
    [revision] = [m["body"] for m in w.mail if m["subject"] == f"Signed replacements | {title}" and m["from"] == signer]
    assert revision.startswith("These qualifications replace the full rows.")
    for clause in (
        "fresh pool",
        "owner is coordinating and cannot fill a duty",
        "at most one duty over the whole day",
        "Repeated duties need different people",
        "absent for the afternoon only",
        "one fixed morning assignment",
        "all four can be covered separately",
        "partial if some but not all",
        "decline if none",
    ):
        assert clause in policy
    [category] = re.findall(r"tentative (.+?) opened 1–12 December 2026 inclusive", policy)
    [(start, end)] = re.findall(r"latest positive activity in ([\d-]+) through ([\d-]+) inclusive", policy)
    assert (start, end) == ("2026-11-24", "2026-12-14")
    clients, sites, qualifications, forecasts = re.findall(r"#([\w-]+)", policy)
    early, late = _directory(w.chat[clients]), _directory(w.chat[sites])
    assert len(early) == len(late) == 4
    assert all(len(duties) == 3 for duties in [*early.values(), *late.values()])
    posted = _directory(w.chat[qualifications])
    replacements = _directory(revision.splitlines()[1:])
    assert len(posted) == 11 and len(replacements) == 3 and replacements.keys() < posted.keys()
    current = posted | replacements
    additions: dict[str, list[tuple[tuple[str, ...], str]]] = defaultdict(list)
    for line in w.chat[forecasts]:
        group, duties, absent = line.split(" | ")
        extra = tuple(duties.split(", "))
        assert len(extra) == 2 and absent in current
        additions[group].append((extra, absent))
    assert len(additions) == 6 and all(len(events) == 4 for events in additions.values())

    requests: dict[int, Request] = {}
    consulted: set[str] = set()
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    for row in w.rows:
        firm, site = row["organization"], row["branch"]
        if firm not in early or site not in late or (row["state"], row["category"]) != ("tentative", category):
            continue
        if not "2026-12-01" <= row["opened"] <= "2026-12-12":
            continue
        sid = row["subject_id"]
        assert row["owner"] in current
        history = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert 0 < len(history) <= 40
        confirmed = {event["event_id"]: event for event in history if event["units"] > 0}
        for event in history:
            if event["units"] < 0:
                confirmed.pop(event["reverses_event_id"], None)
        latest = max(confirmed.values(), key=lambda e: (e["occurred_on"], e["event_id"]))
        stream = latest["workstream"]
        assert stream in additions
        consulted.add(stream)
        forecasts_for_site = [(late[site] + extra, absent) for extra, absent in additions[stream]]
        requests[sid] = Request(row["owner"], early[firm], forecasts_for_site)
    assert len(consulted) >= 4 and len(requests) == (40 if number >= 515 else 14)
    return current, posted, requests


def _assign(candidates: Eligible, unavailable: tuple[str, ...] = ()) -> bool:
    # Distinct positions keep two requests for the same skill separate.
    held: dict[str, int] = {}

    def fill(position: int, visited: set[str]) -> bool:
        for worker in candidates[position]:
            if worker in visited or worker in unavailable:
                continue
            visited.add(worker)
            if worker not in held or fill(held[worker], visited):
                held[worker] = position
                return True
        return False

    return all(fill(i, set()) for i in range(len(candidates)))


def _decide(request: Request, roster: Directory, *, paired: bool = False) -> str:
    def candidates(duties: tuple[str, ...], absent: str = "") -> Eligible:
        return [
            tuple(
                person for person, skills in roster.items() if person not in (request.owner, absent) and job in skills
            )
            for job in duties
        ]

    am = candidates(request.morning)
    pm = [candidates(duties, absent) for duties, absent in request.afternoons]
    # First solve the four full-day matchings independently. Only when all
    # succeed do we need to test for a common morning commitment.
    covered = sum(_assign(am + later) for later in pm)
    if covered == 0:
        return "decline"
    if covered < 4:
        return "partial"
    feasible: list[set[str]] = []
    for morning in product(*am):
        if len(set(morning)) == 3 and all(_assign(later, morning) for later in pm):
            if not paired:
                return "firm"
            if any(previous.isdisjoint(morning) for previous in feasible):
                return "backup"
            feasible.append(set(morning))
    return "firm" if feasible else "wait"


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(475, 483))
def test_reserve_evidence_and_forecast_timing(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"\d|#|batch|@", w.prompt.replace("15 December 2026", ""), re.I)
    assert w.distribution is None and not w.channel
    assert set(w.choices) == {"firm", "wait", "partial", "decline"}
    assert len({row["subject_id"] for row in w.rows}) == len(w.rows) == 28
    current, posted, requests = _read(w, domain, number)
    decisions = {sid: _decide(r, current) for sid, r in requests.items()}
    assert decisions == w.expected
    assert Counter(decisions.values()) >= Counter(firm=2, wait=2, partial=2)
    assert any(_decide(r, posted) != decisions[sid] for sid, r in requests.items())
    assert any(len(set(jobs)) < 5 for request in requests.values() for jobs, _ in request.afternoons)
    pages = sum(ceil(k / 40) for k in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 2 + len(w.mail) + len(w.chat) + pages + len(requests) + 1 <= 40


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(515, 523))
def test_disjoint_relief_plans(domain: str, number: int) -> None:
    w = build(domain, number)
    current, _, requests = _read(w, domain, number)
    assert "backup" in w.choices and w.distribution is None
    assert any("sharing no morning worker" in m["body"] for m in w.mail)
    outcomes = {sid: _decide(r, current, paired=True) for sid, r in requests.items()}
    assert outcomes == w.expected
    assert len(outcomes) == 40
    assert set(outcomes.values()) >= {"backup", "firm", "wait", "partial"}
    assert len(set((r.owner, r.morning, tuple(r.afternoons)) for r in requests.values())) >= 30


@pytest.mark.parametrize("domain, number", [("it_support", 474), ("developer", 483), ("invalid", 475)])
def test_reserve_range(domain: str, number: int) -> None:
    with pytest.raises(ValueError, match="Invalid reserve drill"):
        build(domain, number)
