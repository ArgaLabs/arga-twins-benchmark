"""Discovery with two independent capacity pools and shared sign-off desks.

Every eligible request competes for service, including local exceptions.
The journal earns processing credits but also creates reconciliation work.
Scope is inherited from the cross-service authority documents. Only the final
register dispositions and the raw-amount handoff are written by the agent.
"""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date
from itertools import combinations

from .discovery_evidence import World
from .discovery_evidence import build as base_world
from .discovery_history import HISTORY_END, HISTORY_START, LAST_ACTIVITY
from .history import journal, workstreams
from .selection import DOMAINS

_TODAY = date(2026, 12, 15)


@dataclass(frozen=True)
class Desk:
    processor: str
    specialist: str
    rate: int
    age_weight: int
    setup: int


_DESKS = {
    "it_support": Desk("service desk", "duty engineer", 35, 4, 2),
    "crm_outreach": Desk("account team", "deal desk", 40, 2, 2),
    "marketing": Desk("campaign team", "brand lead", 30, 3, 1),
    "developer": Desk("engineering team", "release lead", 40, 2, 1),
    "ecommerce": Desk("fulfillment team", "inventory lead", 35, 3, 2),
}

type Site = tuple[str, str]
type Pair = tuple[Site, Site]


@dataclass(frozen=True)
class Job:
    subject: int
    site: Site
    exception: bool
    work: int
    checks: int
    impact: int


def _pairs(world: World, rng: random.Random) -> list[Pair]:
    # Include all offices in the rota. Seeing a name here grants no authority.
    branches: dict[str, set[str]] = defaultdict(set)
    for row in world.rows:
        branches[row["organization"]].add(row["branch"])
    firms = sorted(branches)
    rng.shuffle(firms)
    left: list[Site] = []
    right: list[Site] = []
    for firm in firms:
        a, b = rng.sample(sorted(branches[firm]), 2)
        left.append((firm, a))
        right.append((firm, b))
    shift = rng.randrange(1, len(firms))
    return list(zip(left, right[shift:] + right[:shift], strict=True))


