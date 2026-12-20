"""Review the impact of freezing each reservation in a multilateral exchange."""

from __future__ import annotations

import random
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
type Seat = tuple[str, str]
type Chart = dict[Seat, Seat]
type Preferences = dict[Seat, tuple[Seat, ...]]
type Move = dict[Seat, Seat | None]

_FIRMS: tuple[str, ...] = (
    "Sefton Supply",
    "Sefton Services",
    "Drayton",
    "Drayton Foods",
    "Tavistock",
    "Tavistock Group",
    "Pollock Stores",
    "Pollock Trade",
    "Malvern",
    "Malvern West",
)
_SITES: tuple[str, ...] = ("Grand", "Grand South", "Haven", "Locks", "Court", "Court End")
_LEADS: tuple[str, ...] = (
    "Anne Katz",
    "Ana Katz",
    "Han Gray",
    "Hans Gray",
    "Brendan Cole",
    "Brenda Cole",
    "Yuri Patel",
    "Yuki Patel",
    "Helen Watts",
    "Ella Watts",
)
_DAYS = (16, 17, 18, 21, 22, 23, 28, 29, 30, 31)
_CHOICES = ("displaced", "mixed", "loss", "gain", "unchanged")


class Service(NamedTuple):
    title: str
    category: str
    item: str
    required: str


_WORK = {
    "it_support": Service("Maintenance appointment exchange", "support booking", "maintenance visits", "devices"),
    "crm_outreach": Service("Advisory session exchange", "client booking", "client workshops", "attendees"),
    "marketing": Service("Studio booking exchange", "studio booking", "creative sessions", "presenters"),
    "developer": Service("Test lab exchange", "lab booking", "test sessions", "rigs"),
    "ecommerce": Service("Dock appointment exchange", "dock booking", "loading appointments", "pallets"),
}


class Offer(NamedTuple):
    day: int
    hour: int
    capacity: int


class Profile(NamedTuple):
    weight: int
    latest: str


class Booking(NamedTuple):
    sid: int
    need: int
    opened: str
    signals: dict[str, Profile]


def _interest(domain: str, seed: int, sid: int) -> dict[str, Profile]:
    events = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
    reversed_ids = {e["reverses_event_id"] for e in events if e["units"] < 0}
    out: dict[str, Profile] = {}
    for e in events:
        if e["units"] > 0 and e["event_id"] not in reversed_ids:
            key = e["workstream"]
            prior = out.get(key, Profile(0, ""))
            out[key] = Profile(prior.weight + e["units"], e["occurred_on"])
    return out


def _rankings(
    bookings: dict[Seat, Booking], offers: dict[Seat, Offer], streams: dict[str, str], exclusions: set[Seat]
) -> Preferences:
    choices: Preferences = {}
    for home, b in bookings.items():
        service = sorted(streams, key=lambda site: b.signals.get(streams[site], Profile(0, "")), reverse=True)
        options = [
            key
            for key, slot in offers.items()
            if key[0] != home[0]
            and (home[0], key[0]) not in exclusions
            and slot.capacity >= b.need
            and streams[key[1]] in b.signals
        ]
        options.sort(key=lambda key: (service.index(key[1]), offers[key]))
        choices[home] = (*options, home)
    return choices


class Exchange(NamedTuple):
    order: tuple[Seat, ...]
    seniority: tuple[Seat, ...]
    choices: Preferences
    succession: Chart
    follow_chain: bool = True
    limit_proxy: bool = True


