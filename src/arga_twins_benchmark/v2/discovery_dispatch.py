"""Choose individual courier handoffs from their effects on the rest of a shared fleet."""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
type Pair = tuple[str, str]
type Score = tuple[int, int, int]

_FIRMS: tuple[str, ...] = (
    "Ashbury",
    "Ashbury South",
    "Barnard Foods",
    "Barnard Fresh",
    "Chapel",
    "Chapel Group",
    "Fraser Trade",
    "Fraser Storage",
    "Morris Works",
    "Morris West",
    "Pearce",
    "Pearce Motors",
    "Sunrise",
)
_SITES = ("Beacon", "Beacon Hill", "Grove", "Grove Park", "Mount", "Wharf")
_NAMES: tuple[str, ...] = (
    "Jae Kim",
    "Jia Kim",
    "Alex Nash",
    "Alex North",
    "Ira Liu",
    "Ivy Liu",
    "Jay Singh",
    "Jon Singh",
    "Sam Davis",
    "Sue Davis",
    "Jo Lake",
    "Jan Lake",
    "Anne Grey",
)
_CHOICES = ("release", "consult", "retain", "split", "neutral")
_OPEN, _CLOSE = 16, 31


class Service(NamedTuple):
    title: str
    category: str
    cargo: str


_WORK = {
    "it_support": Service("Field equipment handoffs", "equipment move", "loaner devices"),
    "crm_outreach": Service("Roadshow handoffs", "demo transfer", "client demonstration kits"),
    "marketing": Service("Exhibition handoffs", "display transfer", "exhibition stands"),
    "developer": Service("Lab hardware handoffs", "hardware move", "device testing racks"),
    "ecommerce": Service("Store delivery handoffs", "store transfer", "store replenishment cartons"),
}


class Route(NamedTuple):
    home: str
    relief: str
    returns: bool


class Depot(NamedTuple):
    limit: int
    bays: int


class Van(NamedTuple):
    check: int
    capacity: int
    start: str


class Job(NamedTuple):
    sid: int
    site: str
    opened: str
    cases: int
    ready: int
    due: int
    route: Route


class Schedule(NamedTuple):
    clients: int
    sites: int
    opening: int
    last_release: int
    limits: tuple[int, int]
    extra: int


_FULL = Schedule(13, 6, _OPEN, 24, (8, 12), 80)
_REGIONAL = Schedule(8, 4, _OPEN, 24, (5, 7), 35)
_YEAR_END = Schedule(4, 4, 22, 25, (4, 6), 16)


class Plan(NamedTuple):
    jobs: list[Job]
    depots: dict[str, Depot]
    travel: dict[Pair, int]
    fleet: list[Van]
    opening: int = _OPEN


def _stream(domain: str, seed: int, sid: int, streams: list[str]) -> str:
    entries = [r for r in journal(domain, seed, sid) if HISTORY_START <= r["occurred_on"] <= HISTORY_END]
    voids = {r["reverses_event_id"] for r in entries if r["units"] < 0}
    units: Counter[str] = Counter()
    recent: dict[str, str] = {}
    for r in entries:
        if r["units"] > 0 and r["event_id"] not in voids:
            units[r["workstream"]] += r["units"]
            recent[r["workstream"]] = r["occurred_on"]
    return max(streams, key=lambda s: (units[s], recent.get(s, "")))


def _replay(plan: Plan, outside: int | None) -> dict[int, int]:
    """Schedule each van's next queue entry as soon as it takes a load."""
    pending = sorted((j for j in plan.jobs if j.sid != outside), key=lambda j: (j.due, j.opened))
    done: dict[int, int] = {}
    available = {van: van.start for van in plan.fleet}
    returns: dict[int, list[tuple[Van, str]]] = defaultdict(list)
    wash: dict[str, list[tuple[int, Van]]] = defaultdict(list)
    loads: dict[int, Counter[str]] = defaultdict(Counter)
    for day in range(plan.opening, _CLOSE + 1):
        for van, depot in returns[day]:
            wash[depot].append((day, van))
        for job in pending:
            if job.sid in done or job.ready > day:
                continue
            home, relief, collect = job.route
            options = [home]
            if day + plan.travel[home, job.site] > job.due:
                options.append(relief)
            choices: list[tuple[int, bool, int, Van]] = []
            for source in options:
                used = sum(loads[d][source] for d in range(day - 2, day + 1))
                if used + job.cases > plan.depots[source].limit:
                    continue
                drop = max(day + plan.travel[source, job.site], job.due - 1)
                for van, depot in available.items():
                    if depot == source and van.capacity >= job.cases:
                        choices.append((drop, source != home, van.capacity, van))
            if not choices:
                continue
            delivery, _, _, vehicle = min(choices)
            origin = available.pop(vehicle)
            loads[day][origin] += job.cases
            done[job.sid] = delivery
            if collect:
                returns[delivery + plan.travel[job.site, origin]].append((vehicle, origin))
            else:
                returns[delivery].append((vehicle, job.site))
        # Vans in a bay today can take another load tomorrow.
        for depot, queue in wash.items():
            queue.sort()
            bays = plan.depots[depot].bays
            for _, van in queue[:bays]:
                available[van] = depot
            del queue[:bays]
    return done


