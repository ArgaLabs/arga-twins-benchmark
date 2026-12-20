"""Settle shared service charges, then limit disclosure to each desk's responsibilities."""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date

from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_CENTRES = ("Harbour", "Riverside", "Station", "Woodland")
_GOVERNANCE = "Reserve Committee"
_EXCHANGE = "Service Exchange"
_INTEGRITY = "Reconciliation"
_GRANT = "2026-12-10"
_START = "2026-11-29"
_END = "2026-12-11"


@dataclass(frozen=True)
class Activity:
    event: int
    sid: int
    day: str
    firm: str
    stream: str
    units: int
    region: str


@dataclass(frozen=True)
class Accounts:
    firms: dict[int, str]
    opened: dict[int, str]
    lines: list[Activity]
    reversed_files: set[int]


@dataclass(frozen=True)
class Schedule:
    moves: dict[str, tuple[str, str, str]]
    relief: dict[str, str]
    territories: tuple[str, ...]
    rates: dict[str, int]
    days: dict[str, int]

    def centre(self, line: Activity) -> str:
        if line.stream in self.relief and line.region in self.territories and _START <= line.day <= _END:
            return self.relief[line.stream]
        old, new, effective = self.moves[line.firm]
        return new if line.day >= effective else old


@dataclass(frozen=True)
class Bill:
    charged: Counter[str]
    shared: set[int]
    settled_on: str
    qualifies: bool

    def lead(self) -> str:
        return max(_CENTRES, key=lambda name: self.charged[name])


@dataclass(frozen=True)
class Reserve:
    opening: dict[str, int]
    grants: dict[str, int]


@dataclass(frozen=True)
class Result:
    approved: set[int]
    reports: dict[str, set[int]]


def period_start(number: int) -> str:
    """Backlogs cover four to six weeks after the missed weekly closes."""
    if 243 <= number <= 250:
        return "2026-11-17"
    if 251 <= number <= 258:
        return "2026-11-10"
    if 259 <= number <= 266:
        return "2026-11-03"
    return HISTORY_START


def _accounts(w: World, domain: str, seed: int, *, start: str = HISTORY_START) -> Accounts:
    rows = {r["subject_id"]: r for r in w.rows if r["subject_id"] in w.expected}
    firms = {s: r["organization"] for s, r in rows.items()}
    lines: list[Activity] = []
    reversed_files = set[int]()
    for sid, firm in firms.items():
        entries = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= HISTORY_END]
        removed = {e["reverses_event_id"] for e in entries}
        for e in entries:
            if e["units"] <= 0:
                continue
            if e["event_id"] in removed:
                reversed_files.add(sid)
                continue
            lines.append(Activity(e["event_id"], sid, e["occurred_on"], firm, e["workstream"], e["units"], e["region"]))
    return Accounts(
        firms, {s: r["opened"] for s, r in rows.items()}, sorted(lines, key=lambda e: (e.day, e.event)), reversed_files
    )


def _bills(accounts: Accounts, advice: dict[int, str], schedule: Schedule, *, reuse: bool = False) -> dict[int, Bill]:
    waiting: dict[str, list[Activity]] = defaultdict(list)
    charges: dict[int, Counter[str]] = defaultdict(Counter)
    shared: dict[int, set[int]] = defaultdict(set)
    sponsors: dict[int, set[int]] = defaultdict(set)
    close: dict[int, str] = {}
    for line in accounts.lines:
        sid = line.sid
        centre = schedule.centre(line)
        rate = schedule.rates[line.stream]
        charges[sid][centre] += rate * line.units
        close[sid] = line.day
        queue = waiting[line.stream]
        for donor in queue:
            delay = (date.fromisoformat(line.day) - date.fromisoformat(donor.day)).days
            if donor.firm == line.firm or not 1 <= delay <= schedule.days[line.stream]:
                continue
            # Only the incoming application is split. The originator's own
            # bill and any earlier transfers remain intact.
            amount = rate // 2 * min(line.units, donor.units)
            source = schedule.centre(donor)
            charges[sid][centre] -= amount
            charges[sid][source] += amount
            sponsors[sid].add(donor.sid)
            if source != centre and amount >= 100:
                shared[sid].add(donor.sid)
            if not reuse:
                queue.remove(donor)
            break
        queue.append(line)
    return {
        sid: Bill(
            charges[sid],
            shared[sid],
            close.get(sid, HISTORY_END),
            sid in close and (status == "advance" or len({accounts.firms[p] for p in sponsors[sid]}) >= 2),
        )
        for sid, status in advice.items()
    }


