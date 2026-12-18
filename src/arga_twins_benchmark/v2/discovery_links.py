"""Recover one-to-one source links from overlapping receiving-office controls."""

from __future__ import annotations

import random
from collections import Counter
from itertools import pairwise, product
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_SENDERS = (
    "Vance Trading",
    "Vance Trading West",
    "Piermont Group",
    "Piermont Goods",
    "Groveway Stores",
    "Groveway Stores East",
    "Ellis Market",
    "Ellis Markets",
)
_BRANCHES: tuple[str, ...] = ("Station", "Station North", "Civic Hall", "Civic Hill")
_OFFICES = ("Hartwell", "Hartwell Direct", "Cove", "Cove South", "Vista", "Vista Park")
_RECEIVERS = (
    "Birley Partners",
    "Birley Partnership",
    "Coral Works",
    "Coral Works West",
    "Eden Services",
    "Eden Service Group",
)
_STAFF = ("Rae Hunt", "Ray Hunt", "Jen Wu")


class Service(NamedTuple):
    title: str
    outgoing: str
    incoming: str
    units: str
    reason: str


_SERVICES = {
    "it_support": Service(
        "Equipment returns", "equipment manifest", "depot receipt", "devices", "damaged units held for inspection"
    ),
    "crm_outreach": Service("Referral handoffs", "referral list", "partner intake", "contacts", "duplicate prospects"),
    "marketing": Service(
        "Creative deliveries", "creative submission", "studio receipt", "assets", "rejected file formats"
    ),
    "developer": Service(
        "Mirror imports", "package export", "mirror import", "packages", "versions already on the mirror"
    ),
    "ecommerce": Service(
        "Shipment receipts", "shipment notice", "dock receipt", "cartons", "cartons quarantined at the dock"
    ),
}

type Row = dict[str, Any]
type Site = tuple[str, str]
type Limits = tuple[int, int]
type Totals = tuple[int, ...]


class Delivery(NamedTuple):
    sent: int
    day: int
    accepted: int
    received: int


class Book(NamedTuple):
    items: list[Delivery]
    by_clerk: Totals
    possibilities: Counter[Totals]


def _book(limits: list[Limits], rng: random.Random) -> Book:
    # Four sending sites, one submission per preparer at each. Generate a
    # complete underlying return before removing the foreign keys.
    for _ in range(500):
        items: list[Delivery] = []
        for n, (lag, loss) in zip(rng.sample(range(20, 36), 12), limits, strict=True):
            arrival = rng.randint(7, 10)
            items.append(Delivery(n + rng.randint(0, loss), arrival - rng.randint(0, lag), n, arrival))
        options = [
            [
                j
                for j, receipt in enumerate(items)
                if 0 <= receipt.received - source.day <= lag and 0 <= source.sent - receipt.accepted <= loss
            ]
            for source, (lag, loss) in zip(items, limits, strict=True)
        ]
        # Local filters must leave genuine alternatives on both sides.
        if min(map(len, options)) < 2 or min(Counter(j for group in options for j in group).values()) < 2:
            continue
        alternatives: list[list[tuple[int, ...]]] = []
        for i in range(0, 12, 3):
            total = sum(d.accepted for d in items[i : i + 3])
            alternatives.append(
                [
                    triple
                    for triple in product(*options[i : i + 3])
                    if len(set(triple)) == 3 and sum(items[j].accepted for j in triple) == total
                ]
            )
        if min(map(len, alternatives)) < 2:
            continue
        possibilities: Counter[Totals] = Counter()

        def extend(index: int, used: set[int], totals: Totals) -> None:
            if index == len(alternatives):
                possibilities[totals] += 1
                return
            for triple in alternatives[index]:
                if used.isdisjoint(triple):
                    revised = tuple(n + items[j].accepted for n, j in zip(totals, triple, strict=True))
                    extend(index + 1, used.union(triple), revised)

        extend(0, set(), (0, 0, 0))
        by_clerk = tuple(sum(d.accepted for d in items[k::3]) for k in range(3))
        if len(possibilities) >= 4 and possibilities[by_clerk] == 1:
            return Book(items, by_clerk, possibilities)
    raise ValueError("No ambiguous receiving office")


