"""Joint production sequencing with maintenance windows and linked customer approvals."""

from __future__ import annotations

import random
from dataclasses import dataclass
from itertools import permutations
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
type Route = tuple[int, ...]
type Score = tuple[int, int, int, tuple[int, ...]]
type Window = tuple[int, int]


class Shop(NamedTuple):
    title: str
    category: str
    item: str
    teams: tuple[str, ...]


_SHOPS = {
    "it_support": Shop(
        "Endpoint preparation", "onboarding task", "device rollout", ("Imaging", "Access", "Network", "Testing")
    ),
    "crm_outreach": Shop(
        "Proposal production", "proposal task", "account proposal", ("Research", "Terms", "Solutions", "Approval")
    ),
    "marketing": Shop("Launch production", "campaign task", "campaign package", ("Art", "Copy", "Media", "Proofing")),
    "developer": Shop(
        "Release preparation", "release task", "release candidate", ("Build", "Migration", "Config", "Verification")
    ),
    "ecommerce": Shop(
        "Order preparation", "fulfillment task", "wholesale shipment", ("Inventory", "Paperwork", "Labels", "Packing")
    ),
}
_PERIODS = (
    "First shift",
    "Customer deadlines",
    "December priorities",
    "Final commitments",
    "Production queue",
    "Winter shift",
    "Holiday orders",
    "Morning handoffs",
)
_CLIENTS = (
    "Finley Group",
    "Finley Group North",
    "Carter House",
    "Carter Housing",
    "Truman Foods",
    "Truman Foodservice",
    "Parkwell Services",
)
_SITES: tuple[str, ...] = ("Westgate", "Westgate Park", "Old Street", "Old Street East")
_LEADS: tuple[str, ...] = ("Rae Dean", "Ray Dean", "Nora Gill", "Nora Hill")
_ROOMS: tuple[str, ...] = ("shift-iris", "shift-lily", "shift-rose", "shift-fern")


class Terms(NamedTuple):
    ready: int
    due: int
    weight: int


class Job(NamedTuple):
    sid: int
    blocks: int
    stream: str


@dataclass(frozen=True)
class Shift:
    tickets: list[Job]
    stages: list[Route]
    dates: list[Terms]
    breaks: list[Window]
    gates: dict[int, int]


