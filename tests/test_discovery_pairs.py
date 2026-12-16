"""Cross-check pair allocation against direct enumeration, including both tie breakers."""

import random
from collections import Counter
from itertools import combinations

import pytest

from arga_twins_benchmark.v2.discovery_evidence import build
from arga_twins_benchmark.v2.discovery_pairs import Link, solve
from arga_twins_benchmark.v2.selection import DOMAINS


def _quotas(firm: dict[int, str], amounts: dict[int, int]) -> Counter[str]:
    sizes = Counter(firm.values())
    totals: Counter[str] = Counter()
    for sid, name in firm.items():
        totals[name] += amounts[sid]
    quotas = Counter({name: size // 2 for name, size in sizes.items()})
    remaining = len(firm) // 2 - quotas.total()
    order = sorted(sizes, key=lambda name: (-totals[name], name))
    quotas.update([name for name in order if sizes[name] % 2][:remaining])
    return quotas


def _rank(picked: set[int], local: set[int], amounts: dict[int, int], links: list[Link]) -> tuple[int, int, list[int]]:
    points = 3 * sum((s in picked) == (s in local) for s in amounts)
    for a, b, together, weight in links:
        selected = int(a in picked) + int(b in picked)
        if (selected != 1) == together:
            points += weight
    return -points, -sum(amounts[s] for s in picked), sorted(picked)


def test_small_graphs_against_every_possible_release() -> None:
    rng = random.Random(211)
    for size in range(1, 14):
        for _ in range(8):
            subjects = rng.sample(range(1, 10_001), size)
            firm = {s: rng.choice("ABCDE") for s in subjects}
            local = {s for s in subjects if rng.choice((False, True))}
            amounts = {s: rng.randint(1, 6) for s in subjects}
            links = [
                (s, rng.choice(subjects), rng.choice((False, True)), rng.randint(4, 12))
                for s in subjects
                for _ in range(2)
            ]
            quotas = _quotas(firm, amounts)
            released = (
                set(ids) for ids in combinations(subjects, size // 2) if Counter(firm[s] for s in ids) == quotas
            )
            optimum = min(released, key=lambda ids: _rank(ids, local, amounts, links))
            assert solve(firm, local, amounts, links) == optimum


def test_extra_places_go_by_total_eligible_amount_then_firm_name() -> None:
    firms = {1: "C", 2: "B", 3: "A", 4: "Z", 5: "D", 6: "D", 7: "D"}
    amounts = {1: 6, 2: 6, 3: 6, 4: 1, 5: 2, 6: 3, 7: 2}
    # D has the highest total and A wins the tie for the second extra place.
    assert solve(firms, {1, 2, 4}, amounts, []) == {3, 5, 6}


def test_repeated_and_opposing_preferences_preserve_point_priority() -> None:
    firms = {2: "A", 11: "A", 9: "B", 10: "B"}
    amounts = {2: 10**20, 11: 1, 9: 1, 10: 10**20}
    links = [(2, 9, True, 12), (9, 2, False, 11)]
    # Even a one point margin overrides the combined amounts. Of the two
    # equal-value joint dispositions, the one containing 2 wins on numeric IDs.
    assert solve(firms, set(), amounts, links) == {2, 9}
    links.append((9, 2, False, 11))
    assert solve(firms, set(), amounts, links) == {2, 10}
    assert solve(firms, {11, 9}, amounts, links) == {11, 9}


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(107, 115))
def test_full_size_graphs_are_feasible_and_resist_every_single_swap(domain: str, number: int) -> None:
    w = build(domain, number)
    records = [r for r in w.rows if r["subject_id"] in w.expected]
    firms = {r["subject_id"]: r["organization"] for r in records}
    amounts = {r["subject_id"]: r["amount"] for r in records}
    local = {s for s, decision in w.expected.items() if decision == "advance"}
    rng = random.Random(domain + str(number))
    links = [
        (s, rng.choice([i for i in firms if firms[i] != firms[s]]), bool(rng.getrandbits(1)), rng.randint(4, 12))
        for s in sorted(firms)
        for _ in range(2)
    ]
    winners = solve(firms, local, amounts, links)
    assert Counter(firms[s] for s in winners) == _quotas(firms, amounts)
    rank = _rank(winners, local, amounts, links)
    for a in winners:
        for b in firms.keys() - winners:
            if firms[a] == firms[b]:
                assert rank < _rank(winners ^ {a, b}, local, amounts, links)
