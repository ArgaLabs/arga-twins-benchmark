"""Compounded courier transfers with two mobile recovery crews and shared firm promises."""

from __future__ import annotations

import random
from collections import Counter
from datetime import date, timedelta
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .discovery_transfers import Handling, Request, Service, Trip
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
_LABELS = ("relief", "risk", "mixed", "stable")
_START = date(2026, 11, 13)
_SHORT_START = date(2026, 11, 25)
_FIRMS = ("Conifer Works", "Conifer Works North", "Huxley Glass", "Huxley Glazing")
_LEADS = ("Adrian Hall", "Adrienne Hall", "Finn Lane", "Faye Lane", "Eva Shah", "Eve Shah")
_STATIONS = ("Mill", "Depot", "Quay", "Fair")
_HUBS = ("Ash", "Elm", "Oak")
_TARGET = "Central"
_PORTFOLIOS = (
    "Disruption review",
    "Service continuity",
    "Standby capacity",
    "Change control",
    "Winter collection",
    "Emergency cover",
    "Peak traffic",
    "Uptime review",
)

_SERVICE = {
    "it_support": Service("Repair logistics", "bench pickup", "a damaged device", "the technician pool"),
    "crm_outreach": Service("Client roadshow", "sample pickup", "a demo set", "the client event"),
    "marketing": Service("Advertising launch", "creative pickup", "a proof pack", "the media buyer"),
    "developer": Service("Lab deliveries", "rig pickup", "a test rig", "the build lab"),
    "ecommerce": Service("Replacements", "stock pickup", "a replacement item", "the order desk"),
}


class Position(NamedTuple):
    place: str
    ready: int
    credits: int


class Drill(NamedTuple):
    cancellations: tuple[Trip, Trip]
    diversions: dict[str, tuple[str, int]]


class System(NamedTuple):
    departures: list[Trip]
    vans: dict[int, str]
    drills: list[Drill]


def _clock(offset: int) -> str:
    return f"{8 + offset // 60:02d}:{offset % 60:02d}"


def _replay(requests: list[Request], system: System, drill: Drill, private: int | None) -> dict[int, int]:
    queue = {r.sid: Position(r.origin, r.release, 0) for r in requests if r.sid != private}
    arrivals: dict[int, int] = {}
    fleet = {capacity: (hub, 0) for capacity, hub in system.vans.items()}
    for t in system.departures:
        if t in drill.cancellations:
            continue
        ready = [r for r in requests if (loc := queue.get(r.sid)) and loc.place == t.origin and loc.ready <= t.depart]
        ready.sort(key=lambda r: (-queue[r.sid].credits, r.promise, r.day))
        for r in ready[: t.seats]:
            loc = queue.pop(r.sid)
            if t.destination == _TARGET:
                arrivals[r.sid] = t.arrive
            else:
                queue[r.sid] = Position(t.destination, t.arrive + r.unload, loc.credits)
        denied = ready[t.seats :]
        for r in denied:
            queue[r.sid] = Position(t.origin, t.depart, queue[r.sid].credits + 1)
        if denied and t.destination == _TARGET:
            size = max((k for k, (site, minute) in fleet.items() if site == t.origin and minute <= t.depart), default=0)
            if size:
                next_hub, travel = drill.diversions[t.origin]
                arrival = t.depart + travel
                fleet[size] = (next_hub, arrival + 3)
                for r in denied[:size]:
                    queue[r.sid] = Position(next_hub, arrival + r.unload, queue[r.sid].credits)
    return {
        r.sid: int(arrivals.get(r.sid, 999) <= r.promise) + int(arrivals.get(r.sid, 999) <= r.promise + 10)
        for r in requests
        if r.sid != private
    }


