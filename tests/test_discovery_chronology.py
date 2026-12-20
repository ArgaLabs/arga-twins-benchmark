"""Reconstruct shift histories from the visible mail, board, journals and register."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_chronology import build
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Request(NamedTuple):
    sid: int
    local: int
    sender: str
    duty: str
    recipient: str
    recorder: str
    before_reversals: str


@dataclass
class Evidence:
    opening: dict[str, str]
    requests: list[Request]
    options: dict[str, list[int]]
    differences: dict[tuple[str, str], range]
    witnesses: dict[int, tuple[str, str]]


def _read(w: World, domain: str, number: int) -> Evidence:
    title = w.prompt.split(" · ")[0]
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Review instructions | {title}"]
    [initial] = re.findall(r"2026, (.+?) was lead and (.+?) was reviewer for", policy)
    opening: dict[str, str] = {"lead": initial[0], "reviewer": initial[1]}
    [category] = re.findall(r"Take pending (.+?) records opened 17–23 November 2026 inclusive", policy)
    [start, end] = re.findall(r"\d{4}-\d{2}-\d{2}", policy)
    queue, routing, times, sightings = re.findall(r"#([\w-]+)", policy)
    clock_signer, witness_signer = re.findall(r"from ([\w.]+@northstar\.example)", policy)
    [timing] = [m["body"] for m in w.mail if m["from"] == clock_signer and "Signed replacement" in m["subject"]]
    [correction] = [m["body"] for m in w.mail if m["from"] == witness_signer and "Signed correction" in m["subject"]]
    for clause in (
        "true time plus offset",
        "one and five minutes inclusive",
        "after all transfers",
        "recipient holds neither duty",
        "duty or its recipient",
        "simultaneously",
        "confirmed if it takes effect in every",
        "possible if it takes effect in some but not all",
        "excluded if it never takes effect",
    ):
        assert clause in policy

    options: dict[str, list[int]] = {}
    differences: dict[tuple[str, str], range] = {}
    for line in w.chat[times]:
        match = re.fullmatch(r"Pulse (\w+) 08:(\d+) to (\w+) 08:(\d+)\.", line)
        if match:
            a, sent, b, received = match.groups()
            elapsed = int(received) - int(sent)
            differences[a, b] = range(elapsed - 5, elapsed)
    for source in ("\n".join(w.chat[times]), timing):
        for desk, offsets in re.findall(r"^(\w+) offsets — ([-\d, ]+)\.$", source, re.M):
            options[desk] = list(map(int, offsets.split(", ")))
    assert len(options) == len(differences) == 6
    assert all(len(values) == 4 for values in options.values())
    witnesses: dict[int, tuple[str, str]] = {}
    for source in ("\n".join(w.chat[sightings]), correction):
        for minute, role, name in re.findall(r"^09:(\d+) — (\w+) was (.+?)\.$", source, re.M):
            witnesses[int(minute)] = (role, name)
    assert len(witnesses) == 2

    stations = dict(line[:-1].split(" — ") for line in w.chat[routing])
    assert set(stations.values()) == set(options)
    requests: list[Request] = []
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    for posting in w.chat[queue]:
        key, change = posting[:-1].split(" — ")
        org, branch, sender = key.split(" / ")
        duty, recipient = change.split(" to ")
        [row] = [
            r
            for r in w.rows
            if (r["organization"], r["branch"], r["owner"]) == (org, branch, sender)
            and r["state"] == "pending"
            and r["category"] == category
            and "2026-11-17" <= r["opened"] <= "2026-11-23"
        ]
        sid = row["subject_id"]
        history = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert 0 < len(history) <= 40
        active: dict[int, str] = {}
        first = ""
        for event in sorted(history, key=lambda e: (e["occurred_on"], e["event_id"])):
            if event["units"] > 0:
                active[event["event_id"]] = event["workstream"]
                if not first:
                    first = event["workstream"]
            else:
                active.pop(event["reverses_event_id"], None)
        recorder = stations[next(iter(active.values()))]
        requests.append(Request(sid, row["amount"], sender, duty, recipient, recorder, stations[first]))
    assert len({r.sid for r in requests}) == len(requests) == 16
    assert set(r.recorder for r in requests) == set(options)
    assert any(r.recorder != r.before_reversals for r in requests)
    return Evidence(opening, requests, options, differences, witnesses)


def _clocks(evidence: Evidence) -> Iterator[dict[str, int]]:
    def complete(partial: dict[str, int]) -> Iterator[dict[str, int]]:
        if len(partial) == len(evidence.options):
            yield partial
            return
        desk = next(d for d in evidence.options if d not in partial)
        for offset in evidence.options[desk]:
            proposal = {**partial, desk: offset}
            if all(
                proposal[b] - proposal[a] in window
                for (a, b), window in evidence.differences.items()
                if a in proposal and b in proposal
            ):
                yield from complete(proposal)

    return complete({})


def _simulate(evidence: Evidence, offsets: dict[str, int]) -> tuple[frozenset[int], bool, bool]:
    holders = evidence.opening.copy()
    schedule: dict[int, list[Request]] = defaultdict(list)
    for r in evidence.requests:
        schedule[r.local - offsets[r.recorder]].append(r)
    accepted: set[int] = set()
    consistent, conflict = True, False
    for minute in sorted(schedule.keys() | evidence.witnesses.keys()):
        pool = [r for r in schedule[minute] if holders[r.duty] == r.sender and r.recipient not in holders.values()]
        roles = Counter(r.duty for r in pool)
        people = Counter(r.recipient for r in pool)
        changes = [r for r in pool if roles[r.duty] == people[r.recipient] == 1]
        conflict |= len(changes) < len(pool)
        accepted.update(r.sid for r in changes)
        holders.update({r.duty: r.recipient for r in changes})
        assert len(set(holders.values())) == 2
        if minute in evidence.witnesses:
            duty, person = evidence.witnesses[minute]
            consistent &= holders[duty] == person
    return frozenset(accepted), consistent, conflict


def _labels(orders: list[Request], worlds: list[frozenset[int]]) -> dict[int, str]:
    support = Counter(sid for world in worlds for sid in world)
    assert worlds
    return {
        r.sid: "excluded" if support[r.sid] == 0 else "confirmed" if support[r.sid] == len(worlds) else "possible"
        for r in orders
    }


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(467, 475))
def test_transfer_chronologies(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    assert not w.distribution and set(w.choices) == {"confirmed", "possible", "excluded"}
    e = _read(w, domain, number)
    all_runs = [_simulate(e, offsets) for offsets in _clocks(e)]
    admissible = [outcome for outcome, fits, _ in all_runs if fits]
    assert len(admissible) >= 12 and len(set(admissible)) >= 5
    assert any(fits and collision for _, fits, collision in all_runs)
    answers = _labels(e.requests, admissible)
    assert answers == w.expected
    assert set(answers.values()) == set(w.choices)
    unconstrained = _labels(e.requests, [o for o, _, _ in all_runs])
    assert sum(answers[i] != unconstrained[i] for i in answers) >= 2
    assert build(domain, number) == w


@pytest.mark.parametrize("domain,number", [("it_support", 466), ("developer", 475), ("other", 467)])
def test_invalid_chronology(domain: str, number: int) -> None:
    with pytest.raises(ValueError, match="Unknown duty chronology"):
        build(domain, number)


@pytest.mark.parametrize(
    "domain,number",
    [("it_support", 469), ("crm_outreach", 467), ("marketing", 468), ("developer", 470), ("ecommerce", 469)],
)
def test_both_journal_reversals_and_clock_pulses_matter(domain: str, number: int) -> None:
    world = build(domain, number)
    evidence = _read(world, domain, number)
    uncorrected = [r._replace(recorder=r.before_reversals) for r in evidence.requests]
    for variant in (replace(evidence, requests=uncorrected), replace(evidence, differences={})):
        worlds = [outcome for clocks in _clocks(variant) for outcome, fits, _ in [_simulate(variant, clocks)] if fits]
        alternative = _labels(variant.requests, worlds)
        assert sum(label != world.expected[i] for i, label in alternative.items()) >= 2