def _latest(domain: str, seed: int, sid: int) -> str:
    events = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
    reversed_ids = {e["reverses_event_id"] for e in events if e["units"] < 0}
    for e in reversed(events):
        if e["units"] > 0 and e["event_id"] not in reversed_ids:
            return e["workstream"]
    return "No activity"


def _pair(a: Totals, b: Totals) -> Totals:
    return tuple(x + y for x, y in zip(a, b, strict=True))


def _unique(books: list[Book]) -> bool:
    # Each neighboring-office control determines the next preparer totals
    # from the previous ones. Count all assignments, including duplicate totals.
    paths = books[0].possibilities
    for left, right in pairwise(books):
        combined = _pair(left.by_clerk, right.by_clerk)
        paths = Counter(
            {
                totals: count * paths[tuple(n - t for n, t in zip(combined, totals, strict=True))]
                for totals, count in right.possibilities.items()
            }
        )
    return paths.total() == 1


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 331 <= number <= 338:
        raise ValueError("Broken links require 331 through 338")
    service = _SERVICES[domain]
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    sites = [(firm, site) for firm in _SENDERS for site in rng.sample(_BRANCHES, 3)]
    rng.shuffle(sites)
    offices = rng.sample(_OFFICES, 6)
    receivers = {
        office: (firm, rng.choice(_BRANCHES)) for office, firm in zip(offices, rng.sample(_RECEIVERS, 6), strict=True)
    }
    terms = {
        stream: (days, missing)
        for stream, days, missing in zip(
            workstreams(domain), rng.sample([3, 4, 4, 5, 5, 6], 6), rng.sample(range(5, 11), 6), strict=True
        )
    }
    terms["No activity"] = (4, 7)
    ids = iter(rng.sample(range(1, 10001), 288))
    sources = [next(ids) for _ in range(72)]
    limits = [terms[_latest(domain, seed, sid)] for sid in sources]
    for _ in range(20):
        books = [_book(limits[i : i + 12], rng) for i in range(0, len(sources), 12)]
        if _unique(books):
            break
    else:
        raise ValueError("Ambiguous office controls")

    rows: list[Row] = []
    links: dict[int, str] = {}
    controls: list[str] = []
    assignments: dict[Site, str] = {}
    for i, (office, book) in enumerate(zip(offices, books, strict=True)):
        recipient, location = receivers[office]
        for j, line in enumerate(book.items):
            site = sites[i * 4 + j // 3]
            if j % 3 == 0:
                assignments[site] = office
                total = sum(x.accepted for x in book.items[j : j + 3])
                controls.append(f"{site[0]} / {site[1]} — {total} received.")
            sid = sources[i * 12 + j]
            tid = next(ids)
            links[sid] = str(tid)
            dispatch: Row = {
                "subject_id": sid,
                "organization": site[0],
                "branch": site[1],
                "owner": _STAFF[j % 3],
                "category": service.outgoing,
                "opened": f"2026-12-{line.day:02d}",
                "amount": line.sent,
                "state": "pending",
            }
            receipt: Row = {
                "subject_id": tid,
                "organization": recipient,
                "branch": location,
                "owner": rng.choice(("Erin", "Mila", "Andre")),
                "category": service.incoming,
                "opened": f"2026-12-{line.received:02d}",
                "amount": line.accepted,
                "state": "filed",
            }
            for row in (dispatch, receipt):
                near: Row = {**row, "subject_id": next(ids)}
                match rng.randrange(3):
                    case 0:
                        near["category"] += " archive"
                    case 1:
                        near["state"] = "void"
                    case _:
                        near["opened"] = "2026-11-30"
                rows.extend((row, near))
    rng.shuffle(rows)
    rng.shuffle(controls)

    posted = assignments.copy()
    corrections: list[str] = []
    for office, other in zip(offices[::2], offices[1::2], strict=True):
        a = rng.choice([k for k in sites if assignments[k] == office])
        b = rng.choice([k for k in sites if assignments[k] == other])
        posted[a], posted[b] = posted[b], posted[a]
        for k in (a, b):
            corrections.append(f"{k[0]} / {k[1]} now goes to {assignments[k]}.")
    rng.shuffle(corrections)
    directory = [f"{firm} / {site} — {alias}" for (firm, site), alias in posted.items()]
    rng.shuffle(directory)
    joint: list[str] = []
    for i, (left, right) in enumerate(pairwise(offices)):
        combined = _pair(books[i].by_clerk, books[i + 1].by_clerk)
        totals = ", ".join(f"{k} {n}" for k, n in zip(_STAFF, combined, strict=True))
        joint.append(f"{left} + {right} — {totals}.")
    chat = {
        "dispatch-directory": directory,
        "intake-directory": [f"{office} — {firm} / {branch}" for office, (firm, branch) in receivers.items()],
        "acceptance-terms": [
            f"{s} — up to {days} days later and up to {shortage} missing." for s, (days, shortage) in terms.items()
        ],
        "dispatch-controls": controls,
        "joint-controls": joint,
    }
    prompt = (
        f"{service.title} · 15 December 2026. Our December import lost the connections between the "
        f"{service.outgoing} and {service.incoming} records. Reconcile them under the signed instructions. "
        "Restore only the links in the register. Leave everything else untouched and do not contact anyone."
    )

    def letter(sender: str, subject: str, body: str) -> dict[str, Any]:
        return {
            "from": f"{sender}@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "labels": ["INBOX"],
            "subject": subject,
            "body": body,
        }

    mail = [
        letter(
            "records",
            f"Signed instructions | {service.title}",
            f"Restore each source's link to its own dated receipt. Sources are pending {service.outgoing} "
            "records opened 1 through 10 December 2026 inclusive at the sites in #dispatch-directory. "
            f"Receipts are filed {service.incoming} records opened 7 through 10 December 2026 inclusive at "
            "the exact firms and branches in #intake-directory. Match category, organization, branch and "
            "state exactly. Ignore archive variants. Use the signed routing corrections from "
            "routing@northstar.example to replace the relevant receiving aliases in #dispatch-directory. "
            "The corrected alias identifies the only possible receiving office for a source.\n\n"
            "For each source read its linked activity from 2026-11-24 through 2026-12-14 inclusive, including "
            "activity before opening. Remove originals reversed in that window by event ID and ignore negative "
            "entries. Use the latest surviving positive's workstream in #acceptance-terms. Later dates win, "
            "then larger event ID. Without one use No activity. The journal determines tolerances only.\n\n"
            f"Amounts are {service.units}. A receipt can show fewer because of {service.reason}. Its opening "
            "must be on or after the source opening and its amount no greater than the source amount. Apply "
            "both inclusive limits in #acceptance-terms to the calendar days elapsed and the number missing. "
            "A same-day receipt and an exact amount are always within those limits.\n\n"
            "Local matches alone leave alternatives. Every source has exactly one receipt and every receipt "
            "must be used exactly once. Enforce the signed control totals from reconciliation@northstar.example "
            "together. There is one complete solution. Restore only the source links, leaving receipt rows intact.",
        ),
        letter(
            "routing",
            "Signed routing corrections",
            "Replace the office for these sending sites throughout December. All other aliases stand.\n"
            + "\n".join(corrections),
        ),
        letter(
            "reconciliation",
            "Signed control totals",
            "Use raw receipt amounts for both sets of controls. The total in #dispatch-controls is the sum "
            "received against all sources from that exact sending firm and branch. The preparer is the owner "
            "on the source record. Receiving owners do not identify preparers.\n\n"
            "Neighboring receiving offices reconcile jointly. Each line of #joint-controls gives the total "
            "received across those two offices for each named preparer. A receipt contributes to the total "
            "for the preparer of the source linked to it. Apply each line separately. An office appearing "
            "in two lines counts in full for both.",
        ),
    ]
    return World(prompt, service.title, "", mail, chat, rows, links, choices=("link",))
