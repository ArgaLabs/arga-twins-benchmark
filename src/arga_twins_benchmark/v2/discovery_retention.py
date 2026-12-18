"""Keep evidence under legal holds and preserve the older exports needed to read it."""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_FIRST = date.fromisoformat(HISTORY_START)
_LAST = (date.fromisoformat(HISTORY_END) - _FIRST).days
_FIRMS: tuple[str, ...] = (
    "Larkspur Tools",
    "Larkspur Tooling",
    "Holland Marine",
    "Holland Marine West",
    "Monarch Press",
    "Monarch Press Group",
)
_SITES = ("Park", "Park East", "Quay", "Quay North")
_STAFF = ("Sana Roy", "Sonia Roy", "Jon Lee", "John Lee", "Gus Park", "Gina Park")
_CHOICES = ("hold", "support", "retain", "defer", "expiry")


class Service(NamedTuple):
    title: str
    category: str
    unit: str
    days: int
    large: int
    matters: tuple[str, ...]


_SERVICES = {
    "it_support": Service(
        "Endpoint log retention",
        "support log export",
        "device logs",
        8,
        70,
        ("Loaner return", "Office closure", "Seat audit", "Room access", "Print dispute", "Desk escalation"),
    ),
    "crm_outreach": Service(
        "Sales transcript retention",
        "call transcript export",
        "conversations",
        9,
        85,
        ("Lead origin", "Demo claims", "Referral dispute", "Seat count", "Renewal terms", "Trial access"),
    ),
    "marketing": Service(
        "Audience evidence retention",
        "campaign response export",
        "response forms",
        7,
        60,
        ("Attendance claims", "Opt out", "Badge scans", "Download rights", "Ad placement", "Referral traffic"),
    ),
    "developer": Service(
        "Release evidence retention",
        "diagnostic export",
        "trace files",
        8,
        55,
        ("Build signing", "Publish rights", "Test results", "Review dispute", "Missing notice", "Incident timing"),
    ),
    "ecommerce": Service(
        "Delivery evidence retention",
        "warehouse image export",
        "inspection images",
        9,
        75,
        ("Lost shipment", "Dock count", "Return condition", "Substitution", "Collection dispute", "Missing items"),
    ),
}


type Row = dict[str, Any]
type Calendar = dict[str, tuple[tuple[int, int], ...]]


class Entry(NamedTuple):
    day: int
    stream: str
    units: int


class Packet(NamedTuple):
    sid: int
    firm: str
    site: str
    day: int
    owner: str
    minimum: int
    entries: tuple[Entry, ...]


class Series(NamedTuple):
    sites: tuple[str, ...]
    combined: bool
    full: tuple[str, str]


@dataclass(frozen=True)
class Orders:
    index: dict[str, tuple[str, int]]
    links: dict[str, str]
    dates: Calendar
    exemptions: dict[str, str]


def _date(day: int) -> str:
    return (_FIRST + timedelta(days=day)).isoformat()


def _register(
    domain: str, service: Service, seed: int, rng: random.Random
) -> tuple[list[Row], list[Packet], dict[str, Series]]:
    combined = set(rng.sample(_FIRMS, 3))
    series: dict[str, Series] = {}
    ids = iter(rng.sample(range(1, 10001), len(_FIRMS) * len(_SITES) * 6))
    rows: list[Row] = []
    packets: list[Packet] = []
    for firm in _FIRMS:
        lead, deputy = rng.sample(_STAFF, 2)
        series[firm] = Series(tuple(rng.sample(_SITES, 3)), firm in combined, (lead, deputy))
        for site in _SITES:
            dates = [rng.randint(0, 3), rng.randint(4, 8), rng.randint(9, 13)]
            dates.extend([rng.randint(0, 13), rng.randint(0, 13), rng.choice((-1, 14))])
            for n, day in enumerate(dates):
                sid, owner, amount = next(ids), rng.choice(_STAFF), rng.randint(15, 110)
                rows.append(
                    {
                        "subject_id": sid,
                        "organization": firm,
                        "branch": site,
                        "opened": _date(day),
                        "category": service.category + (" draft" if n == 3 else ""),
                        "state": "withdrawn" if n == 4 else "pending",
                        "amount": amount,
                        "owner": owner,
                    }
                )
                if site not in series[firm].sites or n >= 3:
                    continue
                events = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
                voided = {e["reverses_event_id"] for e in events if e["units"] < 0}
                entries = tuple(
                    Entry((date.fromisoformat(e["occurred_on"]) - _FIRST).days, e["workstream"], e["units"])
                    for e in events
                    if e["units"] > 0 and e["event_id"] not in voided
                )
                minimum = service.days + (3 if amount >= service.large else 0)
                packets.append(Packet(sid, firm, site, day, owner, minimum, entries))
    rng.shuffle(rows)
    packets.sort(key=lambda p: (p.day, p.sid))
    return rows, packets, series


