"""Split authorized work between immediate service and the next review desk.

Each firm has its own seat entitlement. The work council wants neither desk
to inherit most of any workload, including local exceptions. All five gaps
are compared exactly, with no per-site rounding of amounts or activity.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import replace
from itertools import combinations
from math import lcm

from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_reconciliation import _contributions  # pyright: ignore[reportPrivateUsage]
from .selection import DOMAINS

type Vector = tuple[int, ...]
type Options = list[tuple[Vector, int]]


def _nearest(groups: list[Options], totals: Vector, *, exclude: int | None = None) -> int:
    """Join all legal plans, skipping pairs that cannot match the best known worst gap."""
    if any(x <= 0 for x in totals):
        raise ValueError("Every published control needs positive total volume")
    common = lcm(*totals)
    weights = [common // x for x in totals]
    left: Options = [((0,) * len(totals), 0)]
    right: Options = [((-common,) * len(totals), 0)]
    for group in sorted(groups, key=len, reverse=True):
        if len(left) > len(right):
            left, right = right, left
        scaled = [(tuple(2 * a * b for a, b in zip(v, weights, strict=True)), m) for v, m in group]
        left = [(tuple(a + b for a, b in zip(v, w, strict=True)), m | n) for v, m in left for w, n in scaled]
    right.sort()
    first = [v[0] for v, _ in right]
    # Start with partial plans near an even share on all measures.
    left.sort(key=lambda p: sum(abs(a) for a in p[0]))
    best: tuple[Vector, int] | None = None
    bound = max(abs(v[0]) for v, _ in left) + max(map(abs, first))
    for v, m in left:
        a, b, c, d, e = v
        start = bisect_left(first, -a - bound)
        end = bisect_right(first, -a + bound)
        for i in range(start, end):
            (p, q, r, s, t), n = right[i]
            if abs(b + q) > bound or abs(c + r) > bound or abs(d + s) > bound or abs(e + t) > bound:
                continue
            gaps = tuple(sorted((abs(a + p), abs(b + q), abs(c + r), abs(d + s), abs(e + t)), reverse=True))
            # The most significant bit represents the lowest record number.
            if (m | n) == exclude:
                continue
            rank = gaps, -(m | n)
            if best is None or rank < best:
                best = rank
                bound = gaps[0]
    assert best is not None
    return -best[1]


def _plan(
    w: World, domain: str, seed: int, *, guarantee: int | None, exclude: set[int] | None = None
) -> set[int]:
    lines = _contributions(w, domain, seed)
    offices: dict[str, list[int]] = defaultdict(list)
    amounts: dict[str, int] = defaultdict(int)
    for row in w.rows:
        sid = row["subject_id"]
        if sid in lines:
            firm = row["organization"]
            offices[firm].append(sid)
            amounts[firm] += row["amount"]

    odd = sorted((k for k, v in offices.items() if len(v) % 2), key=lambda k: (-amounts[k], k))
    extra = set(odd[: len(odd) // 2])
    bits = {sid: 1 << i for i, sid in enumerate(sorted(lines, reverse=True))}

    def total(ids: tuple[int, ...]) -> Vector:
        return tuple(map(sum, zip(*(lines[s][1:] for s in ids), strict=True))) if ids else (0,) * 5

    opened = {r["subject_id"]: (r["opened"], -r["amount"], r["subject_id"]) for r in w.rows}
    groups: list[Options] = []
    for firm, ids in offices.items():
        take = len(ids) // 2 + int(firm in extra)
        protected = min(ids, key=opened.__getitem__) if guarantee is not None and len(ids) >= guarantee else None
        groups.append(
            [
                (total(chosen), sum(bits[s] for s in chosen))
                for chosen in combinations(ids, take)
                if protected is None or protected in chosen
            ]
        )
    omitted = None if exclude is None else sum(bits[s] for s in exclude)
    answer = _nearest(groups, total(tuple(lines)), exclude=omitted)
    return {s for s, bit in bits.items() if bit & answer}


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 99 <= number <= 999:
        raise ValueError("Balance plans require a number from 99 to 999")
    w = local(domain, number)
    seed = 200000 + (1 + DOMAINS.index(domain)) * 10000 + number
    guarantee = 6 if number >= 123 else 4 if number >= 115 else None
    chosen = _plan(w, domain, seed, guarantee=guarantee)
    mail = [m.copy() for m in w.mail]
    [note] = [m for m in mail if m["subject"] == f"Operating note | {w.title}"]
    note["body"] = note["body"].replace("Mark advance when", "The local recommendation is advance when")
    note["body"] += (
        "\n\nThe recommendations above split the work into supported requests (local advance) and "
        "exceptions (local review). Both are eligible for immediate service. Record the service allocation "
        "instead of the local recommendation. The two desks run in parallel. Put advance on the immediate "
        "desk's requests and review on the others. Apply the approved terms in #capacity-planning. "
        "Report the final decisions in the normal reporting channel, using the raw amounts."
    )
    chat = {
        **w.chat,
        "capacity-planning": [
            "September archive. Previously each site rounded its own seat allowance up.",
            "December resolution. Give the immediate desk half of each exact registered organization's "
            "eligible requests, rounding down. Combine branches. Among the organizations with odd eligible "
            "counts, give one extra immediate place to each of the top half, rounding the number of "
            "organizations down. Rank those firms by total raw eligible amount, largest first. Break "
            "any tie by full organization name in ascending alphabetical order. Fill every place.",
            "Balance five workloads across the two desks for the company as a whole. Two of them are the "
            "total raw amounts of locally supported requests and of local exceptions, kept separate. The "
            "other three are total signed activity units for each of the weeks 24–30 November, 1–7 December "
            "and 8–14 December 2026. For each eligible request, count its postings in all workstreams. Include "
            "reversals on the day they posted, with their negative sign. Do not move or remove the originals.",
            "For each workload, take the absolute difference between the two desks divided by their combined "
            "total for that workload. Sort the five gaps largest to smallest. Choose the allocation with "
            "the smallest worst gap. If tied, minimize the second largest gap, then the third and so on. "
            "Compare exact fractions without rounding. For any remaining tie choose the lexicographically "
            "earliest list of immediate record numbers, comparing the two sorted lists numerically at "
            "the first different position.",
        ],
    }
    prompt = (
        f"{w.title} · 15 December 2026. Balance this work across the two desks under the December "
        "resolution. Reconcile regional authority and local recommendations before allocating places. "
        "Mark only eligible requests in the register as 'advance' or 'review'. Post one summary to the "
        "designated internal channel with the record IDs for each decision and the sum of the raw amount "
        "fields for each list. Leave everything else untouched. No external contact or follow-through."
    )
    if guarantee is not None:
        chat["capacity-planning"].append(
            "Binding December aging guarantee. For every organization with at least "
            + ("six" if guarantee == 6 else "four")
            + " eligible requests, "
            "its oldest eligible request must go to the immediate desk. Break ties on opening date by larger "
            "raw amount and then lower numeric record number. This uses one of that firm's places. Include "
            "these protected requests in all five workloads. Optimize the balance among the allocations "
            "that meet the guarantee."
        )
        prompt = prompt.replace(
            "resolution. Reconcile",
            "resolution, including the aging guarantee. Find the best split. No proof required. Reconcile",
        )
    expected = {s: "advance" if s in chosen else "review" for s in w.expected}
    return replace(w, mail=mail, chat=chat, prompt=prompt, expected=expected)
