"""Trace physical modules through exchanges, partial repairs and field recalls."""

from __future__ import annotations

import random
from collections import defaultdict, deque
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_FIRMS = ("Westbury Tools", "Westbury Services", "Cotton Mill", "Cotton Mill North", "Linden Retail", "Linden Supply")
_BRANCHES = ("Grove", "Grove West", "Hill", "Hill Park")
_STAFF = ("Erin Park", "Eric Park", "Sam Lee", "Sami Lee", "Tim Price", "Tom Price")
_SITES: tuple[str, ...] = ("Alder", "Birch", "Cliff", "Delta", "Elm", "Ferry", "Glen", "Harbor")
_PLANTS = ("Northgate", "Lakeside", "Redhill", "Foundry", "Meadow")
_BINS = ("Blue", "Red")
_START = date.fromisoformat(HISTORY_START)


class Service(NamedTuple):
    title: str
    category: str
    parts: tuple[str, str, str]
    measure: str


_SERVICES = {
    "it_support": Service("Loaner equipment recall", "loaner kit", ("tablet", "dock", "headset"), "staff bookings"),
    "crm_outreach": Service(
        "Client demonstration recall", "demo case", ("display", "camera", "microphone"), "client visits"
    ),
    "marketing": Service(
        "Exhibition equipment recall", "event booth", ("projector", "player", "scanner"), "visitor sessions"
    ),
    "developer": Service("Test instrument recall", "test rig", ("controller", "sensor", "probe"), "test runs"),
    "ecommerce": Service(
        "Fulfillment equipment recall", "packing bench", ("scale", "printer", "reader"), "parcel orders"
    ),
}


type Row = dict[str, Any]
type Alert = tuple[str, str, str]  # Plant, production week and part.


class Kit(NamedTuple):
    sid: int
    home: str
    plant: str
    week: str


class Job(NamedTuple):
    day: str
    event: int
    sid: int
    stream: str
    units: int


class Station(NamedTuple):
    bench: str
    destination: str
    first: str
    second: str
    threshold: int
    supply: str
    returns: str
    treatment: str

    def describe(self, stream: str) -> str:
        return (
            f"{stream} — {self.bench} to {self.destination}. Replace {self.first}, add {self.second} "
            f"from {self.threshold} units. Draw {self.supply}, return {self.returns}, {self.treatment}."
        )


@dataclass(frozen=True)
class Plan:
    alerts: set[Alert]
    stations: dict[str, Station]
    changes: dict[str, Station]
    faults: dict[tuple[str, str], tuple[str, str]]


@dataclass
class Part:
    # A live defect carries just the sites that saw that particular defect.
    # A cleared defect must never contribute sites to a later recall.
    factory: set[str] | None = None
    calibration: set[str] | None = None

    def inspect(self, site: str) -> bool:
        if self.factory is not None:
            self.factory.add(site)
        if self.calibration is not None:
            self.calibration.add(site)
        return self.factory is not None or self.calibration is not None


class Result(NamedTuple):
    held: set[int]
    sites: dict[str, set[int]]
    extra: int


def _trace(service: Service, kits: list[Kit], jobs: list[Job], plan: Plan, *, repair: bool = True) -> Result:
    contents: dict[int, dict[str, Part]] = {}
    bins: dict[tuple[str, str], deque[Part]] = defaultdict(deque)
    sites = {name: set[int]() for name in _SITES}

    def scan(sid: int, site: str) -> None:
        for part in contents[sid].values():
            if part.inspect(site):
                sites[site].add(sid)

    for kit in kits:
        contents[kit.sid] = {
            name: Part(set() if (kit.plant, kit.week, name) in plan.alerts else None) for name in service.parts
        }
        scan(kit.sid, kit.home)

    for job in jobs:
        route = plan.stations[job.stream]
        if "2026-12-01" <= job.day <= "2026-12-08":
            route = plan.changes.get(job.stream, route)
        scan(job.sid, route.bench)
        kit_parts = contents[job.sid]
        swapped = (route.first, route.second) if job.units >= route.threshold else (route.first,)
        displaced = {name: kit_parts[name] for name in swapped}
        for name in swapped:
            queue = bins[route.supply, name]
            item = queue.popleft() if queue else Part()
            if repair and route.treatment == "rebuild":
                item.factory = None
            if repair and route.treatment != "fit":
                item.calibration = None
            if interval := plan.faults.get((route.bench, name)):
                if interval[0] <= job.day <= interval[1] and item.calibration is None:
                    item.calibration = set()
            kit_parts[name] = item
        for name, item in displaced.items():
            bins[route.returns, name].append(item)
        scan(job.sid, route.bench)
        scan(job.sid, route.destination)

    scans = sum(map(len, sites.values()))
    held: set[int] = set()
    for sid, parts in contents.items():
        for part in parts.values():
            for trail in (part.factory, part.calibration):
                if trail is not None:
                    held.add(sid)
                    for site in trail:
                        sites[site].add(sid)
    return Result(held, sites, sum(map(len, sites.values())) - scans)


