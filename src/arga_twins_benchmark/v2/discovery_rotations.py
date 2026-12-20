"""Reconstruct on-call ownership through overlapping local shifts and account handoffs."""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Site = tuple[str, str]
type Row = dict[str, Any]
type Answers = dict[int, str]


class Desk(NamedTuple):
    title: str
    category: str
    remit: str


_DESKS = {
    "it_support": Desk("Outage cover", "service interruption", "coordinate recovery when a branch loses service"),
    "crm_outreach": Desk(
        "Account escalation cover", "relationship escalation", "take over unresolved customer complaints"
    ),
    "marketing": Desk(
        "Live campaign cover", "campaign correction", "coordinate corrections to campaigns already in circulation"
    ),
    "developer": Desk(
        "Regression watch", "regression alert", "lead the investigation when a regression survives initial triage"
    ),
    "ecommerce": Desk(
        "Order recovery cover", "order exception", "take over orders still blocked after the first response"
    ),
}
_PERIODS = (
    "Winter handovers",
    "December rotation",
    "Peak operations",
    "Holiday relief",
    "Duty calendar",
    "Reserve coverage",
    "December escalations",
    "Duty changes",
)
_COMPANIES = ("Newton Retail", "Newton Retail East", "Denton House", "Denton Housewares")
_BRANCHES = ("Old Mill", "Old Mill Road", "City Gate", "City Gate West")
_CONTACTS = ("Luis Lima", "Luisa Lima", "Mel Shaw", "Mel Shore", "Jaya Ali", "Jaya Alim")
_STAFF: tuple[str, ...] = ("ani", "ben", "cabir", "dan", "ella", "fei", "gia", "hugo", "izzy", "jay", "kira", "lou")
_OFFICES: dict[str, int] = {"Manila": 480, "Dublin": 0, "Seattle": -480}
_OFFSETS = (-480, -420, -300, 0, 60, 330, 540, 630)
_DAY = 1440


class Branch(NamedTuple):
    lead: str
    offset: int


class Checkpoint(NamedTuple):
    minute: int
    intake: bool
    sid: int
    company: str
    specialty: str


class Trade(NamedTuple):
    city: str
    first: int
    last: int
    one: int
    two: int


@dataclass(frozen=True)
class Rota:
    staff: dict[tuple[str, int], list[str]]
    credentials: dict[str, list[str]]
    trades: dict[int, Trade]
    changes: dict[int, Trade | None]


class Contact(NamedTuple):
    name: str
    seat: int

    def preference(self, candidate: Contact) -> tuple[bool, bool]:
        return candidate.name != self.name, candidate.seat != self.seat


def _register(category: str, rng: random.Random) -> tuple[list[Row], dict[Site, Branch]]:
    ids = iter(rng.sample(range(1, 10001), 128))
    rows: list[Row] = []
    branches: dict[Site, Branch] = {}
    offsets = iter(rng.sample(_OFFSETS * 2, 16))
    for company in _COMPANIES:
        for site in _BRANCHES:
            lead, other = rng.sample(_CONTACTS, 2)
            branches[company, site] = Branch(lead, next(offsets))
            days = rng.sample(range(3, 13), 7) + [rng.choice((2, 13))]
            for i, day in enumerate(days):
                rows.append(
                    {
                        "subject_id": next(ids),
                        "organization": company,
                        "branch": site,
                        "owner": other if i == 4 else lead,
                        "category": category + (" follow-up" if i == 5 else ""),
                        "state": "closed" if i == 6 else "pending",
                        "opened": f"2026-12-{day:02d}",
                        "amount": rng.choice((60, 90, 120, 180, 270, 300, 390, 420, 480, 540, 600, 720)),
                    }
                )
    rng.shuffle(rows)
    return rows, branches


def _timeline(rows: list[Row], branches: dict[Site, Branch], category: str, domain: str, seed: int) -> list[Checkpoint]:
    events: list[Checkpoint] = []
    for row in rows:
        company = row["organization"]
        branch = branches[company, row["branch"]]
        if (
            row["state"] != "pending"
            or row["category"] != category
            or row["owner"] != branch.lead
            or not "2026-12-03" <= row["opened"] <= "2026-12-12"
        ):
            continue
        sid = row["subject_id"]
        history = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
        reversed_ids = {e["reverses_event_id"] for e in history}
        streams = [e["workstream"] for e in history if e["units"] > 0 and e["event_id"] not in reversed_ids]
        # Minutes from 00:00 UTC on 30 November. Escalations sort before coincident intakes.
        arrival = int(row["opened"][-2:]) * _DAY + 540 - branch.offset
        events.append(Checkpoint(arrival, True, sid, company, streams[0] if streams else ""))
        events.append(Checkpoint(arrival + row["amount"], False, sid, company, streams[-1] if streams else ""))
    return sorted(events)


