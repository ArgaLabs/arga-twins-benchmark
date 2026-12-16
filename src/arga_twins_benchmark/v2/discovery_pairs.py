"""Exact pair-preference optimization with a fixed release quota per firm."""

from __future__ import annotations

from collections import defaultdict
from itertools import combinations

type Link = tuple[int, int, bool, int]


def solve(firm: dict[int, str], local: set[int], amounts: dict[int, int], links: list[Link]) -> set[int]:
    """Branch on whole firms, keeping only options that already meet their quotas."""
    groups: dict[str, list[int]] = defaultdict(list)
    for sid in sorted(firm):
        groups[firm[sid]].append(sid)
    odd = [name for name, members in groups.items() if len(members) % 2]
    odd.sort(key=lambda name: (-sum(amounts[s] for s in groups[name]), name))
    extra = set(odd[: len(odd) // 2])
    choices = {
        name: list(combinations(members, len(members) // 2 + (name in extra))) for name, members in groups.items()
    }
    # Branch on smaller groups first. Large groups retain all options until
    # the choices made by their neighbors have narrowed the search.
    names = sorted(groups, key=lambda name: (len(choices[name]), name))
    order = {name: i for i, name in enumerate(names)}

    # Score relative to perfect agreement. One lost point outweighs every
    # possible difference in total amount. Below the amount, the highest bit
    # belongs to the smallest ID, so the first differing ID breaks ties.
    bit = {sid: 1 << i for i, sid in enumerate(sorted(firm, reverse=True))}
    unit = 1 << len(firm)
    point = (1 + sum(abs(amounts[s]) for s in firm)) * unit
    plans = [[sum(bit[s] for s in option) for option in choices[name]] for name in names]

    by_pair: dict[tuple[int, int], list[Link]] = defaultdict(list)
    for a, b, together, weight in links:
        if weight < 0:
            raise ValueError("Pair weights must be nonnegative")
        i, j = order[firm[a]], order[firm[b]]
        if i > j:
            i, j, a, b = j, i, b, a
        by_pair[i, j].append((bit[a], bit[b], together, weight))

    def penalty(a: int, b: int, terms: list[Link]) -> int:
        return point * sum(w for x, y, same, w in terms if (bool(x & a) == bool(y & b)) != same)

    scores: list[list[int]] = []
    for i, name in enumerate(names):
        preferred = sum(bit[s] for s in groups[name] if s in local)
        scores.append(
            [
                mask
                + unit * sum(amounts[s] for s in option)
                - 3 * point * (mask ^ preferred).bit_count()
                - penalty(mask, mask, by_pair[i, i])
                for mask, option in zip(plans[i], choices[name], strict=True)
            ]
        )

    # Charge each cross-firm link once, when its first endpoint becomes fixed.
    # Each matrix maps a pair of option indices to their combined lost points.
    losses = {
        (i, j): [[penalty(a, b, terms) for b in plans[j]] for a in plans[i]]
        for (i, j), terms in by_pair.items()
        if i != j
    }
    best: int | None = None

    def visit(i: int, available: list[list[int]], current: int) -> None:
        nonlocal best
        if not available:
            best = current if best is None else max(best, current)
            return
        values, *rest = available
        # Independent maxima ignore only nonnegative losses between undecided
        # firms. Even the best continuation cannot exceed this upper bound.
        upper = current + sum(map(max, rest))
        for option in sorted(range(len(values)), key=values.__getitem__, reverse=True):
            if best is not None and upper + values[option] <= best:
                break
            following = rest.copy()
            for k, remaining in enumerate(rest):
                if matrix := losses.get((i, i + k + 1)):
                    following[k] = [a - b for a, b in zip(remaining, matrix[option], strict=True)]
            visit(i + 1, following, current + values[option])

    visit(0, scores, 0)
    assert best is not None
    # The per-firm masks are disjoint. All other terms are multiples of unit.
    return {s for s in firm if best & bit[s]}
