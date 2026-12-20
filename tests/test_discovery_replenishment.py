"""Verify each proposed intervention against an independent, unit-by-unit replay."""

from __future__ import annotations

import re
from collections import Counter
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_replenishment import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Terms = dict[str, tuple[int, str, int]]
type OrderKey = tuple[int, int]  # Due day, requesting branch.


class Shipment(NamedTuple):
    sid: int
    day: int
    destination: int
    quantity: int
    route: str
    product: str


class Unit(NamedTuple):
    site: int
    arrival: int
    grade: str
    expires: int


class Account(NamedTuple):
    shipments: list[Shipment]
    opening: list[Unit]
    orders: dict[OrderKey, tuple[int, str, bool]]


def _terms(text: str) -> Terms:
    pattern = r"^(.+?) — lead (\d), grade (\w+), life (\d)\.$"
    return {s: (int(n), grade, int(life)) for s, n, grade, life in re.findall(pattern, text, re.M)}


def _read(w: World, domain: str, number: int) -> tuple[list[Account], Terms, Terms]:
    title = w.prompt.split(" · ")[0]
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Service replay | {title}"]
    [category] = re.findall(r"pending (.+?) opened 7 through 12 December 2026", policy)
    [signer] = re.findall(r"signed corrections from (\S+@\w+\.\w+)\.", policy)
    [notice] = [
        m["body"] for m in w.mail if m["from"] == signer and m["subject"] == "Signed corrections | dispatch terms"
    ]
    directory, handling, bookings = re.findall(r"#([\w-]+)", policy)
    posted = _terms("\n".join(w.chat[handling]))
    revisions = _terms(notice)
    assert len(posted) == 7 and len(revisions) == 2 and revisions.keys() < posted.keys()
    start, end = re.findall(r"journal from ([\d-]+) through ([\d-]+)", policy)[0]
    assert (start, end) == ("2026-11-24", "2026-12-14")
    assert "Never combine proposals" in policy and "one day after dispatch" in policy
    assert "last unit packed" in policy and "through dispatch day plus life" in policy
    result: list[Account] = []
    for line in w.chat[directory]:
        name, a, b, lead = re.findall(r"^(.+?) — (.+?) then (.+?)\. Dispatch lead (.+?)\.$", line)[0]
        sites = (a, b)
        account = Account([], [], {})
        for row in w.rows:
            if (
                row["organization"] == name
                and row["branch"] in sites
                and row["owner"] == lead
                and row["category"] == category
                and row["state"] == "pending"
                and "2026-12-07" <= row["opened"] <= "2026-12-12"
            ):
                seed = 210000 + 10000 * DOMAINS.index(domain) + number
                sid = row["subject_id"]
                records = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
                assert len(records) <= 40
                active = {e["event_id"]: e for e in records if e["units"] > 0 and e["occurred_on"] <= row["opened"]}
                for e in records:
                    if e["units"] < 0:
                        active.pop(e["reverses_event_id"], None)
                ordered = sorted(active.values(), key=lambda e: (e["occurred_on"], e["event_id"]))
                marks = [e["workstream"] for e in ordered] or ["Unassigned"]
                account.shipments.append(
                    Shipment(
                        sid, int(row["opened"][-2:]), sites.index(row["branch"]), row["amount"], marks[0], marks[-1]
                    )
                )
        for block in w.chat[bookings]:
            first, *orders = block.splitlines()
            firm, branch, regular, plus = re.findall(r"^(.+?) / (.+?) — opening (\d+) standard, (\d+) plus\.$", first)[
                0
            ]
            if firm != name:
                continue
            site = sites.index(branch)
            account.opening.extend([Unit(site, 8, "standard", 9)] * int(regular))
            account.opening.extend([Unit(site, 8, "plus", 9)] * int(plus))
            for order in orders:
                day, units, grade, flag = re.findall(r"^(\d+) December — (\d+) (\w+), (return|keep)\.$", order)[0]
                account.orders[int(day), site] = int(units), grade, flag == "return"
        assert len(account.shipments) == 12 and len(account.orders) == 14
        result.append(account)
    assert len(result) == 4
    return result, posted | revisions, posted


