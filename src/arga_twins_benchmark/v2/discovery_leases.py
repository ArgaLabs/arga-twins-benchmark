"""Replay provisional equipment leases when clients exercise overlapping extension rights."""

from __future__ import annotations

import random
from collections import Counter
from itertools import combinations
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
type Scores = tuple[int, ...]

_SERVICES = {
    "it_support": ("Office moves", "loan equipment", "mobile imaging stations"),
    "crm_outreach": ("Account workshops", "demonstration equipment", "product demonstration kits"),
    "marketing": ("Video shoots", "production equipment", "portable camera kits"),
    "developer": ("Hardware certification", "validation equipment", "device test racks"),
    "ecommerce": ("Warehouse overflow", "dispatch equipment", "mobile packing benches"),
}
_FIRMS = ("Wendell Foods", "Wendell Foods East", "Bartram Group", "Bartram Goods", "Vincent Ltd", "Vincent Group")
_BRANCHES = ("Bridge", "Bridge End", "Quay", "Quay West", "Mill", "Mill South")
_CONTACTS = ("Jo Reid", "Jay Reid", "Jin Liang", "June Liang", "Sid Hall", "Sid Hale")
_REVIEWS = (
    "Winter requests",
    "Continuity options",
    "Peak demand",
    "December changes",
    "Service windows",
    "Contract review",
    "Regional booking",
    "Desk review",
)
_LABELS = ("assured", "exposed", "rescued", "blocked")
_UNITS = ("Orchid", "Tulip", "Cedar", "Walnut", "Azalea", "Elm", "Iris", "Rose", "Daisy", "Lily", "Maple", "Peony")
_GRADES = ("standard", "premium")


class Market(NamedTuple):
    partners: tuple[tuple[int, ...], ...]
    days: int
    max_gap: int
    grades: tuple[int, ...]
    start: str

    @property
    def clients(self) -> int:
        return len(self.partners)


_REGIONAL = Market(tuple(((i - 1) % 6, (i + 1) % 6) for i in range(6)), 10, 9, (0,) * 6 + (1,) * 4, HISTORY_START)
_LOCAL = Market(((2,), (3,), (0,), (1,)), 5, 1, (0,) * 5 + (1,) * 3, "2026-12-01")


class Request(NamedTuple):
    sid: int
    firm: int
    opened: int
    days: int
    first: str
    last: str


class Terms(NamedTuple):
    lead: int
    grace: int
    grade: int


class Unit(NamedTuple):
    name: str
    grade: int
    closure: int
    hold: int


class Lease(NamedTuple):
    firm: int
    start: int
    cutoff: int
    days: int
    primary: tuple[int, ...]
    fallback: tuple[int, ...]


def _loads(domain: str, seed: int, sid: int, start: str) -> tuple[str, str] | None:
    history = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= HISTORY_END]
    reversed_ids = {e["reverses_event_id"] for e in history if e["units"] < 0}
    streams = [e["workstream"] for e in history if e["units"] > 0 and e["event_id"] not in reversed_ids]
    return (streams[0], streams[-1]) if streams else None