def _assess(requests: list[Request], system: System) -> tuple[dict[int, str], int]:
    normal = [_replay(requests, system, drill, None) for drill in system.drills]
    answers: dict[int, str] = {}
    largest = 0
    for r in requests:
        deltas: set[int] = set()
        affected: set[int] = set()
        for drill, baseline in zip(system.drills, normal, strict=True):
            trial = _replay(requests, system, drill, r.sid)
            affected.update(k for k, v in trial.items() if baseline[k] != v)
            for site in _STATIONS:
                peers = [p.sid for p in requests if p.origin == site and p.sid != r.sid]
                before = [baseline[k] for k in peers]
                after = [trial[k] for k in peers]
                prior = (before.count(2), before.count(1))
                proposed = (after.count(2), after.count(1))
                deltas.add(int(proposed > prior) - int(proposed < prior))
        largest = max(largest, len(affected))
        answers[r.sid] = (
            ("mixed" if -1 in deltas else "relief") if 1 in deltas else ("risk" if -1 in deltas else "stable")
        )
    return answers, largest


def _network(rng: random.Random, compact: bool) -> System:
    feeders: list[Trip] = []
    outbound: list[Trip] = []
    pickups = range(8, 33, 8) if compact else range(6, 37, 6)
    express = range(25, 59, 11) if compact else range(23, 79, 7)
    # Half the shuttles on each route have a second place.
    for station in _STATIONS:
        routes = rng.sample(_HUBS, 3) * 2
        sizes = rng.sample((1, 1, 2, 2) if compact else (1, 1, 1, 2, 2, 2), len(pickups))
        for n, departure in enumerate(pickups):
            feeders.append(Trip(departure, station, departure + rng.randint(8, 14), routes[n], sizes[n]))
    for i, hub in enumerate(_HUBS):
        sizes = rng.sample((1, 1, 2, 2) if compact else (1, 1, 1, 1, 2, 2, 2, 2), len(express))
        for n, depart in enumerate(express):
            departure = depart + 2 * i
            outbound.append(Trip(departure, hub, departure + rng.randint(10, 15), _TARGET, sizes[n]))
    first = rng.sample([f for f in feeders if 12 <= f.depart <= 30], 2)
    last = rng.sample([t for t in outbound if 30 <= t.depart <= 61], 2)
    vans: dict[int, str] = dict(zip((1, 2), rng.sample(_HUBS, 2), strict=True))
    drills: list[Drill] = []
    for n in (0, 1):
        roads = {h: (_HUBS[(i + (1 if n else -1)) % 3], rng.randint(4, 8)) for i, h in enumerate(_HUBS)}
        drills.append(Drill((first[n], last[n]), roads))
    return System(sorted(feeders + outbound), vans, drills)


def _files(
    domain: str, seed: int, rng: random.Random, service: Service, compact: bool
) -> tuple[list[Row], list[str], list[Request], list[Request], dict[str, Handling], dict[str, Handling]]:
    terms = {
        stream: Handling(unload, promise)
        for stream, unload, promise in zip(
            workstreams(domain), rng.sample((1, 2, 3, 4, 6, 7), 6), rng.sample((45, 50, 56, 61, 68, 72), 6), strict=True
        )
    }
    posted = terms.copy()
    a, b = rng.sample(list(terms), 2)
    posted[a], posted[b] = posted[b], posted[a]
    ids = iter(rng.sample(range(1, 10001), 200))
    offices = list(zip(_FIRMS, rng.sample(_STATIONS, 4), rng.sample(_LEADS, 4), strict=True))
    rows: list[Row] = []
    requests: list[Request] = []
    stale: list[Request] = []
    opening = _SHORT_START if compact else _START
    intake = offices * (5 if compact else 8)
    for day, (firm, branch, lead) in enumerate(rng.sample(intake, len(intake))):
        while True:
            sid = next(ids)
            events = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
            removed = {e["reverses_event_id"] for e in events if e["units"] < 0}
            streams = [e["workstream"] for e in events if e["units"] > 0 and e["event_id"] not in removed]
            if streams and streams[0] != streams[-1]:
                break
        release = rng.randint(1, 22)
        for pool, rules in ((requests, terms), (stale, posted)):
            pool.append(Request(sid, day, branch, release, rules[streams[0]].unload, rules[streams[-1]].promise))
        rows.append(
            {
                "subject_id": sid,
                "organization": firm,
                "branch": branch,
                "owner": lead,
                "category": service.category,
                "opened": (opening + timedelta(days=day)).isoformat(),
                "amount": release,
                "state": "queued",
            }
        )
    for n in range(2 * len(intake)):
        row: Row = {**rng.choice(rows[: len(intake)]), "subject_id": next(ids), "amount": rng.randint(1, 22)}
        field, change = (
            ("branch", row["branch"] + " Annex"),
            ("owner", "Ops cover"),
            ("category", service.category + " draft"),
            ("opened", (opening - timedelta(days=1)).isoformat()),
            ("state", "held"),
            ("branch", next(site for site in _STATIONS if site != row["branch"])),
        )[n % 6]
        row[field] = change
        rows.append(row)
    rng.shuffle(rows)
    directory = [f"{firm} / {site} — owner {lead}." for firm, site, lead in offices]
    return rows, directory, requests, stale, posted, {a: terms[a], b: terms[b]}


