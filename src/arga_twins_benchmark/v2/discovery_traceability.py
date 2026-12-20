"""Trace split print stock and measure the effect of a single disputed quality result."""

from __future__ import annotations

import random
from collections import Counter
from datetime import date, timedelta
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
_FIRMS = ("Beckett Paper", "Beckett Print", "Laurel Group", "Laurel Group East")
_SITES = ("Mill", "Mill West", "Depot", "Depot North")
_LEADS = ("Jon West", "Jo West", "Ellen Fry", "Helen Fry", "Ria Chan", "Rina Chan")
_START = date(2026, 11, 5)
_END = "2026-12-10"
_RISKS = ("stock", "finish")
_LABELS = ("stable", "direct", "indirect", "mixed")
_MILLS = ("Orchard", "Barton", "Weston")
_ROUNDS = (
    "Reserves",
    "Final inspection",
    "Release planning",
    "Factory controls",
    "Supplier review",
    "Rework capacity",
    "Winter checks",
    "Year end",
)


class Product(NamedTuple):
    title: str
    order: str
    purpose: str


_PRODUCTS = {
    "it_support": Product("Equipment labels", "label run", "tag machines before desk deployment"),
    "crm_outreach": Product("Demo inserts", "insert run", "pack briefing sets for client visits"),
    "marketing": Product("Retail coupons", "coupon run", "stock the campaign kiosks"),
    "developer": Product("Prototype labels", "serial label run", "track boards through field trials"),
    "ecommerce": Product("Packing seals", "seal run", "seal cartons before carrier pickup"),
}


class Reel(NamedTuple):
    sid: int
    firm: str
    opened: str
    size: int
    start: str
    last: str


class Ticket(NamedTuple):
    date: str
    code: int
    sid: int
    stream: str
    units: int


class Route(NamedTuple):
    mill: str
    threshold: int
    reverse: bool

    def describe(self, stream: str) -> str:
        winding = "reverse" if self.reverse else "preserve"
        return f"{stream} — {self.mill}, wide from {self.threshold}, {winding}."


class Terms(NamedTuple):
    test: int
    deadline: int


class Day(NamedTuple):
    stock: int
    finish: int
    checks: int


type Manifest = dict[int, Counter[int]]
type Worklist = dict[int, tuple[int, int]]


def _inputs(domain: str, seed: int, rng: random.Random) -> tuple[list[Reel], list[Ticket], list[int]]:
    ids = rng.sample(range(1, 10001), 360)
    tickets: list[Ticket] = []
    reels: list[Reel] = []
    for day in range(16):
        for firm in rng.sample(_FIRMS, 4):
            while True:
                sid = ids.pop()
                events = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
                reversed_ids = {e["reverses_event_id"] for e in events if e["units"] < 0}
                live = [
                    e
                    for e in events
                    if e["units"] > 0 and e["event_id"] not in reversed_ids and e["occurred_on"] <= _END
                ]
                if live and live[0]["workstream"] != live[-1]["workstream"]:
                    break
            opened = (_START + timedelta(days=day)).isoformat()
            reels.append(Reel(sid, firm, opened, rng.randint(6, 10), live[0]["workstream"], live[-1]["workstream"]))
            tickets.extend(Ticket(e["occurred_on"], e["event_id"], sid, e["workstream"], e["units"]) for e in live)
    return reels, sorted(tickets), ids


def _splice(reels: list[Reel], tickets: list[Ticket], board: dict[str, Route], patch: dict[str, Route]) -> Manifest:
    stock = {r.sid: [r.sid] * r.size for r in reels}
    previous: dict[str, int] = {}
    for job in tickets:
        route = board[job.stream]
        if "2026-12-01" <= job.date <= "2026-12-07":
            route = patch.get(job.stream, route)
        other = previous.get(route.mill)
        previous[route.mill] = job.sid
        if other is not None and other != job.sid:
            n = 3 if job.units >= route.threshold else 1
            a, b = stock[job.sid], stock[other]
            step = -1 if route.reverse else 1
            stock[job.sid] = a[n:] + b[:n][::step]
            stock[other] = b[n:] + a[:n][::step]
    return {sid: Counter(pieces) for sid, pieces in stock.items()}


