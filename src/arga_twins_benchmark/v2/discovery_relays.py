"""Plan interlocking field routes with two waves of reserved, paired handoffs."""

from __future__ import annotations

import random
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import permutations, product
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
type Path = tuple[int, ...]
type Roads = tuple[tuple[int, ...], ...]
type Slot = tuple[int, int]
type Costs = tuple[int, int, int, Path, Path]


class Work(NamedTuple):
    title: str
    category: str
    exchange: str
    profiles: tuple[str, str, str]


_WORK = {
    "it_support": Work(
        "Depot relays", "field repair", "exchange diagnostic kits and replacement units", ("bench", "cable", "device")
    ),
    "crm_outreach": Work(
        "Partner visit relays",
        "partner visit",
        "exchange shared demo units and signed documents",
        ("demo", "samples", "contracts"),
    ),
    "marketing": Work(
        "Exhibition relays",
        "exhibition setup",
        "transfer shared staging materials between crews",
        ("print", "lighting", "audio"),
    ),
    "developer": Work(
        "Edge site relays",
        "site upgrade",
        "transfer field consoles and compatibility testers",
        ("gateway", "storage", "compute"),
    ),
    "ecommerce": Work(
        "Delivery relays",
        "store delivery",
        "exchange sealed containers between delivery vans",
        ("chilled", "ambient", "fragile"),
    ),
}
_PERIODS = (
    "Winter schedule",
    "Holiday service",
    "Transfer rounds",
    "December bookings",
    "Final departures",
    "Seasonal changes",
    "Morning run",
    "Confirmed stops",
)
_FIRMS = (
    "Keen Foods",
    "Keen Foodservice",
    "Lyon Products",
    "Lyon Products East",
    "Hamlin Stores",
    "Hamlin Stores West",
    "Raine Trading",
    "Raine Traders",
)
_LEADS: tuple[str, ...] = (
    "Adam Ho",
    "Ada Ho",
    "Tim Hall",
    "Tina Hall",
    "Jane Bell",
    "Jean Bell",
    "Luke Tan",
    "Luka Tan",
)
_CREWS = ("Alder", "Birch", "Cedar", "Elm", "Fir", "Oak", "Pine", "Willow")
_ROOMS: tuple[str, ...] = (
    "relay-red",
    "relay-blue",
    "relay-green",
    "relay-lime",
    "relay-gold",
    "relay-silver",
    "relay-orange",
    "relay-violet",
)
_PLACES = (
    "Yard",
    "Market",
    "Market East",
    "Landing",
    "Grove",
    "Grove Park",
    "Station",
    "Mill",
    "Court",
    "Wharf",
    "Arcade",
)
_FIRST, _SECOND = 9, 10
# The second wave links neighboring first-wave pairs, including the last and first.
_PAIRS = (tuple((i, i + 1) for i in range(0, 8, 2)), tuple((i, (i + 1) % 8) for i in range(1, 8, 2)))


class Stop(NamedTuple):
    sid: int
    duration: int
    profile: int


@dataclass(frozen=True)
class Run:
    stops: dict[int, Stop]
    required: tuple[int, int, int]
    first: int
    second: int


@dataclass(frozen=True)
class Day:
    roads: Roads
    prep: tuple[int, ...]
    delays: set[int]
    wharf: Path
    arcade: Path


class Leg(NamedTuple):
    end: int
    driving: int
    ids: Path