def _dependencies(packets: list[Packet], series: dict[str, Series]) -> dict[int, int]:
    previous: dict[tuple[str, str], int] = {}
    bases: dict[int, int] = {}
    for p in packets:
        policy = series[p.firm]
        key = p.firm, "" if policy.combined else p.site
        if p.owner not in policy.full and key in previous:
            bases[p.sid] = previous[key]
        previous[key] = p.sid
    return bases


def _legal_days(p: Packet, orders: Orders) -> set[int]:
    blocked: set[int] = set()
    for e in p.entries:
        matter, threshold = orders.index[e.stream]
        if e.units < threshold:
            continue
        while True:
            if orders.exemptions.get(p.firm) != matter:
                for first, release in orders.dates[matter]:
                    blocked.update(range(max(first, p.day, e.day), release))
            if matter not in orders.links:
                break
            matter = orders.links[matter]
    return blocked


def _decide(packets: list[Packet], bases: dict[int, int], orders: Orders, *, pause: bool = True) -> dict[int, str]:
    # A base always precedes its dependent. Descending order gives every base
    # the union of all its dependents' protected days before testing its clock.
    inherited: dict[int, set[int]] = defaultdict(set)
    needed: set[int] = set()
    answers: dict[int, str] = {}
    for p in reversed(packets):
        direct = _legal_days(p, orders)
        protected = direct | inherited[p.sid]
        age = _LAST - p.day - (len(protected - {p.day}) if pause else 0)
        if _LAST in direct:
            status = "hold"
        elif _LAST in protected:
            status = "support"
        elif age < p.minimum:
            status = "retain"
        elif p.sid in needed:
            status = "defer"
        else:
            status = "expiry"
        answers[p.sid] = status
        if p.sid in bases:
            base = bases[p.sid]
            inherited[base].update(protected)
            if status != "expiry":
                needed.add(base)
    return answers


def _orders(
    service: Service, streams: tuple[str, ...], packets: list[Packet], bases: dict[int, int], rng: random.Random
) -> tuple[Orders, Calendar, dict[int, str]]:
    for _ in range(400):
        a, b, c, d, e, f = rng.sample(service.matters, 6)
        links = {a: b, b: c, d: e}
        index = {s: (m, rng.randint(52, 85)) for s, m in zip(streams, service.matters, strict=True)}
        dates: Calendar = {}
        for matter in service.matters:
            release = _LAST + 1 if matter in (c, f) else rng.randint(15, _LAST)
            dates[matter] = ((rng.randint(0, 3), rng.randint(6, 10)), (rng.randint(11, 14), release))
        exemptions = dict(zip(_FIRMS, rng.sample((a, b, c, c, e, f), 6), strict=True))
        orders = Orders(index, links, dates, exemptions)
        answers = _decide(packets, bases, orders)
        counts = Counter(answers.values())
        if any(counts[label] < minimum for label, minimum in zip(_CHOICES, (6, 4, 5, 3, 6), strict=True)):
            continue
        posted = dates.copy()
        for matter in (b, c, f):
            early, (restart, _) = dates[matter]
            posted[matter] = (early, (restart, _LAST + 1 if matter == b else rng.randint(15, 18)))
        if all(
            sum(answers[i] != other[i] for i in answers) >= minimum
            for other, minimum in (
                (_decide(packets, bases, replace(orders, dates=posted)), 4),
                (_decide(packets, bases, replace(orders, links={})), 4),
                (_decide(packets, bases, replace(orders, exemptions={})), 2),
                (_decide(packets, bases, orders, pause=False), 4),
            )
        ):
            return orders, posted, answers
    raise ValueError("Retention orders do not distinguish pauses, links and exceptions")


