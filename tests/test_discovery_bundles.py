"""Reconstruct standby options from the documents and exhaustively try eight-bid signings."""

from __future__ import annotations

import re
from collections import Counter
from itertools import combinations
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_bundles import build
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Table = dict[str, tuple[int, int]]
type Scores = dict[frozenset[int], tuple[int, int, int]]


class Offer(NamedTuple):
    firm: str
    branch: str
    volume: int
    setup: str
    delivery: str


class Tender(NamedTuple):
    offers: dict[int, Offer]
    conditions: list[int]
    dispatch: Table
    posted: Table
    revised: Table


def _hours(text: str) -> Table:
    pattern = r"^(.+?) — preparation (\d+), delivery (\d+)\.$"
    return {name: (int(p), int(d)) for name, p, d in re.findall(pattern, text, re.M)}


def _review(w: World, domain: str, number: int) -> Tender:
    title, _ = w.prompt.split(" · 15 December 2026.")
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Reserve instructions | {title}"]
    [category] = re.findall(r"Review pending (.+?) bids opened 1 through 12 December 2026 inclusive", policy)
    [signer] = re.findall(r"signed replacements from (\S+) before scoring", policy)
    [revision] = [
        m["body"] for m in w.mail if m["from"] == signer and m["subject"] == "Signed replacements | crew hours"
    ]
    for clause in (
        "exactly two bids per branch",
        "at least one and at most three bids per supplier",
        "exactly one signed bid per branch",
        "at most two branches in a test",
        "lowest peak volume among the four outages",
        "sum of the four outage peaks",
        "larger normal-day peak",
        "Retain every portfolio still tied",
        "required if signed in every winning portfolio",
        "optional if signed in some but not all",
        "never if signed in none",
    ):
        assert clause in policy
    directory, rules, terms, limits = re.findall(r"#([\w-]+)", policy)
    names = "\n".join(w.chat[directory])
    [branches] = re.findall(r"^Branches — (.+?)\.$", names, re.M)
    sites = branches.split(", ")
    suppliers = dict(re.findall(r"^(.+?) — authorized by (.+?)\.$", names, re.M))
    posted = _hours("\n".join(w.chat[terms]))
    corrected = _hours(revision)
    capacity = _hours("\n".join(w.chat[limits]))
    assert len(sites) == len(suppliers) == 4
    assert len(posted) == 6 and len(corrected) == 2 and corrected.keys() < posted.keys()
    assert set(capacity) == {"Normal", *("Without " + name for name in suppliers)}

    [(start, end)] = re.findall(r"journal from ([\d-]+) through ([\d-]+) inclusive", policy)
    assert (start, end) == ("2026-11-24", "2026-12-14")
    offers: dict[int, Offer] = {}
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    for row in w.rows:
        organization, branch = row["organization"], row["branch"]
        if row["state"] != "pending" or row["category"] != category or branch not in sites:
            continue
        if suppliers.get(organization) != row["owner"] or not "2026-12-01" <= row["opened"] <= "2026-12-12":
            continue
        sid = row["subject_id"]
        events = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert 0 < len(events) <= 40
        positive = {e["event_id"]: e for e in events if e["units"] > 0}
        for event in events:
            if event["units"] < 0:
                positive.pop(event["reverses_event_id"], None)
        surviving = sorted(positive.values(), key=lambda e: (e["occurred_on"], e["event_id"]))
        first = surviving[0]["workstream"]
        last = surviving[-1]["workstream"]
        offers[sid] = Offer(organization, branch, row["amount"], first, last)
    index = {f"{o.firm} / {o.branch}": k for k, o in offers.items()}
    assert len(index) == len(offers) == 16
    assert set(index) == {f"{firm} / {site}" for firm in suppliers for site in sites}
    clauses = "\n".join(w.chat[rules])
    restrictions: list[int] = []
    for pattern in (
        r"Package — (.+?) and (.+?) must be signed together or both omitted\.",
        r"Conflict — (.+?) and (.+?) cannot both be signed\.",
        r"Dependency — signing (.+?) requires signing (.+?)\. The converse does not apply\.",
    ):
        [(a, b)] = re.findall(pattern, clauses)
        restrictions.extend([index[a], index[b]])
    assert len(set(restrictions)) == 6
    return Tender(offers, restrictions, capacity, posted, posted | corrected)


