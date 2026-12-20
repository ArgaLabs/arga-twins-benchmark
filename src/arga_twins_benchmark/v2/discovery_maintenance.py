"""Assess changes to branch preventive service against shared repair crews and localized faults."""

from __future__ import annotations

import random
from collections import Counter
from typing import Any, NamedTuple

from .discovery_evidence import World
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
type Dates = tuple[int, int]
type Change = tuple[int, Dates]
type Contracts = dict[str, tuple[int, int]]
_SERVICES = {
    "it_support": ("Field support", "repair bench", "device repair benches"),
    "crm_outreach": ("Showroom readiness", "demo kiosk", "customer demonstration kiosks"),
    "marketing": ("Event production", "video wall", "campaign video walls"),
    "developer": ("Device testing", "test rig", "hardware test rigs"),
    "ecommerce": ("Parcel dispatch", "label printer", "shipping label printers"),
}
_STUDIES = (
    "Service calendar",
    "Winter readiness",
    "Preventive visits",
    "Holiday rota",
    "Peak operations",
    "Field maintenance",
    "Outage review",
    "Service commitments",
)
_FIRMS = ("Mayfield Stores", "Mayfield Supply", "Ridge Foods", "Ridge Farms")
_STATIONS = ("Brent", "Brent East", "Canal", "Canal Row", "Mill", "Mill Park", "Queen", "Queen Square")
_LEADS = ("Alex Hall", "Alexa Hall", "Jay Bell", "Jan Bell", "Tim Hoy", "Tia Hoy", "Ed Ng", "Eve Ng")
_PARTS = ("power", "control")
_MARKS = ("regression", "tradeoff", "risk", "restore", "strengthen", "steady")


class Review(NamedTuple):
    branches: int
    proposals_per_branch: int
    drills: int
    amendments: int
    distractors: int
    technicians: int
    journal_start: int


_REGIONAL = Review(
    branches=8, proposals_per_branch=10, drills=6, amendments=5, distractors=96, technicians=3, journal_start=1
)
_LOCAL = Review(
    branches=6, proposals_per_branch=5, drills=3, amendments=3, distractors=48, technicians=2, journal_start=8
)
_DISTRICT = _LOCAL._replace(branches=5, proposals_per_branch=3, distractors=18)


class Module(NamedTuple):
    active: int
    spare: int
    limit: int


class Drill(NamedTuple):
    faults: dict[int, int]
    shortage: int
    turnaround: int


class Plan(NamedTuple):
    equipment: list[Module]
    calendar: list[Dates]
    allowance: list[int]
    trials: list[Drill]
    technicians: int