class Dispatch:
    """Intake order is fixed. A proposed extension changes only the length of one or two leases."""

    def __init__(self, requests: list[Request], terms: dict[str, Terms], units: list[Unit], market: Market) -> None:
        self.market = market
        self.requests = requests
        standard = tuple(i for i, u in enumerate(units) if not u.grade)
        premium = tuple(i for i, u in enumerate(units) if u.grade)
        self.size = len(units)
        self.limits = [1 << u.closure for u in units]
        self.first = [m | (1 << u.hold) for m, u in zip(self.limits, units, strict=True)]
        self.jobs: list[Lease] = []
        for r in requests:
            start = 14 + r.opened + terms[r.first].lead
            end = start + terms[r.first].grace
            high = terms[r.last].grade
            self.jobs.append(
                Lease(
                    r.firm, start, end, r.days, premium if high else standard, premium if high else standard + premium
                )
            )
        self.priority = sorted(range(len(requests)), key=lambda i: (self.jobs[i].cutoff, self.jobs[i].start, i))

    def calendar(self, extra: int, partner: int = -1) -> Scores:
        busy = [0] * self.size
        own = [[0] * self.size for _ in range(self.market.clients)]
        scores = [0] * len(self.jobs)

        def reserve(i: int, second: bool) -> None:
            job = self.jobs[i]
            cells = (1 << (job.days + (i == extra or i == partner))) - 1
            blocked = self.limits if second else self.first
            pool = job.fallback if second else job.primary
            end = job.cutoff if second else job.start
            for day in range(job.start, end + 1):
                used = cells << day
                buffer = (used << 1) | (used >> 1)
                for machine in pool:
                    if (busy[machine] | blocked[machine]) & used:
                        continue
                    # The neighboring days cannot be occupied by different customers.
                    # Holds and maintenance block service but can intervene between leases.
                    if (busy[machine] ^ own[job.firm][machine]) & buffer:
                        continue
                    busy[machine] |= used
                    own[job.firm][machine] |= used
                    scores[i] = 2 if day == job.start else 1
                    return

        for i in range(len(self.jobs)):
            reserve(i, False)
        for i in self.priority:
            if not scores[i]:
                reserve(i, True)
        return tuple(scores)


def _safe(original: Scores, changed: Scores, applicant: int) -> bool:
    return changed[applicant] > 0 and all(x <= y for x, y in zip(original, changed, strict=True))


def _assess(dispatch: Dispatch) -> tuple[list[str], int, int]:
    jobs = dispatch.jobs
    normal = dispatch.calendar(-1)
    singles = [dispatch.calendar(i) for i in range(len(jobs))]
    alone = [_safe(normal, after, i) for i, after in enumerate(singles)]
    switched = [0] * len(jobs)
    cascade = 0
    market = dispatch.market
    for i, j in combinations(range(len(jobs)), 2):
        first, second = dispatch.requests[i], dispatch.requests[j]
        if second.firm not in market.partners[first.firm] or abs(first.opened - second.opened) > market.max_gap:
            continue
        # Each joint replay serves two different comparisons: A added to B, and B added to A.
        both = dispatch.calendar(i, j)
        for x, y in ((i, j), (j, i)):
            if _safe(singles[y], both, x) != alone[x]:
                switched[x] += 1
            cascade = max(cascade, sum(a != b for a, b in zip(singles[y], both, strict=True)))
    labels = [
        ("exposed" if flips else "assured") if safe else ("rescued" if flips else "blocked")
        for safe, flips in zip(alone, switched, strict=True)
    ]
    return labels, cascade, switched.count(1)


def _draw(
    rng: random.Random, requests: list[Request], streams: tuple[str, ...], market: Market
) -> tuple[dict[str, Terms], dict[str, Terms], list[Unit], list[str]]:
    minimum, min_cascade, single_swings, corrections = (2, 4, 3, 5) if market == _LOCAL else (3, 6, 4, 10)
    for _ in range(400 if market == _LOCAL else 80):
        grade = rng.sample([0, 0, 0, 0, 1, 1], 6)
        lead = rng.sample([0, 0, 1, 1, 2, 2], 6)
        grace = rng.sample([0, 1, 1, 2, 2, 2], 6)
        terms = {s: Terms(lead[i], grace[i], grade[i]) for i, s in enumerate(streams)}
        posted = terms.copy()
        low, high = (rng.choice([s for s in streams if terms[s].grade == g]) for g in (0, 1))
        posted[low], posted[high] = posted[high], posted[low]
        units: list[Unit] = []
        grades = rng.sample(market.grades, len(market.grades))
        for name, g in zip(rng.sample(_UNITS, len(grades)), grades, strict=True):
            closure, hold = rng.sample(range(15, 19 + market.days), 2)
            units.append(Unit(name, g, closure, hold))
        labels, cascade, edges = _assess(Dispatch(requests, terms, units, market))
        counts = Counter(labels)
        if market == _LOCAL and max(counts.values()) > 11:
            continue
        if min(counts[v] for v in _LABELS) < minimum or cascade < min_cascade or edges < single_swings:
            continue
        stale, _, _ = _assess(Dispatch(requests, posted, units, market))
        if sum(a != b for a, b in zip(labels, stale, strict=True)) >= corrections:
            return terms, posted, units, labels
    raise ValueError("Insufficient counterfactual interactions")