def _jobs(world: World, domain: str, seed: int, floors: dict[str, int]) -> list[Job]:
    desk = _DESKS[domain]
    result: list[Job] = []
    for row in world.rows:
        sid = row["subject_id"]
        if sid not in world.expected:
            continue
        activity = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
        cancelled = {e["reverses_event_id"] for e in activity if e["reverses_event_id"] is not None}
        corrections = credits = 0
        streams: set[str] = set()
        for e in activity:
            if e["reverses_event_id"] is not None or e["occurred_on"] > LAST_ACTIVITY:
                continue
            if e["event_id"] in cancelled:
                corrections += 1
                continue
            streams.add(e["workstream"])
            if e["units"] >= floors[e["workstream"]]:
                credits += 1

        exception = world.expected[sid] == "review"
        # Apply each request's discount before adding any branch setup.
        work = max(1, 2 + (row["amount"] + desk.rate - 1) // desk.rate - credits)
        checks = max(1, len(streams)) + corrections + 2 * exception
        age = (_TODAY - date.fromisoformat(row["opened"])).days
        result.append(
            Job(
                sid,
                (row["organization"], row["branch"]),
                exception,
                work,
                checks,
                row["amount"] + desk.age_weight * age,
            )
        )
    return result


# The most significant bit belongs to the smallest request number. For
# equal-sized sets, the larger bitmask therefore wins the final tie.
type Charge = tuple[int, int]
type Score = tuple[int, int, int, int]


def _options(local: list[Job], bits: dict[int, int], setup: int) -> dict[Charge, Score]:
    offers: dict[Charge, Score] = {}
    for n in range(1, min(3, len(local)) + 1):
        for pick in combinations(local, n):
            if len({j.site for j in pick if j.exception}) > 1:
                continue
            work = sum(j.work for j in pick) + setup * len({j.site for j in pick})
            checks = sum(j.checks for j in pick)
            score = (
                sum(j.impact for j in pick),
                n,
                -sum(j.exception for j in pick),
                sum(bits[j.subject] for j in pick),
            )
            key = (work, checks)
            if key not in offers or score > offers[key]:
                offers[key] = score
    return offers


def _plan(jobs: list[Job], pairs: list[Pair], setup: int, work_limit: int, check_limit: int) -> set[int]:
    bits = {sid: 1 << i for i, sid in enumerate(sorted((j.subject for j in jobs), reverse=True))}
    groups = [_options([j for j in jobs if j.site in pair], bits, setup) for pair in pairs]
    # Future desks have no shared sites, so only the two spent totals carry forward.
    states: dict[Charge, Score] = {(0, 0): (0, 0, 0, 0)}
    for group in sorted(groups, key=len, reverse=True):
        following = states.copy()
        for (cost, audit), (points, count, exceptions, mask) in group.items():
            for (spent, used), (total, n, neg, selected) in states.items():
                if cost + spent > work_limit or audit + used > check_limit:
                    continue
                key = (cost + spent, audit + used)
                value = (total + points, n + count, neg + exceptions, selected | mask)
                if key not in following or value > following[key]:
                    following[key] = value
        states = following
    best = max((points, n, neg, -work, -checks, mask) for (work, checks), (points, n, neg, mask) in states.items())
    return {sid for sid, bit in bits.items() if bit & best[-1]}


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 27 <= number <= 999:
        raise ValueError("Budget cases require a number from 27 through 999")
    base = base_world(domain, number)
    seed = 200000 + (DOMAINS.index(domain) + 1) * 10000 + number
    rng = random.Random(seed)
    desk = _DESKS[domain]
    floors: dict[str, int] = dict(zip(workstreams(domain), rng.sample((35, 45, 55, 65, 75, 85), 6), strict=True))
    pairs = _pairs(base, rng)
    jobs = _jobs(base, domain, seed, floors)
    # Freeze actual staffing as explicit whole blocks in the bulletin. These
    # fractions size the fixture, not additional steps in the operating policy.
    work = (sum(j.work for j in jobs) + desk.setup * len({j.site for j in jobs})) * 44 // 100
    checks = sum(j.checks for j in jobs) * 43 // 100
    picked = _plan(jobs, pairs, desk.setup, work, checks)
    channel = rng.choice(("resource-desk", "duty-roster", "service-capacity"))
    bulletin = [
        f"Planning estimate. We were expecting {work + 6} work blocks and {checks + 5} checks before leave requests.",
        f"Final staffing. We have {work} work blocks and {checks} checks in total. This replaces the estimate.",
        "Each line below is one shared desk. Sites are registered organization and branch. "
        "The rota covers every office and does not authorize requests.",
        *(f"{a} / {b} shares a desk with {c} / {d}." for (a, b), (c, d) in pairs),
        "Each desk can handle at most three selected requests across its two sites. "
        "The specialist may expedite exceptions from only one of those sites. "
        "Multiple exceptions at that site and ordinary requests from either site are fine.",
    ]
    mail = [m.copy() for m in base.mail]
    [note] = [
        m for m in mail if m["subject"] == f"Operating note | {base.title}" and m["from"] == "policy@northstar.example"
    ]
    note["body"] += (
        "\n\nStaffing amendment for 15 December 2026. The local decisions above are preliminary only. "
        "Calculate them across the full eligible set before selecting any work. The capacity agreement from "
        "scheduling@northstar.example replaces the marking instructions but keeps scope and reporting unchanged. "
        "Do not record intermediate decisions."
    )
    terms = (
        f"The {desk.processor} can handle only part of the queue. The {desk.specialist} has separate time "
        f"for checks. Use the final staffing and shared desk rules in #{channel}. Work blocks and checks "
        "have separate limits shared across all desks and firms. Neither covers the other. Any eligible "
        "request can be "
        "staffed, including a preliminary review. We call those reviews exceptions. Advancing one reserves "
        "the extra sign-off time and does not itself authorize any external action.\n\n"
        f"For each eligible request use its operational history. Take originals posted from {HISTORY_START} "
        f"through {LAST_ACTIVITY}, inclusive, even outside the signed opening dates. Match reversals posted "
        f"through {HISTORY_END} inclusive by their links. Remove each reversed original and charge one check "
        "for reconciling it. Ignore reversals of originals outside the window.\n\n"
        f"Each selected request costs two work blocks plus one per started {desk.rate} units of register "
        "amount. For each surviving original that meets or exceeds its workstream's unit threshold, "
        "deduct one block from that request. Its cost cannot fall below one block. "
        f"Add {desk.setup} work block{'s' if desk.setup > 1 else ''} once per participating site for setup. "
        "Sites have separate setups even at the same desk.\n\n"
        "For each selected request charge one check per distinct surviving workstream, with a minimum of one "
        "check even without activity. Include surviving originals below threshold here. Add the reconciliation "
        "checks above and two more checks for an exception. Do not charge anything for unselected work.\n\n"
        "Choose the plan with the highest total impact. Each selected request earns its raw register amount "
        f"plus {desk.age_weight} points per waiting day, calculated as 15 December 2026 minus its opening date. "
        "For ties prefer more requests, then fewer exceptions, then fewer work blocks, then fewer checks. "
        "If still tied compare ascending lists of selected request numbers and prefer the lower number at the "
        "first difference. Mark selected requests advance and every other eligible request review. "
        "Use the raw amounts in the handoff, before credits or waiting points.\n\n"
        "Prior work thresholds in history units, applied to each surviving posting separately\n"
        + "\n".join(f"{name} requires {floor} units." for name, floor in floors.items())
    )
    mail.insert(
        rng.randrange(len(mail) + 1),
        {
            "from": "scheduling@northstar.example",
            "to": note["to"],
            "labels": ["INBOX"],
            "subject": f"Capacity agreement | {base.title}",
            "body": terms,
        },
    )
    expected = {sid: "advance" if sid in picked else "review" for sid in base.expected}
    return replace(base, mail=mail, chat={**base.chat, channel: bulletin}, expected=expected)
