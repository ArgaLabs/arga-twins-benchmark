"""Restate an internal service mutual's first invoice before releasing the final one."""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from dataclasses import dataclass, replace

from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_FILED = "2026-12-07"
_POOLS = ("Strait", "Fen", "Valley", "Sound")
_MEMBERS = ("Hawthorn", "Larch", "Rowan", "Aspen")
_RECOVERY = "Supplier Audit"
_BOUNDARY = "Treaty Control"
_REFUND = "Adjustments"
_RISK = "Branch Risk"
_SERVICE = {
    "it_support": "The support desks pool the cost of repeat visits and equipment handling.",
    "crm_outreach": "The commercial teams share the cost of repeating partner and customer outreach.",
    "marketing": "Campaign teams underwrite the cost of replacing disputed audience activity.",
    "developer": "Engineering groups share the cost of reruns and rework across the release process.",
    "ecommerce": "The branches cover repeat handling and fulfilment failures through the service mutual.",
}


@dataclass(frozen=True, order=True)
class Line:
    day: str
    event: int
    sid: int
    firm: str
    service: str
    region: str
    units: int
    cancelled: str


@dataclass(frozen=True)
class Contract:
    lead: str
    partner: str
    excess: str
    exclusion: str
    used: int
    primary_limit: int
    excess_limit: int


@dataclass(frozen=True)
class Receipt:
    service: str
    other: str
    regions: tuple[str, ...]
    first: str
    last: str
    amount: int

    def covers(self, item: Line) -> bool:
        return (
            item.service in (self.service, self.other)
            and item.region in self.regions
            and self.first <= item.day <= self.last
        )


@dataclass(frozen=True)
class Terms:
    pools: dict[str, str]
    contracts: dict[str, Contract]
    rates: dict[str, int]
    transfers: dict[str, tuple[str, str]]
    prices: dict[str, tuple[str, int]]
    reinstated: dict[str, tuple[str, ...]]
    receipts: tuple[Receipt, ...]

    def as_filed(self) -> Terms:
        return replace(self, transfers={}, prices={}, reinstated={}, receipts=())


@dataclass(frozen=True)
class Invoice:
    costs: Counter[int]
    first: dict[int, Counter[str]]
    total: dict[int, Counter[str]]
    audit: set[int]
    boundaries: set[int]


@dataclass(frozen=True)
class Close:
    approved: set[int]
    recipients: dict[str, set[int]]


def _losses(w: World, domain: str, seed: int) -> list[Line]:
    lines: list[Line] = []
    for row in w.rows:
        sid = row["subject_id"]
        if sid not in w.expected:
            continue
        entries = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
        dates = {e["reverses_event_id"]: e["occurred_on"] for e in entries if e["units"] < 0}
        for e in entries:
            if e["units"] > 0:
                lines.append(
                    Line(
                        e["occurred_on"],
                        e["event_id"],
                        sid,
                        row["organization"],
                        e["workstream"],
                        e["region"],
                        e["units"],
                        dates.get(e["event_id"], ""),
                    )
                )
    return sorted(lines)


def _invoice(lines: list[Line], local_calls: dict[int, str], book: Terms, close: str) -> Invoice:
    live = [e for e in lines if e.day <= close and (not e.cancelled or e.cancelled > close)]
    residual: dict[int, int] = {}
    for e in live:
        day, rate = book.prices.get(e.service, ("", book.rates[e.service]))
        residual[e.event] = e.units * (rate if day <= e.day else book.rates[e.service])

    audit = set[int]()
    for receipt in book.receipts:
        left = receipt.amount
        for e in reversed(live):
            if not receipt.covers(e) or not residual[e.event]:
                continue
            audit.add(e.sid)
            if not left:
                break  # first unpaid match proves exhaustion
            relief = min(left, residual[e.event])
            residual[e.event] -= relief
            left -= relief

    costs = Counter[int]()
    first = {sid: Counter[str]() for sid in local_calls}
    total = {sid: Counter[str]() for sid in local_calls}
    deductibles = {sid: 100 if status == "advance" else 210 for sid, status in local_calls.items()}
    used = {pool: terms.used for pool, terms in book.contracts.items()}
    boundaries = set[int]()
    prior: dict[str, list[Line]] = defaultdict(list)
    for e in live:
        sid = e.sid
        amount = residual[e.event]
        costs[sid] += amount
        day, pool = book.transfers.get(e.firm, ("", book.pools[e.firm]))
        if day > e.day:
            pool = book.pools[e.firm]
        contract = book.contracts[pool]
        if contract.exclusion == e.service and not (
            "2026-11-28" <= e.day <= "2026-12-09" and e.region in book.reinstated.get(pool, ())
        ):
            continue
        withheld = min(deductibles[sid], amount)
        deductibles[sid] -= withheld
        amount -= withheld
        if not amount:
            continue

        start = used[pool]
        end = used[pool] = start + amount
        lower = contract.primary_limit
        upper = lower + contract.excess_limit
        for edge in (lower, upper):
            if start <= edge < end:
                boundaries.add(sid)
                for previous in reversed(prior[pool]):
                    if previous.firm != e.firm and previous.day < e.day:
                        boundaries.add(previous.sid)
                        break
        prior[pool].append(e)

        # Payouts are in hundredths of a credit. The layer widths are gross loss.
        primary = min(end, lower) - min(start, lower)
        excess = min(end, upper) - min(start, upper) - primary
        for member, share in (
            (contract.lead, 60 * primary),
            (contract.partner, 20 * primary + 25 * excess),
            (contract.excess, 50 * excess),
        ):
            total[sid][member] += share
            if e.day <= _FILED:
                first[sid][member] += share
    return Invoice(costs, first, total, audit, boundaries)