def _register(
    domain: str, seed: int, rng: random.Random, owners: list[str], profiles: dict[str, int]
) -> tuple[list[Row], list[Run]]:
    ids = iter(rng.sample(range(1, 10001), 160))
    rows: list[Row] = []
    groups: list[dict[int, Stop]] = []
    for i, firm in enumerate(_FIRMS):
        stops: dict[int, Stop] = {}
        for j, place in enumerate(_PLACES[1:], 1):
            for flag in ("valid", rng.choice(("date", "owner", "category", "state"))):
                day = rng.choice((1, 14)) if flag == "date" else rng.randint(2, 13)
                sid = next(ids)
                amount = rng.choice((10, 15)) if j >= _FIRST else rng.choice((5, 10, 15))
                rows.append(
                    {
                        "subject_id": sid,
                        "organization": firm,
                        "branch": place,
                        "owner": owners[i - 1] if flag == "owner" else owners[i],
                        "category": _WORK[domain].category + (" follow-up" if flag == "category" else ""),
                        "opened": f"2026-12-{day:02d}",
                        "amount": amount,
                        "state": "cancelled" if flag == "state" else "pending",
                    }
                )
                if flag != "valid":
                    continue
                history = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
                reversed_ids = {e["reverses_event_id"] for e in history}
                live = [e["workstream"] for e in history if e["units"] > 0 and e["event_id"] not in reversed_ids]
                profile = profiles[live[-1]] if live else 0
                stops[j] = Stop(sid, amount, profile)
        groups.append(stops)
    rng.shuffle(rows)
    duration: dict[tuple[int, int], int] = {}
    for site, pairs in zip((_FIRST, _SECOND), _PAIRS, strict=True):
        for a, b in pairs:
            duration[a, site] = duration[b, site] = max(groups[a][site].duration, groups[b][site].duration)
    runs: list[Run] = []
    for i, stops in enumerate(groups):
        first, middle, last = rng.sample(range(1, 9), 3)
        runs.append(Run(stops, (first, middle, last), duration[i, _FIRST], duration[i, _SECOND]))
    return rows, runs


def _leg(d: Day, run: Run, origin: int, dest: int, via: Path, start: int) -> Leg:
    clock = start
    drive = 0
    prev = origin
    for place in (*via, dest):
        if prev and place and run.stops[prev].profile != run.stops[place].profile:
            clock += d.prep[run.stops[place].profile]
        travel = d.roads[prev][place]
        if place in d.delays and 120 <= clock < 210:
            travel += 10
        clock += travel
        drive += travel
        if place != dest:
            clock += run.stops[place].duration
        prev = place
    ids = tuple(run.stops[p].sid for p in via)
    if dest:
        ids += (run.stops[dest].sid,)
    return Leg(clock, drive, ids)


def _frontier(legs: Iterable[Leg]) -> list[Leg]:
    # Keep slower routes only when they save driving time under a fleet-wide deadline.
    best: list[Leg] = []
    for leg in sorted(legs):
        if not best or leg.driving < best[-1].driving:
            best.append(leg)
    return best


def _profile(d: Day, run: Run) -> dict[Slot, list[Leg]]:
    # A fixed appointment completely resets the clock. Prior legs contribute
    # driving time and the ordered list, but no advantage for arriving early.
    free = sorted(set(range(1, 9)) - set(run.required))
    before: dict[tuple[Path, int], tuple[int, Path]] = {}
    between: dict[tuple[Path, int, int], tuple[int, Path]] = {}
    after: dict[tuple[Path, int], list[Leg]] = {}
    for mask in range(1 << len(free)):
        subset = tuple(p for i, p in enumerate(free) if mask & (1 << i))
        one, two, three = run.required
        initial = [_leg(d, run, 0, _FIRST, route, 0) for route in permutations((*subset, one))]
        for a in d.wharf:
            first = min(((leg.driving, leg.ids) for leg in initial if leg.end <= a), default=None)
            if first is not None:
                before[subset, a] = first
            middle = [_leg(d, run, _FIRST, _SECOND, route, a + run.first) for route in permutations((*subset, two))]
            for b in d.arcade:
                result = min(((leg.driving, leg.ids) for leg in middle if leg.end <= b), default=None)
                if result is not None:
                    between[subset, a, b] = result
        for b in d.arcade:
            after[subset, b] = _frontier(
                _leg(d, run, _SECOND, 0, route, b + run.second) for route in permutations((*subset, three))
            )
    best: dict[Slot, list[Leg]] = {}
    for legs in product(range(3), repeat=len(free)):
        left, mid, right = (tuple(p for p, k in zip(free, legs, strict=True) if k == part) for part in range(3))
        for a in d.wharf:
            pre = before.get((left, a))
            if not pre:
                continue
            for b in d.arcade:
                transfer = between.get((mid, a, b))
                if not transfer:
                    continue
                options = best.setdefault((a, b), [])
                for post in after[right, b]:
                    options.append(Leg(post.end, pre[0] + transfer[0] + post.driving, pre[1] + transfer[1] + post.ids))
    return {slot: _frontier(legs) for slot, legs in best.items()}


