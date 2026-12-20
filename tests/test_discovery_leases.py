"""Decode the lease book and replay all solo and joint filings with day-by-day unit calendars."""

from __future__ import annotations

import re
from collections import Counter
from functools import cache
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_leases import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Terms = dict[str, tuple[int, int, str]]
type Service = dict[int, int]
type Opening = tuple[str, int, int]


class Machine(NamedTuple):
    name: str
    rank: int
    grade: str
    maintenance: int
    hold: int


class Proposal(NamedTuple):
    company: str
    filing: int
    rank: int
    length: int
    timing: str
    product: str


class Register(NamedTuple):
    jobs: dict[int, Proposal]
    partners: dict[str, set[str]]
    machines: list[Machine]
    original: Terms
    signed: Terms
    max_gap: int


def _terms(text: str) -> Terms:
    pattern = r"^(.+?) — lead (\d+), grace (\d+), grade (standard|premium)\.$"
    return {s: (int(a), int(b), g) for s, a, b, g in re.findall(pattern, text, re.M)}


def _read(w: World, domain: str, number: int) -> Register:
    title, _ = w.prompt.split(" · 15 December 2026.")
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Extension review | {title}"]
    local = 731 <= number <= 738
    [(category, last)] = re.findall(
        r"Review pending (.+?) leases opened 1 through (\d+) December 2026 inclusive", policy
    )
    assert int(last) == (5 if local else 10)
    if local:
        assert "Each client has one partner" in policy
        assert "the same as the request under review or one calendar day earlier or later" in policy
    else:
        assert "Each client has two partners" in policy
        assert "Try every such partner request" in policy
    [(start, end)] = re.findall(r"journal from ([\d-]+) through ([\d-]+) inclusive", policy)
    assert (start, end) == ("2026-12-01" if local else "2026-11-24", "2026-12-14")
    [sender] = re.findall(r"signed replacements from (\S+@\S+)\.", policy)
    [changes] = [m["body"] for m in w.mail if m["from"] == sender and m["subject"] == f"Signed replacements | {title}"]
    for rule in (
        "opening date plus fourteen calendar days plus lead days",
        "adds one day to that length",
        "at least one whole intervening day",
        "Check both sides",
        "only the target start and exact grade",
        "Release all internal holds",
        "earlier final allowed start, then earlier target, then earlier opening date, then lower intake rank",
        "try premium in pool order for that same start",
        "All late starts have the same level",
        "partner's extension in BOTH calendars",
        "no request drops a service level",
        "assured when the extension passes alone and in every joint filing",
        "exposed if it passes alone but fails in any joint filing",
        "rescued if it fails alone but passes in at least one joint filing",
        "blocked if it never passes",
    ):
        assert rule in policy
    directory, terms, equipment = dict.fromkeys(re.findall(r"#([\w-]+)", policy))
    original = _terms("\n".join(w.chat[terms]))
    updates = _terms(changes)
    assert len(original) == 6 and len(updates) == 2 and updates.keys() < original.keys()

    scope: dict[tuple[str, str, str], int] = {}
    partners: dict[str, set[str]] = {}
    for line in w.chat[directory]:
        pattern = r"^(.+?) / (.+?) / (.+?) — intake rank (\d+)\. Partners? (.+?)\.$"
        [(firm, office, signer, priority, names)] = re.findall(pattern, line)
        scope[firm, office, signer] = int(priority)
        partners[firm] = set(names.split(" and "))
    assert len(scope) == len(partners) == (4 if local else 6)
    assert set(scope.values()) == set(range(1, len(scope) + 1))
    for firm, others in partners.items():
        assert len(others) == (1 if local else 2) and firm not in others
        assert all(firm in partners[name] for name in others)

    machines: list[Machine] = []
    for line in w.chat[equipment]:
        pattern = (
            r"^(.+?) — (standard|premium), pool rank (\d+)\. Maintenance (\d+) December\. "
            r"Internal hold (\d+) December\.$"
        )
        [(asset, grade, rank, closed, hold)] = re.findall(pattern, line)
        machines.append(Machine(asset, int(rank), grade, int(closed), int(hold)))
    assert len({u.name for u in machines}) == len(machines) == (8 if local else 10)
    assert {u.rank for u in machines} == set(range(1, len(machines) + 1))

    jobs: dict[int, Proposal] = {}
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    for row in w.rows:
        identity = row["organization"], row["branch"], row["owner"]
        if identity not in scope or row["category"] != category or row["state"] != "pending":
            continue
        if not "2026-12-01" <= row["opened"] <= f"2026-12-{int(last):02d}":
            continue
        sid = row["subject_id"]
        events = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert 0 < len(events) <= 40
        originals = {e["event_id"]: e for e in events if e["units"] > 0}
        for e in events:
            if e["units"] < 0:
                originals.pop(e["reverses_event_id"], None)
        ordered = sorted(originals.values(), key=lambda e: (e["occurred_on"], e["event_id"]))
        jobs[sid] = Proposal(
            identity[0],
            int(row["opened"][-2:]),
            scope[identity],
            row["amount"],
            ordered[0]["workstream"],
            ordered[-1]["workstream"],
        )
    assert len({(r.company, r.filing) for r in jobs.values()}) == len(jobs) == len(scope) * int(last)
    return Register(jobs, partners, machines, original, original | updates, 1 if local else int(last) - 1)


