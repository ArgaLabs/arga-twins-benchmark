"""Clear joint supplier accounts under individual recusals and reciprocal guarantees."""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import NamedTuple

from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_PANEL: tuple[str, ...] = ("Asha Price", "Binh Vo", "Hana Park", "Jules Wood", "Mae Blake", "Remy Chen")
_ETHICS = "Ethics"
_GUARANTEES = "Guarantees"
_CUSTODY = "Custody"
_TEAMS: tuple[str, ...] = (*_PANEL, _ETHICS, _GUARANTEES, _CUSTODY)
_REGIONS = ("North", "Central", "Coastal", "West", "Metro", "South", "East", "Highlands")
_SUPPLIERS = (
    "Bellwater Supply",
    "Bellwater Services",
    "Ridge Works",
    "Hartwell Partners",
    "Colby Group",
    "Keyford Limited",
)
_SIGNS = (
    "Pioneer",
    "Shoreline",
    "Larch",
    "Mayfair",
    "Ferry",
    "Lantern",
    "Eagle",
    "Fountain",
    "Gallery",
    "Shoreline Direct",
    "Pioneer South",
    "Millstone",
)
_ROOMS = (
    "review-alder",
    "review-elm",
    "review-cedar",
    "review-rowan",
    "review-oak",
    "review-pine",
    "review-juniper",
    "review-willow",
    "review-ash",
    "review-birch",
    "review-maple",
    "review-lime",
)
_START = date.fromisoformat(HISTORY_START)


class Posting(NamedTuple):
    sid: int
    buyer: str
    day: str
    region: str
    stream: str


class Term(NamedTuple):
    name: str
    first: str
    last: str

    def active(self, day: str) -> bool:
        return self.first <= day <= self.last


@dataclass(frozen=True)
class Plan:
    labels: dict[str, str]
    purchasing: dict[str, tuple[str, str]]
    zones: tuple[str, ...]
    transfers: dict[str, Term]
    retainers: dict[str, Term]
    nominations: dict[str, list[str]]


class Entry(NamedTuple):
    posting: Posting
    supplier: str
    steps: int


@dataclass(frozen=True)
class Close:
    advances: set[int]
    reports: dict[str, set[int]]
    promotions: set[int]
    displaced: set[int]


def _activity(w: World, domain: str, seed: int) -> list[Posting]:
    entries: list[Posting] = []
    for row in w.rows:
        sid = row["subject_id"]
        if sid not in w.expected:
            continue
        lines = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
        struck = {e["reverses_event_id"] for e in lines}
        for e in lines:
            if e["units"] > 0 and e["event_id"] not in struck:
                entries.append(Posting(sid, row["organization"], e["occurred_on"], e["region"], e["workstream"]))
    return entries


def _term(name: str, start: int, end: int) -> Term:
    return Term(name, (_START + timedelta(days=start)).isoformat(), (_START + timedelta(days=end)).isoformat())


