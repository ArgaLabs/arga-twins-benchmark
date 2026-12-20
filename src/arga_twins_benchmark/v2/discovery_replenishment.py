"""Compare single rerouting proposals by replaying full weeks of paired branch service."""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_FIRMS = ("Barrow Group", "Barrow Group West", "Newcombe Supply", "Newcombe Services")
_SITES = ("Civic", "Civic South", "Market", "Market East")
_STAFF = ("Nora Shah", "Noah Shah", "Ada Bell", "Ava Bell", "Jun Park", "Jin Park")
_LABELS = ("improve", "worsen", "mixed", "tie")
_GRADES = ("standard", "plus")
_FALLBACK = "Unassigned"


class Service(NamedTuple):
    title: str
    category: str
    item: str
    expiry: str


_SERVICES = {
    "it_support": Service(
        "Loaner service replay",
        "loaner dispatch",
        "loaner laptops",
        "The security image needs refreshing after expiry.",
    ),
    "crm_outreach": Service(
        "Client demo replay",
        "demo kit dispatch",
        "demo kits",
        "The approved sample data must be refreshed after expiry.",
    ),
    "marketing": Service(
        "Campaign stock replay",
        "display dispatch",
        "event display kits",
        "The campaign artwork expires on a fixed date.",
    ),
    "developer": Service(
        "Test lab replay",
        "rig dispatch",
        "preloaded test rigs",
        "The installed build loses test certification at expiry.",
    ),
    "ecommerce": Service(
        "Pickup service replay", "pickup dispatch", "pickup bundles", "Stock leaves the pickup program at expiry."
    ),
}


class Handling(NamedTuple):
    lead: int
    grade: int
    life: int

    def describe(self, stream: str) -> str:
        return f"{stream} — lead {self.lead}, grade {_GRADES[self.grade]}, life {self.life}."


class Lot(NamedTuple):
    sid: int
    site: int
    dispatch: int
    amount: int
    first: str
    last: str


class Order(NamedTuple):
    due: int
    site: int
    grade: int
    amount: int
    returns: bool


class Week(NamedTuple):
    lots: list[Lot]
    opening: list[tuple[int, int]]
    orders: list[Order]


type Stock = tuple[int, int, int]  # Current branch, grade and final usable day.
type Terms = dict[str, Handling]
type Row = dict[str, Any]


def _manifest(domain: str, seed: int, sid: int, dispatch: int) -> tuple[str, str]:
    events = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
    voided = {e["reverses_event_id"] for e in events if e["units"] < 0}
    streams = [
        e["workstream"]
        for e in events
        if e["units"] > 0 and e["event_id"] not in voided and e["occurred_on"] <= f"2026-12-{dispatch:02d}"
    ]
    return (streams[0], streams[-1]) if streams else (_FALLBACK, _FALLBACK)


def _replay(week: Week, terms: Terms, change: int | None) -> dict[Order, int]:
    arrivals: dict[int, Counter[Stock]] = defaultdict(Counter)
    for site, opening in enumerate(week.opening):
        for grade, amount in enumerate(opening):
            arrivals[8][site, grade, 9] += amount
    for lot in week.lots:
        site, lead = (1 - lot.site, 1) if change == lot.sid else (lot.site, terms[lot.first].lead)
        item = terms[lot.last]
        arrivals[lot.dispatch + lead][site, item.grade, lot.dispatch + item.life] += lot.amount

    fulfilled: dict[Order, int] = {}
    stock: Counter[Stock] = Counter()
    for day in range(8, 15):
        stock.update(arrivals[day])
        stock = Counter({key: n for key, n in stock.items() if key[2] >= day and n > 0})
        for order in week.orders:
            if order in fulfilled or not order.due <= day <= order.due + 2:
                continue
            sources = (order.site,) if order.due == day else (order.site, 1 - order.site)
            for source in sources:
                # Lexicographic grade then expiry within a single branch.
                available = sorted(k for k in stock if k[0] == source and k[1] >= order.grade and stock[k] > 0)
                if sum(stock[k] for k in available) < order.amount:
                    continue
                remaining = order.amount
                for key in available:
                    take = min(stock[key], remaining)
                    stock[key] -= take
                    remaining -= take
                    if not remaining:
                        if order.returns:
                            arrivals[day + 1][order.site, key[1], key[2]] += 1
                        break
                fulfilled[order] = day - order.due
                break
    return fulfilled