def _design(
    requests: list[Request], stale: list[Request], rng: random.Random, compact: bool
) -> tuple[System, dict[int, str]]:
    least_spillover, largest_class, van_impact, terms_impact = (6, 12, 5, 4) if compact else (10, 17, 8, 6)
    for _ in range(300):
        system = _network(rng, compact)
        answers, largest = _assess(requests, system)
        counts = Counter(answers.values())
        if (
            largest < least_spillover
            or min(counts[label] for label in _LABELS) < 2
            or max(counts.values()) > largest_class
        ):
            continue
        no_vans, _ = _assess(requests, system._replace(vans={}))
        if sum(answers[k] != no_vans[k] for k in answers) < van_impact:
            continue
        outdated, _ = _assess(stale, system)
        if sum(answers[k] != outdated[k] for k in answers) >= terms_impact:
            return system, answers
    raise ValueError("No suitable network of mobile recovery crews")


def _instructions(service: Service, compact: bool) -> str:
    first = _SHORT_START.day if compact else _START.day
    return (
        f"Evaluate every queued {service.category} opened from {first} November through 14 December 2026 inclusive. "
        "Use the exact category and the exact organization, branch and owner triples in #recovery-offices. "
        f"Each item is {service.cargo} bound for {service.destination} at Central. One request opened each day. "
        "All firms share the same transport network today. The amount gives minutes after 08:00 when the item "
        "is ready at its branch. Opening dates determine seniority only. All times are local.\n\n"
        f"Read each item's activity from {HISTORY_START} through {HISTORY_END} inclusive. Remove all negatives and "
        "their reversed originals by event ID. Order surviving positives by date then increasing event ID. "
        "Use the first workstream for unloading time and the last for the promise at Central. Apply the signed "
        "replacements from dispatch@northstar.example to #crossdock-terms first.\n\n"
        "Use #shuttle-board and the two independent drills in #recovery-drills. Start each drill from scratch "
        "with its own road map and cancel just its two listed departures. A cancelled departure has no effect "
        "on queues or van dispatch. No unscheduled services except the recovery vans.\n\n"
        "At each running departure everyone ready at that stop by the departure minute must try to board, "
        "regardless of destination. One place per item. Rank by most prior refusals anywhere in the network, "
        "then earlier promise, then earlier opening date. Fill in that order. Every item left behind in the "
        "ready queue gets one refusal. Credits persist all morning, even after boarding or changing hubs. "
        "Start with zero.\n\n"
        "A branch shuttle carries its passengers to a hub. Ready time there is arrival plus the item's unload "
        "minutes. Refused items stay at the branch. A hub shuttle goes to Central, where shuttle arrival is "
        "the delivery time without further unloading.\n\n"
        "Only a refusal at a hub can trigger a van. Immediately after the shuttle departs, if a recovery van "
        "is ready at this hub and items have just been refused there, dispatch one van. Use the larger if both "
        "are ready. Load only the newly refused items in the same priority order, up to capacity. Never wait "
        "for a full load. Unserved items stay in the queue. Van journeys earn no extra refusals.\n\n"
        "The two crews start as posted in #van-roster. A van follows the drill's road map from its current hub "
        "to the next. It and its crew stay at the new hub, ready for a new dispatch three minutes after arrival. "
        "Its passengers are ready at that hub at arrival plus their own unload time, independently of the crew. "
        "Vans never reposition empty. Items can change hubs repeatedly. All readiness cutoffs are inclusive.\n\n"
        "Each private pickup proposal removes one item from shared transport for the entire morning. Test each "
        "separately in both drills, rerunning all queues and van movements. For the baseline run with all items, "
        "then exclude the private item from scoring only. Compare the remaining items in both versions, "
        "including those from the same firm.\n\n"
        "Score each firm separately in each drill. Prefer more items delivered by their promise. If tied, "
        "prefer more delivered up to ten minutes late inclusive. Later and undelivered items never count. "
        "Compare each score with the same firm's baseline in that drill. Do not offset differences between "
        "firms or drills.\n\n"
        "Mark relief if at least one score improves and none worsen, risk if at least one worsens and none "
        "improve, mixed if some improve and others worsen, or stable if every score stays the same. "
        "Only record these decisions. No bookings, messages or schedule changes."
    )


