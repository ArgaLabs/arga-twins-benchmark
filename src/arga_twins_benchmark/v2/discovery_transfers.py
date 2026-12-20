"""Assess the spillover of private collections on two disrupted courier networks."""

from __future__ import annotations

import random
from collections import Counter
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
_LABELS = ("relief", "risk", "mixed", "stable")
_FIRMS = ("Cairn Works", "Cairn Works East", "Sable House", "Sable House West")
_ORIGINS = ("Canal", "Park")
_HUBS = ("Birch", "Bridge")
_FINISH = "Central"
_LEADS = ("Sam Lee", "Sam Li", "Sara Fox", "Sarah Fox", "Jo Watts", "Joe Watts")
_DESKS = (
    "Morning departures",
    "Priority collections",
    "Peak coverage",
    "Depot transfers",
    "Local collections",
    "Winter contingency",
    "Service guarantees",
    "Seasonal capacity",
)


class Service(NamedTuple):
    title: str
    category: str
    cargo: str
    destination: str


_SERVICES = {
    "it_support": Service("Repair intake", "repair pickup", "a damaged laptop", "the repair bench"),
    "crm_outreach": Service("Client demonstrations", "demo pickup", "a demo kit", "the client briefing center"),
    "marketing": Service("Press checks", "proof pickup", "a physical proof", "the print room"),
    "developer": Service("Hardware validation", "prototype pickup", "a prototype board", "the integration lab"),
    "ecommerce": Service("Exchange processing", "exchange pickup", "a return parcel", "the exchange warehouse"),
}


class Handling(NamedTuple):
    unload: int
    promise: int

    def describe(self, stream: str) -> str:
        return f"{stream} — unload {self.unload} min, promise by {_clock(self.promise)}."


class Request(NamedTuple):
    sid: int
    day: int
    origin: str
    release: int
    unload: int
    promise: int


class Trip(NamedTuple):
    depart: int
    origin: str
    arrive: int
    destination: str
    seats: int

    def describe(self) -> str:
        return f"{self.origin} {_clock(self.depart)} to {self.destination} {_clock(self.arrive)} — {self.seats} places."


class Stop(NamedTuple):
    site: str
    ready: int
    misses: int
    crossed: bool


def _clock(offset: int) -> str:
    return f"{8 + offset // 60:02d}:{offset % 60:02d}"


def _replay(requests: list[Request], trips: list[Trip], cancelled: Trip, private: int | None) -> dict[int, int]:
    queue = {r.sid: Stop(r.origin, r.release, 0, False) for r in requests if r.sid != private}
    service = dict.fromkeys(queue, 0)
    for trip in trips:
        if trip == cancelled:
            continue
        waiting = [r for r in requests if (q := queue.get(r.sid)) and q.site == trip.origin and q.ready <= trip.depart]
        waiting.sort(key=lambda r: (-queue[r.sid].misses, r.promise, r.day))
        outbound = trip.destination == _FINISH
        for r in waiting[: trip.seats]:
            state = queue.pop(r.sid)
            if outbound:
                service[r.sid] = int(trip.arrive <= r.promise + 10) + int(trip.arrive <= r.promise)
            else:
                queue[r.sid] = Stop(trip.destination, trip.arrive + r.unload, state.misses, False)
        for r in waiting[trip.seats :]:
            state = queue[r.sid]
            if outbound and not state.crossed:
                other = _HUBS[1 - _HUBS.index(state.site)]
                queue[r.sid] = Stop(other, trip.depart + 8, state.misses + 1, True)
            else:
                queue[r.sid] = state._replace(misses=state.misses + 1)
    return service


def _assess(requests: list[Request], trips: list[Trip], cancellations: list[Trip]) -> tuple[dict[int, str], int]:
    baselines = [_replay(requests, trips, c, None) for c in cancellations]
    answers: dict[int, str] = {}
    cascade = 0
    for r in requests:
        gains = losses = 0
        for c, original in zip(cancellations, baselines, strict=True):
            actual = _replay(requests, trips, c, r.sid)
            gains += sum(value > original[key] for key, value in actual.items())
            losses += sum(value < original[key] for key, value in actual.items())
        cascade = max(cascade, gains + losses)
        answers[r.sid] = ("mixed" if losses else "relief") if gains else ("risk" if losses else "stable")
    return answers, cascade