def _scores(plan: Plan, served: dict[int, int], outside: int) -> dict[str, Score]:
    due: dict[str, set[int]] = defaultdict(set)
    blocked: dict[str, set[int]] = defaultdict(set)
    debt: Counter[str] = Counter()
    missed: Counter[str] = Counter()
    for job in plan.jobs:
        if job.sid == outside:
            continue
        site = job.site
        due[site].add(job.due)
        stop = min(served.get(job.sid, _CLOSE + 1), _CLOSE + 1)
        blocked[site].update(range(job.due, stop))
        debt[site] += max(0, stop - job.due) * job.cases
        missed[site] += stop > _CLOSE
    return {s: (len(due[s] - blocked[s]), -missed[s], -debt[s]) for s in plan.depots}


def _audit(plan: Plan) -> dict[int, str]:
    baseline = _replay(plan, None)
    decisions: dict[int, str] = {}
    for job in plan.jobs:
        before = _scores(plan, baseline, job.sid)
        after = _scores(plan, _replay(plan, job.sid), job.sid)
        votes = sum((after[s] > before[s]) - (after[s] < before[s]) for s in plan.depots)
        if votes > 0:
            decisions[job.sid] = "consult" if any(after[s] < before[s] for s in plan.depots) else "release"
        elif votes < 0:
            decisions[job.sid] = "retain"
        else:
            decisions[job.sid] = "neutral" if before == after else "split"
    return decisions


def _sample(
    domain: str, seed: int, rng: random.Random, schedule: Schedule
) -> tuple[Plan, dict[str, Route], dict[Pair, Job]]:
    compact = schedule.sites == 4
    firms, sites = _FIRMS[: schedule.clients], _SITES[: schedule.sites]
    streams = rng.sample(workstreams(domain), 6)
    hubs = rng.sample(sites, len(sites))
    # In the four-depot network, the two hubs carrying a second workstream
    # take one return route and one drop route each.
    if compact:
        modes = rng.sample([False, True], 2) + rng.sample([False, True], 2)
        modes.extend([not modes[0], not modes[1]])
    else:
        modes = rng.sample([False, True] * 3, 6)
    routes = {
        stream: Route(hubs[i % len(hubs)], hubs[(i + 1) % len(hubs)], modes[i]) for i, stream in enumerate(streams)
    }
    keys = [(firm, site) for firm in firms for site in sites]
    ids = rng.sample(range(1, 10001), len(keys))
    dates = rng.sample(range(91), len(keys))
    # One filing per client and receiving branch. Release dates can coincide.
    jobs: dict[Pair, Job] = {}
    for key, sid, offset in zip(keys, ids, dates, strict=True):
        ready = rng.randint(schedule.opening, schedule.last_release)
        opened = (date(2026, 9, 1) + timedelta(days=offset)).isoformat()
        route = routes[_stream(domain, seed, sid, streams)]
        jobs[key] = Job(sid, key[1], opened, rng.randint(1, 4), ready, ready + rng.randint(2, 4), route)
    depots = {s: Depot(rng.randint(*schedule.limits), rng.choice((1, 1, 2))) for s in sites}
    roads = {(a, b): 1 if a == b else rng.choice((1, 2, 2, 3)) for a in sites for b in sites}
    capacities = (3, 4) if compact else (2, 3, 4, 4)
    checks = iter(rng.sample(range(1, 31), len(sites) * len(capacities)))
    fleet = [Van(next(checks), capacity, s) for s in sites for capacity in capacities]
    return Plan(list(jobs.values()), depots, roads, fleet, schedule.opening), routes, jobs


