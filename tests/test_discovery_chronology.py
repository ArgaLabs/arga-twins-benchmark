"""Reconstruct shift histories from the visible mail, board, journals and register."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, replace
from functools import cache
from itertools import combinations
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


def _watches(w: World, domain: str, number: int) -> tuple[list[Evidence], dict[int, int]]:
    [rules] = [m["body"] for m in w.mail if m["subject"] == f"Transfer review | {w.title}"]
    opening = {role: person for person, role in re.findall(r"(\w+ \w+) held (lead|reviewer|coordinator)", rules)}
    assert len(opening) == 3
    [category] = re.findall(r"Review pending (.+?) records opened 17–23 November 2026 inclusive", rules)
    start, end = re.findall(r"\d{4}-\d{2}-\d{2}", rules)
    offers, service, pulses, observers = re.findall(r"#([\w-]+)", rules)
    desk, supervisor = re.findall(r"from ([\w.]+@northstar\.example)", rules)
    for clause in (
        "Holders stay on",
        "true time plus offset",
        "at most two minutes",
        "one through five minutes inclusive",
        "after any transfers",
        "continuously from sending",
        "share a duty or recipient",
        "Repeat this removal until stable",
        "including reciprocal exchanges and chains",
        "all observations",
    ):
        assert clause in rules

    [revision] = [m["body"] for m in w.mail if m["from"] == desk and m["subject"].startswith("Signed replacements")]
    [signed] = [m["body"] for m in w.mail if m["from"] == supervisor and m["subject"].startswith("Signed observation")]
    routing: dict[str, tuple[str, int]] = {}
    for src in ("\n".join(w.chat[service]), revision):
        for stream, recorder, lag in re.findall(r"^(.+?) — (\w+), delay (\d+) min\.$", src, re.M):
            routing[stream] = (recorder, int(lag))
    assert len({c for c, _ in routing.values()}) == 6

    watches: dict[str, Evidence] = {}
    for block in w.chat[pulses]:
        name, *lines = block.splitlines()
        hour = name.split()[-1]
        e = Evidence(opening, [], {}, {}, {})
        watches[hour] = e
        for line in lines:
            if line.startswith("Pulse"):
                [(a, sent, b, received)] = re.findall(
                    r"^Pulse (\w+) " + hour + r":(\d+) to (\w+) " + hour + r":(\d+)\.$", line
                )
                delta = int(received) - int(sent)
                e.differences[a, b] = range(delta - 5, delta)
            else:
                recorder, options = line[:-1].split(" offsets ")
                e.options[recorder] = [int(v) for v in options.split(", ")]
        assert len(e.options) == len(e.differences) == 6

    for src in ("\n".join(w.chat[observers]), signed):
        for hour, minute, duty, person in re.findall(r"^(\d+):(\d+) — (\w+) held by (.+?)\.$", src, re.M):
            watches[hour].witnesses[int(minute)] = (duty, person)

    delays: dict[int, int] = {}
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    for entry in w.chat[offers]:
        watch, location, action = entry[:-1].split(" — ")
        firm, branch, sender = location.split(" / ")
        duty, to = action.split(" to ")
        [row] = [
            r
            for r in w.rows
            if (r["category"], r["organization"], r["branch"], r["owner"]) == (category, firm, branch, sender)
            and r["state"] == "pending"
            and "2026-11-17" <= r["opened"] <= "2026-11-23"
        ]
        sid = row["subject_id"]
        postings = [ev for ev in journal(domain, seed, sid) if start <= ev["occurred_on"] <= end]
        assert len(postings) <= 40
        originals = {ev["event_id"]: ev for ev in postings if ev["units"] > 0}
        for ev in postings:
            if ev["units"] < 0:
                originals.pop(ev["reverses_event_id"], None)
        events = sorted(originals.values(), key=lambda x: (x["occurred_on"], x["event_id"]))
        recorder = routing[events[0]["workstream"]][0]
        delays[sid] = routing[events[-1]["workstream"]][1]
        watches[watch].requests.append(Request(sid, row["amount"], sender, duty, to, recorder, ""))
    assert set(watches) == {"06", "07", "08"} and len(delays) == 42
    assert all(len(e.witnesses) == 1 and len(e.requests) == 14 for e in watches.values())
    return [watches[h] for h in sorted(watches)], delays


class Handover(NamedTuple):
    holders: tuple[str, ...]
    accepted: frozenset[int]
    fits: bool
    collision: bool
    joint: bool


def _complete(e: Evidence, lag: dict[int, int], start: tuple[str, ...], offset: dict[str, int]) -> Handover:
    # Keep offers pending only while the original holder keeps the duty.
    # Find the largest simultaneously executable subset by exhaustively
    # considering the distinct role changes left after collisions.
    holders = dict(zip(e.opening, start, strict=True))
    queue: dict[int, list[Request]] = defaultdict(list)
    receipts: dict[int, list[Request]] = defaultdict(list)
    for r in e.requests:
        when = r.local - offset[r.recorder]
        assert 0 <= when <= when + lag[r.sid] < 60
        queue[when].append(r)
        receipts[when + lag[r.sid]].append(r)
    pending: set[Request] = set()
    done: set[int] = set()
    good = True
    collision = joint = False
    for t in sorted(queue.keys() | receipts.keys() | e.witnesses.keys()):
        arrivals = pending.intersection(receipts[t])
        if arrivals:
            by_role = Counter(o.duty for o in arrivals)
            by_target = Counter(o.recipient for o in arrivals)
            pool = [o for o in arrivals if by_role[o.duty] == by_target[o.recipient] == 1]
            collision |= len(pool) < len(arrivals)
            for count in reversed(range(len(pool) + 1)):
                options: list[tuple[Request, ...]] = []
                for subset in combinations(pool, count):
                    board = holders | {r.duty: r.recipient for r in subset}
                    if len(set(board.values())) == len(board):
                        options.append(subset)
                if options:
                    [selected] = options
                    joint |= any(r.recipient in holders.values() for r in selected)
                    changes = {r.duty: r.recipient for r in selected}
                    done.update(r.sid for r in selected)
                    holders.update(changes)
                    pending = {r for r in pending - arrivals if r.duty not in changes}
                    break
        if t in e.witnesses:
            role, observed = e.witnesses[t]
            good &= holders[role] == observed
        pending.update(r for r in queue[t] if holders[r.duty] == r.sender)
    return Handover(tuple(holders.values()), frozenset(done), good, collision, joint)


def _mornings(watches: list[Evidence], lag: dict[int, int]) -> Iterator[tuple[Handover, ...]]:
    clocks = [list(_clocks(w)) for w in watches]

    @cache
    def next_clocks(hour: int, previous: int) -> list[int]:
        if hour == 0:
            return list(range(len(clocks[hour])))
        known = clocks[hour - 1][previous]
        return [j for j, setting in enumerate(clocks[hour]) if all(abs(v - known[k]) <= 2 for k, v in setting.items())]

    @cache
    def run(hour: int, index: int, holders: tuple[str, ...]) -> Handover:
        return _complete(watches[hour], lag, holders, clocks[hour][index])

    def extend(path: tuple[Handover, ...], prev: int) -> Iterator[tuple[Handover, ...]]:
        hour = len(path)
        if hour == len(watches):
            yield path
            return
        held = path[-1].holders if path else tuple(watches[0].opening.values())
        for index in next_clocks(hour, prev):
            yield from extend((*path, run(hour, index, held)), index)

    return extend((), -1)


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(499, 507))
def test_interlocking_watches(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    assert not w.distribution and set(w.choices) == {"confirmed", "possible", "excluded"}
    observations, lag = _watches(w, domain, number)
    all_runs = list(_mornings(observations, lag))
    valid = [path for path in all_runs if all(h.fits for h in path)]
    assert 600 <= len(all_runs) <= 5000 and len(valid) >= 20
    assert len({path[0].holders for path in valid}) >= 2
    assert any(h.collision for path in valid for h in path)
    assert any(h.joint for path in valid for h in path)
    answers: dict[int, str] = {}
    for period, e in enumerate(observations):
        assert len({path[period].accepted for path in valid}) >= 2
        answers.update(_labels(e.requests, [path[period].accepted for path in valid]))
    assert answers == w.expected
    assert set(answers.values()) == set(w.choices)
    prior = {
        k: v
        for i, e in enumerate(observations)
        for k, v in _labels(e.requests, [path[i].accepted for path in all_runs]).items()
    }
    assert sum(answers[sid] != label for sid, label in prior.items()) >= 4


@pytest.mark.parametrize(
    "domain,number",
    [("it_support", 502), ("crm_outreach", 499), ("marketing", 500), ("developer", 506), ("ecommerce", 501)],
)
def test_later_evidence_can_change_first_watch_decisions(domain: str, number: int) -> None:
    world = build(domain, number)
    watches, lag = _watches(world, domain, number)
    early = [path[0].accepted for path in _mornings(watches, lag) if path[0].fits]
    provisional = _labels(watches[0].requests, early)
    # The same clock constraints apply. Only the later observations are missing.
    changed = [key for key, label in provisional.items() if world.expected[key] != label]
    assert changed and all(provisional[k] == "possible" for k in changed)
