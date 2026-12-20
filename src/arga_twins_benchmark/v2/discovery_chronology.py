"""Audit transfer permissions under partially synchronized clocks and independent witness observations."""

from __future__ import annotations

import random
from functools import cache
from itertools import groupby, product
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
type Offsets = tuple[int, ...]
type Check = tuple[int, int]  # True minute, observed role.
type State = tuple[int, ...]
type Pulse = tuple[int, int, int, int]  # Source and destination clocks, respective local readings.

_DUTIES = ("lead", "reviewer")
_NAMES = ("Ren Wu", "Jan West", "James Chen", "Jill Ford", "Tara Sharma")
_FIRMS = ("Tolland Works", "Tolland West", "Roscoe Supply", "Roscoe Trade")
_BRANCHES = ("South", "South Point", "Docks", "Landing")
_DESKS = ("Ash", "Bay", "Cove", "Dune", "Fen", "Glen")
_CHOICES = ("confirmed", "possible", "excluded")


class Service(NamedTuple):
    title: str
    category: str
    subject: str


_WORK = {
    "it_support": Service("Outage duty audit", "duty transfer", "the incident response desk"),
    "crm_outreach": Service("Escalation duty audit", "escalation transfer", "the enterprise escalation line"),
    "marketing": Service("Campaign duty audit", "campaign transfer", "the campaign approvals team"),
    "developer": Service("Deployment duty audit", "deployment transfer", "the release control desk"),
    "ecommerce": Service("Fulfillment duty audit", "fulfillment transfer", "the fulfillment exceptions desk"),
}


class Attempt(NamedTuple):
    recorder: int
    displayed: int
    duty: int
    sender: int
    recipient: int


class Replay(NamedTuple):
    accepted: frozenset[int]
    sightings: State
    conflict: bool


def _replay(attempts: list[Attempt], offsets: Offsets, checks: list[Check]) -> Replay:
    clock = [a.displayed - offsets[a.recorder] for a in attempts]
    holders = [0, 1]
    accepted: set[int] = set()
    sightings: list[int] = []
    conflict = False
    for now, group in groupby(sorted(range(len(clock)), key=clock.__getitem__), key=clock.__getitem__):
        while len(sightings) < len(checks) and checks[len(sightings)][0] < now:
            sightings.append(holders[checks[len(sightings)][1]])
        ready = [
            i for i in group if holders[attempts[i].duty] == attempts[i].sender and attempts[i].recipient not in holders
        ]
        for i in ready:
            event = attempts[i]
            if any(
                j != i and (attempts[j].duty == event.duty or attempts[j].recipient == event.recipient) for j in ready
            ):
                conflict = True
                continue
            holders[event.duty] = event.recipient
            accepted.add(i)
    sightings.extend(holders[duty] for _, duty in checks[len(sightings) :])
    return Replay(frozenset(accepted), tuple(sightings), conflict)


def _calibrate(rng: random.Random) -> tuple[list[Offsets], list[Pulse], list[Offsets]]:
    for _ in range(100):
        options = [tuple(sorted(rng.sample(range(-3, 4), 4))) for _ in _DESKS]
        chosen = [rng.choice(values) for values in options]
        pulses: list[Pulse] = []
        for i, start in enumerate(range(10, 40, 5)):
            j = (i + 1) % len(_DESKS)
            pulses.append((i, j, start + chosen[i], start + rng.randint(1, 5) + chosen[j]))
        feasible = [
            offsets
            for offsets in product(*options)
            if all(1 <= end - offsets[j] - start + offsets[i] <= 5 for i, j, start, end in pulses)
        ]
        if 80 <= len(feasible) <= 360:
            return options, pulses, feasible
    raise ValueError("Insufficient clock uncertainty")


def _classify(plays: list[Replay], n: int) -> list[str]:
    certain = plays[0].accepted.intersection(*(p.accepted for p in plays[1:]))
    possible = plays[0].accepted.union(*(p.accepted for p in plays[1:]))
    return ["confirmed" if i in certain else "possible" if i in possible else "excluded" for i in range(n)]