def _dispatch(drill: Drill, title: str) -> str:
    cancellations = " and ".join(f"{t.origin} at {_clock(t.depart)}" for t in drill.cancellations)
    roads = [f"{origin} to {dest} in {minutes} min." for origin, (dest, minutes) in drill.diversions.items()]
    return "\n".join([f"{title} drill — cancel departures from {cancellations}.", *roads])


def build(domain: str, number: int) -> World:
    if (
        domain not in DOMAINS
        or type(number) is not int
        or not (491 <= number <= 498 or 635 <= number <= 642 or 683 <= number <= 690)
    ):
        raise ValueError("Recovery cases run from 491 through 498, 635 through 642 or 683 through 690")
    compact = number >= 683
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    service = _SERVICE[domain]
    rows, directory, requests, stale, posted, changes = _files(domain, seed, rng, service, compact)
    system, answers = _design(requests, stale, rng, compact)
    board: list[str] = []
    for origin in (*_STATIONS, *_HUBS):
        departures = [
            f"{_clock(t.depart)} to {t.destination}, arrives {_clock(t.arrive)}, capacity {t.seats}."
            for t in system.departures
            if t.origin == origin
        ]
        board.append("\n".join([f"From {origin}", *departures]))
    chat = {
        "recovery-offices": directory,
        "crossdock-terms": [h.describe(s) for s, h in posted.items()],
        "shuttle-board": board,
        "recovery-drills": [_dispatch(d, n) for d, n in zip(system.drills, ("Fog", "Flood"), strict=True)],
        "van-roster": [f"Ready at {hub} from 08:00 — van capacity {size}." for size, hub in system.vans.items()],
        "transport-planning": ["The overnight ferry proposal is still with purchasing for January."],
    }
    title = f"{service.title} · {_PORTFOLIOS[(number - 491) % 8]}"
    corrections = "Signed replacements for this morning's crossdock terms.\n" + "\n".join(
        h.describe(s) for s, h in changes.items()
    )
    mail = [
        {
            "from": who + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }
        for who, subject, body in (
            ("operations", f"Recovery review | {title}", _instructions(service, compact)),
            ("dispatch", "Signed replacements | recovery review", corrections),
            ("planning", "January proposal", "We may allow drivers to return empty next month."),
            ("dispatch", "November archive", "In the previous round crew turnaround took five minutes."),
        )
    ]
    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. Assess how each proposed private pickup would change the remaining "
        "service commitments under the final recovery plan. Record every verdict in the register. "
        "Keep all journeys hypothetical. No bookings or messages."
    )
    return World(prompt, title, "", mail, chat, rows, answers, choices=_LABELS)
