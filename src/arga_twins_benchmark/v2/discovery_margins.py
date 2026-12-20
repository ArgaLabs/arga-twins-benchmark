"""Audit service commitments across every demand history consistent with surviving counts."""

from __future__ import annotations

import random
from collections import defaultdict
from itertools import combinations, product
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
type Vector = tuple[int, ...]
type History = frozenset[int]

_SERVICES = {
    "it_support": ("Desktop support", "installation shift", "workstation installations"),
    "crm_outreach": ("Partner response", "referral shift", "partner callbacks"),
    "marketing": ("Studio delivery", "proofing shift", "creative proofs"),
    "developer": ("Release readiness", "validation shift", "integration checks"),
    "ecommerce": ("Store dispatch", "packing shift", "pickup parcels"),
}
_FIRMS = ("Merrick Group", "Merrick Group West", "Farrell Ltd", "Farrell Works", "Riverside Trading", "Riverside Trade")
_OFFICES = ("Alder", "Alder Point", "Forge", "Forge Park", "Quay", "Quay East")
_OWNERS = ("Lee Song", "Lia Song", "Dara Wu", "Dana Wu", "Lynn Hall", "Lyn Hale")
_REVIEWS = (
    "Winter intake",
    "Regional review",
    "Peak demand",
    "December check",
    "Weekly review",
    "Service audit",
    "Surge review",
    "Close review",
)
_DATES = tuple(f"2026-12-{day:02d}" for day in range(7, 13))
_LABELS = ("met", "missed", "uncertain")


class Controls(NamedTuple):
    office: Vector
    day: Vector
    stream: Vector


class Service(NamedTuple):
    base: Vector
    local: Vector
    additional: Vector
    relief: Vector


def _totals(cells: History, groups: Vector) -> Vector:
    counts = [0] * 12
    for cell in cells:
        counts[cell % 6] += 1
        counts[6 + groups[cell]] += 1
    return tuple(counts)


def _consistent(c: Controls, groups: Vector) -> list[History]:
    # Meet in the middle. The first three offices and the last three must
    # have complementary counts in every day and every workstream.
    menus = [list(combinations(range(i * 6, i * 6 + 6), n)) for i, n in enumerate(c.office)]
    first: dict[Vector, list[History]] = defaultdict(list)
    for a, b, d in product(*menus[:3]):
        left = frozenset(a + b + d)
        first[_totals(left, groups)].append(left)
    result: list[History] = []
    target = c.day + c.stream
    for e, f, g in product(*menus[3:]):
        right = frozenset(e + f + g)
        need = tuple(n - k for n, k in zip(target, _totals(right, groups), strict=True))
        result.extend(left | right for left in first.get(need, ()))
    return result


def _replay(service: Service, groups: Vector, calls: History, *, carry: bool = True) -> set[int]:
    outstanding = [0] * 6
    finished: set[int] = set()
    for day in range(6):
        for office in range(6):
            cell = 6 * office + day
            incoming = service.base[cell] + (service.additional[groups[cell]] if cell in calls else 0)
            brought = outstanding[office] if carry else 0
            outstanding[office] = max(0, brought + incoming - service.local[office])
        # In each pass give at most one completion to each nonempty office
        # starting at the day's first office. Unused relief cannot roll over.
        left = service.relief[day]
        while left and any(outstanding):
            for step in range(6):
                office = (day + step) % 6
                if left and outstanding[office]:
                    outstanding[office] -= 1
                    left -= 1
        finished.update(i * 6 + day for i, k in enumerate(outstanding) if not k)
    return finished


def _results(s: Service, groups: Vector, histories: list[History], *, carry: bool = True) -> list[str]:
    done = [_replay(s, groups, h, carry=carry) for h in histories]
    always = done[0].intersection(*done[1:])
    ever = done[0].union(*done[1:])
    return ["met" if i in always else "uncertain" if i in ever else "missed" for i in range(36)]