def _investigation(rng: random.Random, feasible: list[Offsets]) -> tuple[list[Attempt], list[Check], State, list[str]]:
    # Construct an example where witness statements narrow the answer without
    # identifying a single history. No chosen draw is privileged by the grader.
    for _ in range(240):
        clocks = [*range(6), *range(6), *rng.sample(range(6), 4)]
        rng.shuffle(clocks)
        base = rng.choice(feasible)
        attempts: list[Attempt] = []
        holders = [0, 1]
        minute = 9
        for recorder in clocks:
            minute += rng.choice((1, 2, 3))
            duty = rng.randrange(2)
            sender = holders[duty] if rng.random() < 0.8 else rng.randrange(len(_NAMES))
            free = [p for p in range(len(_NAMES)) if p not in holders and p != sender]
            recipient = holders[1 - duty] if rng.random() < 0.15 and sender == holders[duty] else rng.choice(free)
            attempts.append(Attempt(recorder, minute + base[recorder], duty, sender, recipient))
            if sender == holders[duty] and recipient not in holders:
                holders[duty] = recipient
        checks = [(rng.randint(15, 22), 0), (rng.randint(28, 35), 1)]
        results = [_replay(attempts, offsets, checks) for offsets in feasible]
        prior = _classify(results, len(attempts))
        # Group by both witnesses. The feasible combinations of assignments
        # give the answers, including alternatives to any reference replay.
        groups: dict[State, list[Replay]] = {}
        for result in results:
            groups.setdefault(result.sightings, []).append(result)
        for sightings, group in groups.items():
            if len(group) < 12 or len({p.accepted for p in group}) < 5 or not any(p.conflict for p in group):
                continue
            answers = _classify(group, len(attempts))
            if answers.count("possible") < 4 or min(answers.count(v) for v in _CHOICES) < 2:
                continue
            if sum(a != b for a, b in zip(answers, prior, strict=True)) >= 2:
                return attempts, checks, sightings, answers
    raise ValueError("Insufficient evidence for a contested duty transfer")


def _filings(domain: str, seed: int, rng: random.Random, *, per_stream: int = 3) -> dict[str, list[int]]:
    # Distinct register references per request. Prefer filings where removing
    # reversed originals changes the identity of the first recording desk.
    by_stream: dict[str, list[int]] = {s: [] for s in workstreams(domain)}
    changed = 0
    for sid in rng.sample(range(1, 10001), 500):
        events = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
        canceled = {e["reverses_event_id"] for e in events if e["units"] < 0}
        originals = [e for e in events if e["units"] > 0]
        first = next((e["workstream"] for e in originals if e["event_id"] not in canceled), None)
        if not first:
            continue
        if first != originals[0]["workstream"]:
            by_stream[first].append(sid)
            changed += 1
        else:
            by_stream[first].insert(0, sid)
        if changed >= 3 and all(len(ids) >= per_stream for ids in by_stream.values()):
            return by_stream
    raise ValueError("Insufficient recorder diversity")