def _settle(plan: Exchange, frozen: Seat | None) -> Move:
    vacant = {s for s in plan.order if s != frozen}
    pending = vacant.copy()
    result: Move = {}
    acceptable = {key: set(prefs) for key, prefs in plan.choices.items()}
    while pending:
        requests: Chart = {}
        for key in pending:
            seat = next((s for s in plan.choices[key] if s in vacant), None)
            if seat is None:
                result[key] = None
            else:
                requests[key] = seat
        pending = set(requests)

        # A departed claim can never exercise a proxy, but its nomination
        # survives in the priority chain for other open appointments.
        reserved: set[Seat] = set()
        delegates: Chart = {}
        for seat in plan.order:
            if seat not in vacant:
                continue
            seen = {seat}
            cursor = seat
            while cursor in plan.succession:
                cursor = plan.succession[cursor]
                if cursor in seen:
                    break
                seen.add(cursor)
                if cursor in pending and cursor not in reserved and seat in acceptable[cursor]:
                    delegates[seat] = cursor
                    if plan.limit_proxy:
                        reserved.add(cursor)
                    break
                if not plan.follow_chain:
                    break
            if seat not in delegates:
                if seat in pending:
                    delegates[seat] = seat
                else:
                    standby = next((h for h in plan.seniority if h in pending and seat in acceptable[h]), None)
                    if standby is not None:
                        delegates[seat] = standby

        # Collapse the bipartite graph to one outgoing edge per live claim.
        # Repeatedly peel incoming-free vertices to retain exactly its cycles.
        active = pending.copy()
        while active:
            parent = {delegates[requests[c]] for c in active}
            if parent == active:
                break
            active = parent
        for key in active:
            result[key] = requests[key]
            vacant.remove(requests[key])
        pending.difference_update(active)
    return result


def _audit(plan: Exchange) -> dict[Seat, str]:
    original = _settle(plan, None)
    effect: dict[Seat, str] = {}
    for key in plan.order:
        changed = _settle(plan, key)
        improves = worsens = lost = False
        for other, current in changed.items():
            prior = original[other]
            if current == prior:
                continue
            if current is None:
                lost = True
                break
            if prior is None or plan.choices[other].index(current) < plan.choices[other].index(prior):
                improves = True
            else:
                worsens = True
        if lost:
            effect[key] = "displaced"
        elif improves and worsens:
            effect[key] = "mixed"
        elif worsens:
            effect[key] = "loss"
        elif improves:
            effect[key] = "gain"
        else:
            effect[key] = "unchanged"
    return effect


