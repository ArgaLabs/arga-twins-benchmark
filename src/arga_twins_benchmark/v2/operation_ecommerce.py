"""Assign replacement shipments to two pickups using the corrected warehouse counts."""

from __future__ import annotations

import random
from collections import Counter

from .discovery_operations import File, Plan, Streams

_DEPOTS: tuple[str, ...] = ("boise", "reno", "tulsa", "macon")
_LABELS = (*_DEPOTS, "backorder")
_RULE = (
    "These requests are for the same replacement part. The register amount is the number of units to ship. "
    "We have two pickups today. Use the carrier routes, handling locations and stock counts on the operations "
    "board with the signed recount. Each warehouse shares its stock across all companies.\n\n"
    "Build one queue. An unresolved return takes priority. Read each request's surviving activity in time order. "
    "Returns or Exchanges starts a return if none is open. Further scans of either kind keep the original "
    "start date. Dispatch or Collections closes it. A new return can start after that. Receiving and Packing "
    "leave it unchanged. Put open returns first by earliest unresolved start date, then all other requests. "
    "Break ties within a start date and order all ordinary requests by earliest register opening, then lowest "
    "numeric record ID. Use the same order at both pickups.\n\n"
    "Quality control bars the warehouse that last handled the original item. Look up the workstream of the "
    "latest surviving event for that request, even if unrelated to a return. Without activity there is no "
    "bar. Ignore journal units and region. This restriction applies at both pickups.\n\n"
    "At the morning pickup, start from corrected opening stock. For each request try the company's permitted "
    "warehouses in the order shown, taking the first unbarred one with enough stock for the entire request. "
    "The first success for an exact company and branch fixes that branch's warehouse for this pickup. "
    "Later requests for that branch can use only that warehouse, even if another could supply them. If it "
    "is barred for the later request or short of stock, the request waits. Never split a request. Deduct "
    "the full amount immediately on success. A failed attempt consumes nothing and fixes no new route.\n\n"
    "For the afternoon pickup, carry forward unused stock and add each corrected inbound quantity once. "
    "Release all morning branch assignments. Retry only the waiting requests, applying the same rules "
    "including fresh branch assignments. Record the lowercase warehouse name for each successful request "
    "from either pickup. Record backorder for every request still waiting."
)


def _priority(f: File) -> tuple[str, int, int]:
    since = ""
    for e in f.events:
        if e["workstream"] in ("Dispatch", "Collections"):
            since = ""
        elif e["workstream"] in ("Returns", "Exchanges") and not since:
            since = e["occurred_on"]
    return since or "9999-12-31", f.day, f.id


def _ship(
    queue: list[File],
    routes: dict[str, list[str]],
    handling: dict[str, str],
    opening: dict[str, int],
    inbound: dict[str, int],
    *,
    consolidate: bool = True,
) -> dict[int, str]:
    answers: dict[int, str] = {}
    stock = Counter[str]()
    for delivery in (opening, inbound):
        stock.update(delivery)
        booked: dict[tuple[str, str], str] = {}
        for f in queue:
            if f.id in answers:
                continue
            branch = f.company, f.site
            barred = handling.get(f.events[-1]["workstream"]) if f.events else None
            choices = [booked[branch]] if branch in booked else routes[f.company]
            for warehouse in choices:
                if warehouse != barred and stock[warehouse] >= f.amount:
                    stock[warehouse] -= f.amount
                    answers[f.id] = warehouse
                    if consolidate:
                        booked[branch] = warehouse
                    break
    return {f.id: answers.get(f.id, "backorder") for f in queue}


def plan(files: list[File], streams: Streams, rng: random.Random) -> Plan:
    queue = sorted(files, key=_priority)
    firms = sorted({f.company for f in files})
    demand = sum(f.amount for f in files)
    for _ in range(150):
        routes = {firm: rng.sample(_DEPOTS, 3) for firm in firms}
        handling = dict(zip(streams, rng.sample([*_DEPOTS, *rng.sample(_DEPOTS, 2)], len(streams)), strict=True))
        opening = {d: demand * rng.randint(11, 16) // 100 for d in _DEPOTS}
        inbound = {d: demand * rng.randint(4, 8) // 100 for d in _DEPOTS}
        answers = _ship(queue, routes, handling, opening, inbound)
        counts = Counter(answers.values())
        if min(counts[d] for d in _DEPOTS) < 5 or not 7 <= counts["backorder"] <= 19:
            continue

        # A partial recount changes two opening counts and two inbound deliveries.
        posted, receipts = opening.copy(), inbound.copy()
        revisions: list[str] = []
        for index, d in enumerate(rng.sample(_DEPOTS, len(_DEPOTS))):
            original, actual, label = (posted, opening, "opening") if index < 2 else (receipts, inbound, "inbound")
            original[d] = max(0, actual[d] + rng.choice((-1, 1)) * rng.randint(22, 35))
            revisions.append(f"{d} — {label} {actual[d]}.")
        alternatives = (
            _ship(queue, routes, handling, posted, receipts),
            _ship(queue, routes, {}, opening, inbound),
            _ship(queue, routes, handling, opening, inbound, consolidate=False),
            _ship(sorted(files, key=lambda f: (f.day, f.id)), routes, handling, opening, inbound),
            _ship(queue, routes, handling, opening, {}),
        )
        if any(sum(other[i] != a for i, a in answers.items()) < 5 for other in alternatives):
            continue

        board = [
            *(f"{firm} — route {' then '.join(route)}." for firm, route in routes.items()),
            *(f"{stream} — handled at {depot}." for stream, depot in handling.items()),
            *(f"{d} — opening {posted[d]}, inbound {receipts[d]}." for d in _DEPOTS),
        ]
        amendment = "\n".join(
            [
                "Signed recount for both pickups. Replace only the listed counts in the operations board. "
                "These are final quantities in units. All other counts and routes stand.",
                *revisions,
            ]
        )
        return Plan(_LABELS, _RULE, board, amendment, answers)
    raise ValueError("No consequential warehouse recount")