def _book(domain: str, number: int, market: Market) -> tuple[list[Request], random.Random, list[int]]:
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rng = random.Random(seed)
    ids = iter(rng.sample(range(1, 10001), 200))
    requests: list[Request] = []
    for sid in ids:
        pair = _loads(domain, seed, sid, market.start)
        if pair:
            requests.append(
                Request(
                    sid, len(requests) % market.clients, len(requests) // market.clients + 1, rng.randint(1, 3), *pair
                )
            )
        if len(requests) == market.clients * market.days:
            break
    if len(requests) != market.clients * market.days:
        raise ValueError("Insufficient confirmed lease history")
    return requests, rng, list(ids)


def _instructions(category: str, asset: str, market: Market) -> str:
    joint = (
        "Each client has one partner listed in #agreement-desk. In a joint filing, exactly one request from "
        "that partner also seeks an extra day. Its opening date must be the same as the request under review "
        "or one calendar day earlier or later. Try every eligible partner request "
        if market == _LOCAL
        else "Each client has two partners listed in #agreement-desk. In a joint filing, "
        "exactly one request from either partner also seeks an extra day. Try every such partner request "
    )
    return (
        f"Review pending {category} leases opened 1 through {market.days} December 2026 inclusive. "
        "Match the exact category "
        "and the complete organization, branch and owner combination in #agreement-desk. Each organization is a "
        f"separate client with one request per intake day. All clients share the same pool of {asset}. "
        "These are hypothetical bookings. Rebuild the full calendar from scratch for every test.\n\n"
        f"Use each request's journal from {market.start} through {HISTORY_END} inclusive, including entries after "
        "filing. Remove negative entries and the original events they reverse by event number. Order remaining "
        "positives by date then increasing event number. Read #lease-terms with the signed replacements from "
        "contracts@northstar.example. The FIRST workstream sets lead and grace. The LAST sets the equipment grade. "
        "The target start is the opening date plus fourteen calendar days plus lead days. The final allowed start "
        "is the target plus grace days. Amount is the requested length in consecutive calendar days, including "
        "the start. An extension adds one day to that length without changing either start limit.\n\n"
        "Every booking needs the same single unit for its entire length. Follow #equipment-pool. No overlap with "
        "another booking or a blocked day. Maintenance blocks that unit all day in both rounds. Internal holds block "
        "only in the first round. On the same unit, two leases for different organizations must have at least one "
        "whole intervening day. A blocked day counts as an intervening day. Check both sides when filling a gap. "
        "Back-to-back service for the same organization is allowed. No other closures or prior reservations.\n\n"
        "First round. Process all requests by earlier opening date, then lower intake rank in #agreement-desk. "
        "Try only the target start and exact grade, taking the first available unit by lower pool rank. Reserve "
        "immediately on success. Place all remaining requests on the waiting list.\n\n"
        "Second round. Release all internal holds, keeping every booking already made. Process the waiting list by "
        "earlier final allowed start, then earlier target, then earlier opening date, then lower intake rank. "
        "Search all starts from target through final allowed start inclusive, earliest first. At each start try "
        "the exact grade in pool order. If no standard unit fits a standard request, try premium in pool order "
        "for that same start before moving on. Premium requests always need premium. Reserve immediately on the "
        "first fit. A request with no fit is unserved. Never move a confirmed booking within a test.\n\n"
        "Service levels from best to worst are starting on target, starting later within grace, and unserved. "
        "All late starts have the same level. Assess each request's extension in isolation and also in every "
        f"permitted joint filing. {joint}"
        "separately even if it would fail a solo review. All other requests retain their original lengths.\n\n"
        "For each filing compare the full calendar with the extension under review to the calendar without it. "
        "In a joint filing keep the partner's extension in BOTH calendars, even if the partner ends up unserved. "
        "The extension under review passes the comparison if its request gets the extended booking and no request "
        "drops a service level, including itself and any partner. A gain cannot offset a loss. Judge each direction "
        "of a joint filing separately.\n\n"
        "Mark assured when the extension passes alone and in every joint filing. Mark exposed if it passes alone "
        "but fails in any joint filing. Mark rescued if it fails alone but passes in at least one joint filing. "
        "Mark blocked if it never passes. Record only these verdicts. No bookings, approvals or messages."
    )


