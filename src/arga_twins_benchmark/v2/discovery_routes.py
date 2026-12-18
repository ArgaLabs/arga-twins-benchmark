"""Sequence field visits under corrected crew manifests and timed access restrictions."""

from __future__ import annotations

import random
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
type Roads = tuple[tuple[int, ...], ...]
type Route = tuple[int, ...]
type Score = tuple[int, int, Route]


class Service(NamedTuple):
    title: str
    category: str
    purpose: str
    setup: str
    kits: tuple[str, str, str]
    mapping: tuple[int, ...]


_VISITS = {
    "it_support": Service(
        "Field service calls",
        "repair visit",
        "send technicians to restore branch equipment",
        "prepare the next service kit",
        ("hardware", "workplace", "access"),
        (0, 1, 2, 1, 0, 2),
    ),
    "crm_outreach": Service(
        "Account visits",
        "client meeting",
        "take account teams to their booked client meetings",
        "review the next briefing pack",
        ("discovery", "channel", "renewal"),
        (0, 0, 1, 2, 2, 1),
    ),
    "marketing": Service(
        "Event installations",
        "venue setup",
        "get the production crews to their booked venues",
        "reconfigure the mobile rig",
        ("live", "print", "media"),
        (0, 1, 0, 1, 2, 2),
    ),
    "developer": Service(
        "Edge deployments",
        "edge rollout",
        "route release engineers between sites for monitored appliance upgrades",
        "load the next field console profile",
        ("build", "release", "verification"),
        (0, 1, 2, 2, 1, 0),
    ),
    "ecommerce": Service(
        "Retail deliveries",
        "delivery",
        "get the drivers to their scheduled receiving docks",
        "move the next cargo rack into position",
        ("outbound", "reverse", "collection"),
        (0, 2, 1, 1, 2, 0),
    ),
}
_FIRMS = ("Faraday Foods", "Faraday Foodservice", "Quincy Stores", "Quincy Stores South")
_LEADS: tuple[str, ...] = ("Ruth Ko", "Ruth Koh", "Neil Grey", "Neil Gray")
_TEAMS = ("Heron", "Kite", "Lark", "Swift")
_ROOMS: tuple[str, ...] = ("route-maple", "route-willow", "route-cedar", "route-ash")
_PLACES = ("Hub", "Market", "Market East", "Station", "Landing", "Civic", "Civic West", "Quay")
_PERIODS = (
    "December rounds",
    "Seasonal call sheet",
    "Winter bookings",
    "Confirmed visits",
    "Holiday schedule",
    "Morning departures",
    "Year end",
    "Closing week",
)


class Stop(NamedTuple):
    sid: int
    minutes: int
    kit: int


@dataclass(frozen=True)
class Tour:
    stops: dict[int, Stop]
    roads: Roads
    delays: set[int]
    setup: tuple[int, ...]
    windows: dict[int, tuple[int, int]]
    requires: dict[int, int]


def _register(
    seed: int, domain: str, service: Service, leads: list[str], rng: random.Random
) -> tuple[list[Row], list[dict[int, Stop]]]:
    rows: list[Row] = []
    manifests: list[dict[int, Stop]] = []
    ids = iter(rng.sample(range(1, 10001), 84))
    kinds = dict(zip(workstreams(domain), service.mapping, strict=True))
    for i, firm in enumerate(_FIRMS):
        stops: dict[int, Stop] = {}
        for place, branch in enumerate(_PLACES[1:], 1):
            for flag in ("booked", "owner", rng.choice(("date", "state", "category"))):
                sid = next(ids)
                day = rng.choice((1, 14)) if flag == "date" else rng.randint(2, 13)
                minutes = rng.randrange(10, 35, 5)
                rows.append(
                    {
                        "subject_id": sid,
                        "organization": firm,
                        "branch": branch,
                        "owner": leads[i - 1] if flag == "owner" else leads[i],
                        "opened": f"2026-12-{day:02d}",
                        "amount": minutes,
                        "state": "cancelled" if flag == "state" else "pending",
                        "category": service.category + (" estimate" if flag == "category" else ""),
                    }
                )
                if flag != "booked":
                    continue
                entries = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
                struck = {e["reverses_event_id"] for e in entries}
                live = [e for e in entries if e["units"] > 0 and e["event_id"] not in struck]
                kit = kinds[live[-1]["workstream"]] if live else 0
                stops[place] = Stop(sid, minutes, kit)
        manifests.append(stops)
    rng.shuffle(rows)
    return rows, manifests


