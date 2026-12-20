"""Compare one directed service change at a time under correlated disruptions."""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS


class Service(NamedTuple):
    title: str
    category: str
    network: str
    units: str


_SERVICES = {
    "it_support": Service("Support continuity", "queue transfer", "service desk escalation", "tickets per hour"),
    "crm_outreach": Service("Lead routing resilience", "referral link", "partner enquiry routing", "leads per hour"),
    "marketing": Service("Campaign continuity", "syndication link", "campaign distribution", "assets per hour"),
    "developer": Service("Mirror failover", "replication link", "artifact replication", "packages per hour"),
    "ecommerce": Service("Delivery continuity", "linehaul change", "parcel forwarding", "cartons per hour"),
}
_PERIODS = (
    "December review",
    "Peak coverage",
    "Winter trials",
    "Continuity exercise",
    "Annual inspection",
    "Resilience audit",
    "Disruption trials",
    "Year end",
)
_FIRMS = (
    "Lennox Stores",
    "Lennox Stores West",
    "Abel Trading",
    "Abel Trade",
    "Harper Projects",
    "Harper Project Group",
)
_LEADS: tuple[str, ...] = ("Hana Lee", "Hanna Lee", "Ali Wong", "Alia Wong", "Ted Park", "Teo Park")
_NODES = ("Alder", "Beacon", "Canal", "Delta", "Elm", "Forge", "Grove", "Hill", "Inlet", "Jetty", "Knoll", "Lake")
_AREAS = ("North", "Central", "Coastal", "West", "Metro", "South", "East", "Highlands")
_PORTS = ("amber", "blue", "green")
_LABELS = ("regression", "mixed", "exposure", "restore", "harden", "unchanged")
type Row = dict[str, Any]
type Port = tuple[int, int]
type Checks = set[tuple[int, int]]


class Line(NamedTuple):
    target: int
    area: int
    capacity: int


type Network = dict[Port, Line]


class Drill(NamedTuple):
    closed: int
    down: int
    reduced: int


class Guarantee(NamedTuple):
    source: int
    target: int
    floor: int
    hops: int
    pair: bool


@dataclass(frozen=True)
class Audit:
    monitors: set[int]
    drills: list[Drill]
    contracts: list[Guarantee]


def _register(
    domain: str, seed: int, offices: list[int], leads: list[str], ports: dict[str, int], rng: random.Random
) -> tuple[list[Row], dict[int, tuple[Port, Line]]]:
    ids = iter(rng.sample(range(1, 10001), 120))
    rows: list[Row] = []
    proposals: dict[int, tuple[Port, Line]] = {}
    category = _SERVICES[domain].category
    for i, firm in enumerate(_FIRMS):
        source = offices[i]
        for target in rng.sample([j for j in range(len(_NODES)) if j != source], 10):
            for flag in ("live", rng.choice(("owner", "category", "state", "date"))):
                sid = next(ids)
                day = rng.choice((1, 14)) if flag == "date" else rng.randint(2, 13)
                cap = rng.randrange(35, 115, 5)
                rows.append(
                    {
                        "subject_id": sid,
                        "organization": firm,
                        "branch": _NODES[target],
                        "owner": leads[i - 1] if flag == "owner" else leads[i],
                        "category": category + (" forecast" if flag == "category" else ""),
                        "state": "paused" if flag == "state" else "pending",
                        "amount": cap,
                        "opened": f"2026-12-{day:02d}",
                    }
                )
                if flag != "live":
                    continue
                entries = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
                removed = {e["reverses_event_id"] for e in entries}
                live = [e for e in entries if e["units"] > 0 and e["event_id"] not in removed]
                if not live:
                    raise ValueError("No commissioning data")
                stream = live[-1]["workstream"]
                peak = max(e["units"] for e in live if e["workstream"] == stream)
                trial = Line(target, _AREAS.index(live[-1]["region"]), min(peak, cap))
                proposals[sid] = ((source, ports[stream]), trial)
    rng.shuffle(rows)
    return rows, proposals


def _configuration(offices: list[int], rng: random.Random) -> tuple[Network, Audit]:
    ring = rng.sample(range(len(_NODES)), len(_NODES))
    stride = rng.choice((3, 4, 5))
    lines: Network = {}
    for i, source in enumerate(ring):
        for port, shift in enumerate(rng.sample((1, -1, stride), 3)):
            end = ring[(i + shift) % len(ring)]
            lines[source, port] = Line(end, rng.randrange(len(_AREAS)), rng.randrange(35, 105, 5))
    monitors = set(rng.sample(ring, 5))
    drills = [Drill(-1, -1, -1)]
    for area, node in enumerate(rng.sample(ring, len(_AREAS))):
        slow = rng.choice([i for i in range(len(_AREAS)) if i != area])
        drills.append(Drill(node, area, slow))
    contracts: list[Guarantee] = []
    for source in offices:
        for i, end in enumerate(rng.sample([n for n in ring if n != source], 3)):
            floor = rng.choice((30, 35, 40, 45, 50))
            contracts.append(Guarantee(source, end, floor, rng.choice((3, 4, 5)), i != 0))
    return lines, Audit(monitors, drills, contracts)