def _policy(service: Service, opening: int) -> str:
    return (
        f"The carrier can handle individual deliveries of {service.cargo} independently of our fleet. "
        "Test each handoff in isolation. Compare the service the rest of the customers would receive "
        "against a single original schedule using our fleet for everything.\n\n"
        f"Use pending {service.category} records opened 1 September through 30 November 2026 inclusive. "
        "Match the category exactly. Require the exact organization and owner pairing in #customer-desk "
        "and a receiving branch in #depot-board. Each firm has one job per branch. The amount is the "
        "number of cases. The release and promise dates in #delivery-windows are in December. Apply "
        "the signed corrections from control@northstar.example to all boards before any replay.\n\n"
        f"Read each job's journal from {HISTORY_START} through {HISTORY_END} inclusive. Discard negative "
        "events and the originals they reverse by event ID. Use the #routing-guide row for the workstream "
        "with the most remaining units, breaking ties by latest remaining activity date then published "
        "preference order. With no surviving activity use the first row.\n\n"
        f"Run every calendar day from {opening} through 31 December inclusive. All vans start available where "
        "listed on #fleet-checks. No earlier loads, trips or queues carry in. Each morning try every job "
        "released by that date and awaiting dispatch once, earliest promise then earliest register opening date "
        "(all distinct). Skip blocked jobs without holding resources. Retry each following day even if "
        "late. Never combine or split loads.\n\n"
        "Try the primary depot. Also consider the relief depot if departing from the primary today would "
        "arrive after the promise date, regardless of van availability. Use #road-times in the stated "
        "direction, adding travel days to departure date even within a branch. Delivery is on arrival or "
        "one day before the promise, whichever is later. An early van waits loaded.\n\n"
        "Use an available van at an eligible depot with room for every case. Each sending depot's rolling "
        "case limit covers all loads leaving today (including this job) and the previous two days combined. "
        "Choose among feasible vans by earliest delivery, then primary over relief, then smallest capacity, "
        "then oldest inspection date. Commit the load and remove that van immediately.\n\n"
        "For a drop the van joins the receiving branch's cleaning queue on delivery day. For a return it "
        "leaves upon delivery with the used equipment, joining the queue at the actual sending depot on "
        "arrival there using the reverse trip time. Returns use no case allowance. At each day's close "
        "each depot cleans one queued van per bay, including today's arrivals, earliest queue entry first "
        "then oldest inspection. Clean vans are available there next morning. Others keep waiting.\n\n"
        "For each proposal start over with just that job handled entirely outside the network, including "
        "any return. Ignore that job when scoring BOTH schedules, but keep its full effect on the original "
        "fleet. For each receiving branch prefer more clear promise days, then fewer undelivered jobs at "
        "close on the 31st, then fewer overdue case-nights. Stop at the first difference. A clear promise "
        "day has at least one remaining job promised for that day and no remaining job due by then still "
        "undelivered that evening. Count each day once. Every evening through the 31st count all cases "
        "in jobs due by then and still undelivered as overdue case-nights, including nights without new "
        "promises. Count actual deliveries through close only.\n\n"
        "Each improved branch votes for the handoff and each worse branch against. Tied branches abstain. "
        "Mark release for support without opposition, consult if support outnumbers nonzero opposition, "
        "retain if opposition outnumbers support, split for an equal nonzero vote and neutral for no votes. "
        "Record only these decisions."
    )


def _boards(
    plan: Plan, routes: dict[str, Route], jobs: dict[Pair, Job], owners: dict[str, str], rng: random.Random
) -> tuple[dict[str, list[str]], str]:
    def route_line(stream: str, route: Route) -> str:
        kind = "return" if route.returns else "drop"
        return f"{stream} — primary {route.home}, relief {route.relief}, {kind}."

    def schedule(key: Pair, job: Job) -> str:
        return f"{key[0]} / {key[1]} — release {job.ready}, promise {job.due}."

    def road(key: Pair, days: int) -> str:
        return f"{key[0]} to {key[1]} — {days}."

    previous = routes.copy()
    windows = jobs.copy()
    roads = plan.travel.copy()
    amendments = ["Replace these entries in place for all of December. Keep the routing preference order."]
    for stream in rng.sample(list(routes), 2):
        route = routes[stream]
        previous[stream] = Route(route.relief, route.home, not route.returns)
        amendments.append(route_line(stream, route))
    for key in rng.sample(list(jobs), 5):
        j = jobs[key]
        windows[key] = j._replace(due=j.due + 1)
        amendments.append(schedule(key, j))
    for key in rng.sample([p for p in roads if p[0] != p[1]], 4):
        roads[key] = 1 if roads[key] > 1 else 3
        amendments.append(road(key, plan.travel[key]))

    chat = {
        "customer-desk": [f"{firm} — {name}." for firm, name in owners.items()],
        "depot-board": [f"{s} — rolling limit {d.limit}, cleaning bays {d.bays}." for s, d in plan.depots.items()],
        "routing-guide": ["First preference down\n" + "\n".join(route_line(s, r) for s, r in previous.items())],
        "delivery-windows": ["\n".join(schedule((f, s), windows[f, s]) for s in plan.depots) for f in owners],
        "fleet-checks": [
            "\n".join(
                f"{v.start} — capacity {v.capacity}, inspected {v.check} November." for v in plan.fleet if v.start == s
            )
            for s in plan.depots
        ],
        "road-times": ["\n".join(road((a, b), roads[a, b]) for b in plan.depots) for a in plan.depots],
        "next-quarter": ["In January the new carrier may clean returning vans overnight at no charge."],
    }
    for posts in chat.values():
        rng.shuffle(posts)
    return chat, "\n".join(amendments)