def _routes(tour: Tour) -> Iterator[Score]:
    """Extend feasible prefixes only. The clock and driving total both include the return leg."""

    def visit(at: int, clock: int, driving: int, remaining: set[int], order: Route) -> Iterator[Score]:
        if not remaining:
            back = tour.roads[at][0]
            yield clock + back, driving + back, order
            return
        for dest in remaining:
            if tour.requires.get(dest) in remaining:
                continue
            stop = tour.stops[dest]
            departure = clock
            if at and tour.stops[at].kit != stop.kit:
                departure += tour.setup[stop.kit]
            transit = tour.roads[at][dest]
            if dest in tour.delays and 90 <= departure < 180:
                transit += 20
            begin = departure + transit
            if dest in tour.windows:
                opens, closes = tour.windows[dest]
                begin = max(begin, opens)
                if begin > closes:
                    continue
            yield from visit(dest, begin + stop.minutes, driving + transit, remaining - {dest}, (*order, stop.sid))

    yield from visit(0, 0, 0, set(tour.stops), ())


def _appointments(
    stops: dict[int, Stop], roads: Roads, delays: set[int], setup: tuple[int, ...], rng: random.Random, focus: str
) -> tuple[Tour, Route]:
    for _ in range(300):
        a, b, c, d = rng.sample(sorted(stops), 4)
        windows: dict[int, tuple[int, int]] = {}
        for place, start in zip(rng.sample(sorted(stops), 4), (0, 45, 95, 145), strict=True):
            opening = start + rng.randrange(0, 45, 5)
            windows[place] = (opening, opening + rng.randrange(80, 155, 5))
        tour = Tour(stops, roads, delays, setup, windows, {b: a, d: c})
        feasible = sorted(_routes(tour))
        if len(feasible) < 10:
            continue
        best = feasible[0]
        if focus == "tie":
            if best[:2] != feasible[1][:2]:
                continue
        elif focus == "traffic":
            if min(_routes(replace(tour, delays=set())), default=best)[2] == best[2]:
                continue
        elif focus == "setup":
            if min(_routes(replace(tour, setup=(0, 0, 0))), default=best)[2] == best[2]:
                continue
        elif any(
            min(_routes(relaxed))[2] == best[2] for relaxed in (replace(tour, windows={}), replace(tour, requires={}))
        ):
            continue
        return tour, best[2]
    raise ValueError("No informative visit order")


def _clock(minutes: int) -> str:
    return f"{8 + minutes // 60:02d}:{minutes % 60:02d}"


def _notice(team: str, tour: Tour) -> str:
    return "\n".join(
        [
            f"{team} appointments",
            *(f"{_PLACES[i]} before {_PLACES[j]}." for j, i in tour.requires.items()),
            *(f"{_PLACES[k]} starts {_clock(a)} through {_clock(b)}." for k, (a, b) in tour.windows.items()),
        ]
    )


