"""Solve the continuity board's published rules by grouping full plans by their scores.

One bit represents a complete assignment of six sponsors. This checks the
production solver's choice without sharing its scoring or search code.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable
from itertools import combinations
from math import prod
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_continuity import build
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_handover import organization_prefixes
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Site = tuple[str, str]


class Bid(NamedTuple):
    organization: str
    amount: int
    carrier: str
    region: str
    supported: set[str]
    recommended: bool


class Board(NamedTuple):
    bids: dict[int, Bid]
    duties: dict[Site, tuple[str, str]]
    weights: dict[Site, int]
    outages: list[set[str]]


def _read(w: World, base: World, domain: str, seed: int) -> Board:
    [letter] = [m["body"] for m in w.mail if m["from"] == "resilience@northstar.example"]
    assert "exactly six eligible requests" in letter and "at most two per carrier" in letter
    assert "2026-11-24 through 2026-12-14" in letter and "15 units" in letter
    assert "different carriers AND different regions" in letter
    assert "#continuity-desk" in letter and "#service-readiness" in letter
    carriers: dict[Site, str] = {}
    duties: dict[Site, tuple[str, str]] = {}
    for line in w.chat["continuity-desk"]:
        if " uses " in line:
            location, service = line.split(" uses ")
            firm, branch = location.split(" / ")
            carrier, jobs = service.removesuffix(".").split(". Duties are ")
            first, second = jobs.split(" and ")
            assert first != second and (firm, branch) not in carriers
            carriers[firm, branch] = carrier
            duties[firm, branch] = first, second
    outages: list[set[str]] = []
    floors: dict[str, int] = {}
    for line in w.chat["service-readiness"]:
        if line.startswith("December minimum for "):
            work, minimum = line.removeprefix("December minimum for ").split(" is ")
            floors[work] = int(minimum.split()[0])
        elif line.startswith("Final outage."):
            names = line.removesuffix(".").removeprefix("Final outage. ")
            a, b = names.removeprefix("Carrier ").removeprefix("Regions ").split(" and ")
            outages.append({a, b.removeprefix("region ")})
    assert len(floors) == 6 and len(outages) == 8 and all(len(x) == 2 for x in outages)

    bids: dict[int, Bid] = {}
    weights: dict[Site, int] = {}
    for row in w.rows:
        sid = row["subject_id"]
        if sid not in base.expected:
            continue
        site = row["organization"], row["branch"]
        endorsed = base.expected[sid] == "advance"
        weights[site] = weights.get(site, 1) + int(not endorsed)
        postings = [e for e in journal(domain, seed, sid) if "2026-11-24" <= e["occurred_on"] <= "2026-12-14"]
        [region] = {e["region"] for e in postings}
        originals = {e["event_id"]: e for e in postings if not e["reverses_event_id"]}
        for event in postings:
            originals.pop(event["reverses_event_id"], None)
        credentials = {
            stream
            for stream, floor in floors.items()
            if sum(e["units"] for e in originals.values() if e["workstream"] == stream)
            >= floor + (0 if endorsed else 15)
        }
        bids[sid] = Bid(site[0], row["amount"], carriers[site], region, credentials, endorsed)
    return Board(bids, duties, weights, outages)


def _totals(plans: int, additions: Iterable[tuple[int, int]]) -> dict[int, int]:
    """Separate plans by the total of all increments that apply to them."""
    totals = {0: plans}
    for value, applies in additions:
        if not applies:
            continue
        updated: dict[int, int] = defaultdict(int)
        for score, candidates in totals.items():
            included = candidates & applies
            if included:
                updated[score + value] |= included
            if candidates != included:
                updated[score] |= candidates ^ included
        totals = updated
    return totals


def _all_plans(bids: dict[int, Bid]) -> tuple[int, dict[int, int]]:
    firms: dict[str, list[int]] = defaultdict(list)
    for sid, bid in bids.items():
        firms[bid.organization].append(sid)
    # Each choice of six firms contributes a Cartesian product. An individual
    # bid repeats at a fixed stride throughout that product.
    count = 0
    membership: dict[int, int] = defaultdict(int)
    for group in combinations(firms.values(), 6):
        size = prod(map(len, group))
        stride = 1
        for choices in group:
            period = stride * len(choices)
            visits = int((("0" * (period - stride)) + "1" * stride) * (size // period), 2)
            for i, sid in enumerate(choices):
                membership[sid] |= visits << (count + stride * i)
            stride = period
        count += size
    plans = (1 << count) - 1
    for carrier in {b.carrier for b in bids.values()}:
        loads = _totals(plans, ((1, membership[s]) for s, b in bids.items() if b.carrier == carrier))
        plans = sum(mask for k, mask in loads.items() if k <= 2)
    return plans, membership


def _drill(board: Board, plans: int, members: dict[int, int], closed: set[str]) -> dict[int, int]:
    available: dict[str, list[int]] = defaultdict(list)
    for sid, bid in board.bids.items():
        if bid.carrier not in closed and bid.region not in closed:
            for work in bid.supported:
                available[work].append(sid)
    increments: list[tuple[int, int]] = []
    for site, weight in board.weights.items():
        left, right = (available[job] for job in board.duties[site])
        for side in (left, right):
            present = 0
            for sid in side:
                present |= members[sid]
            increments.append((weight, present))
        independent = 0
        for a in left:
            for b in right:
                x, y = board.bids[a], board.bids[b]
                if x.region != y.region and x.carrier != y.carrier:
                    independent |= members[a] & members[b]
        increments.append((2 * weight, independent))
    return _totals(plans, increments)


def _winner(board: Board) -> set[int]:
    plans, members = _all_plans(board.bids)
    assert plans.bit_count() > 20_000
    drills = [_drill(board, plans, members, closed) for closed in board.outages]
    # Comparing sorted totals is equivalent to minimizing the frequency
    # of the lowest score, then the next lowest and so on.
    for value in sorted({points for d in drills for points in d}):
        counts = _totals(plans, ((1, d.get(value, 0)) for d in drills))
        plans = counts[min(counts)]
        if plans.bit_count() == 1:
            break
    if plans.bit_count() > 1:
        normal = _drill(board, plans, members, set())
        plans = normal[max(normal)]
        approvals = _totals(plans, ((1, members[s]) for s, bid in board.bids.items() if bid.recommended))
        plans = approvals[max(approvals)]
        spend = _totals(plans, ((bid.amount, members[s]) for s, bid in board.bids.items()))
        plans = spend[min(spend)]
    for sid in sorted(members):
        if members[sid] & plans:
            plans &= members[sid]
    assert plans.bit_count() == 1
    return {s for s, mask in members.items() if mask & plans}


def _greedy(board: Board) -> set[int]:
    """Use the same priorities but commit the best next sponsor irrevocably."""

    def score(chosen: set[int]) -> tuple[list[int], int, int, int, list[int]]:
        team = [board.bids[s] for s in chosen]
        scores: list[int] = []
        for closed in [*board.outages, set[str]()]:
            live = [s for s in team if s.carrier not in closed and s.region not in closed]
            total = 0
            for site, weight in board.weights.items():
                left, right = ([s for s in live if task in s.supported] for task in board.duties[site])
                distinct = any(x.carrier != y.carrier and x.region != y.region for x in left for y in right)
                total += weight * (bool(left) + bool(right) + 2 * distinct)
            scores.append(total)
        return (
            sorted(scores[:-1]),
            scores[-1],
            sum(b.recommended for b in team),
            -sum(b.amount for b in team),
            [-s for s in sorted(chosen)],
        )

    chosen: set[int] = set()
    for _ in range(6):
        firms = {board.bids[s].organization for s in chosen}
        loads = Counter(board.bids[s].carrier for s in chosen)
        options = [
            chosen | {sid}
            for sid, bid in board.bids.items()
            if bid.organization not in firms and loads[bid.carrier] < 2
        ]
        if not options:
            break
        chosen = max(options, key=score)
    return chosen


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(91, 99))
def test_continuity_plan(domain: str, number: int) -> None:
    w, base = build(domain, number), local(domain, number)
    assert w.rows == base.rows and w.expected.keys() == base.expected.keys()
    assert "batch" not in w.prompt.lower() and w.channel not in w.prompt
    assert not any(str(sid) in w.prompt.replace("15 December 2026", "") for sid in w.expected)
    assert len(w.mail) <= 80 and max(map(len, w.chat.values())) <= 180
    pages = sum((sum(term in row["organization"] for row in w.rows) + 39) // 40 for term in organization_prefixes(w))
    assert 4 + len(w.mail) + len(w.chat) + pages + len(w.expected) <= 135
    seed = 200000 + 10000 * (1 + DOMAINS.index(domain)) + number
    board = _read(w, base, domain, seed)
    winners = _winner(board)
    assert w.expected == {sid: "advance" if sid in winners else "review" for sid in base.expected}
    assert winners != _greedy(board)
    assert winners != _winner(board._replace(outages=[]))


@pytest.mark.parametrize("number", [90, 99, True])
def test_continuity_range(number: int) -> None:
    with pytest.raises(ValueError, match="91 through 98"):
        build("developer", number)
