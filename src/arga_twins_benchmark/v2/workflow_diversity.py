"""Group by the decision procedure, including variants that use different briefs."""

from __future__ import annotations

import re
from collections import defaultdict
from functools import cache

# Keep aligned with discovery._build. An unregistered case cannot fill a quota.
# Conservative groupings include appeals, longer lookbacks, proposed solutions
# and even the separate layered insurance calculation in the service cost cap.
_COSTS = "Shared charges and insurance"
_WITNESS = "Witness assignment and appeals"
_BALANCE = "Workload balancing"
_RANGES = (
    (10, "Branch eligibility"),
    (18, "Peer deviation"),
    (26, _WITNESS),
    (42, "Capacity planning"),
    (66, _WITNESS),
    (74, "Conflicting reviews"),
    (82, "Reconstructing a release"),
    (90, "Negotiated exceptions"),
    (98, "Continuity planning"),
    (106, _BALANCE),
    (114, "Cross-firm commitments"),
    (130, _BALANCE),
    (138, "Response deadlines"),
    (146, "Deferred acceptance"),
    (154, "Inventory exchange"),
    (162, "Seal inspection"),
    (170, "Delegated authority"),
    (178, "Guarantee transfers"),
    (186, "Contract reconciliation"),
    (194, "Branch coverage"),
    (202, "Disclosure controls"),
    (210, _COSTS),
    (218, _BALANCE),
    (226, _COSTS),
    (234, "Recusals and guarantees"),
    (266, _COSTS),
    (274, "Disclosure controls"),
    (282, "Component recalls"),
    (290, "Migration rollbacks"),
    (298, "Identity resolution"),
)
_OPERATIONS = {
    "IT": "Incident dispatch",
    "CRM": "Contact cadence",
    "MKT": "Conversion attribution",
    "DEV": "Release sequencing",
    "ECOM": "Shipment routing",
}


def family(task: str) -> str:
    match = re.fullmatch(r"(IT|CRM|MKT|DEV|ECOM)-FIND-(?!000)([0-9]{3})", task)
    if match:
        number = int(match[2])
        for end, name in _RANGES:
            if number <= end:
                return name
        if number <= 306:
            return _OPERATIONS[match[1]]
        if number <= 314:
            return "Shift rotations"
        if number <= 322:
            return "Record retention"
        if number <= 330:
            return "Approval ballots"
        if number <= 338:
            return "Broken link reconciliation"
        if number <= 346:
            return "Route planning"
        if number <= 354:
            return "Incident reconstruction"
        if number <= 362:
            return "Complementary suppression"
        if number <= 370:
            return "Network resilience"
        if number <= 378:
            return "Experiment analysis"
        if number <= 386:
            return "Causal diagnosis"
        if number <= 394:
            return "Synchronized job scheduling"
        if number <= 402:
            return "Replenishment trials"
        if number <= 410:
            return "Rights clearance"
        if number <= 418:
            return "Sequential quality monitoring"
        if number <= 426:
            return "Route planning"
        if number <= 434:
            return "Deferred acceptance"
        if number <= 442:
            return "Audit sampling"
        if number <= 450:
            return "Component recalls"
        if number <= 458:
            return "Courier transfer disruptions"
        if number <= 466:
            return "Standby portfolios"
        if number <= 474:
            return "Transfer chronology"
        if number <= 482:
            return "Staffing under uncertain demand"
        if number <= 490:
            return "Contingent staffing rights"
        if number <= 498:
            return "Courier transfer disruptions"
        if number <= 506:
            return "Transfer chronology"
        if number <= 514:
            return "Backlog reconstruction"
        if number <= 522:
            return "Staffing under uncertain demand"
        if number <= 530:
            return "Joint lease extensions"
        if number <= 538:
            return "Reservation exchanges"
        if number <= 546:
            return "Rework and release impact"
        if number <= 554:
            return "Sequential quality monitoring"
        if number <= 562:
            return "Component recalls"
        if number <= 570:
            return "Fleet dispatch"
        if number <= 578:
            return "Overtime and absence cover"
        if number <= 586:
            return "Preventive maintenance"
        if number <= 594:
            return "Joint lease extensions"
        if number <= 602:
            return "Reservation exchanges"
        if number <= 610:
            return "Rework and release impact"
        if number <= 618:
            return "Fleet dispatch"
        if number <= 626:
            return "Overtime and absence cover"
        if number <= 634:
            return "Preventive maintenance"
        if number <= 642:
            return "Courier transfer disruptions"
        if number <= 650:
            return "Preventive maintenance"
        if number <= 658:
            return "Fleet dispatch"
        if number <= 666:
            return "Overtime and absence cover"
        if number <= 674:
            return "Preventive maintenance"
        if number <= 682:
            return "Fleet dispatch"
        if number <= 690:
            return "Courier transfer disruptions"
        if number <= 698:
            return "Service-level guarantees"
        if number <= 706:
            return "Delegated quorum"
        if number <= 714:
            return "Release compatibility"
        if number <= 722:
            return "Overtime and absence cover"
        if number <= 730:
            return "Reservation exchanges"
        if number <= 738:
            return "Joint lease extensions"
    raise ValueError(f"Unclassified discovery workflow {task!r}")