def _audit(rng: random.Random, groups: Vector) -> tuple[Controls, list[History]]:
    for _ in range(120):
        office = tuple(rng.sample([2, 2, 3, 3, 4, 4], 6))
        wave = frozenset(i * 6 + d for i, n in enumerate(office) for d in rng.sample(range(6), n))
        totals = _totals(wave, groups)
        if min(totals) < 1 or max(totals) > 5:
            continue
        controls = Controls(office, totals[:6], totals[6:])
        histories = _consistent(controls, groups)
        if 8 <= len(histories) <= 120:
            mobile = histories[0].union(*histories[1:]) - histories[0].intersection(*histories[1:])
            if len(mobile) >= 18:
                return controls, histories
    raise ValueError("Insufficient alternative surge logs")


def _terms(rng: random.Random, groups: Vector, histories: list[History]) -> tuple[Service, Vector, list[str]]:
    for _ in range(120):
        local = tuple(rng.randint(4, 7) for _ in range(6))
        base = tuple(local[i // 6] + rng.randint(-2, 1) for i in range(36))
        additional = tuple(rng.sample([2, 2, 3, 3, 4, 4], 6))
        relief = tuple(rng.randint(4, 10) for _ in range(6))
        service = Service(base, local, additional, relief)
        labels = _results(service, groups, histories)
        if min(labels.count(k) for k in _LABELS) < 4 or labels.count("uncertain") < 8:
            continue
        no_carry = _results(service, groups, histories, carry=False)
        if sum(a != b for a, b in zip(labels, no_carry, strict=True)) < 4:
            continue
        prior = list(relief)
        smaller = min(range(6), key=lambda i: relief[i])
        larger = max(range(6), key=lambda i: relief[i])
        prior[smaller], prior[larger] = prior[larger], prior[smaller]
        old = _results(service._replace(relief=tuple(prior)), groups, histories)
        if sum(a != b for a, b in zip(labels, old, strict=True)) >= 2:
            return service, tuple(prior), labels
    raise ValueError("Insufficient demand variation")


def _records(domain: str, seed: int, ids: list[int]) -> tuple[list[int], Vector]:
    streams = workstreams(domain)
    accepted: list[int] = []
    groups: list[int] = []
    for sid in ids:
        recent = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
        voided = {e["reverses_event_id"] for e in recent if e["units"] < 0}
        positive = [e for e in recent if e["units"] > 0 and e["event_id"] not in voided]
        if not positive:
            continue
        stream = streams.index(positive[-1]["workstream"])
        if groups.count(stream) < 6:
            accepted.append(sid)
            groups.append(stream)
        if len(accepted) == 36:
            break
    if len(accepted) != 36:
        raise ValueError("Insufficient confirmed demand history")
    return accepted, tuple(groups)


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 507 <= number <= 514:
        raise ValueError("Unknown surge review")
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rng = random.Random(seed)
    candidates = rng.sample(range(1, 10001), 180)
    ids, groups = _records(domain, seed, candidates)
    controls, histories = _audit(rng, groups)
    service, old, labels = _terms(rng, groups, histories)
    name, category, units = _SERVICES[domain]
    title = f"{name} · {_REVIEWS[number - 507]}"
    firms = rng.sample(_FIRMS, 6)
    offices = rng.sample(_OFFICES, 6)
    owners = rng.sample(_OWNERS, 6)
    answers = dict(zip(ids, labels, strict=True))
    rows: list[Row] = [
        {
            "subject_id": sid,
            "organization": firms[cell // 6],
            "branch": offices[cell // 6],
            "owner": owners[cell // 6],
            "category": category,
            "state": "closed",
            "opened": _DATES[cell % 6],
            "amount": service.base[cell],
        }
        for cell, sid in enumerate(ids)
    ]
    noise = [sid for sid in candidates if sid not in answers]
    for i, sid in enumerate(noise[:54]):
        row = rows[i % 36]
        field, value = (
            ("state", "reopened"),
            ("category", category + " planning"),
            ("opened", rng.choice(["2026-12-06", "2026-12-13"])),
            ("branch", offices[(i // 6 + 1) % 6]),
            ("owner", owners[(i // 6 + 1) % 6]),
            ("organization", "Riverside Trading East"),
        )[i % 6]
        rows.append({**row, field: value, "subject_id": sid, "amount": rng.randint(2, 8)})
    rng.shuffle(rows)

    chat = {
        "office-register": [
            f"{firms[i]} / {offices[i]} / {owners[i]} — local capacity {service.local[i]}, "
            f"surge days {controls.office[i]}."
            for i in range(6)
        ],
        "daily-tallies": [f"{day} — surges {controls.day[i]}, relief {old[i]}." for i, day in enumerate(_DATES)],
        "intake-counters": [
            f"{stream} — surges {controls.stream[i]}, extra units per surge {service.additional[i]}."
            for i, stream in enumerate(workstreams(domain))
        ],
        "relief-duty": ["Cycle in order — " + ", ".join(offices) + "."],
        "rotation-planning": ["January draft. Shift unused local capacity to the relief pool after lunch."],
    }
    for messages in chat.values():
        rng.shuffle(messages)
    instructions = (
        f"Review closed {category} records opened 7 through 12 December 2026 inclusive. Match the exact category "
        "and the exact organization, branch and owner together in #office-register. One record per office per day, "
        f"including Saturday. Amount is the scheduled daily count of {units}. Each counts as one unit of work.\n\n"
        "The individual surge flags were lost. Each office had either zero or one surge per day. The surviving "
        "tallies count surges, not units of work. Restore every possible pattern satisfying ALL three controls "
        "at once. Each office must match its total surge days in #office-register. Each date must match the "
        "surge count across offices in #daily-tallies. Each workstream must match its total across all offices "
        "and dates in #intake-counters. No other conditions restrict these flags.\n\n"
        f"For each record use its journal for {HISTORY_START} through {HISTORY_END} inclusive, regardless of the "
        "opening date. Discard negative entries and the original events they reverse by event number. The latest "
        "remaining positive entry sets the workstream. Later dates win and the higher event number is later on "
        "the same date. Ignore journal quantities. A surge adds the extra units for this workstream to the "
        "scheduled count on that day.\n\n"
        "For each possible pattern replay all six days, starting with no backlog. Carry unfinished work to the "
        "next day at the same office. At the start of each day add all scheduled and surge work for that day. "
        "Each office first works off as many units as possible up to its own daily local capacity. Then use the "
        "shared relief pool in #daily-tallies with the signed replacements from dispatch@northstar.example. "
        "Unused local or relief capacity expires each evening. Never transfer local capacity.\n\n"
        "On 7 December start relief at the first office in #relief-duty. Each following day advance that starting "
        "point one place around the cycle, regardless of who got relief. In one pass visit all six offices in "
        "cyclic order from that day's starting point, doing one unit of work at each office that still has work. "
        "An empty office consumes nothing. Repeat passes in the same order until relief runs out or all offices "
        "are empty. At each office, always complete the oldest work first.\n\n"
        "A daily commitment is met exactly when that office has no work left that evening. Later service cannot "
        "repair an earlier miss. Mark each eligible record met if its commitment was met in every possible pattern, "
        "missed if it was missed in every pattern, or uncertain if both outcomes are possible. Leave other "
        "records alone. No messages or staffing changes."
    )
    changes = (
        "Signed replacement relief limits. Keep all surge counts and unlisted relief limits unchanged.\n"
        + "\n".join(
            f"{date} — relief {service.relief[i]}." for i, date in enumerate(_DATES) if service.relief[i] != old[i]
        )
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
            ("operations", f"Continuity audit | {title}", instructions),
            ("dispatch", f"Signed replacements | {title}", changes),
            ("dispatch", "November close | archive", "Last month only. Service on the next day counted as on time."),
            ("planning", "Relief draft", "Next quarter we may allow a second surge on peak days."),
        )
    ]
    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. Reconstruct last week's service performance from the surviving intake counts "
        "and the amended relief schedule. Record which daily commitments were definitely met, definitely missed "
        "or remain uncertain. Keep the review internal and make no other changes."
    )
    return World(prompt, title, "", mail, chat, rows, answers, choices=_LABELS)