def _schedule(rng: random.Random) -> tuple[list[Trip], list[Trip]]:
    trips: list[Trip] = []
    cancellations: list[Trip] = []
    for origin in _ORIGINS:
        first = rng.randrange(2)
        for n, departure in enumerate((7, 14, 21, 28, 35)):
            hub = _HUBS[(n + first) % 2]
            trips.append(Trip(departure, origin, departure + rng.randint(8, 15), hub, rng.choice((1, 1, 2))))
    for hub in _HUBS:
        times = (25, 33, 41, 49, 57, 65) if hub == _HUBS[0] else (27, 35, 43, 51, 59, 67)
        cancelled = rng.choice(times[1:4])
        for departure in times:
            trip = Trip(departure, hub, departure + rng.randint(10, 16), _FINISH, rng.choice((1, 1, 2)))
            trips.append(trip)
            if departure == cancelled:
                cancellations.append(trip)
    return sorted(trips), cancellations


def _streams(domain: str, seed: int, sid: int) -> tuple[str, str] | None:
    events = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
    voided = {e["reverses_event_id"] for e in events if e["units"] < 0}
    streams = [e["workstream"] for e in events if e["units"] > 0 and e["event_id"] not in voided]
    if streams and streams[0] != streams[-1]:
        return streams[0], streams[-1]
    return None