def _policy(service: Service) -> str:
    return (
        f"At 09:00 on 15 December 2026, {_NAMES[0]} was lead and {_NAMES[1]} was reviewer for "
        f"{service.subject}. These are the only two duties. One pair of holders serves all clients "
        "and branches together. Reconstruct every attempted transfer this morning. No other duty changes.\n\n"
        f"Take pending {service.category} records opened 17–23 November 2026 inclusive. Match exact category, "
        "organization, branch and owner against #transfer-requests. Each listing matches exactly one "
        "record. The owner is the person attempting the handoff. Use the duty and recipient shown there. "
        "The amount gives the recorder's displayed minute after 09:00, not the receipt order.\n\n"
        f"Read each request's journal from {HISTORY_START} through {HISTORY_END} inclusive. Remove all negative "
        "entries and every original they reverse by event ID. The first surviving positive by date and then "
        "event number identifies the routing workstream. Use #recorder-map to find its clock. "
        "Every in-scope request has a surviving positive.\n\n"
        "For the entire morning each recorder has a single fixed offset in whole minutes. Displayed time "
        "equals true time plus offset. Choose only from #clock-review after applying the signed replacement "
        "rows from timing@northstar.example. Each pulse there was sent and received at the local times "
        "shown. True elapsed time for each pulse was between one and five minutes inclusive. Offsets may "
        "repeat across desks. Satisfy every pulse and both #duty-witness observations after applying "
        "the signed corrections from supervision@northstar.example. Witnesses use true times and observed "
        "the holders just after all transfers of the indicated minute.\n\n"
        "Process attempts by true minute. At the start of each minute, an attempt qualifies only if the "
        "sender holds the requested duty and the recipient holds neither duty. Discard all others. Among "
        "qualifying attempts that minute, reject every attempt sharing either its duty or its recipient "
        "with another qualifying attempt. Apply all remaining transfers simultaneously. The sender loses "
        "the duty and the recipient takes it. Rejected attempts have no effect. Never retry a request.\n\n"
        "Consider every clock assignment consistent with the evidence. Mark each attempt confirmed if it "
        "takes effect in every such reconstruction, possible if it takes effect in some but not all, "
        "and excluded if it never takes effect. Record the verdicts only. Do not change duty assignments, "
        "send messages or edit any other records."
    )


def build(domain: str, number: int) -> World:
    if domain in DOMAINS and type(number) is int and 499 <= number <= 506:
        return _linked(domain, number)
    if domain not in DOMAINS or type(number) is not int or not 467 <= number <= 474:
        raise ValueError("Unknown duty chronology")
    service = _WORK[domain]
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rng = random.Random(seed)
    options, pulses, feasible = _calibrate(rng)
    attempts, checks, sightings, answers = _investigation(rng, feasible)
    filings = _filings(domain, seed, rng)
    streams = rng.sample(workstreams(domain), len(_DESKS))
    sites = list(product(_FIRMS, _BRANCHES))
    rng.shuffle(sites)
    rows: list[Row] = []
    ledger: list[str] = []
    expected: dict[int, str] = {}
    for action, (firm, branch), answer in zip(attempts, sites, answers, strict=True):
        sid = filings[streams[action.recorder]].pop()
        owner = _NAMES[action.sender]
        ledger.append(f"{firm} / {branch} / {owner} — {_DUTIES[action.duty]} to {_NAMES[action.recipient]}.")
        expected[sid] = answer
        rows.append(
            {
                "subject_id": sid,
                "organization": firm,
                "branch": branch,
                "owner": owner,
                "state": "pending",
                "category": service.category,
                "opened": f"2026-11-{rng.randint(17, 23)}",
                "amount": action.displayed,
            }
        )
    # Keep near matches in the register without revealing their status from IDs.
    extras = rng.sample([i for i in range(1, 10001) if i not in expected], 48)
    for i, sid in enumerate(extras):
        row = {**rng.choice(rows[:16]), "subject_id": sid, "amount": rng.randint(9, 44)}
        field, value = (
            ("category", service.category + " review"),
            ("state", "withdrawn"),
            ("opened", "2026-11-24"),
            ("owner", "Ren Wood"),
        )[i % 4]
        row[field] = value
        rows.append(row)
    rng.shuffle(rows)
    rng.shuffle(ledger)

    def rule(i: int, values: Offsets) -> str:
        return f"{_DESKS[i]} offsets — " + ", ".join(map(str, values)) + "."

    def observation(j: int, person: int) -> str:
        minute, role = checks[j]
        return f"09:{minute:02d} — {_DUTIES[role]} was {_NAMES[person]}."

    corrections = rng.sample(range(6), 2)
    posted = options.copy()
    for i in corrections:
        posted[i] = tuple(sorted({v for v in range(-3, 4) if v not in options[i]}))
    board = [rule(i, values) for i, values in enumerate(posted)]
    board.extend(f"Pulse {_DESKS[i]} 08:{a:02d} to {_DESKS[j]} 08:{b:02d}." for i, j, a, b in pulses)
    wrong = rng.randrange(2)
    witnesses = [observation(i, (person + int(i == wrong)) % len(_NAMES)) for i, person in enumerate(sightings)]
    chat = {
        "transfer-requests": ledger,
        "clock-review": board,
        "duty-witness": witnesses,
        "recorder-map": [f"{s} — {desk}." for s, desk in zip(streams, _DESKS, strict=True)],
        "night-rota": ["Last night's relief was handled by the weekend team. The handover is complete."],
    }
    title = service.title
    prompt = (
        f"{title} · 15 December 2026. Reconcile the conflicting clocks and witness statements for this "
        "morning's handoffs. Record how certain we can be that each transfer took effect. "
        "Keep the live rota unchanged. Do not send messages."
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
            ("operations", f"Review instructions | {title}", _policy(service)),
            (
                "timing",
                "Signed replacement rows | morning clocks",
                "Replace the posted offsets for these recorders in full. Pulses stand.\n"
                + "\n".join(rule(i, options[i]) for i in corrections),
            ),
            (
                "supervision",
                "Signed correction | morning witness",
                "Replace only the observation at the time below.\n" + observation(wrong, sightings[wrong]),
            ),
            ("planning", "January draft", "Next month's proposal would allow an immediate return transfer."),
        )
    ]
    rng.shuffle(mail)
    return World(prompt, title, "", mail, chat, rows, expected, choices=_CHOICES)