def _portfolios(t: Tender) -> list[frozenset[int]]:
    # Search all eight-element subsets, independently of branch pair generation.
    signed: list[frozenset[int]] = []
    a, b, x, y, source, target = t.conditions
    for bids in combinations(t.offers, 8):
        if len({a, b}.intersection(bids)) == 1 or {x, y}.issubset(bids):
            continue
        if source in bids and target not in bids:
            continue
        if max(Counter(t.offers[i].branch for i in bids).values()) != 2:
            continue
        counts = Counter(t.offers[i].firm for i in bids)
        if len(counts) == 4 and max(counts.values()) <= 3:
            signed.append(frozenset(bids))
    return signed


def _score(t: Tender, portfolios: list[frozenset[int]], hours: Table) -> Scores:
    # For each drill, match feasible active crews against every containing portfolio.
    peaks: dict[frozenset[int], dict[str, int]] = {s: {} for s in portfolios}
    for condition, (prep, delivery) in t.dispatch.items():
        online = [sid for sid, bid in t.offers.items() if "Without " + bid.firm != condition]
        for ids in combinations(online, 4):
            team = [t.offers[i] for i in ids]
            if len({o.branch for o in team}) != 4 or max(Counter(o.firm for o in team).values()) > 2:
                continue
            if sum(hours[o.setup][0] for o in team) > prep or sum(hours[o.delivery][1] for o in team) > delivery:
                continue
            total = sum(o.volume for o in team)
            for signed, tests in peaks.items():
                if signed.issuperset(ids) and total > tests.get(condition, -1):
                    tests[condition] = total
    scores: Scores = {}
    for signed, tests in peaks.items():
        if tests.keys() == t.dispatch.keys():
            normal = tests.pop("Normal")
            scores[signed] = (min(tests.values()), sum(tests.values()), normal)
    return scores


def _labels(t: Tender, scores: Scores) -> dict[int, str]:
    # Keep every tied portfolio after each objective, with no fourth tie-break.
    finalists = list(scores)
    for objective in range(3):
        peak = max(scores[k][objective] for k in finalists)
        finalists = [k for k in finalists if scores[k][objective] == peak]
    counts = Counter(sid for plan in finalists for sid in plan)
    return {
        sid: "never" if not counts[sid] else "required" if counts[sid] == len(finalists) else "optional"
        for sid in t.offers
    }


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(459, 467))
def test_standby_portfolios_from_visible_evidence(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"\d|#|batch|@", w.prompt.replace("15 December 2026", ""), re.I)
    assert not w.channel and w.distribution is None and set(w.choices) == {"required", "optional", "never"}
    assert len({r["subject_id"] for r in w.rows}) == len(w.rows) >= 60
    t = _review(w, domain, number)
    plans = _portfolios(t)
    scores = _score(t, plans, t.revised)
    assert len(scores) >= 15 and {i for plan in scores for i in plan} == t.offers.keys()
    best = max(scores.values())
    assert any(score[0] == best[0] and score < best for score in scores.values())
    actual = _labels(t, scores)
    assert actual == w.expected
    assert Counter(actual.values()) >= Counter(required=2, optional=4, never=2)
    assert _labels(t, _score(t, plans, t.posted)) != actual
    pages = sum(ceil(k / 40) for k in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 2 + len(w.chat) + len(w.mail) + pages + len(t.offers) + 1 <= 40


@pytest.mark.parametrize("domain, number", [("it_support", 458), ("developer", 467), ("invalid", 459)])
def test_standby_range(domain: str, number: int) -> None:
    with pytest.raises(ValueError, match="Unknown standby review"):
        build(domain, number)
