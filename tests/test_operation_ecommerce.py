"""Reconstruct both replacement pickups from the published recount and activity."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_operations import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Order(NamedTuple):
    opened: str
    sid: int
    company: str
    branch: str
    amount: int
    since: str
    barred: str


class Recount(NamedTuple):
    orders: list[Order]
    routes: dict[str, list[str]]
    original: dict[tuple[str, str], int]
    revised: dict[tuple[str, str], int]


def _read(w: World, number: int) -> Recount:
    title = w.prompt.split(" · 15 December 2026")[0]
    letters = {(m["from"], m["subject"]): m["body"] for m in w.mail}
    issuer = "operations@northstar.example"
    rules = letters[issuer, f"Signed instructions | {title}"]
    assert "pending replacement opened 2 through 13 December 2026" in rules
    assert "24 November through 14 December 2026" in rules and "reversed within that window" in rules
    assert "Returns or Exchanges" in rules and "Dispatch or Collections" in rules
    assert "latest surviving event" in rules and "Release all morning branch assignments" in rules

    sites: dict[str, set[str]] = {}
    for text in w.chat["registered-sites"]:
        firm, names = text.split(" — ")
        sites[firm] = set(names.split(", "))
    updates = letters["records@northstar.example", "Signed site corrections"]
    corrections = re.findall(r"^(.+?) — replace (.+?) with (.+?)\.$", updates, re.M)
    assert len(corrections) == 3
    for firm, old, new in corrections:
        sites[firm].remove(old)
        sites[firm].add(new)

    board = "\n".join(w.chat["operations-board"])
    routes = {c: r.split(" then ") for c, r in re.findall(r"^(.+?) — route (.+?)\.$", board, re.M)}
    handling = dict(re.findall(r"^(.+?) — handled at (\w+)\.$", board, re.M))
    counts = re.findall(r"^(\w+) — opening (\d+), inbound (\d+)\.$", board, re.M)
    original = {(d, "opening"): int(n) for d, n, _ in counts}
    original.update({(d, "inbound"): int(n) for d, _, n in counts})
    revised = original.copy()
    amendment = letters[issuer, f"Signed amendment | {title}"]
    changes = re.findall(r"^(\w+) — (opening|inbound) (\d+)\.$", amendment, re.M)
    for depot, field, n in changes:
        assert original[depot, field] != int(n)
        revised[depot, field] = int(n)
    assert len(changes) == len(counts) == 4
    assert len(handling) == 6 and routes.keys() == sites.keys()
    warehouses = {d for d, _, _ in counts}
    assert all(len(set(route)) == 3 and set(route) < warehouses for route in routes.values())

    seed = 210000 + 10000 * DOMAINS.index("ecommerce") + number
    orders: list[Order] = []
    for row in w.rows:
        company, branch = row["organization"], row["branch"]
        if branch not in sites.get(company, set()) or row["category"] != "replacement":
            continue
        if row["state"] != "pending" or not "2026-12-02" <= row["opened"] <= "2026-12-13":
            continue
        sid = row["subject_id"]
        events = [e for e in journal("ecommerce", seed, sid) if "2026-11-24" <= e["occurred_on"] <= "2026-12-14"]
        assert len(events) <= 40
        ids = {e["reverses_event_id"] for e in events if e["units"] < 0}
        history = {
            (e["occurred_on"], e["event_id"]): e["workstream"]
            for e in events
            if e["units"] > 0 and e["event_id"] not in ids
        }
        # The first return after the last close determines the priority date.
        close = max((t for t, s in history.items() if s in {"Dispatch", "Collections"}), default=("", 0))
        active = [t[0] for t, s in history.items() if t > close and s in {"Returns", "Exchanges"}]
        barred = handling[history[max(history)]] if history else ""
        orders.append(Order(row["opened"], sid, company, branch, row["amount"], min(active, default=""), barred))
    return Recount(orders, routes, original, revised)


def _replay(book: Recount, *, omit: str = "") -> dict[int, str]:
    counts = book.original if omit == "recount" else book.revised
    queue = sorted(book.orders)
    if omit != "priority":
        queue.sort(key=lambda o: (not o.since, o.since))
    loads: dict[Order, tuple[int, str]] = {}
    for pickup in (1, 2):
        for request in queue:
            if request in loads:
                continue
            # Infer the assigned warehouse and available stock from all
            # preceding dispatches, including morning stock already used.
            assigned = {
                depot
                for order, (wave, depot) in loads.items()
                if wave == pickup and (order.company, order.branch) == (request.company, request.branch)
            }
            assert omit == "consolidation" or len(assigned) <= 1
            for depot in book.routes[request.company]:
                if assigned and depot not in assigned and omit != "consolidation":
                    continue
                if depot == request.barred and omit != "handling":
                    continue
                received = counts[depot, "opening"]
                if pickup == 2 and omit != "inbound":
                    received += counts[depot, "inbound"]
                used = sum(order.amount for order, (_, d) in loads.items() if d == depot)
                if used + request.amount <= received:
                    loads[request] = (pickup, depot)
                    break
    return {r.sid: loads.get(r, (0, "backorder"))[1] for r in queue}


@pytest.mark.parametrize("number", range(299, 307))
def test_warehouse_recount(number: int) -> None:
    w = build("ecommerce", number)
    book = _read(replace(w, expected={}, choices=()), number)
    assert len(book.orders) == 54 and w.distribution is None
    assert not re.search(r"[#@\d]|batch", w.prompt.replace("15 December 2026", ""))
    answers = _replay(book)
    assert answers == w.expected and set(answers.values()) == set(w.choices)
    counts = Counter(answers.values())
    assert min(counts.values()) >= 5 and 7 <= counts["backorder"] <= 19
    for skip in ("recount", "priority", "handling", "inbound", "consolidation"):
        wrong = _replay(book, omit=skip)
        assert sum(wrong[i] != route for i, route in answers.items()) >= 5, skip
    pages = Counter(r["organization"].split()[0] for r in w.rows)
    searches = sum((n + 39) // 40 for n in pages.values())
    assert 3 + len(w.mail) + len(w.chat) + searches + len(book.orders) <= 80