def _joint(d: Day, profiles: list[dict[Slot, Leg]]) -> Costs:
    # Once the first wave is set, each second-wave appointment determines
    # the complete schedules of exactly two crews.
    best: Costs = (10**6, 0, 0, (), ())

    def search(total: int, latest: int, drive: int, first: Path, second: Path) -> None:
        nonlocal best
        if (latest, drive, total) > best[:3]:
            return
        index = len(second)
        if index == 4:
            best = min(best, (latest, drive, total, first, second))
            return
        x, y = _PAIRS[1][index]
        for time in d.arcade:
            if time in second:
                continue
            left = profiles[x].get((first[x // 2], time))
            right = profiles[y].get((first[y // 2], time))
            if left and right:
                search(
                    total + left.end + right.end,
                    max(latest, left.end, right.end),
                    drive + left.driving + right.driving,
                    first,
                    (*second, time),
                )

    for first in permutations(d.wharf, 4):
        search(0, 0, 0, first, ())
    if not best[3]:
        raise ValueError("No synchronized crew itineraries")
    return best


def _assign(d: Day, runs: list[Run]) -> list[Path]:
    choices = [_profile(d, run) for run in runs]
    local = [{slot: plan[0] for slot, plan in crew.items()} for crew in choices]
    earliest = _joint(d, local)
    limit = earliest[0]
    final = [
        {slot: next(p for p in reversed(seq) if p.end <= limit) for slot, seq in crew.items() if seq[0].end <= limit}
        for crew in choices
    ]
    picked = _joint(d, final)
    if picked[1] >= earliest[1]:
        return []
    _, _, _, first, second = picked
    return [
        final[i][first[i // 2], second[j]].ids
        for i in range(len(runs))
        for j, team in enumerate(_PAIRS[1])
        if i in team
    ]


def _clock(minute: int) -> str:
    return f"{8 + minute // 60:02d}:{minute % 60:02d}"


def _rules(work: Work) -> str:
    return (
        f"Field plan for 16 December 2026, all times local. The crews need to {work.exchange}. "
        f"Use only pending {work.category} records opened 2 through 13 December 2026 inclusive. Match "
        "organization and owner together in #field-crews and use the exact category. Each crew has one "
        "job per branch. Include its own Wharf and Arcade jobs. Apply the signed amendments from "
        "dispatch@northstar.example to #relay-slots and the road table before planning.\n\n"
        "All crews leave Yard at 08:00 sharp. Visit every assigned stop once and return directly to Yard. "
        "Each crew must meet its Wharf partner first and its Arcade partner later. #load-order names the "
        "required stop before Wharf, the one between Wharf and Arcade, and the one after Arcade for that "
        "crew. The other five ordinary stops can go anywhere. Start ordinary service immediately upon arrival. "
        "The register amount is the service time in minutes for every stop.\n\n"
        "Each meeting point has one bay. Choose one listed start per pair at that point. No other pair "
        "can take the same slot there. Both crews must arrive by the chosen time. Wait if early. Start both "
        "jobs exactly then, in parallel. Release both crews together when the longer of the two jobs ends. "
        "Unused time in the reserved slot does not delay departure. Only these meetings link crews.\n\n"
        f"Use each job's own activity journal for {HISTORY_START} through {HISTORY_END} inclusive, including "
        "history before opening. Remove negatives and the original entries they reverse by event number. "
        "The latest surviving positive workstream determines the handling profile in #handling, with the higher "
        f"event number later on a date. If none survives use {work.profiles[0]}. Include both meeting jobs "
        "in this rule. Partners retain their own profiles.\n\n"
        "After ordinary service or release from a meeting, if the next profile differs, spend the preparation "
        "minutes of the next profile before driving. No preparation for matching profiles or either Yard leg. "
        "Leave as soon as ready. No optional waits, detours or work during waits. Take direct driving minutes "
        "in #road-table from the origin row to the destination column. Directions can differ.\n\n"
        "Choose a single feasible plan for the entire fleet. In order, minimize the time the last crew gets "
        "back to Yard, then total driving minutes across all crews, then the sum of elapsed minutes from "
        "08:00 to each crew's return. Driving includes both Yard legs and road delays, excluding preparation, "
        "service and waiting. A crew may finish later to save driving if the last return does not slip.\n\n"
        "For a remaining tie compare the meeting start times in pair number order at Wharf, then pair number "
        "order at Arcade, choosing the earlier time at the first difference. Finally concatenate the crew "
        "lists in alphabetical crew order and choose the lower numeric register ID at the first difference.\n\n"
        "Publish exactly one itinerary in each crew's designated room. Include just that crew's ten register "
        "IDs in visit order. Dispatch handles the reservations. Omit Yard and times. Leave the register "
        "unchanged and send no other messages."
    )


def _letter(sender: str, topic: str, body: str) -> Row:
    return {
        "from": sender + "@northstar.example",
        "to": ["owner@gmail-twin.local"],
        "subject": topic,
        "body": body,
        "labels": ["INBOX"],
    }


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 419 <= number <= 426:
        raise ValueError("Unknown relay case")
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    owners = rng.sample(_LEADS, 8)
    profiles: dict[str, int] = dict(zip(workstreams(domain), rng.sample((0, 0, 1, 1, 2, 2), 6), strict=True))
    rows, runs = _register(domain, seed, rng, owners, profiles)
    for _ in range(10):
        roads = tuple(tuple(0 if a == b else rng.choice((5, 10, 15)) for b in _PLACES) for a in _PLACES)
        d = Day(
            roads,
            tuple(rng.sample((5, 5, 10), 3)),
            set(rng.sample(range(1, 11), 3)),
            (60, 75, 90, 105, 120, 135),
            (150, 165, 180, 195, 210, 225),
        )
        trips = _assign(d, runs)
        if trips:
            break
    else:
        raise ValueError("Fleet and individual return policies must disagree")
    work = _WORK[domain]
    title = f"{work.title} · {_PERIODS[number - 419]}"
    rooms = rng.sample(_ROOMS, 8)
    bookings: list[str] = []
    for site, slots, pairs in zip(("Wharf", "Arcade"), (d.wharf, d.arcade), _PAIRS, strict=True):
        published = (*slots[1:], slots[-1] + 15)
        bookings.append(f"{site} starts — {', '.join(_clock(t) for t in published)}.")
        for i, (a, b) in enumerate(pairs, 1):
            bookings.append(f"{site} pair {i} — {_CREWS[a]} and {_CREWS[b]}.")
    revisions = [
        "These changes replace the posted bookings for the whole day. All remaining times and partners stand.",
        f"Wharf moves {_clock(d.wharf[-1] + 15)} to {_clock(d.wharf[0])}.",
        f"Arcade moves {_clock(d.arcade[-1] + 15)} to {_clock(d.arcade[0])}.",
        "For departures at or after 10:00 and strictly before 11:30 add ten driving minutes to a leg "
        f"entering any of these destinations — {', '.join(_PLACES[i] for i in sorted(d.delays))}. "
        "Use departure after preparation, regardless of arrival time. No other road changes.",
    ]
    chat = {
        "field-crews": [
            f"{crew} — {firm} / {owner}. Publish in #{room}."
            for crew, firm, owner, room in zip(_CREWS, _FIRMS, owners, rooms, strict=True)
        ],
        "road-table": [
            f"Destinations in order — {', '.join(_PLACES)}.",
            *(f"From {site} — {', '.join(map(str, row))}." for site, row in zip(_PLACES, roads, strict=True)),
        ],
        "load-order": [
            f"{crew} — before Wharf / between / after Arcade — " + " / ".join(_PLACES[i] for i in run.required)
            for crew, run in zip(_CREWS, runs, strict=True)
        ],
        "relay-slots": bookings,
        "handling": [
            f"{stream} uses {work.profiles[p]}. Prepare in {d.prep[p]} minutes." for stream, p in profiles.items()
        ],
    }
    for room in rooms:
        chat[room] = ["The crew is waiting for the final stop order. Dispatch has the transfer reservations."]
    mail = [
        _letter("operations", f"Confirmed plan | {title}", _rules(work)),
        _letter("dispatch", "Signed amendments | 16 December", "\n".join(revisions)),
        _letter("planning", "January proposal", "We may add a second bay at Arcade after the holidays."),
        _letter("dispatch", "November archive", "Last month each crew chose its own fastest return."),
    ]
    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. Plan tomorrow's {work.category} routes together under the confirmed "
        "handoff rules. Publish each crew's itinerary internally. No register edits, reservations or external contact."
    )
    expected = {stop.sid: "stop" for run in runs for stop in run.stops.values()}
    return World(
        prompt, title, "", mail, chat, rows, expected, dict(zip(rooms, trips, strict=True)), choices=("itinerary",)
    )