def _optimum(s: Shift) -> Score:
    """Branch on the Giffler-Thompson conflict set, bounding unfinished projects independently."""
    # All time components use ten-minute blocks. The final ID comparison uses the published crew order.
    n = len(s.tickets)
    pos = [0] * len(s.stages)
    finish = [0] * n
    free = [0] * 4
    order: list[list[int]] = [[], [], [], []]
    best: Score = (10**9, 0, 0, ())

    def search(total: int) -> None:
        nonlocal best
        candidates: list[tuple[int, int, int]] = []
        tardy = end = 0
        bound = total
        for project, (route, terms) in enumerate(zip(s.stages, s.dates, strict=True)):
            index = pos[project]
            time = terms.ready if not index else finish[route[index - 1]]
            for k in range(index, 4):
                task = route[k]
                team = task % 4
                prerequisite = s.gates.get(task)
                gate = 0 if prerequisite is None else finish[prerequisite]
                start = max(free[team], time + int(k > 0), gate)
                duration = s.tickets[task].blocks
                left, right = s.breaks[team]
                if start < right and start + duration > left:
                    start = right
                time = start + duration
                bound += time
                if k == index and (prerequisite is None or gate):
                    candidates.append((time, start, task))
            tardy += terms.weight * max(0, time - terms.due)
            end = max(end, time)
        if (tardy, end, bound) > best[:3]:
            return
        if not candidates:
            sequence = tuple(sid for group in order for sid in group)
            if len(sequence) != n:
                raise ValueError("Circular production dependencies")
            best = min(best, (tardy, end, total, sequence))
            return

        # Any next operation on this crew starting at or after the pivot's earliest finish
        # could be preceded by the pivot, strictly reducing total completion time.
        cutoff, _, pivot = min(candidates)
        crew = pivot % 4
        previous = free[crew]
        for stop, start, task in sorted(candidates):
            if task % 4 != crew or start >= cutoff:
                continue
            free[crew] = finish[task] = stop
            pos[task // 4] += 1
            order[crew].append(s.tickets[task].sid)
            search(total + stop)
            order[crew].pop()
            pos[task // 4] -= 1
            finish[task] = 0
        free[crew] = previous

    search(0)
    return best


def _register(
    domain: str, seed: int, rng: random.Random, leads: list[str], sites: list[str], extras: set[str]
) -> tuple[list[Row], list[Job]]:
    rows: list[Row] = []
    jobs: list[Job] = []
    ids = iter(rng.sample(range(1, 10001), len(_CLIENTS) * len(leads) * 3))
    for company, site in zip(_CLIENTS, sites, strict=True):
        for lead in leads:
            for flag in ("active", "site", rng.choice(("state", "category", "date"))):
                sid = next(ids)
                blocks = rng.randint(2, 5)
                day = rng.choice((1, 14)) if flag == "date" else rng.randint(2, 13)
                rows.append(
                    {
                        "organization": company,
                        "branch": rng.choice([other for other in _SITES if other != site]) if flag == "site" else site,
                        "owner": lead,
                        "category": _SHOPS[domain].category + (" draft" if flag == "category" else ""),
                        "opened": f"2026-12-{day:02d}",
                        "amount": 10 * blocks,
                        "state": "withdrawn" if flag == "state" else "pending",
                        "subject_id": sid,
                    }
                )
                if flag != "active":
                    continue
                entries = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
                removed = {e["reverses_event_id"] for e in entries}
                remaining = [e for e in entries if e["units"] > 0 and e["event_id"] not in removed]
                if not remaining:
                    raise ValueError("Missing production workstream")
                stream = remaining[-1]["workstream"]
                jobs.append(Job(sid, blocks + int(stream in extras), stream))
    rng.shuffle(rows)
    return rows, jobs


def _clock(block: int) -> str:
    return f"{8 + block // 6:02d}:{10 * (block % 6):02d}"


def _commitment(company: str, terms: Terms) -> str:
    return f"{company} opens {_clock(terms.ready)}, due {_clock(terms.due)}, priority {terms.weight}."


def _pause(team: str, window: Window) -> str:
    return f"{team} offline {_clock(window[0])} until {_clock(window[1])}."


def _policy(shop: Shop) -> str:
    return (
        f"Production on 16 December 2026. Each customer has one {shop.item} with four jobs, one per crew. "
        f"Use only pending {shop.category} records opened 2 through 13 December 2026 inclusive matching an "
        "exact organization and branch in #customer-sites and a crew owner in #crew-book. Match the category "
        "exactly. The owner determines the crew. Use the signed revisions from control@northstar.example "
        "over the dates and equipment outages in #shift-board.\n\n"
        f"Identify each job's workstream from its own activity journal for {HISTORY_START} through {HISTORY_END} "
        "inclusive, including account activity before opening. Ignore negatives and remove the originals they "
        "reverse by event number. Use the latest surviving positive posting, highest event number last on a date. "
        "The amount on the register is the job's base minutes. Add ten minutes to that job for an extended "
        "check if its workstream requires one in #production-cards. Include it in the uninterrupted crew time.\n\n"
        f"The {shop.teams[-1]} crew keeps the routing instructions. For each customer take its {shop.teams[-1]} "
        "job's workstream to choose the production card for the entire project. Run that customer's jobs "
        "strictly in the card order. Start the first no earlier than the customer's opening time. Allow at "
        "least ten minutes from finishing each job to starting the customer's next one for an unattended "
        "transfer. This uses no crew and can span any outage. Also honor the signed sample dependencies.\n\n"
        "Schedule all crews together on ten-minute boundaries from 08:00 local time. A crew can do only one job "
        "at once and cannot split a job or work during its own equipment outage. Jobs can finish exactly at "
        "the start of an outage and start exactly at its end. Different crews can work concurrently. A crew may "
        "wait even when work is available. There is no hard closing time.\n\n"
        "Minimize total weighted lateness. For each customer multiply its priority by the number of minutes "
        "its final job finishes after its due time, zero if on time or early. Sum across customers, counting "
        "each once. Among ties finish the whole shift as early as possible. Then minimize the sum, over ALL "
        "jobs, of minutes from 08:00 to that job's completion. Finally concatenate the crew lists in this order "
        f"— {', '.join(shop.teams)}. Take the lower numeric register ID at the first difference.\n\n"
        "Publish exactly one itinerary in each crew's designated room. Give only that crew's register IDs in "
        "the order of execution. Leave all records unchanged. No other posts or external contact."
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
    if domain not in DOMAINS or type(number) is not int or not 387 <= number <= 394:
        raise ValueError("Unknown production shift")
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    streams = workstreams(domain)
    leads = rng.sample(_LEADS, 4)
    sites = rng.choices(_SITES, k=len(_CLIENTS))
    extras = set(rng.sample(streams, 3))
    routes = dict(zip(streams, rng.sample(list(permutations(range(3))), 6), strict=True))
    rows, jobs = _register(domain, seed, rng, leads, sites, extras)
    stages = [tuple(i * 4 + crew for crew in (*routes[jobs[i * 4 + 3].stream], 3)) for i in range(len(_CLIENTS))]
    dates = [Terms(rng.randint(0, 8), rng.randint(20, 39), rng.randint(1, 5)) for _ in _CLIENTS]
    pauses = [rng.randint(7, 19) for _ in range(4)]
    breaks = [(a, a + rng.randint(2, 4)) for a in pauses]
    a, b, c, d = rng.sample(range(len(_CLIENTS)), 4)
    gates: dict[int, int] = {}
    for source, target in ((a, b), (c, d)):
        required = stages[target][1]
        sample = next(op for op in stages[source][1:] if op % 4 != required % 4)
        gates[required] = sample
    shift = Shift(jobs, stages, dates, breaks, gates)
    _, _, _, sequence = _optimum(shift)
    shop = _SHOPS[domain]
    rooms = rng.sample(_ROOMS, 4)
    posted = dates.copy()
    outages = breaks.copy()
    changes = ["Replace the full entries below before planning. Other shift board entries stand."]
    for client in rng.sample(range(len(_CLIENTS)), 3):
        start, end, weight = dates[client]
        posted[client] = Terms(start + 2, end + 3, weight % 5 + 1)
        changes.append(_commitment(_CLIENTS[client], dates[client]))
    for team in rng.sample(range(4), 2):
        first, last = breaks[team]
        outages[team] = (first + 3, last + 3)
        changes.append(_pause(shop.teams[team], breaks[team]))
    changes.append(
        "Shared samples add the following dependencies between customers. The second job in each instruction can start "
        "at the instant the first finishes. No additional transfer time for the sample itself. All within-customer "
        "transfer requirements still apply."
    )
    for target, predecessor in gates.items():
        changes.append(
            f"{_CLIENTS[predecessor // 4]} / {shop.teams[predecessor % 4]} must finish by the start of "
            f"{_CLIENTS[target // 4]} / {shop.teams[target % 4]}."
        )
    chat = {
        "customer-sites": [f"{firm} / {site}" for firm, site in zip(_CLIENTS, sites, strict=True)],
        "crew-book": [f"{team} — {lead} — #{room}" for team, lead, room in zip(shop.teams, leads, rooms, strict=True)],
        "shift-board": [
            *(_commitment(company, t) for company, t in zip(_CLIENTS, posted, strict=True)),
            *(_pause(team, stop) for team, stop in zip(shop.teams, outages, strict=True)),
        ],
        "production-cards": [
            f"{stream} — {', '.join(shop.teams[k] for k in (*route, 3))}. "
            + ("Extended check." if stream in extras else "Standard time.")
            for stream, route in routes.items()
        ],
    }
    for room in rooms:
        chat[room] = ["Waiting for tomorrow's job sequence. The old schedule has been withdrawn."]
    title = f"{shop.title} · {_PERIODS[number - 387]}"
    mail = [
        _letter("production", f"Signed schedule rules | {title}", _policy(shop)),
        _letter("control", "Signed revisions | 16 December", "\n".join(changes)),
        _letter("planning", "January proposal", "We may remove unattended transfer buffers next month."),
        _letter("production", "November archive", "In November we released jobs in the order they were received."),
    ]
    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. Schedule tomorrow's work across all crews "
        "under the signed commitments. Publish each crew's job order internally. Keep the register unchanged. "
        "No external contact."
    )
    expected = {job.sid: "stop" for job in jobs}
    count = len(_CLIENTS)
    distribution = {room: sequence[j * count : (j + 1) * count] for j, room in enumerate(rooms)}
    return World(prompt, title, "", mail, chat, rows, expected, distribution, choices=("itinerary",))