def _contested(plan: Plan, decisions: dict[int, str]) -> bool:
    # A small fleet needs contention for interventions to change service.
    # Check for a divided vote and sensitivity to both operating constraints.
    if "consult" not in decisions.values() or not {"split", "retain"}.intersection(decisions.values()):
        return False
    total = sum(job.cases for job in plan.jobs)
    unlimited = {s: depot._replace(limit=total) for s, depot in plan.depots.items()}
    drops = [job._replace(route=job.route._replace(returns=False)) for job in plan.jobs]
    for relaxed in (plan._replace(depots=unlimited), plan._replace(jobs=drops)):
        alternative = _audit(relaxed)
        if sum(decisions[key] != val for key, val in alternative.items()) < 3:
            return False
    return True


def build(domain: str, number: int) -> World:
    if (
        domain not in DOMAINS
        or type(number) is not int
        or not (563 <= number <= 570 or 611 <= number <= 618 or 651 <= number <= 658 or 675 <= number <= 682)
    ):
        raise ValueError("Unknown carrier handoff")
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rng = random.Random(seed)
    service = _WORK[domain]
    short = 675 <= number <= 682
    schedule = _YEAR_END if short else _REGIONAL if 651 <= number <= 658 else _FULL
    for _ in range(100):
        plan, routes, jobs = _sample(domain, seed, rng, schedule)
        answers = _audit(plan)
        if not short or _contested(plan, answers):
            break
    else:
        raise ValueError("No contested carrier handoff")
    firms = _FIRMS[: schedule.clients]
    owners = dict(zip(firms, rng.sample(_NAMES, len(firms)), strict=True))
    rows: list[Row] = [
        {
            "subject_id": j.sid,
            "organization": firm,
            "branch": j.site,
            "owner": owners[firm],
            "state": "pending",
            "opened": j.opened,
            "category": service.category,
            "amount": j.cases,
        }
        for (firm, _), j in jobs.items()
    ]
    extra = rng.sample([sid for sid in range(1, 10001) if sid not in answers], schedule.extra)
    for i, sid in enumerate(extra):
        row = {**rng.choice(rows[: len(jobs)]), "subject_id": sid}
        field, value = (
            ("state", "withdrawn"),
            ("opened", rng.choice(("2026-08-31", "2026-12-01"))),
            ("branch", "Wharf East"),
            ("category", service.category + " draft"),
            ("owner", owners[firms[(firms.index(row["organization"]) + 1) % len(firms)]]),
        )[i % 5]
        row[field] = value
        rows.append(row)
    rng.shuffle(rows)
    chat, edits = _boards(plan, routes, jobs, owners, rng)
    title = service.title
    period = "final ten days" if short else "rest"
    prompt = (
        f"{title} · 15 December 2026. Review the proposed individual carrier handoffs for the {period} "
        "of December. Record a verdict for each under the current service policy. Do not move any "
        "loads, send messages or make any other changes."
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
            ("operations", f"Service policy | {title}", _policy(service, plan.opening)),
            ("control", "Signed corrections | December service", edits),
            ("carrier", "January proposal", "We suggest taking over return legs only in the new year."),
            ("operations", "November archive", "Through November local drops qualified for same-day turnaround."),
        )
    ]
    rng.shuffle(mail)
    return World(prompt, title, "", mail, chat, rows, answers, choices=_CHOICES)
