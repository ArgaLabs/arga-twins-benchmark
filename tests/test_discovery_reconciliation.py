"""Reconcile actual mail and Slack totals without using the generator's solver.

The two local queues have independent register amount controls. Match those
first, then join the remaining count and three signed activity totals. All
columns stay separate and duplicate subtotal vectors retain every selection.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator
from datetime import date

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_reconciliation import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

# Register amount, count, and the three signed week totals.
type Line = tuple[int, int, int, int, int]
# Count and three signed week totals, followed by a within-queue selection mask.
type Match = tuple[int, int, int, int, int]


def _subtotals(lines: list[Line]) -> list[Line]:
    # Position in this list is the subset mask. Adding the next record
    # produces the upper half without disturbing any previous selection.
    totals: list[Line] = [(0, 0, 0, 0, 0)]
    for amount, count, x, y, z in lines:
        totals.extend([(a + amount, n + count, u + x, v + y, w + z) for a, n, u, v, w in totals])
    return totals


def _amount_matches(lines: list[Line], amount: int) -> Iterator[Match]:
    split = len(lines) // 2
    by_amount: dict[int, list[Match]] = defaultdict(list)
    for mask, (a, n, u, v, w) in enumerate(_subtotals(lines[:split])):
        by_amount[a].append((n, u, v, w, mask))
    for mask, (b, m, x, y, z) in enumerate(_subtotals(lines[split:])):
        for n, u, v, w, other in by_amount.get(amount - b, []):
            yield n + m, u + x, v + y, w + z, other | (mask << split)


def _controls(world: World) -> tuple[int, int, int, int, int, int]:
    [message] = [
        m["body"]
        for m in world.mail
        if m["subject"] == f"Release reconciliation | {world.title}" and m["from"] == "control@northstar.example"
    ]
    [(count, advance, review)] = re.findall(
        r"Records ([+-]?\d+)\. Local advance amount ([+-]?\d+)\. Local review amount ([+-]?\d+)\.", message
    )
    prefix = f"Confirmed for {world.title}. Weekly activity "
    [confirmed] = [post.removeprefix(prefix) for post in world.chat["ledger-close"] if post.startswith(prefix)]
    [(first, second, third)] = re.findall(r"^([+-]?\d+), ([+-]?\d+), ([+-]?\d+)\.", confirmed)
    return int(count), int(advance), int(review), int(first), int(second), int(third)


def _line(domain: str, seed: int, sid: int, amount: int) -> Line:
    weeks = [0, 0, 0]
    for event in journal(domain, seed, sid):
        age = (date.fromisoformat(event["occurred_on"]) - date(2026, 11, 24)).days
        if 0 <= age < 21:
            # A reversal belongs to its own week, even for an older original.
            weeks[age // 7] += event["units"]
    return amount, 1, weeks[0], weeks[1], weeks[2]


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(75, 83))
def test_unique_release(domain: str, number: int) -> None:
    before = local(domain, number)
    world = build(domain, number)
    count, advance, review, x, y, z = _controls(world)
    seed = 200000 + (1 + DOMAINS.index(domain)) * 10000 + number
    register = {r["subject_id"]: r for r in world.rows}
    assert all(register[row["subject_id"]] == row for row in before.rows if row["subject_id"] in before.expected)
    subjects = {key: [i for i, v in before.expected.items() if v == key] for key in ("advance", "review")}
    targets = {"advance": advance, "review": review}
    small, large = sorted(subjects, key=lambda k: len(subjects[k]))

    def possible(queue: str) -> Iterator[Match]:
        lines = [_line(domain, seed, i, register[i]["amount"]) for i in subjects[queue]]
        return _amount_matches(lines, targets[queue])

    needed: dict[tuple[int, int, int, int], list[int]] = defaultdict(list)
    for n, u, v, w, mask in possible(small):
        needed[count - n, x - u, y - v, z - w].append(mask)
    # Unpacking exactly one pair rules out both missing and ambiguous results.
    [(left, right)] = [
        (candidate, mask) for n, u, v, w, mask in possible(large) for candidate in needed.get((n, u, v, w), [])
    ]
    released = {
        sid
        for queue, mask in ((small, left), (large, right))
        for index, sid in enumerate(subjects[queue])
        if mask & (1 << index)
    }
    assert len(released) == count
    assert world.expected == {i: "advance" if i in released else "review" for i in before.expected}


def test_alternative_records_with_identical_controls_are_distinct() -> None:
    duplicates: list[Line] = [(40, 1, -3, 5, 7), (40, 1, -3, 5, 7), (60, 1, 3, -5, -7)]
    assert sorted(_amount_matches(duplicates, 100)) == [(2, 0, 0, 0, 5), (2, 0, 0, 0, 6)]
    assert list(_amount_matches(duplicates, 0)) == [(0, 0, 0, 0, 0)]