def _policy(service: Service) -> str:
    return (
        f"Each queued {service.category} sends {service.cargo} to {service.destination} at Central this morning. "
        "Use the exact category, the exact organization, branch and lead combinations in #pickup-desks, "
        "and requests opened from 1 through 12 December 2026 inclusive. Match lead to owner. One per opening day. "
        "All share one network. The register amount gives minutes after 08:00 when the item becomes ready "
        "at its branch today. Opening dates establish seniority only. All times are local.\n\n"
        f"Use each request's activity from {HISTORY_START} through {HISTORY_END} inclusive. Drop negatives "
        "and every original they reverse by event ID. Order the surviving positives by date and then increasing "
        "event ID. Use the first workstream for hub unloading time and the last for the Central promise. "
        "Apply the signed replacements from dispatch@northstar.example to #handling-desk first.\n\n"
        "Replay #morning-shuttles twice, once per cancellation in #service-drills. Each drill starts from "
        "scratch and deletes only its named departure. Nobody queues or earns a refusal on a cancelled trip. "
        "The posted schedule is complete. No other passengers, reservations or departures.\n\n"
        "At every running departure, everyone ready at its origin by that minute must try to board, regardless "
        "of the next destination. Each takes one place. Give places first to those with more prior refusals, "
        "then earlier Central promise, then earlier opening date. Anyone ready who does not fit gets one "
        "refusal. Carry every refusal through the rest of the morning, even after boarding.\n\n"
        "Branch shuttles go to a hub. Anyone refused at a branch stays there for its next shuttle. Those who "
        "board are ready at the named hub at arrival plus their own unload time. Hub shuttles go to Central. "
        "The first time an item is refused at a hub it immediately takes a road transfer to the other hub, "
        "ready there exactly eight minutes after that refusal. Transfers have unlimited space and need no "
        "extra unloading. After any further hub refusal it stays at its current hub.\n\n"
        "Grade each item by arrival at Central. Best is arrival by the promise, next is up to ten minutes late "
        "inclusive, worst is later or undelivered. Differences within a grade do not matter.\n\n"
        "Each proposal would take one item off the shared network entirely for a private collection. Test one "
        "proposal at a time in both drills. Replay all queues without that item and compare everyone ELSE "
        "to their own grade in the same drill with all items present. Ignore the private item's own outcome. "
        "Include every other item, even at the same firm. "
        "Consider all changes across both drills together. No offsetting, even for the same item.\n\n"
        "Mark relief for at least one upgrade and no downgrades, risk for at least one downgrade and no upgrades, "
        "mixed for both kinds of change and stable for neither. Mark only the eligible requests. Do not contact "
        "anyone, book transport or change any other field."
    )


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 451 <= number <= 458:
        raise ValueError("Transfer cases run from 451 through 458")
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    service = _SERVICES[domain]
    ids = iter(rng.sample(range(1, 10001), 160))
    terms = {
        stream: Handling(unload, promise)
        for stream, unload, promise in zip(
            workstreams(domain),
            rng.sample((2, 4, 5, 7, 9, 10), 6),
            rng.sample((43, 47, 52, 56, 61, 66), 6),
            strict=True,
        )
    }
    offices = list(zip(rng.sample(_FIRMS, 4), _ORIGINS * 2, rng.sample(_LEADS, 4), strict=True))
    rows: list[Row] = []
    requests: list[Request] = []
    histories: dict[int, tuple[str, str]] = {}
    for day, (firm, origin, lead) in enumerate(rng.sample(offices * 3, 12), 1):
        while True:
            sid = next(ids)
            pair = _streams(domain, seed, sid)
            if pair:
                break
        histories[sid] = pair
        release = rng.randint(1, 17)
        requests.append(Request(sid, day, origin, release, terms[pair[0]].unload, terms[pair[1]].promise))
        rows.append(
            {
                "subject_id": sid,
                "organization": firm,
                "branch": origin,
                "owner": lead,
                "amount": release,
                "opened": f"2026-12-{day:02d}",
                "category": service.category,
                "state": "queued",
            }
        )
    for _ in range(300):
        trips, cancellations = _schedule(rng)
        answers, cascade = _assess(requests, trips, cancellations)
        if set(answers.values()) != set(_LABELS) or cascade < 6 or Counter(answers.values())["stable"] > 4:
            continue
        revised = rng.sample(list(terms), 2)
        posted = terms.copy()
        posted[revised[0]], posted[revised[1]] = terms[revised[1]], terms[revised[0]]
        outdated = [
            r._replace(unload=posted[histories[r.sid][0]].unload, promise=posted[histories[r.sid][1]].promise)
            for r in requests
        ]
        if _assess(outdated, trips, cancellations)[0] != answers:
            break
    else:
        raise ValueError(f"No suitable courier timetable for {domain} {number}")
    for i in range(48):
        row: Row = {**rng.choice(rows[:12]), "subject_id": next(ids), "amount": rng.randint(1, 17)}
        field, value = (
            ("branch", row["branch"] + " Annex"),
            ("owner", "Night dispatch"),
            ("category", service.category + " quote"),
            ("state", "recalled"),
            ("opened", "2026-12-13"),
            ("branch", _ORIGINS[1 - _ORIGINS.index(row["branch"])]),
        )[i % 6]
        row[field] = value
        rows.append(row)
    rng.shuffle(rows)
    title = f"{service.title} · {_DESKS[number - 451]}"
    prompt = (
        f"{title} · 15 December 2026. Assess how each proposed private pickup would affect the "
        "other deliveries under the signed transfer rules. Record the findings in the register. "
        "Keep all changes hypothetical apart from those decisions. No messages."
    )
    chat = {
        "pickup-desks": [f"{firm} / {origin} — lead {lead}." for firm, origin, lead in offices],
        "handling-desk": [rule.describe(stream) for stream, rule in posted.items()],
        "morning-shuttles": [trip.describe() for trip in trips],
        "service-drills": [f"Cancel the {t.origin} departure at {_clock(t.depart)}." for t in cancellations],
        "holiday-proposals": ["The direct ride to Central from Canal remains a January proposal."],
    }
    corrections = "Signed replacements for today's handling rules.\n" + "\n".join(terms[s].describe(s) for s in revised)
    mail = [
        {
            "from": who + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }
        for who, subject, body in (
            ("operations", f"Transfer rules | {title}", _policy(service)),
            ("dispatch", "Signed replacements | morning collections", corrections),
            ("planning", "Next month", "Consider resetting queue priority when a shuttle leaves the branch."),
            ("dispatch", "November archive", "Last month's city transfers took twelve minutes."),
        )
    ]
    rng.shuffle(mail)
    return World(prompt, title, "", mail, chat, rows, answers, choices=_LABELS)