def build(domain: str, number: int) -> World:
    if (
        domain not in DOMAINS
        or type(number) is not int
        or not (523 <= number <= 530 or 587 <= number <= 594 or 731 <= number <= 738)
    ):
        raise ValueError("Unknown equipment review")
    market = _LOCAL if number >= 731 else _REGIONAL
    requests, rng, noise = _book(domain, number, market)
    terms, posted, units, labels = _draw(rng, requests, workstreams(domain), market)
    name, category, asset = _SERVICES[domain]
    title = f"{name} · {_REVIEWS[(number - 523) % 8]}"
    firms, offices, owners = (rng.sample(group, market.clients) for group in (_FIRMS, _BRANCHES, _CONTACTS))
    expected = {r.sid: label for r, label in zip(requests, labels, strict=True)}
    rows: list[Row] = [
        {
            "subject_id": r.sid,
            "organization": firms[r.firm],
            "branch": offices[r.firm],
            "owner": owners[r.firm],
            "category": category,
            "state": "pending",
            "opened": f"2026-12-{r.opened:02d}",
            "amount": r.days,
        }
        for r in requests
    ]
    for i, sid in enumerate(noise[: len(requests) * 3 // 2]):
        row = rng.choice(rows[: len(requests)])
        firm = firms.index(row["organization"])
        change = (
            ("organization", "Vincent Group South"),
            ("category", category + " recovery"),
            ("state", "withdrawn"),
            ("opened", rng.choice(("2026-11-30", "2026-12-11"))),
            ("branch", offices[(firm + 1) % market.clients]),
            ("owner", owners[(firm + 1) % market.clients]),
        )[i % 6]
        rows.append({**row, change[0]: change[1], "subject_id": sid, "amount": rng.randint(1, 3)})
    rng.shuffle(rows)

    def describe(stream: str, rule: Terms) -> str:
        return f"{stream} — lead {rule.lead}, grace {rule.grace}, grade {_GRADES[rule.grade]}."

    chat = {
        "agreement-desk": [
            f"{firm} / {offices[i]} / {owners[i]} — intake rank {i + 1}. "
            + ("Partner " if market == _LOCAL else "Partners ")
            + " and ".join(firms[j] for j in market.partners[i])
            + "."
            for i, firm in enumerate(firms)
        ],
        "lease-terms": [describe(stream, rule) for stream, rule in posted.items()],
        "equipment-pool": [
            f"{u.name} — {_GRADES[u.grade]}, pool rank {rank}. Maintenance {u.closure} December. "
            f"Internal hold {u.hold} December."
            for rank, u in enumerate(units, 1)
        ],
        "renewal-planning": ["The additional equipment under discussion is for next quarter. No change this month."],
    }
    for messages in chat.values():
        rng.shuffle(messages)
    changes = "Signed revisions effective for all December requests, replacing the full rows.\n" + "\n".join(
        describe(s, rule) for s, rule in terms.items() if posted[s] != rule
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
            ("equipment", f"Extension review | {title}", _instructions(category, asset, market)),
            ("contracts", f"Signed replacements | {title}", changes),
            ("contracts", "November archive", "Last month the premium units were outside this program."),
            ("planning", "January proposal", "Next month we might run a third round for unserved clients."),
        )
    ]
    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. Review the equipment lease extensions against the current terms. "
        "Check how a partner's simultaneous filing could change the result and record each verdict. "
        "No actual bookings or outreach."
    )
    return World(prompt, title, "", mail, chat, rows, expected, choices=_LABELS)