_ROLES = ("lead", "reviewer", "coordinator")
_TEAM = (*_NAMES, "Eli Palmer")
type Calibration = tuple[list[Offsets], list[Pulse], list[Offsets]]
type SequenceOfClocks = tuple[Offsets, Offsets, Offsets]


class Offer(NamedTuple):
    sid: int
    recorder: int
    displayed: int
    delay: int
    role: int
    sender: int
    recipient: int


class Result(NamedTuple):
    holders: State
    observed: int
    accepted: frozenset[int]
    exchange: bool
    conflict: bool


def _morning_clocks(rng: random.Random) -> tuple[list[Calibration], list[SequenceOfClocks]]:
    def adjacent(group: list[Offsets], current: Offsets) -> list[Offsets]:
        return [old for old in group if all(abs(x - y) <= 2 for x, y in zip(old, current, strict=True))]

    # Join adjacent watches before simulating any transfers. No assumptions
    # about a clock carry over except the signed bound on its hourly movement.
    groups: list[Calibration] = []
    for _ in range(180):
        calibration = _calibrate(rng)
        if len(calibration[2]) > 165:
            continue
        groups.append(calibration)
        if len(groups) < 3:
            continue
        groups = groups[-3:]
        early, middle, late = (g[2] for g in groups)
        paths: list[SequenceOfClocks] = []
        for clock in middle:
            previous = adjacent(early, clock)
            if previous:
                following = adjacent(late, clock)
                paths.extend((a, clock, c) for a, c in product(previous, following))
            if len(paths) > 5000:
                break
        if 600 <= len(paths) <= 5000:
            return groups, paths
    raise ValueError("Insufficient linked watches")