def _simulate(account: Account, terms: Terms, shuttle: int | None, skip: str) -> dict[OrderKey, int]:
    # Pre-schedule every attempt and track individual units, including those
    # still in transit. A consumed unit leaves the ledger until its return.
    available = account.opening.copy()
    for lot in account.shipments:
        lead = terms[lot.route][0]
        _, product, life = terms[lot.product]
        site = lot.destination
        if lot.sid == shuttle:
            site = 1 - site
            lead = 1
        if skip == "lead":
            lead = 1
        available.extend([Unit(site, lot.day + lead, product, lot.day + life)] * lot.quantity)
    attempts = sorted(
        (due + late, due, grade != "plus", site)
        for (due, site), (_, grade, _) in account.orders.items()
        for late in range(1 if skip == "backorders" else 3)
        if due + late <= 14
    )
    deliveries: dict[OrderKey, int] = {}
    for day, due, _, site in attempts:
        key = due, site
        if key in deliveries:
            continue
        amount, grade, return_one = account.orders[key]
        for destination in (site, 1 - site):
            if destination != site and (due == day or skip == "sharing"):
                break
            stock = [
                u
                for u in available
                if u.site == destination
                and u.arrival <= day
                and (u.expires >= day or skip == "expiry")
                and (u.grade == grade or (grade == "standard" and skip != "upgrade"))
            ]
            if len(stock) < amount:
                continue
            selected = sorted(stock, key=lambda u: (u.grade != grade, u.expires))[:amount]
            for u in selected:
                available.remove(u)
            if return_one and skip != "returns":
                available.append(selected[-1]._replace(site=site, arrival=day + 1))
            deliveries[key] = day
            break
    return deliveries


def _scores(deliveries: dict[OrderKey, int]) -> list[tuple[int, int, int]]:
    # Once on-time and total completions tie, fewer aggregate late days
    # is equivalent to more one-day fills because there are only two retries.
    scores: list[tuple[int, int, int]] = []
    for branch in (0, 1):
        waits = [day - due for (due, site), day in deliveries.items() if site == branch]
        scores.append((waits.count(0), len(waits), -sum(waits)))
    return scores


def _evaluate(account: Account, terms: Terms, skip: str = "") -> dict[int, str]:
    baseline = _simulate(account, terms, None, skip)
    before = _scores(baseline)
    outcomes: dict[int, str] = {}
    largest = 0
    for lot in account.shipments:
        changed = _simulate(account, terms, lot.sid, skip)
        largest = max(largest, sum(changed.get(k) != baseline.get(k) for k in account.orders))
        after = _scores(changed)
        if after == before:
            decision = "tie"
        elif all(a >= b for a, b in zip(after, before, strict=True)):
            decision = "improve"
        elif all(a <= b for a, b in zip(after, before, strict=True)):
            decision = "worsen"
        else:
            decision = "mixed"
        outcomes[lot.sid] = decision
    if not skip:
        assert largest >= 4 and len(set(outcomes.values())) == 4
    return outcomes


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(395, 403))
def test_replenishment_from_public_evidence(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not w.channel and w.distribution is None
    assert not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    accounts, terms, posted = _read(w, domain, number)
    results = {i: verdict for account in accounts for i, verdict in _evaluate(account, terms).items()}
    assert len(results) == 48 and set(results.values()) == set(w.choices)
    assert results == w.expected
    for skip in ("lead", "returns", "expiry", "backorders", "sharing", "upgrade", "corrections"):
        alternate = posted if skip == "corrections" else terms
        shortcut = {i: verdict for account in accounts for i, verdict in _evaluate(account, alternate, skip).items()}
        assert shortcut != results, skip
    pages = sum(ceil(n / 40) for n in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 3 + len(w.mail) + len(w.chat) + pages + len(results) < 100


@pytest.mark.parametrize("number", (394, 403))
def test_replenishment_range(number: int) -> None:
    with pytest.raises(ValueError, match="Replenishment cases"):
        build(DOMAINS[0], number)


@pytest.mark.parametrize(
    ("domain", "number", "changes", "label"),
    [
        ("developer", 400, {(12, 0): (12, 13), (13, 0): (14, 13)}, "tie"),
        ("ecommerce", 397, {(12, 0): (14, 13), (13, 0): (None, 14)}, "improve"),
    ],
)
def test_replay_branch_examples(
    domain: str, number: int, changes: dict[OrderKey, tuple[int | None, int | None]], label: str
) -> None:
    world = build(domain, number)
    accounts, terms, _ = _read(world, domain, number)
    matches: list[str] = []
    for account in accounts:
        before = _simulate(account, terms, None, "")
        for lot in account.shipments:
            after = _simulate(account, terms, lot.sid, "")
            delta = {k: (before.get(k), after.get(k)) for k in account.orders if before.get(k) != after.get(k)}
            if delta == changes:
                left, right = _scores(before), _scores(after)
                assert left[1] == right[1]
                assert left[0][0] == right[0][0] and left[0][2] == right[0][2]
                assert right[0][1] - left[0][1] == int(label == "improve")
                matches.append(world.expected[lot.sid])
    assert matches and set(matches) == {label}