def _rota(streams: tuple[str, ...], rng: random.Random) -> Rota:
    people = rng.sample(_STAFF, len(_STAFF))
    staff: dict[tuple[str, int], list[str]] = {}
    trades: dict[int, Trade] = {}
    changes: dict[int, Trade | None] = {}
    for index, city in enumerate(_OFFICES):
        team = people[4 * index : 4 * index + 4]
        staff[city, 1] = team
        staff[city, 0] = team[2:] + team[:2]
        a, b, c = rng.sample((1, 2, 3), 3)
        offset = 4 * index
        trades[offset + 1] = Trade(city, 2, 8, a, 4)
        trades[offset + 2] = Trade(city, 6, 12, b, 4)
        trades[offset + 3] = Trade(city, 4, 11, b, c)
        trades[offset + 4] = Trade(city, 5, 12, a, c)
        changes[offset + 2] = Trade(city, 4, 10, b, 4)
        changes[offset + 4] = None
    credentials = {name: rng.sample(streams, 3) for name in _STAFF}
    return Rota(staff, credentials, trades, changes)


def _shifts(rota: Rota, *, amended: bool) -> dict[int, list[Contact]]:
    schedule: dict[int, list[Contact]] = {}
    for city, offset in _OFFICES.items():
        for day in range(1, 15):
            slots = rota.staff[city, day % 2].copy()
            for number, published in sorted(rota.trades.items()):
                trade = rota.changes.get(number, published) if amended else published
                if trade and trade.city == city and trade.first <= day <= trade.last:
                    a, b = trade.one - 1, trade.two - 1
                    slots[a], slots[b] = slots[b], slots[a]
            start = day * _DAY + 480 - offset
            schedule[start] = [Contact(name, seat) for seat, name in enumerate(slots[:3], 1)]
    return schedule


def _replay(events: list[Checkpoint], rota: Rota, *, amended: bool = True, continuity: bool = True) -> Answers:
    schedule = _shifts(rota, amended=amended)
    intake: dict[int, str] = {}
    book: dict[str, list[tuple[int, int, Contact]]] = defaultdict(list)
    answers: Answers = {}
    for minute, opening, sid, company, stream in events:
        candidates = [
            contact
            for start in sorted(schedule, reverse=True)
            if start <= minute < start + 600
            for contact in schedule[start]
            if stream in rota.credentials[contact.name]
        ]
        prior = next(
            (contact for when, other, contact in reversed(book[company]) if other != sid and minute - when <= 36 * 60),
            None,
        )
        # Stable sorts retain the newer desk, then lower seat, within each preference.
        if continuity and prior:
            candidates.sort(key=prior.preference)
        if not opening:
            candidates.sort(key=lambda c: c.name != intake[sid])
        name = "supervisor"
        if candidates:
            name = candidates[0].name
            book[company].append((minute, sid, candidates[0]))
        if opening:
            intake[sid] = name
        else:
            answers[sid] = name
    return answers


def _select(events: list[Checkpoint], streams: tuple[str, ...], rng: random.Random) -> tuple[Rota, Answers]:
    for _ in range(200):
        rota = _rota(streams, rng)
        answers = _replay(events, rota)
        if len(set(answers.values())) < len(_STAFF) + 1 or list(answers.values()).count("supervisor") < 3:
            continue
        posted = _replay(events, rota, amended=False)
        isolated = _replay(events, rota, continuity=False)
        if (
            sum(posted[i] != a for i, a in answers.items()) >= 8
            and sum(isolated[i] != a for i, a in answers.items()) >= 8
        ):
            return rota, answers
    raise ValueError("On-call amendments and handoff history must both affect ownership")


def _zone(minutes: int) -> str:
    hours, rest = divmod(abs(minutes), 60)
    return f"UTC{'+' if minutes >= 0 else '-'}{hours:02d}:{rest:02d}"