def _replay(plan: Plan, calendar: list[Dates], drill: Drill) -> int:
    # Pairs in standing priority order, power before control. Ages count days in service.
    ages = [m.active for m in plan.equipment]
    spares = [m.spare for m in plan.equipment]
    limits = [m.limit for m in plan.equipment]
    ready = [0] * len(ages)
    closed = [0] * len(plan.allowance)
    streak = closed.copy()
    breached = 0
    for day in range(16, 31):
        fault = drill.faults.get(day)
        if fault is not None:
            ages[fault] = limits[fault]
        queue: list[tuple[bool, int, int]] = []
        for part, age in enumerate(ages):
            if day < ready[part]:
                continue
            working = age < limits[part]
            if not working or day in calendar[part]:
                queue.append((working, -streak[part // 2], part))
        slots = plan.technicians - int(day in (drill.shortage, drill.shortage + 1))
        for _, _, part in sorted(queue)[:slots]:
            ages[part] = spares[part]
            spares[part] = 0
            ready[part] = day + drill.turnaround
        for site, cap in enumerate(plan.allowance):
            a = site * 2
            b = a + 1
            if ages[a] < limits[a] and ages[b] < limits[b]:
                ages[a] += 1
                ages[b] += 1
                streak[site] = 0
            else:
                closed[site] += 1
                streak[site] += 1
                if closed[site] > cap:
                    breached |= 1 << (2 * site)
                if streak[site] > 1:
                    breached |= 2 << (2 * site)
    return breached


def _outcome(normal_loss: int, normal_gain: int, losses: int, gains: int) -> str:
    if normal_loss:
        return "regression"
    if losses:
        return "tradeoff" if gains else "risk"
    if normal_gain:
        return "restore"
    return "strengthen" if gains else "steady"


def _audit(plan: Plan, changes: dict[int, Change]) -> tuple[dict[int, str], int, int, int, bool]:
    original = [_replay(plan, plan.calendar, d) for d in plan.trials]
    answers: dict[int, str] = {}
    away = reversals = precedence = 0
    drill_tradeoff = False
    for sid, (part, visits) in changes.items():
        dates = plan.calendar.copy()
        dates[part] = visits
        losses = gains = normal_loss = normal_gain = drill_gains = 0
        for i, drill in enumerate(plan.trials):
            after = _replay(plan, dates, drill)
            losses |= after & ~original[i]
            gains |= original[i] & ~after
            if i:
                drill_gains |= original[i] & ~after
            else:
                normal_loss, normal_gain = losses, gains
        answers[sid] = _outcome(normal_loss, normal_gain, losses, gains)
        # Changes can affect another branch or reverse the same guarantee in different conditions.
        away += bool((losses | gains) & ~(3 << (2 * (part // 2))))
        reversals += bool(losses & gains)
        # With no normal loss, an overlapping drill gain reverses that exact promise in another drill.
        drill_tradeoff |= answers[sid] == "tradeoff" and bool(losses & drill_gains)
        precedence += bool(normal_loss and gains)
    return answers, away, reversals, precedence, drill_tradeoff


def _plan(rng: random.Random, changes: dict[int, Change], review: Review) -> Plan:
    equipment: list[Module] = []
    dates: list[Dates] = []
    for i in range(2 * review.branches):
        life = rng.randint(5, 8)
        equipment.append(Module(rng.randrange(life), rng.randrange(life), life))
        candidates = [
            (d, d + gap) for d in range(16, 23) for gap in range(5, 9) if (i, (d, d + gap)) not in changes.values()
        ]
        dates.append(rng.choice(candidates))
    trials = [Drill({}, 0, 3)]
    for i in range(review.drills):
        first, second = sorted(rng.sample(range(16, 30), 2))
        a, b = rng.sample(range(len(equipment)), 2)
        trials.append(Drill({first: a, second: b}, rng.randint(17, 28), 3 + i % 3))
    return Plan(equipment, dates, [rng.randint(2, 3) for _ in range(review.branches)], trials, review.technicians)


def _proposals(
    domain: str, seed: int, rng: random.Random, contracts: Contracts, ids: list[int], review: Review
) -> dict[int, Change]:
    choices: dict[int, Change] = {}
    start = f"2026-12-{review.journal_start:02d}"
    for i in range(review.branches * review.proposals_per_branch):
        site = i // review.proposals_per_branch
        while ids:
            sid = ids.pop()
            events = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= "2026-12-14"]
            removed = {e["reverses_event_id"] for e in events if e["units"] < 0}
            live = [e["workstream"] for e in events if e["units"] > 0 and e["event_id"] not in removed]
            if not live:
                continue
            part = 2 * site + contracts[live[-1]][0]
            interval = contracts[live[0]][1]
            days = [d for d in range(16, 23) if (part, (d, d + interval)) not in choices.values()]
            if days:
                due = rng.choice(days)
                choices[sid] = (part, (due, due + interval))
                break
        else:
            raise ValueError("Insufficient active service requests")
    return choices


def _draw(rng: random.Random, changes: dict[int, Change], review: Review) -> tuple[Plan, dict[int, str], list[Module]]:
    if review == _DISTRICT:
        minimum, maximum, remote, reversals_needed, stale_changes = 1, 8, 4, 1, 3
    elif review == _LOCAL:
        minimum, maximum, remote, reversals_needed, stale_changes = 1, 16, 8, 2, 6
    else:
        minimum, maximum, remote, reversals_needed, stale_changes = 2, 42, 25, 7, 12
    for _ in range(500 if review == _DISTRICT else 300):
        plan = _plan(rng, changes, review)
        answers, away, reversals, precedence, tradeoff = _audit(plan, changes)
        if review == _DISTRICT and not tradeoff:
            continue
        counts = Counter(answers.values())
        if min(counts[m] for m in _MARKS) < minimum or max(counts.values()) > maximum:
            continue
        if away < remote or reversals < reversals_needed or not precedence:
            continue
        # Older workshop sheets contain uncorrected spare ages.
        published = plan.equipment.copy()
        for i in rng.sample(range(len(plan.equipment)), review.amendments):
            m = published[i]
            published[i] = m._replace(spare=0 if m.spare >= m.limit // 2 else m.limit - 1)
        stale, *_ = _audit(plan._replace(equipment=published), changes)
        if sum(stale[sid] != label for sid, label in answers.items()) >= stale_changes:
            return plan, answers, published
    raise ValueError("Insufficient calendar interactions")


def _register(
    rng: random.Random,
    category: str,
    locations: list[tuple[str, str, str]],
    changes: dict[int, Change],
    ids: list[int],
    review: Review,
) -> list[Row]:
    rows: list[Row] = []
    for sid, (part, (due, _)) in changes.items():
        firm, site, owner = locations[part // 2]
        rows.append(
            {
                "subject_id": sid,
                "organization": firm,
                "branch": site,
                "owner": owner,
                "category": category,
                "opened": f"2026-12-{rng.randint(1, 12):02d}",
                "state": "pending",
                "amount": due,
            }
        )
    others = {site: locations[i - 1] for i, (_, site, _) in enumerate(locations)}
    for i in range(review.distractors):
        row = rng.choice(rows[: len(changes)])
        _, site, owner = others[row["branch"]]
        field, value = (
            ("state", "withdrawn"),
            ("category", category + " forecast"),
            ("opened", rng.choice(("2026-11-30", "2026-12-13"))),
            ("owner", owner),
            ("branch", site),
            ("organization", row["organization"] + " North"),
        )[i % 6]
        rows.append({**row, "subject_id": ids.pop(), field: value, "amount": rng.randint(16, 22)})
    rng.shuffle(rows)
    return rows


def _policy(category: str, assets: str, journal_start: int) -> str:
    return (
        f"Review the shared repair team's preventive visits for our {assets}. Take pending {category} "
        "proposals opened 1 through 12 December 2026 inclusive. Require the exact category and the full "
        "organization, branch and owner match in #branch-desk. Check each proposal on its own against the "
        "same current plan. Never combine them.\n\n"
        f"Read that record's journal from {journal_start} through 14 December inclusive, even before opening. "
        "Remove all "
        "negative postings and the originals they reverse by event number. Order the remaining positives by "
        "date then increasing event number. Under #service-codes the first workstream supplies the interval "
        "and the last supplies the module. Replace both preventive dates for that module at that branch. "
        "Amount gives the December day number of the first visit. Add the interval in days for the second.\n\n"
        "Use the dispatch manual and #workshop, applying the signed spare age corrections from fleet control "
        "to every replay including the current plan. Compare normal service and each drill in #field-drills "
        "separately. Every branch has two independent promises in each condition. One limits the total days "
        "closed to its allowance in #branch-desk. The other forbids two consecutive closed days. A loss is a "
        "pass becoming a fail on the same promise, branch and condition. A gain is the reverse. Count changes "
        "anywhere, even at other branches. Never net them.\n\n"
        "Use the first matching verdict in this order.\n"
        "regression — any loss under normal service, even with gains.\n"
        "tradeoff — both losses and gains, even across different conditions.\n"
        "risk — any remaining loss.\n"
        "restore — any gain under normal service.\n"
        "strengthen — any other gain.\n"
        "steady — no promise changed its result.\n"
        "Record only the verdicts. No scheduling or outreach."
    )


def _manual(technicians: int) -> str:
    full, short = ("three", "two") if technicians == 3 else ("two", "one")
    return (
        "Run each calendar from 16 to 30 December inclusive. Start each run with the opening ages "
        "and an empty closure history. Every branch has power and control modules, each with its own local "
        "spare. Ages count days of use. At the limit a module fails before the next dispatch and stays failed "
        "until swapped. On a drill fault date also fail the named installed module before dispatch, even if "
        "recently changed. Each field drill message describes one independent run.\n\n"
        "Dispatch once each morning. A swap needs a ready spare and one technician for the day. Prioritize all "
        "failed modules, then working modules scheduled for today. Within each group take longer consecutive "
        "closure through yesterday first, then lower branch rank, then power before control. Use as many "
        "technicians as possible. Both modules at a branch may get a swap. Missed preventive dates lapse. "
        "Swaps never move or cancel future dates.\n\n"
        "All spares start ready. A swap installs the spare at its existing age before opening. The removed "
        "module returns as its replacement spare at age zero on the morning of swap date plus turnaround, "
        f"ready before dispatch. Normally turnaround is three days and {full} technicians serve all branches "
        f"together. Each drill sets its own turnaround for every swap and reduces the team to {short} only on the "
        "listed dates.\n\n"
        "After dispatch the branch opens if and only if both installed modules work. Both age one day at "
        "close on open days. On closed days neither ages. Spares never age in storage."
    )


def build(domain: str, number: int) -> World:
    if (
        domain not in DOMAINS
        or type(number) is not int
        or not (579 <= number <= 586 or 627 <= number <= 634 or 643 <= number <= 650 or 667 <= number <= 674)
    ):
        raise ValueError("Unknown maintenance review")
    review = _DISTRICT if number >= 667 else _LOCAL if number >= 643 else _REGIONAL
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rng = random.Random(seed)
    ids = rng.sample(range(1, 10001), 240)
    parts = rng.sample([0, 0, 0, 1, 1, 1], 6)
    gaps = rng.sample([5, 6, 6, 7, 7, 8], 6)
    contracts = dict(zip(workstreams(domain), zip(parts, gaps, strict=True), strict=True))
    changes = _proposals(domain, seed, rng, contracts, ids, review)
    plan, answers, published = _draw(rng, changes, review)
    firms = rng.sample(_FIRMS + _FIRMS[: review.branches - len(_FIRMS)], review.branches)
    names = rng.sample(_STATIONS, review.branches)
    locations: list[tuple[str, str, str]] = list(zip(firms, names, rng.sample(_LEADS, review.branches), strict=True))
    service, unit, assets = _SERVICES[domain]
    title = f"{service} · {_STUDIES[(number - 579) % 8]}"
    category = f"{unit} service change"
    rows = _register(rng, category, locations, changes, ids, review)

    def label(i: int) -> str:
        return names[i // 2] + " / " + _PARTS[i % 2]

    chat = {
        "branch-desk": [
            f"{firm} / {site} / {owner} — rank {i + 1}, allowance {plan.allowance[i]} days."
            for i, (firm, site, owner) in enumerate(locations)
        ],
        "service-codes": [f"{s} — {_PARTS[p]}, interval {gap} days." for s, (p, gap) in contracts.items()],
        "workshop": [
            f"{label(i)} — installed {m.active}, spare {m.spare}, limit {m.limit}. "
            f"Preventive dates {a} and {b} December."
            for i, (m, (a, b)) in enumerate(zip(published, plan.calendar, strict=True))
        ],
        "field-drills": [
            "Faults "
            + " and ".join(f"{label(p)} on {d}" for d, p in drill.faults.items())
            + f". Short team on {drill.shortage} and {drill.shortage + 1}. Turnaround {drill.turnaround} days."
            for drill in plan.trials[1:]
        ],
    }
    for messages in chat.values():
        rng.shuffle(messages)
    revisions = "Signed opening spare ages for December. Replace only the spare ages below.\n" + "\n".join(
        f"{label(i)} — spare {item.spare}." for i, item in enumerate(plan.equipment) if item != published[i]
    )
    mail = [
        {
            "from": sender + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }
        for sender, subject, body in (
            ("operations", f"Preventive review | {title}", _policy(category, assets, review.journal_start)),
            ("fleet.control", "Dispatch manual | December", _manual(review.technicians)),
            ("fleet.control", "Signed spare age corrections | December", revisions),
            ("operations", "November archive", "In November we carried missed visits into the next working day."),
            ("planning", "January proposal", "Next quarter we may test four technicians on the early shift."),
        )
    ]
    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. Assess the proposed {unit} maintenance changes against our current "
        "service promises, including the field drills. Record each verdict in the register. No visits or messages."
    )
    return World(prompt, title, "", mail, chat, rows, answers, choices=_MARKS)
