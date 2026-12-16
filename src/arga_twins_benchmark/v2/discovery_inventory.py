"""Replay a service exchange from corrected earnings, weekly reservations and interfirm loans."""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any

from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Site = tuple[str, str]
type Lot = tuple[str, int]  # Last usable day and original event number.
type Stock = dict[Site, Counter[Lot]]
type Row = dict[str, Any]

_CLOSES = ("2026-11-30", "2026-12-07", HISTORY_END)
_SERVICE = {
    "it_support": "field technicians for equipment and access work",
    "crm_outreach": "account specialists for client follow-up",
    "marketing": "production staff for partner campaigns",
    "developer": "platform engineers for scheduled changes",
    "ecommerce": "warehouse crews for order handling",
}


@dataclass(frozen=True)
class Agreement:
    block: int
    rates: dict[str, tuple[int, int]]
    circuits: list[list[Site]]
    limits: dict[Site, int]
    moves: dict[str, list[str]]

    def sponsors(self, day: str) -> dict[Site, Site]:
        replacements: dict[Site, Site] = {}
        for firm in self.moves.get(day, []):
            a, b = [site for site in self.limits if site[0] == firm]
            replacements[a], replacements[b] = b, a
        result: dict[Site, Site] = {}
        for circuit in self.circuits:
            seats = [replacements.get(s, s) for s in circuit]
            result.update(zip(seats, seats[1:] + seats[:1], strict=True))
        return result


def _site(row: Row) -> Site:
    return row["organization"], row["branch"]


def _terms(w: World, domain: str, number: int, rng: random.Random) -> Agreement:
    # Publish the entire network, including branches without a current mandate.
    sites = sorted({_site(r) for r in w.rows})
    firms = sorted({s[0] for s in sites})
    circuits: list[list[Site]] = [[], []]
    for firm in firms:
        pair = [s for s in sites if s[0] == firm]
        rng.shuffle(pair)
        for circuit, site in zip(circuits, pair, strict=True):
            circuit.append(site)
    for circuit in circuits:
        rng.shuffle(circuit)
    rng.shuffle(firms)
    moves = {_CLOSES[1]: firms[:4], _CLOSES[2]: firms[4:]}
    prices = rng.sample([10, 12, 14, 16, 18, 20], 6)
    lives = rng.sample([8, 10, 12, 14, 17, 21], 6)
    rates = dict(zip(workstreams(domain), zip(prices, lives, strict=True), strict=True))
    limits = {site: rng.choice((10, 12, 15, 18, 20, 22)) for site in sites}
    block = 15 if (number - 1) % 8 in (2, 6) else 10
    return Agreement(block, rates, circuits, limits, moves)