def _release(requirements: Worklist, days: list[Day], priority: list[int], due: dict[int, int]) -> set[int]:
    # A packet can occupy either the workshop or the sign-off queue, never both.
    todo = requirements.copy()
    checks: dict[int, int] = {}
    ontime = set(due) - set(todo)
    for day, capacity in enumerate(days, 11):
        if day > 11:
            # Dict order is submission order, including the signed priority on a single day.
            for sid in list(checks)[: capacity.checks]:
                stage = checks.pop(sid)
                if stage == 1 or not todo[sid][1]:
                    del todo[sid]
                    if day <= due[sid]:
                        ontime.add(sid)
                else:
                    todo[sid] = (0, todo[sid][1])
        if day == 14:
            break
        available = [capacity.stock, capacity.finish]
        for sid in priority:
            if sid in todo and sid not in checks:
                stage = 0 if todo[sid][0] else 1
                count = todo[sid][stage]
                if count <= available[stage]:
                    available[stage] -= count
                    checks[sid] = stage
    return ontime


def _assess(
    manifest: Manifest,
    reels: list[Reel],
    terms: dict[str, Terms],
    holds: dict[int, int],
    days: list[Day],
    firms: list[str],
) -> tuple[dict[int, str], int]:
    due = {r.sid: terms[r.last].deadline for r in reels}
    priority = [r.sid for r in sorted(reels, key=lambda r: (due[r.sid], r.opened, firms.index(r.firm)))]
    usual: Worklist = {}
    for sid, pieces in manifest.items():
        a = sum(amount for source, amount in pieces.items() if holds.get(source) == 0)
        b = sum(amount for source, amount in pieces.items() if holds.get(source) == 1)
        if a or b:
            usual[sid] = (a, b)
    normal = _release(usual, days, priority, due)
    answers: dict[int, str] = {}
    largest = 0
    for reel in reels:
        challenge = terms[reel.start].test
        pending = usual.copy()
        exposed = set[int]()
        for sid, pieces in manifest.items():
            if count := pieces[reel.sid]:
                exposed.add(sid)
                a, b = pending.get(sid, (0, 0))
                pending[sid] = (a + count, b) if challenge == 0 else (a, b + count)
        changed = normal ^ _release(pending, days, priority, due)
        direct = bool(changed & exposed)
        indirect = bool(changed - exposed)
        largest = max(largest, len(changed))
        answers[reel.sid] = _LABELS[int(direct) + 2 * int(indirect)]
    return answers, largest


class Plan(NamedTuple):
    terms: dict[str, Terms]
    holds: dict[int, int]
    days: list[Day]
    firms: list[str]
    routes: dict[str, Route]
    revisions: dict[str, Route]


def _draw(reels: list[Reel], rng: random.Random, domain: str) -> Plan:
    streams = workstreams(domain)
    firms: list[str] = rng.sample(_FIRMS, 4)
    routes = {
        name: Route(mill, rng.randint(35, 70), rng.random() < 0.5)
        for name, mill in zip(streams, rng.sample(_MILLS * 2, 6), strict=True)
    }
    revisions = {
        s: Route(rng.choice([m for m in _MILLS if m != routes[s].mill]), rng.randint(30, 65), not routes[s].reverse)
        for s in rng.sample(streams, 3)
    }
    flags = rng.sample([0, 0, 0, 1, 1, 1], 6)
    deadlines = rng.sample([12, 12, 13, 13, 14, 14], 6)
    terms = {s: Terms(f, d) for s, f, d in zip(streams, flags, deadlines, strict=True)}
    holds = {r.sid: 1 - terms[r.start].test for r in rng.sample(reels, 15)}
    days = [
        Day(rng.randint(18, 26), rng.randint(18, 26), 0),
        Day(rng.randint(16, 24), rng.randint(16, 24), rng.randint(16, 23)),
        Day(rng.randint(12, 17), rng.randint(12, 17), rng.randint(13, 22)),
        Day(0, 0, rng.randint(13, 21)),
    ]
    return Plan(terms, holds, days, firms, routes, revisions)