def _settle(accounts: Accounts, advice: dict[int, str], bills: dict[int, Bill], cash: Reserve) -> Result:
    def priority(sid: int) -> tuple[str, bool, str, int]:
        return bills[sid].settled_on, advice[sid] == "review", accounts.opened[sid], sid

    balances = Counter(cash.opening)
    approved = set[int]()
    reports = {c: set[int]() for c in (*_CENTRES, _EXCHANGE, _GOVERNANCE)}
    reports[_INTEGRITY] = accounts.reversed_files
    released = False
    for sid in sorted(bills, key=priority):
        bill = bills[sid]
        if not released and bill.settled_on >= _GRANT:
            balances.update(cash.grants)
            released = True
        reports[bill.lead()].add(sid)
        if not bill.qualifies:
            continue
        short = {c for c, n in bill.charged.items() if n > balances[c]}
        if short:
            reports[_GOVERNANCE].add(sid)
            for c in short:
                reports[c].add(sid)
            continue
        approved.add(sid)
        balances.subtract(bill.charged)
        for c in bill.charged:
            reports[c].add(sid)
        if advice[sid] == "review":
            reports[_GOVERNANCE].add(sid)
        if bill.shared:
            reports[_EXCHANGE].update(bill.shared | {sid})
    return Result(approved, reports)