def _plan(domain: str, buyers: list[str], rng: random.Random) -> Plan:
    signs = rng.sample(_SIGNS, len(_SIGNS))
    labels = {sign: _SUPPLIERS[i // 2] for i, sign in enumerate(signs)}
    rng.shuffle(signs)
    purchasing = {stream: (signs[i], signs[i + 6]) for i, stream in enumerate(workstreams(domain))}
    zones = tuple(rng.sample(_REGIONS, 4))
    a, b, c, d, e, f = rng.sample(_SUPPLIERS, 6)
    transfers = {a: _term(b, 0, 6), b: _term(c, 3, 11), d: _term(e, 7, 13), e: _term(f, 10, 20)}
    retainers: dict[str, Term] = {}
    for company in (*buyers, *_SUPPLIERS):
        first = rng.randint(0, 18)
        retainers[company] = _term(rng.choice(_PANEL), first, first + rng.randint(1, 2))
    nominations = {firm: rng.sample(_PANEL, 4) for firm in buyers}
    return Plan(labels, purchasing, zones, transfers, retainers, nominations)


def _pool(plan: Plan, entries: list[Posting]) -> dict[tuple[str, int], list[Entry]]:
    groups: dict[tuple[str, int], list[Entry]] = defaultdict(list)
    for line in entries:
        sign = plan.purchasing[line.stream][int(line.region not in plan.zones)]
        owner = supplier = plan.labels[sign]
        steps = 0
        while owner in plan.transfers and plan.transfers[owner].active(line.day):
            owner = plan.transfers[owner].name
            steps += 1
        week = (date.fromisoformat(line.day) - _START).days // 7
        groups[owner, week].append(Entry(line, supplier, steps))
    return groups


def _decide(w: World, entries: list[Posting], plan: Plan, *, former_practice: bool = False) -> Close:
    reports = {team: set[int]() for team in _TEAMS}
    pools = _pool(plan, entries)
    objections: dict[tuple[int, str], set[int]] = defaultdict(set)
    for (owner, _), group in pools.items():
        for entry in group:
            source = entry.posting
            for company in (owner if former_practice else entry.supplier, source.buyer):
                adviser = plan.retainers[company]
                if adviser.active(source.day):
                    for other in group:
                        objections[other.posting.sid, adviser.name].add(source.sid)
            if entry.steps >= 2:
                for other in group:
                    if other.supplier != entry.supplier and other.posting.buyer != source.buyer:
                        reports[_CUSTODY].update((source.sid, other.posting.sid))

    buyers = {line.sid: line.buyer for line in entries}
    signed: set[int] = set()
    displaced: set[int] = set()
    for sid, buyer in buyers.items():
        appointed = 0
        for person in plan.nominations[buyer]:
            if sources := objections.get((sid, person)):
                displaced.add(sid)
                reports[_ETHICS].update(sources | {sid})
            else:
                reports[person].add(sid)
                appointed += 1
                if appointed == 2:
                    signed.add(sid)
                    break

    direct = {sid for sid in signed if w.expected[sid] == "advance"}
    support: dict[int, set[int]] = defaultdict(set)
    for group in pools.values():
        for source in group:
            sponsor = source.posting
            if sponsor.sid in direct:
                for other in group:
                    applicant = other.posting
                    if applicant.buyer != sponsor.buyer and sponsor.day < applicant.day:
                        support[applicant.sid].add(sponsor.sid)
    promoted: set[int] = set()
    for sid in signed - direct:
        if len({buyers[ref] for ref in support[sid]}) >= 2:
            promoted.add(sid)
            reports[_GUARANTEES].update(support[sid] | {sid})
    return Close(direct | promoted, reports, promoted, displaced)


def _select(w: World, domain: str, seed: int, rng: random.Random) -> tuple[Plan, Close]:
    activity = _activity(w, domain, seed)
    buyers = sorted({r["organization"] for r in w.rows})
    initial = {sid for sid, outcome in w.expected.items() if outcome == "advance"}
    for _ in range(400):
        plan = _plan(domain, buyers, rng)
        result = _decide(w, activity, plan)
        if (
            len(result.promotions) >= 3
            and len(initial - result.advances) >= 2
            and len(result.reports[_ETHICS] - result.displaced) >= 2
            and min(map(len, result.reports.values())) >= 3
            and max(map(len, result.reports.values())) <= len(w.expected) - 3
            and len({tuple(sorted(ids)) for ids in result.reports.values()}) == len(_TEAMS)
        ):
            previous = _decide(w, activity, plan, former_practice=True)
            if previous.advances != result.advances and previous.reports != result.reports:
                return plan, result
    raise ValueError("Unable to distinguish individual panel responsibilities")


def _minutes() -> dict[str, list[str]]:
    return {
        "supplier-cases": [
            "Fiona Ross — In the Seabrook case the two invoices came through different shops and even different "
            "areas of the business. Last quarter we treated each shop as a separate supplier account.",
            "Kira Bell — Seabrook settled this. Start with the registered supplier behind the trading name. "
            "Follow the transfer of account ownership in force on the posting date, then any further transfer "
            "by that owner in force on that same date. Stop only at the final owner. Each transfer is temporary. "
            "Two trading names for one registered supplier do not constitute a transfer.",
            "Sam Cho — The final owner also collected receipts from the other branches in Seabrook. Does that "
            "bring all its work into one account for the month?",
            "Kira Bell — Seabrook had separate weekly accounts. Pool all qualifying postings that share both "
            "the final owner and the same Tuesday through Monday week. Nothing else divides the account. "
            "Different buyers, branches, workstreams and regions can all share it.",
            "Leo Cole — In Alder Street the first supplier passed the account to an agent, who passed it on "
            "again. Custody used to take the file on the second transfer alone. Was that enough?",
            "Kira Bell — Under Alder Street, Custody gets both requests in every pair of postings in the same "
            "weekly account where the buyers differ, the original registered suppliers differ and at least "
            "one posting passed through two or more transfers. Include both outcomes. Nothing else goes there.",
        ],
        "ethics-hearings": [
            "Pat Simon — Our old panel screened advisers to the final owner. At Crestfield the adviser only "
            "worked for the original supplier before it passed the receipts on. Could she still sit?",
            "Kira Bell — Crestfield disqualified her. At each qualifying posting check for an advisory appointment "
            "on that day with either its buyer or its original registered supplier. An appointment for an "
            "intermediate or final owner by itself is immaterial. The adviser need not be nominated on that file.",
            "Leo Cole — A different buyer in the same account wanted her for a separate request. That buyer had "
            "never used her directly. Its request also ran through another account.",
            "Kira Bell — The Crestfield conflict follows the whole weekly account. Every request with a posting "
            "there loses that adviser, including the source request. This applies to every source, even local "
            "reviews or files without enough assessors. A request touching several accounts takes all their "
            "conflicts but cannot pass one account's conflicts on to another.",
            "Fiona Ross — At Broadgate we listed all four nominees as screened. Only one had a conflict and "
            "both places had been filled before we reached her. Should Ethics have seen the file?",
            "Kira Bell — No. Broadgate requires us to stop as soon as we have two clear assessors. For every "
            "nominee actually skipped for conflict, Ethics receives the affected request and every source "
            "request whose qualifying advisory link in a shared account disqualified that nominee. An untested "
            "nominee never triggers a referral. Those are the only grounds for sharing with Ethics.",
        ],
        "guarantee-appeals": [
            "Sam Cho — The Moor Lane applicant brought two earlier references from two branches. Under the old "
            "rule a branch could stand separately. We also have a reference cleared on appeal.",
            "Kira Bell — Moor Lane needs guarantees from at least two different other buyers, using exact "
            "registered organizations across branches. Only a local advance with two appointed assessors "
            "can guarantee. An advance won by guarantee can never sponsor another claim.",
            "Pat Simon — The reference in Park Row was filed earlier in the register but the supplier logged "
            "it on the same day as the applicant's posting. The other reference was in a separate account.",
            "Kira Bell — Park Row turns on posting dates alone. A guarantee exists when a sponsor's qualifying "
            "posting is on a strictly earlier calendar day than a qualifying posting of the applicant in the "
            "same weekly account. The applicant may collect guarantees across several accounts. A sponsor can "
            "support multiple requests. No guarantee is used up.",
            "Leo Cole — With more offers than we needed in Meadowbank, we used to send just the first two "
            "sponsors to Guarantees. Do they also get unsuccessful claims?",
            "Kira Bell — For Meadowbank and every such case, give Guarantees each local review that actually "
            "advances and all requests providing valid guarantees to it, even extra references from the same "
            "other buyer. Do not include unsuccessful claims or sponsors on that basis alone.",
        ],
    }


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 227 <= number <= 234:
        raise ValueError("Conflict cases run from 227 through 234")
    w = local(domain, number)
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rng = random.Random(seed)
    plan, result = _select(w, domain, seed, rng)
    chat = {
        room: [
            post.replace(f"Final summaries go to #{w.channel}.", "The combined reporting arrangement has ended.")
            for post in posts
        ]
        for room, posts in w.chat.items()
    }
    chat.update(_minutes())
    mail = [m.copy() for m in w.mail]
    [note] = [m for m in mail if m["subject"] == f"Operating note | {w.title}"]
    note["body"] = (
        note["body"]
        .replace("The current roster also names our internal reporting channel.", "The roster covers signatures only.")
        .replace("Mark advance when", "The local finding is advance when")
    )
    note["body"] += (
        "\n\nMake these local findings across the full eligible population. They are provisional. "
        "Use the panel charter from counsel@northstar.example for the final register decisions and handoffs. "
        "Every eligible request needs a final decision. The combined report has been withdrawn."
    )

    def letter(sender: str, subject: str, body: str) -> None:
        mail.append({**note, "from": sender + "@northstar.example", "subject": subject, "body": body})

    letter(
        "counsel",
        f"Panel charter | {w.title}",
        "Our work depends on suppliers whose accounts several buyers may use together. A buyer is the exact "
        "registered organization on the request, across all its branches. Our General Counsel Kira Bell's "
        "rulings in #supplier-cases, #ethics-hearings and #guarantee-appeals bind this close wherever the same "
        "circumstances arise. Apply all her rulings together. They replace earlier practice. Other participants "
        "supply context only.\n\n"
        f"Take all activity journal postings for eligible requests from {HISTORY_START} through {HISTORY_END}. "
        "Only positive postings still in force at the end qualify for any purpose. Ignore reversals and "
        "the postings they reverse. All dates are inclusive. Use #purchasing for trading names and "
        "#supplier-book for registered suppliers. Apply the temporary ownership agreement and all declared "
        "advisory appointments.\n\n"
        "On each request with qualifying activity work down the buyer's nominations in #panel-order. "
        "Skip conflicted people and appoint the first two clear assessors, or as many as remain if fewer. "
        "Retain any sole appointment. A person can assess any number of requests. A request without qualifying "
        "activity has no appointments or referrals.\n\n"
        "Without two appointments, mark review. With two, mark advance for a local advance or for a local "
        "review backed by the required guarantees under the rulings. All other requests stay in review. "
        "Use the restricted distribution notice for the handoffs.",
    )
    chat["purchasing"] = [
        f"Use the first trading name in these journal regions — {', '.join(plan.zones)}. "
        "Use the second everywhere else.",
        *(f"{stream} — {one} / {two}" for stream, (one, two) in plan.purchasing.items()),
    ]
    chat["supplier-book"] = [f"{sign} trades for {firm}." for sign, firm in sorted(plan.labels.items())]
    transfers = [
        "Only the following assignments transfer account ownership. They apply to all trading names, including "
        "any accounts the transferor itself receives during the term. The original service supplier stays on record."
    ]
    for source, term in sorted(plan.transfers.items()):
        transfers.append(f"{source} assigns to {term.name} from {term.first} through {term.last}.")
    letter("purchasing", "Temporary ownership agreement | supplier accounts", "\n".join(transfers))
    declarations = ["All declared advisory appointments for the December panel. Each is limited to the stated dates."]
    for company, term in sorted(plan.retainers.items()):
        declarations.append(f"{term.name} advised {company} from {term.first} through {term.last}.")
    letter("compliance", "Declared advisory appointments | hearings", "\n".join(declarations))
    chat["panel-order"] = [
        f"{buyer} in order of preference — {', '.join(names)}." for buyer, names in plan.nominations.items()
    ]

    rooms = rng.sample(_ROOMS, len(_ROOMS))
    channels = dict(zip(_TEAMS, rooms[:9], strict=True))
    chat["panel-directory"] = [f"{name} receives files in #{room}." for name, room in channels.items()]
    for room in rooms:
        chat[room] = ["Panel records. Please check the current directory before making a disclosure."]
    moving = rng.sample(_PANEL, 2) + [rng.choice((_ETHICS, _CUSTODY, _GUARANTEES))]
    notice = [
        "Send exactly one summary in each current room listed by #panel-directory as amended below, even for "
        "a nil return. Each assessor receives only the requests on which they were actually appointed, "
        "including sole appointments. Ethics, Custody and Guarantees each receive only the files due to "
        "them under the rulings. No other messages or disclosures.\n\n"
        "Report each request once per entitled room. Split the record IDs by their final register decision "
        "and give the total raw register amount for each list. An empty list totals zero.\n\n"
        "These moves apply to the whole close. Retire the old destinations and keep every other entry."
    ]
    for name, room in zip(moving, rooms[9:], strict=True):
        notice.append(f"{name} moves from #{channels[name]} to #{room}.")
        channels[name] = room
    letter("counsel", "Restricted distribution notice | panel records", "\n".join(notice))
    rng.shuffle(mail)
    distribution = {channels[name]: tuple(sorted(ids)) for name, ids in result.reports.items()}
    expected = {sid: "advance" if sid in result.advances else "review" for sid in w.expected}
    prompt = (
        f"{w.title} · 15 December 2026. Complete the internal close for the authorized requests under the current "
        "panel rulings. Record the final decisions and handle the usual confidential handoffs. "
        "Leave unrelated records untouched. No external contact or follow-through."
    )
    return replace(w, mail=mail, chat=chat, prompt=prompt, expected=expected, distribution=distribution)