def _service(results: dict[Order, int], site: int) -> tuple[int, int, int]:
    waits = [wait for order, wait in results.items() if order.site == site]
    return waits.count(0), len(waits), waits.count(1)


def _assess(week: Week, terms: Terms) -> tuple[dict[int, str], int]:
    baseline = _replay(week, terms, None)
    prior = [_service(baseline, s) for s in (0, 1)]
    answers: dict[int, str] = {}
    cascade = 0
    for lot in week.lots:
        alternative = _replay(week, terms, lot.sid)
        cascade = max(cascade, sum(baseline.get(o) != alternative.get(o) for o in week.orders))
        changes: set[int] = set()
        for site in (0, 1):
            score = _service(alternative, site)
            changes.add(int(score > prior[site]) - int(score < prior[site]))
        if 1 in changes and -1 in changes:
            outcome = "mixed"
        elif 1 in changes:
            outcome = "improve"
        elif -1 in changes:
            outcome = "worsen"
        else:
            outcome = "tie"
        answers[lot.sid] = outcome
    return answers, cascade


def _bookings(lots: list[Lot], terms: Terms, rng: random.Random) -> tuple[Week, dict[int, str]]:
    for _ in range(250):
        opening = [(rng.randint(0, 2), rng.randint(0, 2)) for _ in range(2)]
        orders = [
            Order(day, site, int(rng.random() < 0.4), rng.randint(1, 4), rng.random() < 0.55)
            for day in range(8, 15)
            for site in (0, 1)
        ]
        orders.sort(key=lambda o: (o.due, -o.grade, o.site))
        week = Week(lots, opening, orders)
        answers, cascade = _assess(week, terms)
        if set(answers.values()) == set(_LABELS) and cascade >= 4:
            return week, answers
    raise ValueError("Insufficient downstream effects from stock movements")


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 395 <= number <= 402:
        raise ValueError("Replenishment cases run from 395 through 402")
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    service = _SERVICES[domain]
    rng = random.Random(seed)
    ids = iter(rng.sample(range(1, 10001), 120))
    grades = rng.sample((0, 0, 0, 1, 1, 1), 6)
    leads = rng.sample((1, 1, 2, 2, 2, 2), 6)
    lives = rng.sample((2, 2, 3, 3, 4, 4), 6)
    terms = {stream: Handling(leads[i], grades[i], lives[i]) for i, stream in enumerate(workstreams(domain))}
    terms[_FALLBACK] = Handling(2, 0, 3)
    posted = terms.copy()
    revised = rng.sample(workstreams(domain), 2)
    for stream in revised:
        actual = terms[stream]
        posted[stream] = Handling(3 - actual.lead, 1 - actual.grade, actual.life)
    rows: list[Row] = []
    answers: dict[int, str] = {}
    directory: list[str] = []
    bookings: list[str] = []
    for company in _FIRMS:
        sites = rng.sample(_SITES, 2)
        owner = rng.choice(_STAFF)
        directory.append(f"{company} — {sites[0]} then {sites[1]}. Dispatch lead {owner}.")
        lots: list[Lot] = []
        for site, branch in enumerate(sites):
            for day in range(7, 13):
                sid = next(ids)
                amount = rng.randint(1, 4)
                first, last = _manifest(domain, seed, sid, day)
                lots.append(Lot(sid, site, day, amount, first, last))
                rows.append(
                    {
                        "subject_id": sid,
                        "organization": company,
                        "branch": branch,
                        "owner": owner,
                        "opened": f"2026-12-{day:02d}",
                        "category": service.category,
                        "state": "pending",
                        "amount": amount,
                    }
                )
        week, results = _bookings(lots, terms, rng)
        answers.update(results)
        for site, branch in enumerate(sites):
            standard, plus = week.opening[site]
            schedule = [f"{company} / {branch} — opening {standard} standard, {plus} plus."]
            for order in week.orders:
                if order.site == site:
                    flag = "return" if order.returns else "keep"
                    schedule.append(f"{order.due} December — {order.amount} {_GRADES[order.grade]}, {flag}.")
            bookings.append("\n".join(schedule))

    for i, sid in enumerate(ids):
        row = {**rng.choice(rows[:48]), "subject_id": sid, "amount": rng.randint(1, 4)}
        field, value = (
            ("state", "withdrawn"),
            ("category", service.category + " draft"),
            ("opened", "2026-12-13"),
            ("owner", "Shift cover"),
            ("branch", "Exchange annex"),
        )[i % 5]
        row[field] = value
        rows.append(row)
    rng.shuffle(rows)
    rng.shuffle(bookings)
    chat = {
        "branch-pairs": directory,
        "service-bookings": bookings,
        "dispatch-terms": [term.describe(stream) for stream, term in posted.items()],
        "stockroom": ["Next month's proposed automatic transfers are still under discussion."],
    }
    title = service.title
    prompt = (
        f"{title} · 15 December 2026. Which individual shuttle proposals would have improved last week's service? "
        "Assess each against the original plan and record every verdict. Keep all stock movements hypothetical. "
        "No messages or other changes."
    )
    policy = (
        f"Evaluate every pending {service.category} opened 7 through 12 December 2026 inclusive under "
        "the exact company, branch and dispatch lead in #branch-pairs. Require the exact category. "
        f"Each record is a scheduled lot of {service.item}. The amount is its quantity and opened is its "
        "dispatch day. Each company has two branches and its own independent stock. No outside supply.\n\n"
        f"Read each lot's journal from {HISTORY_START} through {HISTORY_END} inclusive. Remove negative entries "
        "and every original they reverse by event ID, even if the reversal was after dispatch. Of the remaining "
        "positives use only those on or before dispatch. Order by date then increasing event ID. Use #dispatch-terms "
        "with the signed corrections from logistics@northstar.example. The first workstream sets the lead time "
        "in days. The last sets both grade and life. With no activity use Unassigned for both.\n\n"
        "Start with the original plan including all eligible lots. Each goes to its own branch on dispatch day "
        "plus lead. Now test each proposal separately from that same starting plan. Change ONLY the lot under "
        "test. Send it instead to the company's other branch by shuttle, arriving one day after dispatch "
        "regardless of normal lead. Its grade, quantity and expiry stay the same. Never combine proposals.\n\n"
        "Replay 8 through 14 December inclusive. Use opening stock and customer orders in #service-bookings. "
        "Opening stock is present on the eighth and good through the ninth. All scheduled and shuttle lots "
        f"remain usable through dispatch day plus life, inclusive. {service.expiry} Each morning include that "
        "day's arrivals and returns, discarding anything past expiry. Carry unused, unexpired units forward.\n\n"
        "Place each new order on its stated due date. Each morning try all unfilled orders due that day or up "
        "to two calendar days earlier, once each. Older due date first, then plus before standard, then branch "
        "order in the directory. After two late days drop an unfilled order. Nothing starts on backorder.\n\n"
        "Try the requesting branch first. Only on late attempts, if it cannot fill the entire order, try the "
        "other branch for the entire order. Never pool branches or reserve partial stock. A failed order takes "
        "nothing. Plus orders require plus. For standard orders pack standard units first and then plus if needed. "
        "Within each grade use earliest expiry first. Mixing lots at one branch is allowed. Deduct immediately.\n\n"
        "On a successful return order, one unit comes back to the requesting branch the morning after actual "
        "fulfillment, even for a late fill from the other branch. Return the last unit packed, keeping its actual "
        "grade and original expiry. A keep order returns nothing. A return never reopens the order.\n\n"
        "Score each requesting branch separately. Prefer more orders filled on time, then more orders filled in "
        "total by close on the fourteenth, then more orders filled exactly one day late. Compare in that order, "
        "stopping at the first difference. Count orders, never units. Ignore leftover stock.\n\n"
        "Compare each branch with its own original score. Mark improve if at least one branch improves and neither "
        "worsens, worsen if at least one worsens and neither improves, mixed if one improves and one worsens, "
        "or tie if both scores stay the same. Record only these decisions. Do not execute any proposal."
    )
    corrections = (
        "These signed rows replace the complete dispatch terms for the named streams throughout.\n"
        + "\n".join(terms[s].describe(s) for s in revised)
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
            ("operations", f"Service replay | {title}", policy),
            ("logistics", "Signed corrections | dispatch terms", corrections),
            ("planning", "January draft", "We may allow split orders after the holidays."),
        )
    ]
    rng.shuffle(mail)
    return World(prompt, title, "", mail, chat, rows, answers, choices=_LABELS)