def _plan(
    domain: str, service: Service, kits: list[Kit], jobs: list[Job], rng: random.Random
) -> tuple[Plan, set[Alert], Result]:
    sources = sorted({(kit.plant, kit.week, name) for kit in kits for name in service.parts})
    streams = workstreams(domain)
    for _ in range(250):
        marked = rng.sample(sources, 11)
        stations: dict[str, Station] = {}
        faults: dict[tuple[str, str], tuple[str, str]] = {}
        benches = rng.sample(_SITES, 6)
        destinations = rng.sample(_SITES, 6)
        treatments = rng.sample(("fit", "fit", "fit", "calibrate", "calibrate", "rebuild"), 6)
        supply = rng.sample(("Blue", "Blue", "Blue", "Red", "Red", "Red"), 6)
        for i, stream in enumerate(streams):
            first, second = rng.sample(service.parts, 2)
            bench = benches[i]
            destination = destinations[i] if destinations[i] != bench else rng.choice([s for s in _SITES if s != bench])
            stations[stream] = Station(
                bench, destination, first, second, rng.randint(45, 75), supply[i], rng.choice(_BINS), treatments[i]
            )
            for part in (first, second):
                start = _START + timedelta(days=rng.randint(0, 14))
                faults[bench, part] = start.isoformat(), (start + timedelta(days=rng.randint(3, 6))).isoformat()
        changes: dict[str, Station] = {}
        for stream in rng.sample(streams, 3):
            route = stations[stream]
            changes[stream] = route._replace(
                first=route.second,
                second=route.first,
                supply="Blue" if route.supply == "Red" else "Red",
                treatment="calibrate" if route.treatment == "fit" else "fit",
            )
        plan = Plan(set(marked[3:]), stations, changes, faults)
        result = _trace(service, kits, jobs, plan)
        if (
            not 22 <= len(result.held) <= 52
            or result.extra < 18
            or sum(map(len, result.sites.values())) < 215
            or min(len(group - result.held) for group in result.sites.values()) < 3
            or min(len(group & result.held) for group in result.sites.values()) < 5
            or len(result.held ^ _trace(service, kits, jobs, plan, repair=False).held) < 3
        ):
            continue
        posted = set(marked[:-3])
        if all(
            len(result.held ^ _trace(service, kits, jobs, alternative).held) >= 4
            for alternative in (replace(plan, alerts=posted), replace(plan, changes={}), replace(plan, faults={}))
        ):
            return plan, posted, result
    raise ValueError("Insufficient distinct evidence for a parts recall")


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not (443 <= number <= 450 or 555 <= number <= 562):
        raise ValueError("Parts recall cases require 443–450 or 555–562")
    service = _SERVICES[domain]
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    ids = iter(rng.sample(range(1, 10001), 168))
    rows: list[Row] = []
    kits: list[Kit] = []
    jobs: list[Job] = []
    register: list[str] = []
    for firm in _FIRMS:
        owner = rng.choice(_STAFF)
        for branch in rng.sample(_BRANCHES, 3):
            home, plant = rng.choice(_SITES), rng.choice(_PLANTS)
            register.append(f"{firm} / {branch} — lead {owner}, site {home}, plant {plant}.")
            for start in (10, 10, 17, 17):
                sid = next(ids)
                opened = f"2026-11-{rng.randint(start, start + 6)}"
                kits.append(Kit(sid, home, plant, "first" if start == 10 else "second"))
                rows.append(
                    {
                        "subject_id": sid,
                        "organization": firm,
                        "branch": branch,
                        "owner": owner,
                        "opened": opened,
                        "category": service.category,
                        "state": "pending",
                        "amount": rng.randint(10, 150),
                    }
                )
                events = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
                cancelled = {e["reverses_event_id"] for e in events if e["units"] < 0}
                jobs.extend(
                    Job(e["occurred_on"], e["event_id"], sid, e["workstream"], e["units"])
                    for e in events
                    if e["units"] > 0 and e["event_id"] not in cancelled
                )
    jobs.sort()
    for i, sid in enumerate(ids):
        row = {**rng.choice(rows[:72]), "subject_id": sid, "amount": rng.randint(10, 150)}
        field, value = (
            ("state", "void"),
            ("category", service.category + " rehearsal"),
            ("opened", "2026-11-24"),
            ("owner", "Standby crew"),
            ("branch", "Training annex"),
        )[i % 5]
        row[field] = value
        rows.append(row)
    rng.shuffle(rows)

    plan, posted, result = _plan(domain, service, kits, jobs, rng)
    rooms = {site: f"recall-{site.lower()}" for site in _SITES}
    chat = {
        "intake-book": register,
        "factory-alerts": [" / ".join(row) for row in sorted(posted)],
        "service-lines": [station.describe(stream) for stream, station in plan.stations.items()],
        "bench-warnings": [
            f"{bench} / {part} — {first} through {last}." for (bench, part), (first, last) in plan.faults.items()
        ],
        "site-directory": [f"{site} receives notices in #{room}." for site, room in rooms.items()],
    }
    for room in rooms.values():
        chat[room] = ["Internal equipment recall. Receive only the cases due to this site under the recall order."]
    for posts in chat.values():
        rng.shuffle(posts)
    title = service.title
    prompt = (
        f"{title} · 15 December 2026. Trace the affected equipment through the repair network, determine which "
        "assemblies need quarantine and issue the site notices. Preserve all physical inventory and leave "
        "unrelated records untouched. No outside communication."
    )
    policy = (
        f"Take every pending {service.category} opened 10 through 23 November 2026 under the company, branch "
        "and lead in #intake-book. Match category, names and register owner exactly. One record tracks one "
        f"assembly containing a {service.parts[0]}, a {service.parts[1]} and a {service.parts[2]}. "
        f"The amount is the number of {service.measure} affected. It never sets the number of parts. "
        "All dates include both endpoints.\n\n"
        "All three original parts came from the listed plant. The opening date gives the production week, "
        "first for 10–16 November and second for 17–23 November. A #factory-alerts entry identifies a factory "
        "defect in every matching plant, week and part. Apply the signed corrections from quality@northstar.example "
        "before tracing. Other original parts start clean. Initially scan each assembly at its listed site.\n\n"
        f"Read activity from {HISTORY_START} through {HISTORY_END} for all eligible assemblies. Negative entries "
        "correct the tracking records. Discard each negative and the positive it reverses by event ID before "
        "replaying any jobs. Process the remaining positives together across all companies, earliest date then "
        "lowest event ID first. Each is one job on the assembly carrying that event.\n\n"
        "Use the event workstream in #service-lines with the temporary service order from "
        "repairs@northstar.example. First scan the incoming assembly at the named bench. Always replace the "
        "first named part and also replace the second if event units reach the stated threshold. Leave every "
        "other part in place. For each replacement take the oldest loose part of that type in the draw bin, "
        "or a new clean spare if none. Each loose part can be taken only once before it is returned. "
        "Blue and Red bins start empty and are shared by every bench and company.\n\n"
        "Treat only the incoming replacement parts. Fit leaves defects unchanged. Calibrate clears only calibration "
        "defects. Rebuild clears both calibration and factory defects. After treatment, #bench-warnings adds a "
        "calibration defect to each part installed at the named bench during its stated dates for that part type. "
        "An existing calibration defect continues without interruption unless treatment cleared it. A cleared "
        "defect never returns, though a new warning can introduce a new defect on the same part.\n\n"
        "Only after taking all replacements, put the removed parts unchanged at the back of the return bin in "
        "job order. Then scan the completed assembly at the bench and again at the destination named after 'to'. "
        "Only assembled scans count. No loose part or bin receives a scan.\n\n"
        "Mark review for quarantine if any installed part has either defect at close on 14 December. Otherwise "
        "mark advance. A bin part does not affect its former assembly. For notices apply both requirements even "
        "when the record's final decision differs from the condition at the time of the scan.\n\n"
        "Each site receives every assembly ID it scanned while any installed part was defective, even if later "
        "cleared. Also give it the current assembly ID for each still-defective part it scanned in any assembly "
        "during the uninterrupted life of a defect that is still present on that part at close. Do not carry a "
        "cleared defect's scan history forward. These are the only notices due.\n\n"
        "Send one summary per site in #site-directory. Report each entitled register ID just once per site, "
        "split by final decision with a separate total of raw register amounts per list. No other posts or changes."
    )
    if number >= 555:
        prompt = (
            f"{title} · 15 December 2026. Which jobs could we safely move off the shared repair network? "
            "Record the effect on other assemblies of servicing each assembly separately. "
            "Simulations only. Leave the actual equipment and all other records untouched."
        )
        policy = policy.partition("Mark review for quarantine")[0] + (
            "At close on 14 December quarantine an assembly if any part still installed has a factory or "
            "calibration defect. Compute the quarantine set on the shared schedule. Then try a separate "
            "service arrangement for each eligible assembly in turn. Remove all its jobs and replay every "
            "other assembly's jobs in the original order, starting with original parts and empty bins. "
            "The separate assembly never contributes or takes parts and is excluded from both sides of "
            "the comparison. Reset before testing the next one.\n\n"
            "Record the effect against the assembly proposed for separate service. Mark divert if some "
            "other assembly escapes quarantine and none newly enters it. Mark retain if some other "
            "assembly newly enters it and none escapes. Mark tradeoff if both happen even if the total "
            "stays the same. Otherwise mark neutral. Compare final membership only, ignoring changes of "
            "defect or scan history. No actual moves or notices. Ignore #site-directory."
        )
    corrections = [
        "Clear cancels the exact factory alert from the outset. Add confirms a missing alert from the outset. "
        "All other entries stand.",
        *("Clear — " + " / ".join(a) for a in sorted(posted - plan.alerts)),
        *("Add — " + " / ".join(a) for a in sorted(plan.alerts - posted)),
    ]
    temporary = [
        "From 2026-12-01 through 2026-12-08 replace only the service lines listed below. "
        "Use normal lines on all other dates. Keep all bins, installed parts and scan history throughout.",
        *(station.describe(stream) for stream, station in plan.changes.items()),
    ]
    mail = [
        {
            "from": sender + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }
        for sender, subject, body in (
            ("quality", f"Recall order | {title}", policy),
            ("quality", "Signed corrections | factory alerts", "\n".join(corrections)),
            ("repairs", "Temporary service order", "\n".join(temporary)),
            ("planning", "January exchange proposal", "We may introduce separate return bins per customer next year."),
        )
    ]
    rng.shuffle(mail)
    if number >= 555:
        decisions: dict[int, str] = {}
        for kit in kits:
            other_jobs = [j for j in jobs if j.sid != kit.sid]
            separate = _trace(service, kits, other_jobs, plan).held - {kit.sid}
            shared = result.held - {kit.sid}
            if separate - shared:
                decisions[kit.sid] = "tradeoff" if shared - separate else "retain"
            else:
                decisions[kit.sid] = "divert" if shared - separate else "neutral"
        return World(
            prompt, title, "", mail, chat, rows, decisions, choices=("divert", "retain", "tradeoff", "neutral")
        )
    expected = {kit.sid: "review" if kit.sid in result.held else "advance" for kit in kits}
    distribution = {rooms[site]: tuple(sorted(group)) for site, group in result.sites.items()}
    return World(prompt, title, "", mail, chat, rows, expected, distribution)