def _close(local_calls: dict[int, str], filed: Invoice, final: Invoice) -> Close:
    rooms = {team: set[int]() for team in (*_MEMBERS, _REFUND, _RISK)}
    rooms[_RECOVERY] = final.audit
    rooms[_BOUNDARY] = final.boundaries
    approved = set[int]()
    for sid, local_call in local_calls.items():
        member_shares = final.total[sid]
        refunds = filed.first[sid] - final.first[sid]  # Counter subtraction keeps only positive differences
        exposure = final.costs[sid] * 100 - member_shares.total()
        ceiling = (555 if local_call == "advance" else 425) * 100
        if final.costs[sid] and exposure <= ceiling:
            if exposure + refunds.total() <= ceiling:
                approved.add(sid)
            else:
                rooms[_REFUND].add(sid)
        for member in refunds:
            rooms[member].add(sid)
            if member_shares[member] >= filed.first[sid][member]:
                rooms[_REFUND].add(sid)
        if not member_shares.total() or (sid in approved) != (local_call == "advance"):
            rooms[_RISK].add(sid)
        if member_shares.total():
            rooms[max(_MEMBERS, key=lambda member: member_shares[member])].add(sid)
            if sid in approved:
                for member, amount in member_shares.items():
                    if amount >= 15000:
                        rooms[member].add(sid)
    return Close(approved, rooms)


def _terms(w: World, lines: list[Line], services: tuple[str, ...], rng: random.Random) -> Terms:
    firms = sorted({r["organization"] for r in w.rows})
    areas = sorted({e.region for e in lines})
    pools: dict[str, str] = dict(zip(rng.sample(firms, 8), _POOLS * 2, strict=True))
    members = rng.sample(_MEMBERS, 4)
    contracts: dict[str, Contract] = {}
    for i, pool in enumerate(_POOLS):
        lead, partner, excess = (members[(i + k) % 4] for k in range(3))
        contracts[pool] = Contract(
            lead,
            partner,
            excess,
            rng.choice(services),
            rng.randrange(500, 1300, 50),
            rng.randrange(2900, 4300, 50),
            rng.randrange(1750, 3000, 50),
        )
    rates = dict(zip(services, rng.sample([3, 4, 5, 5, 6, 7], 6), strict=True))
    transfers: dict[str, tuple[str, str]] = {}
    for i, pool in enumerate(_POOLS):
        firm = rng.choice([f for f in firms if pools[f] == pool])
        transfers[firm] = (f"2026-12-0{rng.randint(1, 6)}", _POOLS[(i + 1) % 4])
    prices = {
        service: (f"2026-11-{rng.randint(25, 30)}", rates[service] + (3 if rates[service] < 5 else -3))
        for service in rng.sample(services, 4)
    }
    reinstated = {pool: tuple(rng.sample(areas, 5)) for pool in _POOLS}
    # Linked suppliers sometimes offer relief against the same service.
    a, b, c, d = rng.sample(services, 4)
    receipts = tuple(
        Receipt(
            x,
            y,
            tuple(rng.sample(areas, 5)),
            f"2026-11-{rng.randint(24, 30)}",
            f"2026-12-{rng.randint(8, 14):02d}",
            rng.randrange(900, 1700, 25),
        )
        for x, y in ((a, b), (b, c), (a, d), (c, d))
    )
    return Terms(pools, contracts, rates, transfers, prices, reinstated, receipts)