def _sample(
    domain: str, rng: random.Random, seed: int, firms: tuple[str, ...], sites: tuple[str, ...]
) -> tuple[dict[Seat, Booking], dict[Seat, Offer], dict[str, str], set[Seat], Exchange]:
    seats = [(firm, site) for firm in firms for site in sites]
    days = [
        f"2026-{month:02d}-{day:02d}" for month, count in ((9, 30), (10, 31), (11, 15)) for day in range(1, count + 1)
    ]
    filings = rng.sample(range(1, 10001), len(seats))
    bookings = {
        seat: Booking(sid, rng.randint(2, 9), day, _interest(domain, seed, sid))
        for seat, sid, day in zip(seats, filings, rng.sample(days, len(seats)), strict=True)
    }
    streams = dict(zip(sites, rng.sample(workstreams(domain), len(sites)), strict=True))
    slots = [(day, hour) for day in _DAYS[: len(firms)] for hour in range(9, 9 + len(sites))]
    rng.shuffle(slots)
    offers = {s: Offer(d, h, bookings[s].need + rng.randint(0, 3)) for s, (d, h) in zip(seats, slots, strict=True)}
    excluded = {(firm, rng.choice([k for k in firms if k != firm])) for firm in firms}
    prefs = _rankings(bookings, offers, streams, excluded)
    rights: Chart = {}
    # Leave 15% of slots without an initial nominee in both markets.
    for s in rng.sample(seats, len(seats) * 17 // 20):
        beneficiaries = [r for r in seats if r != s and s in prefs[r]]
        others = [r for r in seats if r != s and r[0] != s[0]]
        rights[s] = rng.choice(beneficiaries if beneficiaries and rng.random() < 0.55 else others)
    plan = Exchange(
        tuple(sorted(seats, key=offers.__getitem__)),
        tuple(sorted(seats, key=lambda s: bookings[s].opened)),
        prefs,
        rights,
    )
    return bookings, offers, streams, excluded, plan


def _contested(plan: Exchange, answers: dict[Seat, str]) -> bool:
    # In a small market, a documented nomination can be immaterial.
    # Keep boards where both succession and exclusivity affect decisions.
    for alternative in (plan._replace(follow_chain=False), plan._replace(limit_proxy=False)):
        changed = _audit(alternative)
        if sum(changed[key] != answer for key, answer in answers.items()) < 4:
            return False
    return True


def _policy(service: Service) -> str:
    return (
        f"The compact lets clients trade {service.item} for December. Each filing contributes one appointment "
        "and makes one claim. A freeze keeps the filing's original booking out of the exchange. Test the "
        "effect of each individual freeze on the other claimants. The review must not alter any bookings.\n\n"
        f"Use pending {service.category} records opened 1 September through 15 November 2026 inclusive. "
        "Require exact category, organization and owner from #exchange-directory, and a branch listed in "
        "#service-classes. Each firm has one filing per listed branch. All opening dates are distinct. "
        f"The amount is the number of {service.required} the appointment must cover. The original firm and "
        "branch identify both a claim and its contributed slot. A reassignment never changes these names.\n\n"
        f"For each filing, read activity from {HISTORY_START} through {HISTORY_END} inclusive. Remove "
        "negative entries and the originals they reverse by event ID. For each workstream with surviving "
        "positive activity, keep the sum of units and latest surviving date on that stream. Include all firms.\n\n"
        "Use #slot-board and #release-rights with the signed changes from registrar@northstar.example. "
        "Each claimant accepts a slot at another firm only if the slot has enough capacity, its branch's "
        "workstream has surviving positive activity on that claim and the slot is not at the firm barred "
        "for that claimant by the directory. Bars apply only in the stated direction. Rank acceptable "
        "external slots by higher stream total, then later stream date, then branch priority as published "
        "in the service list, then earlier appointment date and time. Each claim always accepts its own "
        "slot as last choice and no other slot at its own firm. Waiting is worse than any acceptable slot. "
        "Keep these rankings fixed for the entire review.\n\n"
        "Start with all participating claims active and all their original slots open. At the start of each "
        "round send any active claimant with no acceptable open slot to the waiting list and remove it. "
        "Each remaining claim points to its best still open slot. Slots point to claims under these rules.\n\n"
        "Process ALL open slots in order of appointment date and time, including slots nobody currently "
        "points to. No two times coincide. A slot first tries to use its delegated priority. Start with "
        "the nominee in the original slot's row of the rights book. Use the first nominee in the chain "
        "that is active, accepts this slot and has not already been given delegated priority at another "
        "slot in this round. They can point elsewhere. Assign the priority immediately and point the slot "
        "to that nominee. Otherwise continue from that nominee's own rights row, even after its claim or "
        "slot leaves the exchange or is frozen. Stop before revisiting any name, including the originating "
        "slot itself. A dash means there is no further nomination.\n\n"
        "If no nominee qualifies, point to the slot's original claimant if active. Otherwise point to "
        "the active claimant with the earliest opening date among those accepting this slot. If nobody "
        "accepts it the slot has no pointer. These fallback rights never use or depend on delegated priority. "
        "The one-slot limit is only on delegations and resets at the next round.\n\n"
        "Settle every closed cycle of claim and slot pointers simultaneously. A two-way claim and slot "
        "cycle counts. Each claimant ON a cycle receives the slot the claimant pointed to. All other "
        "claims remain unresolved, even if they pointed to a slot on a cycle. Remove settled claims "
        "and awarded slots, leaving all other slots open. Rebuild every pointer from scratch in the next "
        "round. Continue until every participating claim has an appointment or is waiting.\n\n"
        "Compute the original result without freezes. Then start over for each candidate, excluding only "
        "that claim and its own original slot before the first round. Compare each OTHER claim's result with "
        "its original result, using its own fixed ranking. If anyone moved from an appointment to waiting, "
        "mark the candidate displaced regardless of gains. Otherwise mark mixed if some gained and others "
        "lost, loss for losses only, gain for gains only, unchanged if nobody's result changed. A move "
        "from waiting to an appointment is a gain. Record only the freeze verdicts."
    )


def build(domain: str, number: int) -> World:
    if (
        domain not in DOMAINS
        or type(number) is not int
        or not (531 <= number <= 538 or 595 <= number <= 602 or 723 <= number <= 730)
    ):
        raise ValueError("Unknown appointment exchange")
    service = _WORK[domain]
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rng = random.Random(seed)
    small = 723 <= number <= 730
    firms, sites = (_FIRMS[:5], _SITES[:4]) if small else (_FIRMS, _SITES)
    for _ in range(100):
        bookings, offers, streams, bars, plan = _sample(domain, rng, seed, firms, sites)
        answers = _audit(plan)
        if not small or _contested(plan, answers):
            break
    else:
        raise ValueError("No contested appointment exchange")
    names = dict(zip(firms, rng.sample(_LEADS, len(firms)), strict=True))
    blocked = dict(bars)
    directory = [f"{firm} / {names[firm]} — barred from {blocked[firm]}." for firm in firms]
    rows: list[Row] = [
        {
            "subject_id": b.sid,
            "organization": firm,
            "branch": site,
            "owner": names[firm],
            "state": "pending",
            "opened": b.opened,
            "category": service.category,
            "amount": b.need,
        }
        for (firm, site), b in bookings.items()
    ]
    expected = {bookings[k].sid: v for k, v in answers.items()}
    extras = rng.sample([sid for sid in range(1, 10001) if sid not in expected], 25 if small else 80)
    for i, sid in enumerate(extras):
        row = {**rng.choice(rows[: len(bookings)]), "subject_id": sid, "amount": rng.randint(2, 9)}
        field, value = (
            ("state", "withdrawn"),
            ("opened", rng.choice(("2026-08-31", "2026-11-16"))),
            ("branch", "Locks East"),
            ("category", service.category + " preview"),
            ("owner", names[firms[(firms.index(row["organization"]) + 1) % len(firms)]]),
        )[i % 5]
        row[field] = value
        rows.append(row)
    rng.shuffle(rows)

    def slot(key: Seat, entry: Offer) -> str:
        return f"{key[0]} / {key[1]} — {entry.day} December {entry.hour:02d}:00, capacity {entry.capacity}."

    def rights(key: Seat, chart: Chart) -> str:
        successor = " / ".join(chart[key]) if key in chart else "-"
        return f"{key[0]} / {key[1]} — {successor}."

    old = offers.copy()
    old_chart = plan.succession.copy()
    corrections = [
        "The following rows replace the corresponding posted entries in full for the entire exchange.",
        "Slot board",
    ]
    for key in rng.sample(list(bookings), 5):
        old[key] = offers[key]._replace(capacity=offers[key].capacity + 4)
        corrections.append(slot(key, offers[key]))
    corrections.append("Rights book")
    # Include both withdrawals and replacements. No corrections are inferred
    # from the order in which the appointment board was posted.
    for key in rng.sample(list(plan.succession), 6) + rng.sample([s for s in bookings if s not in plan.succession], 2):
        if key in plan.succession:
            del old_chart[key]
        else:
            old_chart[key] = rng.choice([r for r in bookings if r[0] != key[0]])
        corrections.append(rights(key, plan.succession))
    meetings = ["\n".join(slot((f, b), old[f, b]) for b in sites) for f in firms]
    nominations = ["\n".join(rights((f, b), old_chart) for b in sites) for f in firms]
    for messages in (meetings, nominations, directory):
        rng.shuffle(messages)
    chat = {
        "exchange-directory": directory,
        "slot-board": meetings,
        "release-rights": nominations,
        "service-classes": ["Highest priority first\n" + "\n".join(f"{site} — {streams[site]}." for site in sites)],
        "new-year-exchange": ["For January we are considering a single clearing round and no waiting list."],
    }
    title = service.title
    prompt = (
        f"{title} · 15 December 2026. Review the impact of letting each client freeze an individual "
        "reservation under the current exchange rules. Record each verdict. Do not execute trades or "
        "freezes, send messages or make any other changes."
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
            ("operations", f"Exchange compact | {title}", _policy(service)),
            ("registrar", "Signed changes | December exchange", "\n".join(corrections)),
            (
                "scheduling",
                "Proposal for January",
                "We may allow separate bookings at the same firm to be traded directly.",
            ),
            ("planning", "November archive", "The previous pilot used the standby register in place of delegations."),
        )
    ]
    rng.shuffle(mail)
    return World(prompt, title, "", mail, chat, rows, expected, choices=_CHOICES)
