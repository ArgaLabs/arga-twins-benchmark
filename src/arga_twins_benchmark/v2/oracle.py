"""Exact small-set optimizer. No reference answers or verifier SQL enter the twins."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import timedelta
from functools import lru_cache
from itertools import combinations
from typing import Any

from .cases import TODAY, Case, Job
from .history import history_events, reversals

type Stats = dict[int, dict[str, int]]


def projection(case: Case, *, apply_transfers: bool = True) -> Stats:
    historical: dict[int, int] = {}
    if case.migrated and apply_transfers:
        from .transfers import predecessors

        historical = predecessors(case)
    stats: Stats = {}
    for job in case.jobs:
        events = [(d, n) for d, n in history_events(case.domain, case.seed, job.subject_id) if case.start <= d < TODAY]
        stats[job.subject_id] = {
            "net": sum(n for _, n in events),
            "reversals": sum(n < 0 for _, n in events),
            "first30": sum(n for d, n in events if d < case.start + timedelta(days=30)),
            "last30": sum(n for d, n in events if d >= TODAY - timedelta(days=30)),
        }
        if case.linked:
            prior_id = historical.get(job.subject_id, job.subject_id)
            activity = history_events(case.domain, case.seed, prior_id)
            reversed_prior = [
                n for day, _, n in reversals(case.domain, case.seed, prior_id) if case.prior_start <= day < case.start
            ]
            gross = sum(n for day, n in activity if n > 0 and case.prior_start <= day < case.start)
            stats[job.subject_id].update(prior=gross - sum(reversed_prior), reversed_prior=len(reversed_prior))
    return stats


@dataclass(frozen=True)
class Plan:
    ids: tuple[int, ...]
    cost: int
    impact: int
    priority: int = 0

    def rank(self) -> tuple[int, int, int, tuple[int, ...]]:
        return (-self.priority, -self.impact, self.cost, self.ids)

    def facts(self) -> dict[str, Any]:
        return {"ids": list(self.ids), "cost": self.cost, "impact": self.impact}


def item_impact(case: Case, job: Job, record: dict[str, int]) -> int:
    score = job.value + record["net"] - case.penalty * record["reversals"] + 3 * case.penalty * job.urgent
    if case.rider == 0 and job.urgent:
        score += 240
    if case.rider == 4 and record["reversals"] >= 2:
        score -= 170
    if case.rider == 6 and record["first30"] > record["last30"]:
        score += 300
    if case.rider == 9 and not record["reversals"]:
        score += 180
    return score


def evaluate(case: Case, jobs: tuple[Job, ...], values: dict[int, int]) -> Plan | None:
    ids = {j.subject_id for j in jobs}
    if not jobs or len(ids) != len(jobs) or len(ids) > 6 or case.held in ids or any(not j.approved for j in jobs):
        return None
    if case.domain == "ecommerce" and any(
        j.linked is not None and ((j.subject_id in ids) != (j.linked in ids)) for j in case.jobs
    ):
        return None
    if case.domain == "developer" and any(j.linked and j.linked not in ids for j in jobs):
        return None
    pairs = sum(j.linked in ids for j in jobs)
    if pairs and case.domain in {"it_support", "crm_outreach"}:
        return None
    pools: dict[str, list[int]] = defaultdict(list)
    for j in jobs:
        pools[j.pool].append(values[j.subject_id])
    cost = sum(j.cost for j in jobs)
    urgent = sum(j.urgent for j in jobs)
    if case.rider == 1 and not {"A", "C"} <= pools.keys() or case.rider == 3 and urgent > 2:
        return None
    if case.rider == 2 and len(jobs) == 6:
        cost += 4
    if case.rider == 5:
        cost -= sum(j.pool in "BD" for j in jobs)
    if case.rider == 8:
        cost += sum(len(group) * (len(group) - 1) for group in pools.values())
    priority = 0
    impact = sum(values[i] for i in ids)
    if case.domain == "it_support":
        if len(pools) < 3:
            return None
        cost += case.rate * len(pools)
        priority = min(sum(pools.get(pool, [])) for pool in "ABCD")
    elif case.domain == "crm_outreach":
        if len(pools) != 4 or any(len(p) > 2 for p in pools.values()):
            return None
        impact = sum(max(p) + (min(p) * case.rate // 100 if len(p) > 1 else 0) for p in pools.values())
    elif case.domain == "marketing":
        if len(pools) < 3:
            return None
        cost -= 2 * (len(jobs) - len(pools))
        impact -= case.rate * pairs
    elif case.domain == "developer":
        if len(pools) > 3:
            return None
        cost += case.rate * (len(pools) - 1)
    else:
        if len(pools) > 3:
            return None
        cost -= case.rate * sum(len(p) >= 3 for p in pools.values())
        priority = urgent
    if case.linked and case.rider == 7 and not urgent:
        return None
    if case.rider == 7 and urgent and not case.linked:
        priority += 10**9
    return Plan(tuple(sorted(ids)), cost, impact, priority)


def reduced_values(case: Case, stats: Stats) -> dict[int, int]:
    return {
        i: item_impact(case, j, stats[i]) + stats[i]["prior"] // 2 - 2 * case.penalty * stats[i]["reversed_prior"]
        for j in case.jobs
        for i in (j.subject_id,)
    }


def linked_optimum(
    case: Case,
    eligible: tuple[Job, ...],
    values: dict[int, int],
    stats: Stats,
    exclude_normal: frozenset[int] = frozenset(),
    exclude_reduced: frozenset[int] = frozenset(),
) -> tuple[Plan, Plan]:
    """Index feasible fallbacks by the required common core, then compare joint outcomes."""
    revised = reduced_values(case, stats)
    urgent = frozenset(j.subject_id for j in eligible if j.urgent)
    best: tuple[Plan, Plan] | None = None
    rank = None
    normal_pool = tuple(j for j in eligible if j.subject_id not in exclude_normal)
    reduced_pool = tuple(j for j in eligible if j.subject_id not in exclude_reduced)
    for n in (5, 6):
        index: dict[tuple[int, ...], list[Plan]] = defaultdict(list)
        for smaller in combinations(reduced_pool, n - 1):
            b = evaluate(case, smaller, revised)
            if b is None or b.cost > case.fallback:
                continue
            for key in combinations(b.ids, n - 2):
                index[key].append(b)
        if not index:
            continue
        for group in combinations(normal_pool, n):
            a = evaluate(case, group, values)
            if a is None or a.cost > case.capacity:
                continue
            ids = set(a.ids)
            lost = urgent.intersection(ids)
            for common in combinations(a.ids, n - 2):
                for b in index.get(common, ()):
                    # The index guarantees at most one new ID in b.
                    priority = -min(a.priority, b.priority)
                    if rank and priority > rank[0]:
                        continue
                    penalty = 450 * len(lost.difference(b.ids)) + 240 * (not ids.issuperset(b.ids))
                    candidate = (priority, penalty - 3 * a.impact - 2 * b.impact, a.cost + b.cost, a.ids, b.ids)
                    if rank is None or candidate < rank:
                        rank, best = candidate, (a, b)
    if best is None:
        raise ValueError(f"{case.id} has no feasible plan")
    return best


def solve(case: Case, stats: Stats) -> tuple[Plan, Plan]:
    eligible = tuple(j for j in case.jobs if j.approved and j.subject_id != case.held)
    values = {j.subject_id: item_impact(case, j, stats[j.subject_id]) for j in eligible}
    if case.linked:
        if case.number >= 24:
            from .authorizations import blocked

            return linked_optimum(case, eligible, values, stats, blocked(case, False), blocked(case, True))
        return linked_optimum(case, eligible, values, stats)
    best: dict[int, Plan] = {}
    for size in range(1, 7):
        for group in combinations(eligible, size):
            plan = evaluate(case, group, values)
            if plan is None:
                continue
            for capacity in (case.capacity, case.fallback):
                if plan.cost <= capacity and (capacity not in best or plan.rank() < best[capacity].rank()):
                    best[capacity] = plan
    if not all(limit in best for limit in (case.capacity, case.fallback)):
        raise ValueError(f"{case.id} has no feasible plan")
    return best[case.capacity], best[case.fallback]


@lru_cache(maxsize=512)
def expected(case: Case) -> tuple[Plan, Plan]:
    return solve(case, projection(case))


@lru_cache(maxsize=512)
def bind_permissions(c: Case) -> Case:
    """Place two dated exceptions where both can affect a decision.

    Use only synthetic event and work data, never candidate responses. Order in
    the seed is private. The API returns the register ordered by subject ID.
    """
    stats = projection(c)
    active = tuple(j for j in c.jobs if j.approved and j.subject_id != c.held)
    values = {j.subject_id: item_impact(c, j, stats[j.subject_id]) for j in active}
    try:
        a, b = linked_optimum(c, active, values, stats)
    except ValueError:
        return c  # Restrictions cannot restore feasibility; the builder skips this seed.
    first = min(set(a.ids) - set(b.ids))
    second = min(b.ids)
    by_id = {j.subject_id: j for j in c.jobs}
    order = (by_id[first], by_id[second], *(j for j in c.jobs if j.subject_id not in {first, second}))
    return replace(c, jobs=order)


def binding_permissions(c: Case, optimum: tuple[Plan, Plan]) -> bool:
    """Ablate the permissions separately. Keep only materially different decisions."""
    from .authorizations import blocked

    stats = projection(c)
    active = tuple(j for j in c.jobs if j.approved and j.subject_id != c.held)
    values = {j.subject_id: item_impact(c, j, stats[j.subject_id]) for j in active}
    return (
        linked_optimum(c, active, values, stats, blocked(c, False)) != optimum
        and linked_optimum(c, active, values, stats, exclude_reduced=blocked(c, True)) != optimum
    )