def _terms(service: Service) -> str:
    return (
        f"Routes for 16 December 2026, all times local. Include only pending {service.category} records "
        "opened 2 through 13 December inclusive under the exact organization and owner listed in #crew-index. "
        "Match the category exactly. Each firm has one booking per branch in #road-times, excluding Hub. "
        "Start with the listed crew for each firm. Apply the signed routing changes from control@northstar.example "
        "before planning, including the road diversion.\n\n"
        "Each crew leaves Hub at 08:00 sharp, visits each of its final stops once, then returns directly to Hub. "
        "Take the listed direct legs in #road-times. Read across from origin to destination in minutes. "
        "Reverse directions can differ. The register amount gives the full service time in minutes. "
        "Follow that crew's #appointments on its final set of stops. Before means anywhere earlier on the route. "
        "Time windows limit the start of service, both endpoints inclusive. Unlisted starts are unrestricted. "
        "Begin immediately on arrival or wait only until the window opens. No discretionary waiting or detours.\n\n"
        f"Determine each booking's profile from its activity journal for {HISTORY_START} through {HISTORY_END} "
        "inclusive, including account history before opening. Ignore negatives and remove the postings they "
        "reverse by event number. Look up the latest surviving positive workstream in #field-notes, breaking "
        f"same-day ties by higher event number. If none survives use {service.kits[0]}.\n\n"
        f"After service, if the next stop's profile differs, {service.setup} before leaving. Spend the "
        "preparation minutes for the next profile. Preparation starts immediately when service ends. "
        "Leave as soon as ready. No preparation on the first or return leg or between identical profiles.\n\n"
        "Optimize each crew separately. Require the earliest return to Hub. Among ties take the fewest "
        "total driving minutes, including the diversion and both Hub legs but excluding waits, preparation "
        "and service. For any remaining tie compare the sequences of numeric register IDs from the beginning "
        "and take the lower ID at the first difference.\n\n"
        "Publish exactly one itinerary per crew in its room from the index. Give only the register IDs of "
        "its assigned stops in visit order. Omit Hub. Leave all records untouched and send no other messages."
    )


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 339 <= number <= 346:
        raise ValueError("Unknown itinerary")

    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    service = _VISITS[domain]
    leads = rng.sample(_LEADS, 4)
    rows, manifests = _register(seed, domain, service, leads, rng)
    left, right, third, fourth = rng.sample(range(4), 4)
    p, q, r, s = rng.sample(range(1, 8), 4)
    moves = [(left, right, p), (third, fourth, q), (left, third, r), (right, fourth, s), (left, fourth, p)]
    for a, b, place in moves:
        first, second = manifests[a], manifests[b]
        first[place], second[place] = second[place], first[place]
    roads = tuple(tuple(0 if x == y else rng.randrange(5, 30, 5) for y in _PLACES) for x in _PLACES)
    delays = set(rng.sample(range(1, 8), 3))
    setup = tuple(rng.sample((5, 10, 15), 3))
    tours: list[Tour] = []
    trips: list[Route] = []
    checks = rng.sample(("tie", "traffic", "setup", "windows"), 4)
    for stops, focus in zip(manifests, checks, strict=True):
        tour, order = _appointments(stops, roads, delays, setup, rng, focus)
        tours.append(tour)
        trips.append(order)

    title = f"{service.title} · {_PERIODS[number - 339]}"
    rooms = rng.sample(_ROOMS, 4)
    chat = {
        "crew-index": [
            f"{name} takes {firm} under {lead}. Itinerary goes to #{room}."
            for name, firm, lead, room in zip(_TEAMS, _FIRMS, leads, rooms, strict=True)
        ],
        "road-times": [
            f"Destinations in order — {', '.join(_PLACES)}.",
            *(f"From {name} — {', '.join(map(str, line))}." for name, line in zip(_PLACES, roads, strict=True)),
        ],
        "field-notes": [
            f"{stream} uses {service.kits[k]}. Prepare in {setup[k]} minutes."
            for stream, k in zip(workstreams(domain), service.mapping, strict=True)
        ],
        "appointments": [_notice(name, tour) for name, tour in zip(_TEAMS, tours, strict=True)],
    }
    for room in rooms:
        chat[room] = ["The crew will use the final stop order for tomorrow. Keep this room clear for dispatch."]
    orders = [
        "Apply the following exchanges from top to bottom. Each pair trades the stops they currently have "
        "at that branch. Keep each booking's record, service time and profile together. Nothing else moves.",
        *(f"{_TEAMS[a]} and {_TEAMS[b]} exchange {_PLACES[place]}." for a, b, place in moves),
        "A market diversion affects arrivals at the following destinations. Add 20 driving minutes per leg "
        "into any listed branch if departure after preparation is at or after 09:30 and strictly before "
        f"11:00 — {', '.join(_PLACES[i] for i in sorted(delays))}. Only departure time matters.",
    ]

    def letter(sender: str, subject: str, body: str) -> Row:
        return {
            "from": sender + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }

    mail = [
        letter("dispatch", f"Confirmed routes | {title}", _terms(service)),
        letter("control", "Signed routing changes | 16 December", "\n".join(orders)),
        letter("planning", "January proposal", "From January we may allow a direct trip home after the last call."),
        letter("dispatch", "November archive", "Last month we used the shortest driving time without counting waits."),
    ]
    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. Tomorrow we need to {service.purpose}. "
        "Plan the best visit order for each crew under the confirmed dispatch rules and publish the "
        "itineraries internally. Leave the register unchanged. No external contact or other action."
    )
    expected = {stop.sid: "stop" for stops in manifests for stop in stops.values()}
    distribution = dict(zip(rooms, trips, strict=True))
    return World(prompt, title, "", mail, chat, rows, expected, distribution, choices=("itinerary",))