def _watch(offers: list[Offer], clock: Offsets, opening: State, check: Check) -> Result:
    # Process receipts in actual time. A later successful transfer out of
    # a role invalidates outstanding offers even if its old owner returns.
    held = list(opening)
    last = [-1] * len(held)
    arrivals: dict[int, list[Offer]] = {}
    for offer in offers:
        at = offer.displayed - clock[offer.recorder] + offer.delay
        arrivals.setdefault(at, []).append(offer)
    accepted: set[int] = set()
    seen = held[check[1]]
    exchange = conflict = False
    for minute in sorted(arrivals):
        ready = [a for a in arrivals[minute] if held[a.role] == a.sender and last[a.role] <= minute - a.delay]
        # A holder who is also receiving another duty must actually relinquish
        # their current duty. Remove blocked offers to a fixed point, keeping swaps.
        moving: dict[int, Offer] = {
            a.role: a
            for a in ready
            if not any(a != b and (a.role == b.role or a.recipient == b.recipient) for b in ready)
        }
        conflict |= len(moving) < len(ready)
        while moving:
            stationary = {person for role, person in enumerate(held) if role not in moving}
            cleared = {role: a for role, a in moving.items() if a.recipient not in stationary}
            if len(cleared) == len(moving):
                break
            moving = cleared
        exchange |= any(a.recipient in held for a in moving.values())
        for role, a in moving.items():
            held[role] = a.recipient
            last[role] = minute
            accepted.add(a.sid)
        if minute <= check[0]:
            seen = held[check[1]]
    return Result(tuple(held), seen, frozenset(accepted), exchange, conflict)


def _rotations(rng: random.Random, design: SequenceOfClocks, records: list[tuple[int, int, int]]) -> list[list[Offer]]:
    # Use short runs of possible, competing and mutually enabling transfers to
    # construct the evidence. Witnesses and verdicts are computed independently.
    rng.shuffle(records)
    available = iter(records)
    held = [0, 1, 2]
    mornings: list[list[Offer]] = []
    for clock in design:
        watch: list[Offer] = []
        modes = ["swap", "chain", "clash", "chain", *["single"] * 6]
        rng.shuffle(modes)
        for slot, mode in enumerate(modes):
            a, b = rng.sample(range(3), 2)
            spare = rng.choice([i for i in range(len(_TEAM)) if i not in held])
            moves = [(a, spare)]
            if mode == "swap":
                moves = [(a, held[b]), (b, held[a])]
            elif mode == "chain":
                moves = [(a, held[b]), (b, spare)]
            elif mode == "clash":
                moves.append((b, spare))
            for role, target in moves:
                sid, desk, lag = next(available)
                shown = 10 + 4 * slot - lag + clock[desk]
                watch.append(Offer(sid, desk, shown, lag, role, held[role], target))
            if mode != "clash":
                for role, target in moves:
                    held[role] = target
        mornings.append(watch)
    return mornings


def _linked_cases(
    rng: random.Random, paths: list[SequenceOfClocks], records: list[tuple[int, int, int]]
) -> tuple[list[list[Offer]], list[Check], State, dict[int, str]]:
    for _ in range(80):
        attempts = _rotations(rng, rng.choice(paths), records)
        checks = [(rng.randrange(20, 47), i) for i in rng.sample(range(3), 3)]

        @cache
        def replay(period: int, clock: Offsets, opening: State) -> Result:
            return _watch(attempts[period], clock, opening, checks[period])

        groups: dict[State, list[tuple[Result, Result, Result]]] = {}
        for start, middle, last in paths:
            first = replay(0, start, (0, 1, 2))
            second = replay(1, middle, first.holders)
            third = replay(2, last, second.holders)
            witness = (first.observed, second.observed, third.observed)
            groups.setdefault(witness, []).append((first, second, third))

        def labels(series: list[tuple[Result, Result, Result]]) -> dict[int, str]:
            verdicts: dict[int, str] = {}
            for period, requests in enumerate(attempts):
                histories = {row[period].accepted for row in series}
                for a in requests:
                    hits = sum(a.sid in h for h in histories)
                    verdicts[a.sid] = "excluded" if not hits else "confirmed" if hits == len(histories) else "possible"
            return verdicts

        prior = labels([row for group in groups.values() for row in group])
        for witness, group in groups.items():
            if len(group) < 20 or len({row[0].holders for row in group}) < 2:
                continue
            if any(len({row[i].accepted for row in group}) < 2 for i in range(3)):
                continue
            if not any(r.conflict for row in group for r in row) or not any(r.exchange for row in group for r in row):
                continue
            answers = labels(group)
            values = list(answers.values())
            if min(values.count(k) for k in _CHOICES) < 4 or values.count("possible") < 10:
                continue
            if sum(answers[i] != prior[i] for i in answers) >= 4:
                return attempts, checks, witness, answers
    raise ValueError("Insufficient interdependent transfers")