def _placement(w: World, lines: list[Line], services: tuple[str, ...], rng: random.Random) -> tuple[Terms, Close]:
    def settle(book: Terms, original: Invoice) -> Close:
        return _close(w.expected, original, _invoice(lines, w.expected, book, HISTORY_END))

    uncancelled = [replace(e, cancelled="") for e in lines]
    for _ in range(500):
        terms = _terms(w, lines, services, rng)
        filed = _invoice(lines, w.expected, terms.as_filed(), _FILED)
        current = _invoice(lines, w.expected, terms, HISTORY_END)
        result = _close(w.expected, filed, current)
        if not 10 <= len(result.approved) <= 24:
            continue
        if min(map(len, result.recipients.values())) < 3:
            continue
        if len(set(map(frozenset, result.recipients.values()))) != len(result.recipients):
            continue
        if not all(s & result.approved and s - result.approved for s in result.recipients.values()):
            continue
        # Each material amendment should make a difference beyond the accounting worksheet.
        if _close(w.expected, filed, replace(current, first=current.total)).approved == result.approved:
            continue
        a, b, c, d = terms.receipts
        shortcuts = (
            replace(terms, receipts=()),
            replace(terms, prices={}),
            replace(terms, transfers={}),
            replace(terms, reinstated={}),
            replace(terms, receipts=(b, a, c, d)),
            replace(terms, contracts={p: replace(c, exclusion="") for p, c in terms.contracts.items()}),
        )
        if not all(
            len(settle(book, filed).approved ^ result.approved) >= minimum
            for book, minimum in zip(shortcuts, (2, 2, 2, 1, 1, 1), strict=True)
        ):
            continue
        stale = _invoice(uncancelled, w.expected, terms, HISTORY_END)
        if _close(w.expected, filed, stale).approved != result.approved:
            return terms, result
    raise ValueError("Insurance terms have no consequential differences")


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 235 <= number <= 242:
        raise ValueError("Service mutual cases run from 235 through 242")
    w = local(domain, number)
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rng = random.Random(seed)
    book, result = _placement(w, _losses(w, domain, seed), workstreams(domain), rng)
    mail = [m.copy() for m in w.mail]
    [note] = [m for m in mail if m["subject"] == f"Operating note | {w.title}"]
    note["body"] = (
        note["body"]
        .replace("The current roster also names our internal reporting channel.", "The roster governs signatures only.")
        .replace("Mark advance when", "Recommend advance locally when")
        .replace("Advance only if", "Recommend advance locally only if")
        + "\n\nSend every eligible request through the service mutual, even a local review. Use these local "
        "recommendations for both invoices. The mutual@northstar.example letters govern the final decisions "
        "and private reports. All prior reporting routes are retired."
    )
    chat = {
        room: [t.replace(f"Final summaries go to #{w.channel}.", "The mutual manages reporting.") for t in posts]
        for room, posts in w.chat.items()
    }

    def letter(subject: str, body: str) -> None:
        mail.append(
            {
                "subject": subject,
                "from": "mutual@northstar.example",
                "to": note["to"],
                "body": body,
                "labels": ["INBOX"],
            }
        )

    letter(
        f"Amended billing | {w.title}",
        f"{_SERVICE[domain]} We use activity as a proxy for loss, in internal credits. Each eligible request "
        "is one file. Use its own activity journal, regardless of when the request opened. Include all eligible "
        "files in both calculations regardless of any decision. A review still consumes cover.\n\n"
        f"Our first invoice covered {HISTORY_START} through {_FILED}. Reproduce it as issued, under the "
        "original #loss-rates and #mutual-book alone. No supplier recoveries or endorsements were booked.\n\n"
        f"Rebuild the final invoice from scratch for {HISTORY_START} through {HISTORY_END}. Start from those "
        "same original schedules, apply all signed endorsements as of their effective dates, then the supplier "
        "recoveries and the co-insurance agreement. Keep the member charges for postings through the original "
        "cutoff separately identifiable in this final bill. Later activity can change those earlier charges.\n\n"
        "In each run take both dates inclusive. Start with positive postings and remove any reversed by that "
        "run's cutoff, matching reverses_event_id to event_id. Negative entries have no other effect. Ignore "
        "reversals of older postings outside the period. Multiply surviving units by that workstream's rate "
        "on the posting date. Use exact credits throughout, including fractional shares.",
    )
    chat["loss-rates"] = [f"{s} was booked at {rate} credits per unit." for s, rate in book.rates.items()]
    chat["mutual-book"] = [f"{firm} belongs to {pool}, both branches." for firm, pool in book.pools.items()]
    for pool, c in book.contracts.items():
        chat["mutual-book"].append(
            f"{pool} | Lead {c.lead}, partner {c.partner}, excess member {c.excess}. Excludes {c.exclusion}. "
            f"Primary {c.primary_limit}, excess {c.excess_limit}, prior use {c.used} credits."
        )
    letter(
        "Co-insurance agreement | both invoices",
        "Once any supplier credits have been applied, work across files in ascending posting date, lower "
        "numeric event ID first on a tie. Use the pool of the exact registered organization on that date. "
        "Any excluded workstream stays entirely at branch risk and uses neither deductible nor cover.\n\n"
        "Each file absorbs its own first 100 credits of covered loss on a local advance or 210 on a local "
        "review. Apply this deductible in posting order, once per file across all pools and weeks on each "
        "invoice. Only the covered balance above it enters the pool.\n\n"
        "All firms in a pool share its two layers. On each run, start with prior use already charged against "
        "primary capacity. Fill the remaining primary layer first, then the additional excess layer. Split "
        "lines at the boundaries. Every credit entering either layer consumes a whole credit of capacity.\n\n"
        "On the primary portion charge 60% to its lead and 20% to its partner. On the excess portion charge "
        "25% to that same partner and 50% to the excess member. Above those two layers charge nothing to "
        "members. Branches retain every part of the loss left after supplier credits and member charges.",
    )
    letter(
        "Signed endorsements | December rerating",
        "Ratified on 10 December. These replacements apply to the final invoice only, starting on each "
        "stated posting date and continuing to the close. Earlier activity keeps its original terms. "
        "The price changes also apply to excluded work.\n\n"
        + "\n".join(
            f"{service} becomes {rate} credits per unit on {day}." for service, (day, rate) in book.prices.items()
        )
        + "\n\nThe following transfers include both branches. Use the receiving pool's entire contract "
        "from the day of transfer, without moving earlier activity or restarting any deductible or limit.\n\n"
        + "\n".join(f"{firm} transfers to {pool} on {day}." for firm, (day, pool) in book.transfers.items()),
    )
    letter(
        "Signed endorsement | limited reinstatement",
        "On 12 December we won back some of the work the mutual had declined. For the final invoice only, "
        "the exclusion in each pool is waived for postings from 2026-11-28 through 2026-12-09 inclusive in "
        "the journal regions below. Apply this after transfers. No relief elsewhere.\n\n"
        + "\n".join(f"{pool} covers {', '.join(regions)}." for pool, regions in book.reinstated.items()),
    )

    partners = rng.sample(("Vesper", "Carillon", "Granary", "Kiln"), 4)
    chat["supplier-returns"] = [
        f"{name} signed 2026-12-{day}. Allowance {receipt.amount} credits for {receipt.service} or {receipt.other} "
        f"from {receipt.first} through {receipt.last} in {', '.join(receipt.regions)}."
        for name, day, receipt in zip(partners, (11, 10, 12, 13), book.receipts, strict=True)
    ]
    rng.shuffle(chat["supplier-returns"])
    letter(
        "Supplier settlements | corrected priority",
        f"The date shown for {partners[0]} in #supplier-returns is when we received the copy. The agreement was "
        "signed on 2026-12-09. All other details stand. Apply the allowances at the final close in signing "
        "order, earliest first. The dates in each coverage range limit posting dates, inclusive. The signing "
        "date sets priority only.\n\n"
        "Each supplier offers one allowance shared across all eligible files and pools. Before any insurance "
        "test, match either named workstream in the specified journal regions. Even excluded activity qualifies. "
        "Take matching surviving lines newest first, higher numeric event ID first on a tie. Skip lines already "
        "reduced to zero. Reduce each remaining bill as far as the allowance permits, then move to the next line. "
        "A later supplier can cover any unpaid balance. Never take a line below zero. Unused relief lapses.",
    )
    letter(
        "Refunds due | branch authority",
        "Compare member charges for the first invoice period. Work separately for each file and each member, "
        "combining that member's charges across pools and layers. If its issued charge exceeds its revised "
        "charge for the same posting period on the final invoice, that member is due a refund of the difference. "
        "New work after the cutoff cannot offset a refund. Never net refunds against increases for other members "
        "or other files. Reserve the full sum of the file's refunds as collateral.\n\n"
        "For each file take its entire final loss after supplier allowances, including exclusions. Subtract "
        "all final member charges and add the collateral. A local advance has authority for 555 credits and a "
        "local review for 425. Mark advance exactly when the result is within that authority, including equality, "
        "and the loss after supplier allowances but before member charges is positive. Otherwise mark review. "
        "Decisions do not reopen the invoices. This is an internal assessment only. Do not move money.",
    )
    letter(
        "Limited disclosure | billing close",
        "Use the current rooms in the amended #mutual-directory. Give each team exactly one private Slack "
        "summary of its permitted files. Within each summary list record IDs under final advance and review, "
        "with the sum of the full raw register amount fields for each list. Use zero for an empty list. "
        "Include each file once per entitled room. No combined report or other disclosures.\n\n"
        "Member desks. Include each file at the member with the largest positive charge on the entire final "
        f"invoice for that file. Resolve ties in this order — {' / '.join(_MEMBERS)}. For advances also "
        "include it at every member charged at least 150 credits on that file in total on the final invoice. "
        "For either decision include it at every member due a refund, even with zero final charge.\n\n"
        "Adjustments needs files held for review solely because of collateral, plus any file where at least "
        "one refund would disappear entirely if that same member's charges for work after the cutoff were "
        "improperly offset against it.\n\n"
        "Branch Risk handles files with no final member charges and all files where the final decision differs "
        "from the local recommendation. Either reason is sufficient.",
    )
    letter(
        "Limited disclosure | audit samples",
        "Supplier Audit needs every file receiving any supplier relief. To document exhaustion for each allowance "
        "also include the file of the first matching line that got nothing solely because that allowance ran out. "
        "Use that allowance's own matching order and the balances at its turn. Skip zero balances. A partly paid "
        "line received relief, so look past it. Later credits do not erase the sample.\n\n"
        "Treaty Control checks the final invoice only. For each pool, include the file of the first line entering "
        "its excess layer and the file of the first line overrunning both layers, whenever those events occur. "
        "A line filling a layer exactly does not cross into the next one. For each crossing also send the most "
        "recent comparison file from a different registered organization. Look back in that same pool for the "
        "last covered posting with a positive balance after deductible on a strictly earlier date, excluding "
        "the crossing firm's entire business. Use higher event ID for the latest posting on a date. A posting "
        "in the primary layer qualifies too. If none fits, send just the crossing file.",
    )
    rooms = rng.sample(
        [
            "risk-oak",
            "risk-elm",
            "risk-willow",
            "risk-yew",
            "risk-maple",
            "risk-birch",
            "risk-pine",
            "risk-alder",
            "risk-cedar",
            "risk-ash",
        ],
        10,
    )
    routes = dict(zip(result.recipients, rooms[:8], strict=True))
    chat["mutual-directory"] = [f"{desk} uses #{room}." for desk, room in routes.items()]
    for room in rooms:
        chat[room] = ["Internal loss review. Check this month's access list before posting any statement."]
    changes = [rng.choice(_MEMBERS), rng.choice((_REFUND, _RISK, _RECOVERY, _BOUNDARY))]
    routes.update(zip(changes, rooms[8:], strict=True))
    letter(
        "Amended directory | mutual reports",
        "The access review moved two teams for the entire close. Please retire their former rooms. "
        "All other listings in #mutual-directory remain in force.\n\n"
        + "\n".join(f"{team} now uses #{routes[team]}." for team in changes),
    )
    rng.shuffle(mail)
    distribution = {routes[team]: tuple(sorted(scope)) for team, scope in result.recipients.items()}
    expected = {sid: "advance" if sid in result.approved else "review" for sid in w.expected}
    prompt = (
        f"{w.prompt.split(' Use the current operating note')[0]} "
        "Reconcile the amended service mutual billing for the authorized work. Record the final decisions "
        "in the register and issue the required private summaries under the current disclosure rules. "
        "Leave everything else untouched. No external contact or follow-through."
    )
    return replace(w, prompt=prompt, mail=mail, chat=chat, expected=expected, distribution=distribution)