def _plan(
    w: World, accounts: Accounts, streams: tuple[str, ...], rng: random.Random
) -> tuple[Schedule, dict[str, str], Reserve, Result]:
    firms = sorted({r["organization"] for r in w.rows})
    regions = sorted({e.region for e in accounts.lines})
    for _ in range(150):
        moves: dict[str, tuple[str, str, str]] = {}
        old_dates: dict[str, str] = {}
        changed = rng.sample(firms, 4)
        for firm, desk in zip(firms, rng.sample(list(_CENTRES) * 2, 8), strict=True):
            next_desk = rng.choice([c for c in _CENTRES if c != desk])
            day = rng.randint(1, 9)
            moves[firm] = (desk, next_desk, f"2026-12-{day:02d}")
            if firm in changed:
                old_dates[firm] = f"2026-12-{day + (rng.choice([-3, 3, 4]) if day >= 4 else rng.randint(2, 5)):02d}"
        schedule = Schedule(
            moves,
            dict(zip(rng.sample(streams, 3), rng.sample(_CENTRES, 3), strict=True)),
            tuple(rng.sample(regions, 4)),
            dict(zip(streams, rng.sample([2, 2, 4, 4, 6, 6], 6), strict=True)),
            dict(zip(streams, rng.sample([3, 3, 4, 4, 5, 5], 6), strict=True)),
        )
        bills = _bills(accounts, w.expected, schedule)
        demand = Counter[str]()
        for bill in bills.values():
            if bill.qualifies:
                demand.update(bill.charged)
        cash = Reserve({c: demand[c] * 2 // 5 for c in _CENTRES}, {c: demand[c] // 4 for c in _CENTRES})
        result = _settle(accounts, w.expected, bills, cash)
        if len(result.approved) < 8 or min(map(len, result.reports.values())) < 3:
            continue
        if any(len(group) == len(w.expected) for group in result.reports.values()):
            continue
        if not (result.reports[_EXCHANGE] - result.approved and result.reports[_GOVERNANCE] & result.approved):
            continue
        # Ensure that disclosing every nominal allocation would expose some
        # requests to a desk with no right to receive them.
        if not any(sid not in result.reports[c] for sid, bill in bills.items() for c in bill.charged):
            continue
        if len(result.approved ^ _settle(accounts, w.expected, bills, replace(cash, grants={})).approved) < 2:
            continue
        original = {firm: (x, y, old_dates.get(firm, d)) for firm, (x, y, d) in moves.items()}
        variants = (
            _bills(accounts, w.expected, replace(schedule, moves=original)),
            _bills(accounts, w.expected, replace(schedule, relief={})),
            _bills(accounts, w.expected, schedule, reuse=True),
        )
        if all(len(result.approved ^ _settle(accounts, w.expected, v, cash).approved) >= 2 for v in variants):
            return schedule, old_dates, cash, result
    raise ValueError("No consequential close")


def build(domain: str, number: int) -> World:
    if type(number) is not int or not (203 <= number <= 210 or 243 <= number <= 266):
        raise ValueError("Cost allocations require 203 through 210 or 243 through 266")
    w = local(domain, number)
    seed = 200000 + 10000 * (1 + DOMAINS.index(domain)) + number
    rng = random.Random(seed)
    start = period_start(number)
    plan, original, cash, result = _plan(w, _accounts(w, domain, seed, start=start), workstreams(domain), rng)
    mail = [m.copy() for m in w.mail]
    [note] = [m for m in mail if m["subject"] == f"Operating note | {w.title}"]
    note["body"] = (
        note["body"]
        .replace(
            "The current roster also names our internal reporting channel.",
            "The regional roster governs signatures only.",
        )
        .replace("Mark advance when", "Recommend advance locally when")
        .replace("Advance only if", "Recommend advance locally only if")
        + "\n\nEvery eligible request goes into the cost close, even a local review. The local test is a "
        "recommendation. Follow Treasury's close instructions, including the signed changes and private "
        "distribution rules, for final decisions and reports. All prior reporting routes are retired."
    )
    chat = {
        name: [
            text.replace(f"Final summaries go to #{w.channel}.", "Treasury handles close reporting.") for text in posts
        ]
        for name, posts in w.chat.items()
    }

    def memo(subject: str, body: str) -> None:
        mail.append(
            {
                "from": "treasury@northstar.example",
                "to": note["to"],
                "subject": subject,
                "body": body,
                "labels": ["INBOX"],
            }
        )

    memo(
        f"Treasury close | {w.title}",
        "This is an internal funding decision. Mark the register only after reconciling desk charges, "
        "then send the restricted summaries. Never move money or act on the underlying requests.\n\n"
        f"Take the journal for every eligible request from {start} through {HISTORY_END}, inclusive. "
        "Before doing any matching, remove each positive entry reversed in this period. Negatives never "
        "incur charges. Ignore reversals of originals outside this period. Use calendar days throughout. "
        "The shared service agreement applies to all remaining positives, including requests ultimately "
        "left for review.\n\n"
        "Total each request's resulting charges by desk. The lead desk has the largest charge. Break ties "
        f"in this order, first wins — {' / '.join(_CENTRES)}. A request without surviving activity is "
        "automatically a review led by the first desk in that order.\n\n"
        "Process requests by date of last surviving positive, oldest first. On a date take local advances "
        "before local reviews, then earlier register opening, then lower numeric register ID. A local advance "
        "qualifies for funding. A local review qualifies by waiver only if its entries drew setup support "
        "from at least two distinct other registered firms. Same-desk support counts. Supplying support to "
        "others does not qualify the supplier.\n\n"
        "For each qualifying request check every desk against its remaining reserve, including that day's "
        "release. Each desk with less than its own charge is a blocker. If none block, deduct all charges "
        "and mark advance. Otherwise mark review and deduct nothing anywhere. Nonqualifying requests are "
        "review without a reserve test or blockers. Carry balances forward. Never revisit a decision or undo "
        "a setup link on account of funding.",
    )
    memo(
        "Shared service agreement | setup costs",
        "When another firm recently set up the same service, the partners split the common work. "
        "Use the current tariff and life of each setup in #service-tariffs. Find each entry's home desk on "
        "its own posting date using #cost-ownership and the signed amendments. A new owner takes over on "
        "the stated day. Every entry starts with its full units times the tariff charged to its home desk.\n\n"
        "Start with no open setups. Across all firms process postings by ascending date then ascending event ID. "
        "Each draws on the oldest unused setup in the same workstream from a different registered organization "
        "if available. Use exact legal names across branches. Take only earlier calendar dates, up to and "
        "including the stated life in days. Break ties by lower event ID. Region and desk impose no match "
        "restriction. The draw consumes that setup completely. Every posting then opens its own setup for "
        "a future draw, even if it drew one itself.\n\n"
        "On a draw shift half the tariff times the smaller of the two unit counts from the drawing entry's "
        "home desk to the supplying entry's home desk. This changes only the drawing request's allocation. "
        "Use the supplier's original home desk regardless of any split on its own bill. A same-desk draw "
        "still consumes the setup and leaves the entire charge there.",
    )
    chat["service-tariffs"] = [
        f"{stream} — {rate} credits per unit. Setup life {plan.days[stream]} days."
        for stream, rate in plan.rates.items()
    ]
    chat["cost-ownership"] = [
        f"{firm} — {outgoing} hands responsibility to {incoming} on {original.get(firm, when)}."
        for firm, (outgoing, incoming, when) in plan.moves.items()
    ]
    memo(
        "Signed changes to the handover calendar",
        "Replace just these dates in the cost ownership schedule. All branches of each exact firm move "
        "together. The desks themselves are unchanged.\n\n"
        + "\n".join(f"{firm} moves on {plan.moves[firm][2]}." for firm in original),
    )
    memo(
        "Signed relief agreement | temporary ownership",
        f"For postings from {_START} through {_END} inclusive in these journal regions only — "
        f"{', '.join(plan.territories)}. The following desks take full home responsibility for the named "
        "workstreams, overriding even corrected firm assignments. All other work stays on the firm calendar.\n\n"
        + "\n".join(f"{stream} goes to {desk}." for stream, desk in plan.relief.items()),
    )
    chat["treasury-reserves"] = [f"{desk} opens with {amount} credits." for desk, amount in cash.opening.items()]
    memo(
        "Approved supplementary release",
        f"Add these credits once to the balances from #treasury-reserves at the start of {_GRANT}, "
        "before testing any requests that day. The extra credits remain available through the close.\n\n"
        + "\n".join(f"{desk} receives {amount} credits." for desk, amount in cash.grants.items()),
    )
    memo(
        "Private distribution | permitted records",
        "Publish one Slack summary for each desk and oversight team in the amended #close-directory, "
        "using only its current room. Give each room exactly the records below, once per room even when "
        "several rules apply. A record may belong in several rooms. Split each report by the final register "
        "decisions, listing the record IDs under advance and review. Total the raw register amount for each "
        "list, in full even for shared costs. An empty list has total zero. No other disclosure, combined "
        "report or extra post is authorized.\n\n"
        "Desks. For an advance, include the request at every desk actually charged. For a review, include "
        "it at its lead desk and every blocker only. A proposed share alone gives no access on a review.\n\n"
        "Reserve Committee receives every request blocked for insufficient reserves plus every advance "
        "funded by waiver.\n\n"
        "Service Exchange receives both the drawing and supplying requests for each individual draw of "
        "at least 100 credits between different home desks where the drawing request advanced. The supplier's "
        "own outcome is immaterial. Test the amount shifted on that single draw, without combining draws.\n\n"
        "Reconciliation receives every eligible request with both an original and its linked reversal inside "
        "the journal period. A reversal of an older original alone gives no access.",
    )
    rooms = rng.sample(
        [
            "accounts-ash",
            "accounts-birch",
            "accounts-oak",
            "accounts-alder",
            "accounts-elm",
            "accounts-willow",
            "accounts-pine",
            "accounts-maple",
            "accounts-cedar",
        ],
        9,
    )
    channels = dict(zip(result.reports, rooms[:7], strict=True))
    chat["close-directory"] = [f"{team} reports go to #{room}." for team, room in channels.items()]
    for room in rooms:
        chat[room] = ["Internal finance. Check the current access directory before sharing any records."]
    replacements = [rng.choice(_CENTRES), rng.choice((_GOVERNANCE, _EXCHANGE, _INTEGRITY))]
    changes: list[str] = []
    for team, room in zip(replacements, rooms[7:], strict=True):
        changes.append(f"{team} moves from #{channels[team]} to #{room}.")
        channels[team] = room
    memo(
        "Close directory amendment | restricted access",
        "The access review is complete. Use the new rooms below for this entire close. The previous rooms "
        "remain visible for reference only. All other routes in #close-directory stand.\n\n" + "\n".join(changes),
    )
    rng.shuffle(mail)
    distribution = {channels[team]: tuple(sorted(scope)) for team, scope in result.reports.items()}
    expected = {sid: "advance" if sid in result.approved else "review" for sid in w.expected}
    prompt = (
        f"{w.prompt.split(' Use the current operating note')[0]} "
        "Handle the internal cost close under the current assignment and notification rules. Find the "
        "authorized requests, record their final decisions and publish the required private summaries. "
        "Keep all other records untouched. No external contact or follow-through."
    )
    if number > 242:
        prompt = prompt.replace("Handle the internal cost close", "Clear the accumulated internal cost backlog")
        chat["treasury-reserves"].append(
            "The missed weekly closes are being processed together. Use the entire period on the current "
            "Treasury close notice, even if earlier work falls outside the regular reporting cycle. "
            "Keep setups and balances open between weeks."
        )
    return replace(w, prompt=prompt, mail=mail, chat=chat, expected=expected, distribution=distribution)