def _linked_policy(service: Service) -> str:
    return (
        f"The {service.subject.removeprefix('the ')} covered all clients as one team on 15 December 2026. "
        "The morning had three consecutive watches beginning at 06:00, 07:00 and 08:00. At 06:00 Ren Wu "
        "held lead, Jan West held reviewer and James Chen held coordinator. Holders stay on across watch changes. "
        "No duty changes occurred except the transfers that took effect under these rules.\n\n"
        f"Review pending {service.category} records opened 17–23 November 2026 inclusive. Require the exact "
        "category. Each entry in #watch-offers matches one record by exact organization, branch and owner. "
        "The owner sent the offer to transfer the indicated duty to the named person. The amount is the "
        "displayed minute of sending within that entry's watch.\n\n"
        f"Use journal activity from {HISTORY_START} through {HISTORY_END} inclusive. Discard negatives and "
        "every original they reverse by event ID. Sort surviving positives by date then increasing event "
        "number. The first workstream determines the recording clock and the last determines the processing "
        "delay. Both are always present. Use #service-routing with the signed replacements from "
        "routing@northstar.example. Apply replacements throughout the morning.\n\n"
        "Each recorder keeps one fixed offset for each watch, in whole minutes. Displayed time equals true "
        "time plus offset. Choose only listed offsets in #clock-service for each recorder and watch. At a "
        "watch change any recorder's offset can move by at most two minutes in either direction or stay "
        "unchanged. Each pulse shows the sending and receiving recorders' local readings in the stated watch. "
        "True elapsed time per pulse was one through five minutes inclusive. Pulses never affect duties.\n\n"
        "At the end of each true minute, after any transfers that minute, offers are sent. A receipt is due "
        "exactly the processing delay in minutes after the true send time. All sends and receipts fall in "
        "their stated watch. Offers reserve nothing. At receipt, discard an offer unless its sender held "
        "the duty continuously from sending up to the start of this receipt minute. An interruption invalidates "
        "it even if that person regained the duty.\n\n"
        "Among the surviving receipts in the same true minute, cancel all that share a duty or recipient "
        "with another survivor. Then remove offers whose recipient already holds a duty and is not giving "
        "it up in another remaining receipt that minute. Repeat this removal until stable. Apply every "
        "remaining transfer simultaneously, including reciprocal exchanges and chains. The sender relinquishes "
        "the duty and the recipient takes it. Other attempts have no effect. There are no retries.\n\n"
        "The observations in #watch-witnesses use true time just after that minute's transfers. Apply "
        "the signed correction from supervision@northstar.example. Use every reconstruction consistent with "
        "all pulses, offset rules and all observations across the entire morning. For each offer, mark "
        "confirmed if it took effect in all reconstructions, possible in some but not all, excluded in none. "
        "No messages or changes beyond these verdicts."
    )