type Cost = tuple[int, ...]
type Pool = list[tuple[str, Cost]]


def choose(pools: list[Pool], size: int, limit: int) -> tuple[str, ...] | None:
    """Keep one option per family and pass pattern, then search all feasible slates.

    The ordinary selector's pruning by pass pattern alone is unsound here.
    First maximize distinct procedures across the entire release. Break ties
    by preferring specialized and new procedures, then nonfinancial ones.
    Within a family use task order, never a model's pass rate.
    """

    def priority(name: str) -> tuple[bool, bool, bool, str]:
        return name not in _OPERATIONS.values(), name not in new, name == _COSTS, name

    new = {family(task) for pool in pools for task, _ in pool if int(task[-3:]) >= 275}
    groups: list[list[dict[Cost, str]]] = []
    names: list[list[str]] = []
    for pool in pools:
        grouped: dict[str, dict[Cost, str]] = defaultdict(dict)
        for task, cost in sorted(pool):
            grouped[family(task)].setdefault(cost, task)
        if len(grouped) < size:
            return None
        names.append(sorted(grouped, key=priority))
        groups.append([grouped[name] for name in names[-1]])

    @cache
    def minimum(domain: int, start: int, needed: int) -> Cost:
        if domain == len(groups):
            return (0,) * 5
        future = minimum(domain + 1, 0, size)
        remaining = groups[domain][start:]
        return tuple(
            rest + sum(sorted(min((*c, sum(c))[i] for c in group) for group in remaining)[:needed])
            for i, rest in enumerate(future)
        )

    @cache
    def available(domain: int, start: int) -> frozenset[str]:
        if domain == len(groups):
            return frozenset()
        return available(domain + 1, 0).union(names[domain][start:])

    @cache
    def visit(
        domain: int, start: int, needed: int, left: Cost, seen: frozenset[str], target: int
    ) -> tuple[str, ...] | None:
        if len(seen | available(domain, start)) < target:
            return None
        if domain == len(groups):
            return ()
        if not needed:
            return visit(domain + 1, 0, size, left, seen, target)
        if len(seen) + needed + (len(groups) - 1 - domain) * size < target:
            return None
        if any(a < b for a, b in zip((*left, sum(left)), minimum(domain, start, needed), strict=True)):
            return None
        for i in range(start, len(groups[domain]) - needed + 1):
            for cost, task in groups[domain][i].items():
                budget = tuple(a - b for a, b in zip(left, cost, strict=True))
                if min(budget) >= 0:
                    rest = visit(domain, i + 1, needed - 1, budget, seen | {names[domain][i]}, target)
                    if rest is not None:
                        return (task, *rest)
        return None

    for target in range(min(len(available(0, 0)), size * len(groups)), size - 1, -1):
        result = visit(0, 0, size, (limit,) * 4, frozenset[str](), target)
        if result is not None:
            return result
        visit.cache_clear()
    return None