def _active(lines: Network, drill: Drill, monitors: set[int]) -> list[list[Line]]:
    # All operating sites start online. Loss of a second distinct qualifying
    # feeder can disable another site, including the endpoint of a contract.
    outgoing: list[list[Line]] = [[] for _ in _NODES]
    feeders: dict[int, set[int]] = {node: set() for node in monitors}
    for (source, _), (target, area, cap) in lines.items():
        if area == drill.down:
            continue
        if area == drill.reduced:
            cap = max(0, cap - 25)
        outgoing[source].append(Line(target, area, cap))
        if target in feeders and cap >= 35:
            feeders[target].add(source)
    offline = {drill.closed}
    while lost := {v for v, incoming in feeders.items() if v not in offline and len(incoming - offline) < 2}:
        offline.update(lost)
    return [
        [] if origin in offline else [line for line in group if line.target not in offline]
        for origin, group in enumerate(outgoing)
    ]


def _meets(graph: list[list[Line]], g: Guarantee) -> bool:
    # Low bits record interior sites. Higher bits record every region on the path.
    # Endpoints can be shared, and a region may recur within one path.
    paths: list[int] = []
    stack = [(g.source, 0, g.hops)]
    while stack:
        node, used, left = stack.pop()
        for dest, area, capacity in graph[node]:
            if capacity < g.floor or dest == g.source or used & (1 << dest):
                continue
            span = used | (1 << (len(_NODES) + area))
            if dest == g.target:
                if not g.pair or any(not (candidate & span) for candidate in paths):
                    return True
                paths.append(span)
            elif left > 1:
                stack.append((dest, span | (1 << dest), left - 1))
    return False


def _checks(lines: Network, audit: Audit) -> Checks:
    passed: Checks = set()
    for i, drill in enumerate(audit.drills):
        graph = _active(lines, drill, audit.monitors)
        passed.update((i, j) for j, rule in enumerate(audit.contracts) if _meets(graph, rule))
    return passed


def _classify(before: Checks, after: Checks) -> str:
    losses, gains = before - after, after - before
    if any(i == 0 for i, _ in losses):
        return "regression"
    if losses:
        return "mixed" if gains else "exposure"
    if any(i == 0 for i, _ in gains):
        return "restore"
    return "harden" if gains else "unchanged"


def _evaluate(proposals: dict[int, tuple[Port, Line]], lines: Network, audit: Audit) -> dict[int, str]:
    initial = _checks(lines, audit)
    return {sid: _classify(initial, _checks({**lines, port: trial}, audit)) for sid, (port, trial) in proposals.items()}


def _policy(service: Service) -> str:
    return (
        f"Review the {service.network} network as of 15 December 2026. Rates are in {service.units}. "
        f"Include only pending {service.category} records opened 2 through 13 December 2026 inclusive with "
        "the exact organization and owner in #site-register. Match the category exactly. The register gives "
        "the destination in branch and the proposed maximum rate in amount. The site register gives the source.\n\n"
        "The live network has three outgoing ports per site. Use #live-links with the signed corrections from "
        "control@northstar.example for the baseline. All links are directed. Test each proposal separately "
        "against that same corrected baseline. Replace the whole line on the indicated source port for that "
        "trial only. Keep all other lines, including any parallel links. Neither the old destination, region "
        "nor rate carries over. Never install changes or combine proposals.\n\n"
        f"For each eligible proposal read its operating history from {HISTORY_START} through {HISTORY_END} "
        "inclusive, including activity before opening. Ignore negative postings and remove any originals "
        "they reverse using the linked event number. Take the latest remaining positive posting, higher "
        "event number last on a date. Its journal region is the proposed link's region. Its workstream "
        "determines the port in #port-assignments. Cap the proposal at the largest surviving single posting "
        "in that exact workstream on this record. Each unit proves one unit of hourly throughput.\n\n"
        "Run every guarantee in #service-levels under normal conditions and again under each drill in "
        "#disruptions. Each guarantee and condition is a separate pass or fail. Test all of them on the "
        "baseline and again for each proposed network. Apply the resilience manual from control to each "
        "network afresh. Changes can affect contracts anywhere.\n\n"
        "Compare the same guarantee in the same condition. A loss is a pass becoming a fail. A gain is a "
        "fail becoming a pass. A change in the route alone does not count. Use the first applicable mark.\n"
        "regression — any loss under normal conditions, even with gains.\n"
        "mixed — both losses and gains.\n"
        "exposure — any other loss.\n"
        "restore — any gain under normal conditions.\n"
        "harden — any other gain.\n"
        "unchanged — no gain or loss.\n\n"
        "Record only these decisions in the register. Leave all other records untouched. No messages or "
        "operational changes."
    )