def _linked(domain: str, number: int) -> World:
    service = _WORK[domain]
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rng = random.Random(seed)
    groups, paths = _morning_clocks(rng)
    streams = rng.sample(workstreams(domain), len(_DESKS))
    delays = rng.sample((1, 1, 2, 3, 3, 4), 6)
    records: list[tuple[int, int, int]] = []
    filings = _filings(domain, seed, rng, per_stream=7)
    for desk, stream in enumerate(streams):
        for sid in filings[stream][-7:]:
            events = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
            removed = {e["reverses_event_id"] for e in events if e["units"] < 0}
            last = next(e["workstream"] for e in reversed(events) if e["units"] > 0 and e["event_id"] not in removed)
            records.append((sid, desk, delays[streams.index(last)]))
    attempts, checks, witness, answers = _linked_cases(rng, paths, records)
    sites = list(
        product((*_FIRMS, "Riley Stores", "Riley Stores North"), (*_BRANCHES, "Quay", "Crossing", "North Point"))
    )
    rng.shuffle(sites)
    rows: list[Row] = []
    offers: list[str] = []
    clocks: list[str] = []
    sightings: list[str] = []

    def observe(watch: int, person: int) -> str:
        time, role = checks[watch]
        return f"0{watch + 6}:{time:02d} — {_ROLES[role]} held by {_TEAM[person]}."

    wrong = rng.randrange(3)
    for watch, group in enumerate(attempts):
        hour = watch + 6
        for move in group:
            office, branch = sites.pop()
            owner = _TEAM[move.sender]
            offers.append(f"0{hour} — {office} / {branch} / {owner} — {_ROLES[move.role]} to {_TEAM[move.recipient]}.")
            rows.append(
                {
                    "subject_id": move.sid,
                    "organization": office,
                    "branch": branch,
                    "owner": owner,
                    "state": "pending",
                    "category": service.category,
                    "opened": f"2026-11-{rng.randint(17, 23)}",
                    "amount": move.displayed,
                }
            )
        choices, pulses, _ = groups[watch]
        clock = [f"{d} offsets {', '.join(map(str, offsets))}." for d, offsets in zip(_DESKS, choices, strict=True)]
        clock.extend(
            f"Pulse {_DESKS[a]} 0{hour}:{sent:02d} to {_DESKS[b]} 0{hour}:{received:02d}."
            for a, b, sent, received in pulses
        )
        clocks.append(f"Watch 0{hour}\n" + "\n".join(clock))
        sightings.append(observe(watch, (witness[watch] + int(watch == wrong)) % len(_TEAM)))
    rng.shuffle(offers)
    for i, sid in enumerate(rng.sample([s for s in range(1, 10001) if s not in answers], 68)):
        extra = {**rng.choice(rows[: len(answers)]), "subject_id": sid, "amount": rng.randint(5, 48)}
        key, value = (
            ("state", "void"),
            ("category", service.category + " draft"),
            ("opened", "2026-11-24"),
            ("branch", "Landing North"),
        )[i % 4]
        extra[key] = value
        rows.append(extra)
    rng.shuffle(rows)

    def routing(i: int, recorder: int, delay: int) -> str:
        return f"{streams[i]} — {_DESKS[recorder]}, delay {delay} min."

    a, b = rng.sample(range(len(_DESKS)), 2)
    swap = {a: b, b: a}
    chat = {
        "watch-offers": offers,
        "watch-witnesses": sightings,
        "clock-service": clocks,
        "service-routing": [routing(i, swap.get(i, i), 5 - d if i in swap else d) for i, d in enumerate(delays)],
        "weekend-planning": ["A single clock for all departments is under discussion for January."],
    }
    title = service.title + " across watches"
    mail = [
        {
            "from": sender + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }
        for sender, subject, body in (
            ("operations", f"Transfer review | {title}", _linked_policy(service)),
            (
                "routing",
                "Signed replacements | recorder and processing time",
                "Replace these rows in full.\n" + "\n".join(routing(i, i, delays[i]) for i in (a, b)),
            ),
            (
                "supervision",
                "Signed observation correction",
                "Replace this observation in full.\n" + observe(wrong, witness[wrong]),
            ),
            ("planning", "December draft", "The proposed on-call rules are still awaiting review."),
        )
    ]
    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. Reconstruct this morning's handoffs across the changing watches. "
        "Record the certainty of every transfer under the signed rules. "
        "Keep the live rota unchanged and send no messages."
    )
    return World(prompt, title, "", mail, chat, rows, answers, choices=_CHOICES)
