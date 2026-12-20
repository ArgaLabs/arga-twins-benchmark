"""Reconstruct placements from public preferences using provider-side matchings."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace
from itertools import pairwise, permutations, product
from math import prod
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_stability import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Pair = tuple[str, str]
type Filing = tuple[str, str, str]


class Offer(NamedTuple):
    sid: int
    applicant: int
    provider: int
    endorsed: bool


@dataclass
class Evidence:
    offers: dict[Filing, Offer]
    itinerary: list[str]
    prior: list[str]
    retired: set[Filing]
    posted: set[Filing]


def _read(w: World, domain: str, number: int) -> Evidence:
    title = w.prompt.split(" · ")[0]
    mail = {(m["from"], m["subject"]): m["body"] for m in w.mail}
    terms = mail["council@northstar.example", f"Signed procedure | {title}"]
    [category] = re.findall(r"every pending (.+?) entry opened 2 through 13 December 2026", terms)
    [start, end] = re.findall(r"\d{4}-\d\d-\d\d", terms)
    assert (start, end) == ("2026-11-24", "2026-12-14")
    assert "capped at four" in terms and "BOTH strictly prefer" in terms
    assert "Nonconsecutive repeats" in terms and "A tie for highest qualifies" in terms
    assert "one endorsed placement" in terms and "every ratified plan" in terms

    [tour] = w.chat["market-tour"]
    prior = tour.removesuffix(".").split(" — ")[1].split(" then ")
    correction = mail["scheduling@northstar.example", "Signed tour correction"]
    [(second, third)] = re.findall(r"Visit (.+?) before (.+?)\.", correction)
    assert len(set(prior)) == 4 and prior[1:3] == [third, second]
    itinerary = [prior[0], second, third, prior[-1]]
    contacts: dict[str, str] = {}
    support: dict[str, set[str]] = {}
    for text in w.chat["provider-directory"]:
        host, agent, services = text.split(" — ")
        contacts[agent] = host
        support[host] = set(services.split(" and "))
        assert len(support[host]) == 2
    assert len(contacts) == len(support) == 5

    preferences: dict[Filing, int] = {}
    for line in w.chat["applicant-grades"]:
        left, options = line.split(" — ")
        region, company = left.split(" / ")
        assert region in itinerary
        for entry in options.split(", "):
            host, grade = entry.rsplit(" ", 1)
            assert host in support
            preferences[region, company, host] = int(grade)
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    offers: dict[Filing, Offer] = {}
    for r in w.rows:
        if r["state"] != "pending" or r["category"] != category or r["owner"] not in contacts:
            continue
        if not "2026-12-02" <= r["opened"] <= "2026-12-13":
            continue
        host = contacts[r["owner"]]
        key = r["branch"], r["organization"], host
        if key not in preferences:
            continue
        sid = r["subject_id"]
        records = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert len(records) <= 40
        active = {e["event_id"]: (e["occurred_on"], e["event_id"], e["workstream"]) for e in records if e["units"] > 0}
        for event in records:
            if event["units"] < 0:
                active.pop(event["reverses_event_id"], None)
        qualified = bool(active) and max(active.values())[2] in support[host]
        assert key not in offers
        offers[key] = Offer(sid, preferences[key], r["amount"], qualified)
    assert len(offers) == len(preferences) == 100

    posted: set[Filing] = set()
    for line in w.chat["offer-withdrawals"]:
        region, company, host = line.removesuffix(" withdrawn.").split(" / ")
        posted.add((region, company, host))
    updates = mail["records@northstar.example", "Signed substitutions"]
    retired = posted.copy()
    for text in updates.splitlines()[1:]:
        [(r, a, b, x, y)] = re.findall(r"^(.+) — restore (.+) / (.+)\. Withdraw (.+) / (.+)\.$", text)
        retired.remove((r, a, b))
        retired.add((r, x, y))
    assert posted | retired < offers.keys()
    assert len(posted) == len(retired) == len(posted ^ retired) == 8
    return Evidence(offers, itinerary, prior, retired, posted)


class Assignment(NamedTuple):
    pairs: set[Pair]
    favorites: set[str]
    experienced: set[str]
    ids: set[int]


def _regional(e: Evidence, region: str) -> list[Assignment]:
    offers = {(a, b): offer for (r, a, b), offer in e.offers.items() if region == r and (r, a, b) not in e.retired}
    companies = sorted({a for a, _ in offers})
    hosts = sorted({b for _, b in offers})
    assert len(companies) == len(hosts) == 5 and len(offers) == 23

    # For each tentative pairing collect the offers on which that party
    # would leave. A challenge needs both parties to choose the same offer.
    company_wants: dict[Pair, set[Pair]] = {}
    provider_wants: dict[Pair, set[Pair]] = {}
    provider_grade = {key: min(v.provider + v.endorsed, 4) for key, v in offers.items()}
    for (a, b), value in offers.items():
        company_wants[a, b] = {p for p, v in offers.items() if p[0] == a and v.applicant > value.applicant}
        provider_wants[a, b] = {p for p, n in provider_grade.items() if p[1] == b and n > provider_grade[a, b]}

    stable: list[Assignment] = []
    for applicants in permutations(companies):
        paired = set(zip(applicants, hosts, strict=True))
        if not paired <= offers.keys():
            continue
        leaving = {p for slot in paired for p in company_wants[slot]}
        inviting = {p for slot in paired for p in provider_wants[slot]}
        if leaving.isdisjoint(inviting):
            favorites = {p[0] for p in paired if not company_wants[p]}
            experienced = {p[1] for p in paired if offers[p].endorsed}
            stable.append(Assignment(paired, favorites, experienced, {offers[p].sid for p in paired}))
    return stable


def _plans(tour: list[str], alternatives: dict[str, list[Assignment]]) -> list[set[int]]:
    plans: list[set[int]] = []
    for route in product(*(alternatives[region] for region in tour)):
        if any(a.pairs & b.pairs for a, b in pairwise(route)):
            continue
        if len({firm for s in route for firm in s.favorites}) < 5:
            continue
        if len({host for s in route for host in s.experienced}) < 5:
            continue
        plans.append({sid for s in route for sid in s.ids})
    return plans


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(427, 435))
def test_national_ratification(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"[#@\d]|batch", w.prompt.replace("15 December 2026", ""))
    assert all(r["organization"] not in w.prompt for r in w.rows)
    dossier = _read(replace(w, expected={}, choices=()), domain, number)
    alternatives = {r: _regional(dossier, r) for r in dossier.itinerary}
    assert min(map(len, alternatives.values())) >= 3
    assert prod(map(len, alternatives.values())) >= 3000
    plans = _plans(dossier.itinerary, alternatives)
    assert 5 <= len(plans) <= 80 and all(len(p) == 20 for p in plans)
    frequency = Counter(sid for plan in plans for sid in plan)
    expected: dict[int, str] = {}
    for pair, offer in dossier.offers.items():
        if pair in dossier.retired:
            expected[offer.sid] = "withdrawn"
        elif frequency[offer.sid] == len(plans):
            expected[offer.sid] = "certain"
        elif frequency[offer.sid]:
            expected[offer.sid] = "possible"
        else:
            expected[offer.sid] = "excluded"
    assert expected == w.expected and set(expected.values()) == set(w.choices)
    assert w.distribution is None
    guaranteed = set[int].intersection(*plans)
    regional = {sid for group in alternatives.values() for sid in set[int].intersection(*(s.ids for s in group))}
    assert len(guaranteed - regional) >= 2
    old = _plans(dossier.prior, alternatives)
    assert not old or (set[int].union(*old), set[int].intersection(*old)) != (set[int].union(*plans), guaranteed)
    pages = Counter(r["organization"].split()[0] for r in w.rows)
    searches = sum((n + 39) // 40 for n in pages.values())
    assert 3 + len(w.mail) + len(w.chat) + len(expected) + searches <= 125


@pytest.mark.parametrize("number", (426, 435, True))
def test_placement_range(number: int) -> None:
    with pytest.raises(ValueError, match="Placement audits"):
        build("developer", number)