def _manual(monitors: set[int]) -> str:
    return (
        "Normal conditions start with all sites and regions in service at their full rates. Each drill "
        "starts independently. Close the named site, drop every line in the lost region across the network "
        "and reduce each line in the restricted region by 25 units, to a minimum of zero. A closed site "
        "loses all incoming and outgoing lines.\n\n"
        f"The sites with automatic isolation are {', '.join(_NODES[i] for i in sorted(monitors))}. "
        "Under every condition, including normal, close any such site receiving direct lines of at least "
        "35 units each from fewer than two distinct open source sites. Use the effective rates after "
        "disruption. Parallel lines from one source count at most once. No route or regional independence "
        "test applies to these feeds. Repeat closures until no further site must close. Other sites never "
        "isolate automatically.\n\n"
        "Each guarantee requires the stated number of directed paths between its exact endpoints. A closed "
        "endpoint fails. Every path must visit each site at most once, stay within the listed maximum "
        "number of links and meet the full minimum rate on every link. Never add rates together.\n\n"
        "Where two paths are required, find any pair sharing no intermediate site and no link region. "
        "Only their two endpoint sites may be shared. The same region may repeat within one path. A direct "
        "line still uses its region. Judge each guarantee independently with all links available again."
    )


def _letter(sender: str, subject: str, body: str) -> Row:
    return {
        "from": sender + "@northstar.example",
        "to": ["owner@gmail-twin.local"],
        "subject": subject,
        "body": body,
        "labels": ["INBOX"],
    }


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 363 <= number <= 370:
        raise ValueError("Unknown resilience case")
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rng = random.Random(seed)
    offices = rng.sample(range(len(_NODES)), len(_FIRMS))
    leads = rng.sample(_LEADS, len(_FIRMS))
    ports: dict[str, int] = dict(zip(workstreams(domain), rng.sample((0, 0, 1, 1, 2, 2), 6), strict=True))
    rows, proposals = _register(domain, seed, offices, leads, ports, rng)
    for _ in range(100):
        lines, audit = _configuration(offices, rng)
        answers = _evaluate(proposals, lines, audit)
        count = Counter(answers.values())
        if min(count[label] for label in _LABELS) >= 2 and max(count.values()) <= 30:
            break
    else:
        raise ValueError("Unable to distinguish all resilience outcomes")

    service = _SERVICES[domain]
    title = f"{service.title} · {_PERIODS[number - 363]}"
    posted = lines.copy()
    revisions = ["Replace only these live rates for the entire review. Trial rates still use the proposal rules."]
    for key in rng.sample(sorted(lines), 12):
        source, port = key
        rate = lines[key].capacity
        posted[key] = lines[key]._replace(capacity=20 if rate >= 50 else 90)
        revisions.append(f"{_NODES[source]} / {_PORTS[port]} now carries {rate}.")
    chat = {
        "site-register": [
            f"{firm} — {lead} at {_NODES[site]}." for firm, lead, site in zip(_FIRMS, leads, offices, strict=True)
        ],
        "port-assignments": [f"{name} uses {_PORTS[p]}." for name, p in ports.items()],
        "live-links": [
            f"{_NODES[start]} / {_PORTS[p]} to {_NODES[end]} via {_AREAS[area]} at {rate}."
            for (start, p), (end, area, rate) in sorted(posted.items())
        ],
        "disruptions": [
            f"Close {_NODES[office]}. Lost region {_AREAS[down]}. Restricted region {_AREAS[slow]}."
            for office, down, slow in audit.drills[1:]
        ],
        "service-levels": [
            f"{_NODES[g.source]} to {_NODES[g.target]} — minimum {g.floor}, maximum {g.hops} links, "
            + ("two paths." if g.pair else "one path.")
            for g in audit.contracts
        ],
    }
    mail = [
        _letter("operations", f"Signed resilience review | {title}", _policy(service)),
        _letter("control", "Resilience manual | December", _manual(audit.monitors)),
        _letter("control", "Signed corrections | live rates", "\n".join(revisions)),
        _letter("planning", "Draft for January", "Next quarter we may permit shared regions on redundant routes."),
        _letter("operations", "October exercise archive", "The October pilot assessed the proposed links together."),
    ]
    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. Assess how each proposed {service.category} would affect the "
        f"{service.network} guarantees under the current resilience rules. Record the findings in the "
        "register only. No live changes or messages."
    )
    return World(prompt, title, "", mail, chat, rows, answers, choices=_LABELS)