def _policy(title: str, desk: Desk) -> str:
    return (
        f"Signed duty review for {title}. We need the specialist who should {desk.remit}. "
        f"Review every pending {desk.category} opened 3 through 12 December 2026 inclusive with the registered "
        "owner for its organization and branch in #branch-clocks. Match all names and the category exactly. "
        "Follow-ups are separate work. Leave all other records untouched.\n\n"
        "Each case has two checkpoints. Intake is at 09:00 on the opening date in the branch's local time. "
        "The register amount is the response window in minutes. Assume the case remained unresolved. "
        "It escalates exactly that many elapsed minutes after intake. Replay both checkpoints for all cases "
        "in one timeline from earliest to latest instant. At a tie, process escalations before intakes, then "
        "lower numeric record ID first within each kind. All offsets are fixed.\n\n"
        f"Use the linked account's corrected journal from {HISTORY_START} through {HISTORY_END} inclusive "
        "to classify the work retrospectively. Include activity before and after opening. Drop every negative "
        "and the original it reverses, using the event link. Order surviving positive events by date then "
        "increasing event ID. Intake needs the first event's workstream. Escalation needs the last one's. "
        "A sole event sets both. With no surviving activity send both to the supervisor. Ignore journal "
        "units, filing notes and region.\n\n"
        "Use #duty-rota and #seat-exchanges with the signed corrections from staffing@northstar.example. "
        "A candidate must be on duty at the checkpoint and certified for its workstream in #specialists. "
        "Within each preference below take the desk whose shift began more recently, then the lowest seat "
        "number. All offices serve all branches. No assignment uses up a specialist.\n\n"
        "At escalation first try to keep the case's actual intake specialist. Then, or immediately at intake, "
        "check the organization's most recent specialist assignment on any OTHER case across all branches "
        "within the previous 36 elapsed hours, including exactly 36 and earlier assignments at this instant. "
        "Both checkpoint types count. Try that specialist, then any specialist now holding the same seat "
        "number that person held at that checkpoint, even at a different desk. Never go further back.\n\n"
        "If no preference succeeds, use any eligible candidate under the usual desk and seat order. If none "
        "qualifies, use supervisor. Remember each specialist assignment immediately with its actual seat, "
        "starting with no previous assignments. Supervisor coverage never enters this history or earns a "
        "preference. Record only the escalation specialist's handle or supervisor in the register. "
        "No pages, messages or other action."
    )


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 307 <= number <= 314:
        raise ValueError("Unknown duty rotation")
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    desk = _DESKS[domain]
    title = f"{desk.title} · {_PERIODS[number - 307]}"
    rows, branches = _register(desk.category, rng)
    events = _timeline(rows, branches, desk.category, domain, seed)
    rota, answers = _select(events, workstreams(domain), rng)
    roster = [
        "Every desk works daily from 08:00 inclusive to 18:00 exclusive by its own local clock. "
        "Use that desk's local December day number for both the lineup and every exchange. Start fresh each "
        "day. The four positions are seats one through four. Only the first three are on duty after swaps."
    ]
    for city, offset in _OFFICES.items():
        roster.append(
            f"{city} {_zone(offset)}. Odd days — {', '.join(rota.staff[city, 1])}. "
            f"Even days — {', '.join(rota.staff[city, 0])}."
        )
    orders = [
        "December. Apply every effective exchange in increasing order number, swapping the current occupants "
        "of the two numbered seats. Both end dates count. Apply the signed corrections before doing any swaps."
    ]
    for order, trade in rota.trades.items():
        orders.append(
            f"Order {order} — {trade.city} swaps seats {trade.one} and {trade.two} "
            f"from {trade.first} through {trade.last} December."
        )
    corrections = ["These are the signed corrections to the December seat exchanges. No other changes."]
    for order, change in rota.changes.items():
        if change:
            corrections.append(f"Order {order} — replace dates with {change.first} through {change.last} December.")
        else:
            corrections.append(f"Order {order} — cancelled in full.")
    chat = {
        "branch-clocks": [
            f"{company} / {site} — {branch.lead} at {_zone(branch.offset)}."
            for (company, site), branch in branches.items()
        ],
        "duty-rota": roster,
        "seat-exchanges": orders,
        "specialists": [f"{name} covers {', '.join(skills)}." for name, skills in rota.credentials.items()],
        "general": ["The desks will review the January relief plan after the holidays."],
    }

    def letter(sender: str, subject: str, body: str) -> Row:
        return {
            "from": sender + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }

    mail = [
        letter("operations", f"Signed duty review | {title}", _policy(title, desk)),
        letter("staffing", "Signed corrections | December seat exchanges", "\n".join(corrections)),
        letter("planning", "January duty proposal", "Next month we may allow the fourth seat to take live cases."),
        letter("operations", f"Archive | {desk.title}", "In October we kept the original intake contact throughout."),
    ]
    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. Reconstruct who should have taken over each {desk.category} "
        "at escalation under the signed duty instructions. Update the register only. Do not contact anyone."
    )
    return World(prompt, title, "", mail, chat, rows, answers, choices=(*_STAFF, "supervisor"))
