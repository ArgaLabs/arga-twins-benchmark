"""Decode the availability evidence, then run independent minute-by-minute service clocks."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_sla import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Logs = dict[str, set[int]]


class Contract(NamedTuple):
    owner: str
    reopen: int
    p75: int
    shared: int


class Request(NamedTuple):
    firm: str
    site: str
    main: str
    backup: str
    allowance: int


class Review(NamedTuple):
    terms: dict[str, Contract]
    coverage: dict[str, set[int]]
    pauses: dict[str, set[int]]
    delays: dict[str, int]
    published: Logs
    signed: Logs
    claims: dict[int, Request]


def _minutes(span: str) -> set[int]:
    a, b = span.split("–")
    times = [60 * int(s[:2]) + int(s[3:]) for s in (a, b)]
    start, stop = times
    assert 0 <= start < stop <= 1440
    return set(range(start, stop))


def _logs(lines: list[str]) -> Logs:
    logs: Logs = {}
    for line in lines:
        gate, text = line.removesuffix(".").split(" — ")
        intervals = [_minutes(s) for s in text.split(", ")]
        assert gate not in logs and len(intervals) == 8
        logs[gate] = set().union(*intervals)
    return logs


def _read(w: World, domain: str, number: int) -> Review:
    title, _ = w.prompt.split(" · 15 December 2026.")
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Signed claims review | {title}"]
    [category] = re.findall(r"Review pending (.+?) claims opened 11 through 14 December 2026 inclusive", policy)
    control = {m["subject"]: m["body"] for m in w.mail if m["from"] == "network.control@northstar.example"}
    manual = control["Availability manual | December"]
    for rule in (
        "one claim per organization and branch",
        "journal for 1 through 10 December inclusive",
        "originals they reverse by event number",
        "first workstream gives the primary",
        "latest posting in a different workstream for the backup",
        "Measure only 10 December",
        "including the start and excluding the end",
        "total lost minutes exceed Amount",
        "75th percentile of episode lengths exceeds the P75 limit or shared minutes exceed the shared limit",
        "Equality is within every limit",
    ):
        assert rule in policy
    for clause in (
        "Overlapping or touching reports belong to one outage",
        "switchover delay expires",
        "service is lost only while the backup is also down",
        "wall time even outside coverage",
        "excluding the listed customer pause",
        "other branch of the same organization",
        "regardless of how many branches were down",
        "healthy covered minutes between them do not exceed",
        "excluding healthy gaps",
        "3N/4 rounded up, counting from one",
    ):
        assert clause in manual
    accounts, hours, service, incidents = dict.fromkeys(re.findall(r"#([\w-]+)", policy))
    terms: dict[str, Contract] = {}
    for line in w.chat[accounts]:
        pattern = r"^(.+?) / (.+?) — reopen (\d+), P75 limit (\d+), shared limit (\d+) minutes\.$"
        [(firm, owner, reopen, p75, shared)] = re.findall(pattern, line)
        terms[firm] = Contract(owner, int(reopen), int(p75), int(shared))
    assert len(terms) == 4
    coverage: dict[str, set[int]] = {}
    pauses: dict[str, set[int]] = {}
    for line in w.chat[hours]:
        [(site, a, b, pause)] = re.findall(r"^(.+?) — (\S+) and (\S+)\. Customer pause (\S+)\.$", line)
        coverage[site] = _minutes(a) | _minutes(b)
        pauses[site] = _minutes(pause)
    assert len(coverage) == 6
    delays: dict[str, int] = {}
    gateways: dict[str, str] = {}
    for line in w.chat[service]:
        [(stream, gate, lag)] = re.findall(r"^(.+?) — (\w+)\. Switchover (\d+) minutes\.$", line)
        delays[gate] = int(lag)
        gateways[stream] = gate
    assert len(gateways) == len(delays) == 6
    published = _logs(w.chat[incidents])
    assert delays.keys() == published.keys()
    instructions, *updates = control["Signed corrections | 10 December"].splitlines()
    assert "Replace the entire report" in instructions
    replacements = _logs(updates)
    assert len(replacements) == 2 and replacements.keys() < published.keys()
    signed = published | replacements
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    claims: dict[int, Request] = {}
    for r in w.rows:
        firm, site = r["organization"], r["branch"]
        if firm not in terms or site not in coverage or r["owner"] != terms[firm].owner:
            continue
        if r["category"] != category or r["state"] != "pending" or not "2026-12-11" <= r["opened"] <= "2026-12-14":
            continue
        sid = r["subject_id"]
        events = [e for e in journal(domain, seed, sid) if "2026-12-01" <= e["occurred_on"] <= "2026-12-10"]
        assert 2 <= len(events) <= 40
        active = {e["event_id"]: e for e in events if e["units"] > 0}
        for e in events:
            if e["units"] < 0:
                active.pop(e["reverses_event_id"], None)
        sequence = sorted((e["occurred_on"], e["event_id"], gateways[e["workstream"]]) for e in active.values())
        main = sequence[0][2]
        backup = [gate for _, _, gate in sequence if gate != main][-1]
        claims[sid] = Request(firm, site, main, backup, r["amount"])
    assert len(claims) == 24
    assert {(c.firm, c.site) for c in claims.values()} == {(firm, site) for firm in terms for site in coverage}
    return Review(terms, coverage, pauses, delays, published, signed, claims)


def _duration(eligible: set[int], lost: set[int], reopen: int) -> int:
    episodes: list[int] = []
    gap = 0
    for minute in sorted(eligible):
        if minute not in lost:
            gap += 1
            continue
        if not episodes or gap > reopen:
            episodes.append(0)
        episodes[-1] += 1
        gap = 0
    return sorted(episodes)[ceil(0.75 * len(episodes)) - 1] if episodes else 0


def _review(
    book: Review,
    logs: Logs,
    *,
    reopen: bool = True,
    pause: bool = True,
    audit: dict[int, tuple[int, ...]] | None = None,
) -> tuple[dict[int, str], int, int, int]:
    lost: dict[int, set[int]] = {}
    hours: dict[int, set[int]] = {}
    by_firm: dict[str, Counter[int]] = defaultdict(Counter)
    for sid, c in book.claims.items():
        hours[sid] = book.coverage[c.site] - (book.pauses[c.site] if pause else set())
        lost[sid] = set()
        elapsed = 0
        for minute in range(24 * 60):
            if minute not in logs[c.main]:
                elapsed = 0
                continue
            elapsed += 1
            if minute in hours[sid] and (elapsed <= book.delays[c.main] or minute in logs[c.backup]):
                lost[sid].add(minute)
        by_firm[c.firm].update(lost[sid])

    answers: dict[int, str] = {}
    duration_only = shared_only = ties = 0
    for sid, c in book.claims.items():
        t = book.terms[c.firm]
        shared = sum(by_firm[c.firm][m] > 1 for m in lost[sid])
        duration = _duration(hours[sid], lost[sid], t.reopen if reopen else 0)
        if audit is not None:
            audit[sid] = (len(lost[sid]), c.allowance, shared, t.shared, duration, t.p75)
        excess = len(lost[sid]) - c.allowance
        over = max(duration - t.p75, shared - t.shared)
        duration_only += duration > t.p75 and shared <= t.shared
        shared_only += duration <= t.p75 and shared > t.shared
        ties += excess == 0 or over == 0
        if excess > 0:
            answers[sid] = "credit" if over <= 0 else "both"
        else:
            answers[sid] = "met" if over <= 0 else "escalate"
    return answers, duration_only, shared_only, ties


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(691, 699))
def test_service_guarantees(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"\d|#|batch|@", w.prompt.replace("15 December 2026", ""), re.I)
    assert not w.channel and w.distribution is None
    assert len(w.rows) == len({r["subject_id"] for r in w.rows}) == 60
    book = _read(w, domain, number)
    labels, duration, shared, ties = _review(book, book.signed)
    assert labels == w.expected
    assert set(labels.values()) == set(w.choices) == {"met", "credit", "both", "escalate"}
    assert min(Counter(labels.values()).values()) >= 2 and min(duration, shared) >= 3 and ties > 0
    stale, *_ = _review(book, book.published)
    strict, *_ = _review(book, book.signed, reopen=False)
    assert sum(stale[sid] != label for sid, label in labels.items()) >= 7
    assert sum(strict[sid] != label for sid, label in labels.items()) >= 2
    unpaused, *_ = _review(book, book.signed, pause=False)
    instant, *_ = _review(book._replace(delays=dict.fromkeys(book.delays, 0)), book.signed)
    assert sum(unpaused[sid] != label for sid, label in labels.items()) >= 2
    assert sum(instant[sid] != label for sid, label in labels.items()) >= 4
    pages = sum(ceil(sum(firm in row["organization"] for row in w.rows) / 40) for firm in book.terms)
    assert 2 + len(w.chat) + len(w.mail) + pages + len(book.claims) + 1 <= 40


@pytest.mark.parametrize(
    "domain, number, sid, metrics, action",
    [
        ("developer", 692, 500, (190, 130, 127, 160, 83, 45), "both"),
        ("it_support", 691, 5563, (156, 170, 145, 140, 37, 45), "escalate"),
        ("crm_outreach", 696, 5883, (133, 130, 133, 180, 66, 45), "both"),
        ("ecommerce", 697, 3933, (190, 190, 180, 180, 50, 55), "met"),
    ],
)
def test_saved_service_examples(domain: str, number: int, sid: int, metrics: tuple[int, ...], action: str) -> None:
    world = build(domain, number)
    book = _read(world, domain, number)
    audit: dict[int, tuple[int, ...]] = {}
    answers, *_ = _review(book, book.signed, audit=audit)
    assert audit[sid] == metrics
    assert answers[sid] == world.expected[sid] == action


@pytest.mark.parametrize("domain,number", [("marketing", 690), ("it_support", 699), ("unknown", 691)])
def test_invalid_review(domain: str, number: int) -> None:
    with pytest.raises(ValueError, match="Unknown service review"):
        build(domain, number)