def _earnings(
    records: list[Row], domain: str, seed: int, agreement: Agreement
) -> dict[str, list[tuple[Site, Lot, int]]]:
    incoming: dict[str, list[tuple[Site, Lot, int]]] = defaultdict(list)
    for row in records:
        events = [
            event
            for event in journal(domain, seed, row["subject_id"])
            if HISTORY_START <= event["occurred_on"] <= HISTORY_END
        ]
        cancelled = {event["reverses_event_id"] for event in events}
        for event in events:
            if event["units"] <= 0 or event["event_id"] in cancelled:
                continue
            rate, life = agreement.rates[event["workstream"]]
            expiry = date.fromisoformat(event["occurred_on"]) + timedelta(days=life - 1)
            close = next(day for day in _CLOSES if day >= event["occurred_on"])
            incoming[close].append((_site(row), (expiry.isoformat(), event["event_id"]), event["units"] // rate))
    return incoming


def _collect(stock: Stock, held: Stock, draws: list[tuple[Site, int]], fee: int) -> None:
    """Commit a fully funded reservation. The deposit retains the lender and the lot's original expiry."""
    for source, required in draws:
        balance = stock[source]
        for lot in sorted(balance):
            if not required:
                break
            take = min(balance[lot], required)
            balance[lot] -= take
            required -= take
            spent = min(fee, take)
            fee -= spent
            held[source][lot] += take - spent
        assert not required
    assert not fee


def _settle(w: World, domain: str, seed: int, terms: Agreement) -> dict[int, str]:
    records = [r for r in w.rows if r["subject_id"] in w.expected]
    incoming = _earnings(records, domain, seed, terms)
    queues: dict[str, list[Row]] = defaultdict(list)
    counts: Counter[Site] = Counter()

    def seniority(row: Row) -> tuple[str, int, int]:
        return row["opened"], -row["amount"], row["subject_id"]

    for row in sorted(records, key=seniority):
        site = _site(row)
        day = _CLOSES[min(2, counts[site])]
        if row["opened"] > day:
            raise ValueError("Reservation precedes opening")
        queues[day].append(row)
        counts[site] += 1
    fees = {r["subject_id"]: (r["amount"] + terms.block - 1) // terms.block for r in records}
    priority = {i for i, decision in w.expected.items() if decision == "advance"}
    stock: Stock = defaultdict(Counter)
    held: Stock = defaultdict(Counter)
    decisions: dict[int, str] = {}
    for day in _CLOSES:
        for site, deposits in held.items():
            stock[site].update(deposits)
        held.clear()
        for site, lot, quantity in incoming[day]:
            stock[site][lot] += quantity
        for site, lots in stock.items():
            stock[site] = Counter({lot: n for lot, n in lots.items() if lot[0] >= day and n})

        sponsor = terms.sponsors(day)
        lines = terms.limits.copy()
        protected: Counter[Site] = Counter()
        for row in queues[day]:
            if row["subject_id"] in priority:
                protected[_site(row)] += 2 * fees[row["subject_id"]]

        def free(site: Site) -> int:
            return max(0, stock[site].total() - protected[site])

        for row in sorted(queues[day], key=lambda r: (r["subject_id"] not in priority, seniority(r))):
            sid, home = row["subject_id"], _site(row)
            need = 2 * fees[sid]
            if sid in priority:
                protected[home] -= need
            direct = sponsor[home]
            backer = sponsor[direct]
            own = min(need, stock[home].total())
            loan = min(need - own, free(direct), lines[home])
            relay = min(need - own - loan, free(backer), lines[home] - loan, lines[direct]) if loan else 0
            if own + loan + relay < need:
                decisions[sid] = "review"
                continue
            lines[home] -= loan + relay
            lines[direct] -= relay
            _collect(stock, held, [(home, own), (direct, loan), (backer, relay)], fees[sid])
            decisions[sid] = "advance"
    return decisions


def _bulletins(terms: Agreement) -> list[str]:
    posts = [
        "Signed December exchange schedule. Each activity line earns whole credits separately. "
        "Drop any remainder. The activity date counts as day one and the last day is usable.",
        *[
            f"{stream} earns one credit per {price} units, valid for {life} days."
            for stream, (price, life) in terms.rates.items()
        ],
        "The next seat in your circuit sponsors you. The last seat looks to the first. "
        "The limit beside a branch is how many credits it may draw from its sponsor in one close, "
        "including any it passes on. Limits reset at every close and stay with the named branch after a move.",
    ]
    for name, members in zip(("Cedar", "Willow"), terms.circuits, strict=True):
        lines = [f"{org} / {branch} — limit {terms.limits[org, branch]}" for org, branch in members]
        posts.append(f"{name} circuit in standing order\n" + "\n".join(lines))
    return posts


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 147 <= number <= 154:
        raise ValueError("Inventory cases run from 147 through 154")
    base = local(domain, number)
    seed = 200000 + (1 + DOMAINS.index(domain)) * 10000 + number
    rng = random.Random(seed)
    terms = _terms(base, domain, number, rng)
    mail = [m.copy() for m in base.mail]
    [policy] = [m for m in mail if m["subject"] == f"Operating note | {base.title}"]
    policy["body"] = policy["body"].replace("Mark advance when", "The local recommendation is advance when")
    policy["body"] += (
        "\n\nThis month the local recommendation sets priority only. For final decisions follow the "
        "signed service agreement and circuit changes from exchange@northstar.example. Keep the same "
        "eligible requests, reporting channel and raw register amounts."
    )
    agreement = (
        f"Members share {_SERVICE[domain]}. Treat each registered organization and branch as a separate site. "
        "Start with no credits. Apply the earning rates, validity periods and standing circuits in "
        "#service-exchange together with our signed circuit changes.\n\n"
        f"Use all activity dated {HISTORY_START} through {HISTORY_END} inclusive for every eligible request, "
        "even before opening or after a decision. Credit its site on the activity date. Before replaying any "
        "close, remove every positive posting reversed by the end of that period using the reversal link. "
        "Ignore negative postings themselves, including those for earlier originals.\n\n"
        f"The three closes are {_CLOSES[0]}, {_CLOSES[1]} and {_CLOSES[2]}, after that day's earnings. "
        "At each site schedule its oldest eligible request for the first close, its second oldest for the "
        "second and all remaining requests for the last. Throughout, break ties in opening date by larger "
        "raw amount then lower numeric record number. At each close process one company-wide queue. "
        "All local advances go first, then all local reviews. Within each group take the oldest first.\n\n"
        f"Charge one credit per started {terms.block} units of the raw request amount and require an equal "
        "refundable deposit. Protect the total fee and deposit of every unprocessed local advance due at "
        "that site today against lending. Protect a quantity only, without earmarking particular credits. "
        "Release each protection on that request's turn even if it fails. A site's own request can draw "
        "on its entire balance.\n\n"
        "Take as much as needed first from home, then from the sponsor's unprotected balance within the "
        "remaining line limit. If the sponsor supplies none of its own credits, stop. Otherwise draw any "
        "shortfall from its own sponsor's unprotected balance. Those credits pass through both "
        "lines and count against both limits. Stop there. If the full fee and deposit cannot be raised, "
        "mark review and use no credits or limits. No second attempt. Otherwise mark advance.\n\n"
        "Within each source take the earliest expiring credits first, breaking ties by lower original event "
        "number. In draw order spend the fee first and hold the rest as deposit. At the next close return "
        "each held credit to the site that earned it, keeping its original expiry. Discard all expired credits "
        "before any bookings. Carry all other unused credits forward. No interest or other repayment is due."
    )
    moves = "Apply each change only on its stated date. Start each close from the standing order.\n" + "\n".join(
        f"On {day} exchange the two branches of each of these firms between their circuit seats — {', '.join(firms)}."
        for day, firms in terms.moves.items()
    )
    for subject, body in (("Signed service agreement", agreement), ("Signed circuit changes", moves)):
        letter = {**policy, "from": "exchange@northstar.example", "subject": f"{subject} | {base.title}", "body": body}
        mail.insert(rng.randrange(len(mail) + 1), letter)
    prompt = (
        f"{base.title} · 15 December 2026. Settle December's service reservations under the exchange agreement. "
        "Check regional authority, local recommendations and corrections before recording the final decisions. "
        "Mark only eligible requests in the register as 'advance' or 'review'. Post one summary to the designated "
        "internal channel with the record IDs for each decision and the sum of the raw amount fields for each list. "
        "Leave everything else untouched. No external contact or follow-through."
    )
    return replace(
        base,
        prompt=prompt,
        mail=mail,
        chat={**base.chat, "service-exchange": _bulletins(terms)},
        expected=_settle(base, domain, seed, terms),
    )