def _review(
    t: Register, rates: Terms, *, effects: dict[tuple[int, int | None], list[tuple[int, int, int]]] | None = None
) -> tuple[dict[int, str], int, int]:
    # Precompute all acceptable intervals per request, independent of bookings.
    # Real occupancy is checked against the date-to-lessee mapping at reservation.
    jobs = t.jobs
    choices: dict[tuple[int, bool, bool], list[Opening]] = {}
    intake = sorted(jobs, key=lambda key: (jobs[key].filing, jobs[key].rank))
    target: dict[int, int] = {}
    cutoff: dict[int, int] = {}
    for sid, r in jobs.items():
        lead, grace, _ = rates[r.timing]
        grade = rates[r.product][2]
        target[sid] = r.filing + 14 + lead
        cutoff[sid] = target[sid] + grace
        for extended in (True, False):
            for second in (True, False):
                units = [u for u in t.machines if u.grade == grade or (second and grade == "standard")]
                units.sort(key=lambda u: (u.grade != grade, u.rank))
                slots: list[Opening] = []
                for day in range(target[sid], (cutoff[sid] if second else target[sid]) + 1):
                    last = day + r.length + int(extended) - 1
                    assert 15 <= day <= last <= 31
                    for u in units:
                        if day <= u.maintenance <= last or (not second and day <= u.hold <= last):
                            continue
                        slots.append((u.name, day, last))
                choices[sid, extended, second] = slots
    wait = sorted(intake, key=lambda sid: (cutoff[sid], target[sid]))

    @cache
    def replay(extended: frozenset[int]) -> Service:
        diary: dict[str, dict[int, str]] = {u.name: {} for u in t.machines}
        service: Service = {}
        for second, queue in ((False, intake), (True, wait)):
            for sid in queue:
                if sid in service:
                    continue
                company = jobs[sid].company
                for name, first, last in choices[sid, sid in extended, second]:
                    reservations = diary[name]
                    if (
                        reservations.get(first - 1, company) != company
                        or reservations.get(last + 1, company) != company
                    ):
                        continue
                    dates = range(first, last + 1)
                    if any(day in reservations for day in dates):
                        continue
                    reservations.update(dict.fromkeys(dates, company))
                    service[sid] = int(first != target[sid])  # Zero on time, one late.
                    break
        return {sid: service.get(sid, 2) for sid in jobs}

    largest = 0
    outcomes: dict[int, str] = {}
    thin = 0
    for sid, job in jobs.items():
        others = [
            i
            for i, r in jobs.items()
            if r.company in t.partners[job.company] and abs(r.filing - job.filing) <= t.max_gap
        ]
        assert len(others) in ((2, 3) if len(jobs) == 20 else (20,))
        checks: list[bool] = []
        for existing in [frozenset[int](), *(frozenset({i}) for i in others)]:
            baseline = replay(existing)
            proposed = replay(existing | {sid})
            changes = [i for i in jobs if proposed[i] != baseline[i]]
            if effects is not None:
                effects[sid, next(iter(existing), None)] = [(i, baseline[i], proposed[i]) for i in changes]
            if existing:
                largest = max(largest, len(changes))
            checks.append(proposed[sid] < 2 and not any(proposed[i] > baseline[i] for i in changes))
        single, *paired = checks
        thin += sum(single != joint for joint in paired) == 1
        if single:
            outcomes[sid] = "assured" if all(paired) else "exposed"
        else:
            outcomes[sid] = "rescued" if any(paired) else "blocked"
    assert replay.cache_info().misses == (47 if len(jobs) == 20 else 661)
    replay.cache_clear()
    return outcomes, largest, thin


def test_saved_extension_only_hurts_another_booking_in_one_calendar() -> None:
    book = _read(build("it_support", 731), "it_support", 731)
    effects: dict[tuple[int, int | None], list[tuple[int, int, int]]] = {}
    verdicts, *_ = _review(book, book.signed, effects=effects)
    assert verdicts[5572] == "exposed"
    assert {partner: change for (sid, partner), change in effects.items() if sid == 5572} == {
        None: [(646, 1, 0)],
        1314: [(646, 1, 0)],
        3707: [(646, 1, 0)],
        2018: [(8865, 0, 1)],
    }


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(523, 531), *range(587, 595), *range(731, 739)])
def test_joint_lease_extensions(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"\d|#|batch|@", w.prompt.replace("15 December 2026", ""), re.I)
    assert not w.channel and w.distribution is None and set(w.choices) == {"assured", "blocked", "exposed", "rescued"}
    local = 731 <= number <= 738
    assert len(w.rows) == len({row["subject_id"] for row in w.rows}) == (50 if local else 150)
    book = _read(w, domain, number)
    results, cascade, borderline = _review(book, book.signed)
    assert results == w.expected
    counts = Counter(results.values())
    assert set(counts) == set(w.choices)
    if local:
        assert min(counts.values()) >= 2 and max(counts.values()) <= 11
        assert cascade >= 4 and borderline >= 3
    else:
        assert min(counts.values()) >= 3
        assert cascade >= 6 and borderline >= 4
    prior, _, _ = _review(book, book.original)
    assert sum(prior[i] != results[i] for i in book.jobs) >= (5 if local else 10)
    pages = sum(ceil(k / 40) for k in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 2 + len(w.chat) + len(w.mail) + pages + len(book.jobs) + 1 <= (35 if local else 80)


@pytest.mark.parametrize(
    "domain, number", [("developer", 522), ("ecommerce", 531), ("unknown", 523), ("marketing", 730), ("ecommerce", 739)]
)
def test_invalid_lease_case(domain: str, number: int) -> None:
    with pytest.raises(ValueError, match="Unknown equipment review"):
        build(domain, number)