def _plan(reels: list[Reel], tickets: list[Ticket], rng: random.Random, domain: str) -> tuple[Plan, dict[int, str]]:
    # Require a real downstream cascade and material effects from both the
    # temporary line assignments and the cap on morning quality inspections.
    for _ in range(240):
        plan = _draw(reels, rng, domain)
        terms, holds, days, firms, routes, revisions = plan
        manifest = _splice(reels, tickets, routes, revisions)
        answers, largest = _assess(manifest, reels, terms, holds, days, firms)
        counts = Counter(answers.values())
        if largest < 7 or min(counts[k] for k in _LABELS) < 4 or max(counts.values()) > 36:
            continue
        old, _ = _assess(_splice(reels, tickets, routes, {}), reels, terms, holds, days, firms)
        if sum(answers[k] != v for k, v in old.items()) < 12:
            continue
        fast, _ = _assess(manifest, reels, terms, holds, [d._replace(checks=100) for d in days], firms)
        if sum(answers[k] != v for k, v in fast.items()) >= 6:
            return plan, answers
    raise ValueError("No suitable production and release history")


def _instructions(product: Product) -> str:
    return (
        f"The orders supply blank print stock we use to {product.purpose}. Evaluate each pending {product.order} "
        "opened 5 through 20 November 2026 inclusive. Require the exact category, organization, branch and "
        "owner shown here and in #print-directory. Each firm has one eligible "
        "order per opening date. Each starts with a reel of its own panels, the amount in the register. "
        "The firm and opening date identify both the original source and the finished order.\n\n"
        f"Read activity for these orders from {HISTORY_START} through {HISTORY_END} inclusive. "
        "Remove negatives and all originals "
        f"they reverse by event ID. Use only surviving positives through {_END} inclusive. Even a later "
        "reversal in the window cancels a production ticket. Sort all firms’ tickets by earliest date then "
        "increasing event ID. For each order, its first ticket's workstream gives the open test on its ORIGINAL "
        "panels. Its last gives the promised release date of the FINISHED order. Use #quality-controls.\n\n"
        "Process each ticket on the line in #splice-board. Apply the signed substitutions from "
        "production@northstar.example only on the dates they specify. Each line remembers the order on its "
        "most recent ticket, starting empty. If that order exists and differs from the current order, "
        "exchange strips between their two current reels, even across firms. Otherwise no exchange. "
        "Then remember the current order on this line. The other lines keep their own pointers to live reels. "
        "Never reset at day boundaries or on a change of routing.\n\n"
        "Use the current ticket's rules for both strips. Cut three panels from the front of each reel if the "
        "ticket units reach the wide threshold, otherwise one. Cut both before joining. Attach each strip to "
        "the back of the opposite reel. Preserve or reverse each strip as instructed. Every panel keeps its "
        "original source. After all exchanges, hold reel contents fixed.\n\n"
        "Run #inspection-calendar for 11 through 14 December. Only tests in #standing-holds fail at baseline. "
        "A failed test affects every panel from that source wherever it ended up. Each finished order needs "
        "one rework visit per affected test, stock before finish if it needs both. A panel failing both "
        "tests needs repair under both. Orders needing neither are released on the eleventh.\n\n"
        "Each morning sign off prior visits in submission order, up to the checks available. One check per "
        "visit regardless of panel count. All checks pass. Carry any backlog ahead of new submissions. "
        "Release an order on the morning its last required visit passes.\n\n"
        "Each afternoon through the thirteenth, consider every unreleased order not awaiting sign-off, "
        "including those cleared for their second visit that morning. Process in one queue by earliest promise, "
        "then earliest opening, then firm priority in #print-directory (one first). "
        "Keep overdue orders in the queue. "
        "Each visit consumes one unit of its test's daily capacity per affected panel on that reel. If the "
        "whole visit fits, do it and submit it immediately for a future morning check. Otherwise skip the "
        "order for today without using capacity. No partial visits or carryover of unused capacity. "
        "No second visit before the first passes.\n\n"
        "Now independently fail the open test of each source, one at a time, retaining the standing failures. "
        "Rerun the full calendar from scratch. Compare with baseline for every finished order, even the source's "
        "own order. Count a change only when release by the promise inclusive flips between yes and no, in either "
        "direction. Unreleased at close means late. A direct change is on a reel still containing at least one "
        "panel of the challenged source. Any other change is indirect.\n\n"
        "Mark the challenged source stable for no changes, direct for direct changes only, indirect for indirect "
        "changes only, or mixed for both. Record only these decisions. No actual holds, releases or messages."
    )


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not (539 <= number <= 546 or 603 <= number <= 610):
        raise ValueError("Traceability cases run from 539 through 546 or 603 through 610")
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    product = _PRODUCTS[domain]
    reels, tickets, ids = _inputs(domain, seed, rng)
    plan, answers = _plan(reels, tickets, rng, domain)
    offices = {
        firm: (site, lead)
        for firm, site, lead in zip(_FIRMS, rng.sample(_SITES, 4), rng.sample(_LEADS, 4), strict=True)
    }
    rows: list[Row] = []
    for r in reels:
        site, lead = offices[r.firm]
        rows.append(
            {
                "subject_id": r.sid,
                "organization": r.firm,
                "branch": site,
                "owner": lead,
                "opened": r.opened,
                "state": "pending",
                "category": product.order,
                "amount": r.size,
            }
        )
    for i in range(72):
        row: Row = {**rng.choice(rows[:64]), "subject_id": ids.pop(), "amount": rng.randint(6, 10)}
        key, value = (
            ("branch", row["branch"] + " Annex"),
            ("owner", "Night supervisor"),
            ("opened", "2026-11-21"),
            ("state", "void"),
            ("category", product.order + " proof"),
            ("branch", next(site for site in _SITES if site != row["branch"])),
        )[i % 6]
        row[key] = value
        rows.append(row)
    rng.shuffle(rows)
    chat = {
        "print-directory": [
            f"Priority {rank} — {firm} / {offices[firm][0]} / {offices[firm][1]}."
            for rank, firm in enumerate(plan.firms, 1)
        ],
        "splice-board": [route.describe(stream) for stream, route in plan.routes.items()],
        "quality-controls": [
            f"{s} — open {_RISKS[t.test]} test, promise {t.deadline} December." for s, t in plan.terms.items()
        ],
        "standing-holds": [
            f"{r.firm} / {r.opened} — failed {_RISKS[plan.holds[r.sid]]}." for r in reels if r.sid in plan.holds
        ],
        "inspection-calendar": [
            f"{day} December — morning checks {d.checks}, afternoon stock {d.stock}, afternoon finish {d.finish}."
            for day, d in enumerate(plan.days, 11)
        ],
        "studio-notes": ["Automatic sign-off on the day of repair remains a January proposal."],
    }
    title = f"{product.title} · {_ROUNDS[(number - 539) % 8]}"
    changes = (
        "Signed line substitutions from 1 through 7 December 2026 inclusive. Replace these entire rows.\n"
        + "\n".join(rule.describe(stream) for stream, rule in plan.revisions.items())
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
            ("assurance", f"Impact assessment | {title}", _instructions(product)),
            ("production", "Signed line substitutions", changes),
            ("production", "November archive", "In the last review, each reel retained its original end strips."),
            ("planning", "Next quarter", "We may move to a single inspection for both repairs next year."),
        )
    ]
    prompt = (
        f"{title} · 15 December 2026. Assess how each outstanding supplier test could affect promised releases "
        "after rework. Record each impact in the register under the final production terms. "
        "Keep the scenarios hypothetical. No outside communication or other changes."
    )
    rng.shuffle(mail)
    return World(prompt, title, "", mail, chat, rows, answers, choices=_LABELS)
