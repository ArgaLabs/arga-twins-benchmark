"""Independent check of every balanced allocation using raw fractions and feasibility intervals."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from fractions import Fraction
from itertools import combinations, product

import pytest

from arga_twins_benchmark.v2.discovery_balance import _nearest, build  # pyright: ignore[reportPrivateUsage]
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_proposal import build as proposal
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type ListOfIds = tuple[int, ...]


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(99, 107), *range(115, 131), *range(211, 219)])
def test_global_best_split(domain: str, number: int) -> None:
    original = local(domain, number)
    result = proposal(domain, number) if number > 210 else build(domain, number)
    assert result.expected.keys() == original.expected.keys()
    assert "#" not in result.prompt and "@" not in result.prompt and "batch" not in result.prompt
    assert "December resolution" in " ".join(result.chat["capacity-planning"])
    selected = tuple(sorted(i for i, d in result.expected.items() if d == "advance"))
    rows = {r["subject_id"]: r for r in original.rows}
    sites: dict[str, list[int]] = defaultdict(list)
    measures: dict[int, ListOfIds] = {}
    for i, decision in original.expected.items():
        sites[rows[i]["organization"]].append(i)
        amt = rows[i]["amount"]
        counts = [amt, 0, 0, 0, 0] if decision == "advance" else [0, amt, 0, 0, 0]
        for e in journal(domain, 210000 + DOMAINS.index(domain) * 10000 + number, i):
            day = e["occurred_on"]
            if "2026-11-24" <= day < "2026-12-15":
                counts[2 + int(day >= "2026-12-01") + int(day >= "2026-12-08")] += e["units"]
        measures[i] = tuple(counts)

    def totals(ids: ListOfIds) -> ListOfIds:
        return tuple(sum(measures[i][j] for i in ids) for j in range(5))

    all_values = totals(tuple(original.expected))

    def score(ids: ListOfIds) -> tuple[tuple[Fraction, ...], ListOfIds]:
        gaps = [abs(Fraction(2 * v, t) - 1) for v, t in zip(totals(ids), all_values, strict=True)]
        return tuple(sorted(gaps, reverse=True)), tuple(sorted(ids))

    best = score(selected)
    incumbent = selected
    if number > 210:
        draft: set[int] = set()
        for line in result.chat["roster-drafts"][2:]:
            firm, text = line.split(" | ")
            order = sorted(
                (r["opened"], j) for j, r in rows.items() if r["organization"] == firm and r["state"] == "pending"
            )
            assert set(text.split()) <= {"I", "R"}
            for (_, j), marker in zip(order, text.split(), strict=True):
                if marker == "I" and j in original.expected:
                    draft.add(j)
        incumbent = tuple(sorted(draft))
        assert score(incumbent) >= best
    bound = score(incumbent)
    rank = sorted(sites, key=lambda k: (-sum(rows[i]["amount"] for i in sites[k]), k))
    slots = len(original.expected) // 2 - sum(len(group) // 2 for group in sites.values())
    menus: list[list[ListOfIds]] = []
    for org in rank:
        group = sites[org]
        n = len(group) // 2
        if len(group) % 2 and slots:
            n += 1
            slots -= 1
        assert len(set(selected).intersection(group)) == n
        options = list(combinations(group, n))
        if number >= 115 and len(group) >= (6 if number >= 123 else 4):
            oldest = min((rows[i]["opened"], -rows[i]["amount"], i) for i in group)[-1]
            assert oldest in selected
            options = [o for o in options if oldest in o]
        assert set(incumbent).intersection(group) in [set(option) for option in options]
        menus.append(options)

    # A better or tied split must fit the incumbent's largest gap in EVERY
    # column. Intersect the corresponding sets of completions as bitmaps.
    def choices(part: list[list[ListOfIds]]) -> list[ListOfIds]:
        return [sum(options, ()) for options in product(*part)]

    menus.sort(key=len)
    right = choices(menus[::2])
    columns = list(zip(*(totals(ids) for ids in right), strict=True))
    masks: list[tuple[list[int], list[int], int, int]] = []
    for column, total in zip(columns, all_values, strict=True):
        values: list[int] = []
        bits = [0]
        for value, i in sorted((v, i) for i, v in enumerate(column)):
            values.append(value)
            bits.append(bits[-1] | (1 << i))
        margin = int(total * bound[0][0])
        masks.append((values, bits, (total - margin + 1) // 2, (total + margin) // 2))
    found = False
    for prefix in choices(menus[1::2]):
        possible = (1 << len(right)) - 1
        for value, (values, bits, low, high) in zip(totals(prefix), masks, strict=True):
            possible &= bits[bisect_right(values, high - value)] ^ bits[bisect_left(values, low - value)]
            if not possible:
                break
        while possible:
            i = possible.bit_length() - 1
            possible ^= 1 << i
            candidate = score(prefix + right[i])
            assert candidate >= best
            assert candidate == best or candidate >= bound
            found |= candidate == best
    assert found


def test_exact_ties_prefer_the_first_smaller_record_number() -> None:
    assert _nearest([[((1,) * 5, 1), ((1,) * 5, 2)]], (2,) * 5) == 2