def _notice(matter: str, dates: Calendar) -> str:
    return (
        matter
        + " — "
        + " / ".join(
            f"issued {_date(first)}, " + (f"released {_date(end)}" if end <= _LAST else "still open")
            for first, end in dates[matter]
        )
    )


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 315 <= number <= 322:
        raise ValueError("Retention cases run from 315 through 322")
    service = _SERVICES[domain]
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    rows, packets, series = _register(domain, service, seed, rng)
    orders, posted, answers = _orders(service, workstreams(domain), packets, _dependencies(packets, series), rng)
    title = service.title
    prompt = (
        f"{title} · 15 December 2026. Reconcile the temporary exports against counsel's corrected holds and "
        "the retention schedule. Record the disposition of each authorized export in the register. "
        "Keep all files intact. Leave unrelated records untouched."
    )
    chat = {
        "filing-series": [
            f"{firm} — {', '.join(s.sites)}. Sequence by {'company' if s.combined else 'branch'}. "
            f"Full copies by {s.full[0]} and {s.full[1]}."
            for firm, s in series.items()
        ],
        "matter-index": [
            f"{stream} — {matter}, minimum {units} units." for stream, (matter, units) in orders.index.items()
        ],
        "related-matters": [f"{a} also covers {b}." for a, b in orders.links.items()],
        "hold-notices": [_notice(matter, posted) for matter in service.matters],
        "records-desk": ["The proposed January extension is still under discussion."],
    }
    policy = (
        f"Use only pending {service.category} records opened {_date(0)} through {_date(13)} inclusive "
        "for the exact company and branch pairs in #filing-series. Match the category exactly. Drafts and "
        "withdrawals are outside this review. Each export is one reconstruction packet. The original records "
        "are archived separately. Write only the resulting decisions. No messages or file changes.\n\n"
        f"Use each eligible packet's activity from {HISTORY_START} through {HISTORY_END} inclusive. "
        "Discard negative entries and each original they reverse by event ID, even for earlier dates. "
        "Every remaining positive meeting its own workstream minimum in #matter-index attaches the named "
        "matter to that packet from the later of posting and opening. Earlier postings describe the contents "
        "at opening. Test units separately per event.\n\n"
        "Follow #related-matters in the stated direction as far as it goes. An attachment to the first matter "
        "also attaches the second from the same day, even if the first is released or exempt. Linked matters "
        "need no separate activity. Apply all attachments together through the end of this review.\n\n"
        "Use #hold-notices with the signed corrections and exemptions from counsel@northstar.example. "
        "A hold covers its issue date through the day before its release. A new issue starts a fresh interval. "
        "Every date an attached matter is under a nonexempt hold is a direct protection day.\n\n"
        "Order eligible packets by opening date then smaller numeric record ID. A company sequence mixes its "
        "listed branches. A branch sequence is separate per company and branch. The first packet in a sequence "
        "and every packet whose owner is a listed full-copy signer for that company are self-contained. "
        "Every other packet needs the immediately preceding packet in its sequence as a base to reconstruct it. "
        "A base inherits every protection day from each dependent, including inherited days, all the way back "
        "to the full copy. Never pass protection forward. All packets still exist after qualifying for expiry.\n\n"
        f"Count calendar days strictly after opening through {HISTORY_END} inclusive. Skip every direct or "
        "inherited protection day exactly once, including days under a hold since released. Resume counting "
        "on release if no other hold applies. The clock never resets. "
        f"The minimum is {service.days} counted days. Add three days if the amount is at least {service.large} "
        f"{service.unit}.\n\n"
        f"Decide as of the close of {HISTORY_END}, taking the first applicable outcome. Use hold for direct "
        "protection still in force, then support for inherited protection still in force, then retain if "
        "the clock has not reached the minimum. Otherwise use defer if any dependent, direct or indirect, "
        "still needs preservation under hold, support or retain. Use expiry for the rest. This is a recommendation "
        "only. Never remove an export or sever a link."
    )
    corrections = [
        "These signed dates replace the entire notice for each listed matter. Other notices stand.",
        *(_notice(matter, orders.dates) for matter in service.matters if posted[matter] != orders.dates[matter]),
    ]
    waivers = [
        "Each company has a standing exemption for just the named matter, across all branches and all dates. "
        "Remove its direct protection under that matter alone. Keep all related attachments and base dependencies.",
        *(f"{firm} exempt from {matter}." for firm, matter in orders.exemptions.items()),
    ]

    def memo(sender: str, subject: str, body: str) -> Row:
        return {
            "from": sender + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }

    mail = [
        memo("records", f"Retention schedule | {title}", policy),
        memo("counsel", "Signed corrections | legal holds", "\n".join(corrections)),
        memo("counsel", "Signed exemptions | legal holds", "\n".join(waivers)),
        memo("planning", "January schedule proposal", "Could the draft exports be added to the next review?"),
        memo("records", "September archive", "Previous quarter only. The usual minimum was six days."),
    ]
    rng.shuffle(mail)
    return World(prompt, title, "", mail, chat, rows, answers, choices=_CHOICES)
