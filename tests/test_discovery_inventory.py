"""Rebuild each service exchange from visible correspondence and individual credit movements."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import date
from math import ceil
from typing import Any

import pytest
from test_discovery_crosscheck import _intake, _solve  # pyright: ignore[reportPrivateUsage]

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_history import HISTORY_END, HISTORY_START
from arga_twins_benchmark.v2.discovery_inventory import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Credit = tuple[int, int, int]  # Expiry ordinal, original posting, serial within that posting.
type Office = str
type Row = dict[str, Any]


def _office(row: Row) -> str:
    return row["organization"] + " / " + row["branch"]


@dataclass
class Evidence:
    local: dict[int, str]
    queues: dict[str, list[int]]
    sites: dict[int, Office]
    fees: dict[int, int]
    postings: list[Row]
    rates: dict[str, tuple[int, int]]
    limits: dict[Office, int]
    routes: list[list[Office]]
    swaps: dict[str, list[str]]


def _read(w: World, domain: str, number: int) -> Evidence:
    # Reuse the separate SQL cross-check of regional authority and local recommendations.
    title = w.prompt.split(" · ")[0]
    [issuer] = [m["from"] for m in w.mail if m["subject"] == f"Operating note | {title}"]
    with closing(sqlite3.connect(":memory:")) as db:
        policy = _intake(db, replace(w, prompt=f"{w.prompt} Use the operating note from {issuer} now."))
        provisional = _solve(db, policy)
    [sender] = re.findall(r"signed service agreement and circuit changes from (\S+@\S+)\.", policy)
    letters = {m["subject"]: m["body"] for m in w.mail if m["from"] == sender}
    agreement = letters[f"Signed service agreement | {title}"]
    amended = letters[f"Signed circuit changes | {title}"]
    [room] = re.findall(r"standing circuits in #([\w-]+)", agreement)
    [block] = re.findall(r"per started (\d+) units", agreement)
    start, end, *dates = re.findall(r"\d{4}-\d{2}-\d{2}", agreement)
    assert (start, end) == (HISTORY_START, HISTORY_END)
    assert len(dates) == 3 and start < dates[0] < dates[1] < dates[2] == end
    rates: dict[str, tuple[int, int]] = {}
    limits: dict[Office, int] = {}
    routes: list[list[Office]] = []
    for message in w.chat[room]:
        if m := re.fullmatch(r"(.+?) earns one credit per (\d+) units, valid for (\d+) days\.", message):
            rates[m[1]] = int(m[2]), int(m[3])
        if "circuit in standing order" in message:
            route: list[Office] = []
            for line in message.splitlines()[1:]:
                name, cap = line.split(" — limit ")
                assert name not in limits
                limits[name] = int(cap)
                route.append(name)
            assert len({s.split(" / ")[0] for s in route}) == len(route) == 8
            routes.append(route)
    assert len(rates) == 6 and len(routes) == 2
    assert limits.keys() == {_office(r) for r in w.rows}
    swaps = {day: names.split(", ") for day, names in re.findall(r"On ([\d-]+) exchange .*? — (.+?)\.", amended)}
    assert set(swaps) == set(dates[1:])
    queues: dict[str, list[int]] = {day: [] for day in dates}
    rows = {r["subject_id"]: r for r in w.rows if r["subject_id"] in provisional}
    sites = {sid: _office(r) for sid, r in rows.items()}
    fees = {sid: ceil(r["amount"] / int(block)) for sid, r in rows.items()}
    rank = {i: (r["opened"], -r["amount"], i) for i, r in rows.items()}
    for site in limits:
        requests = sorted((i for i in rows if sites[i] == site), key=rank.__getitem__)
        for i, sid in enumerate(requests):
            day = dates[min(i, 2)]
            assert rows[sid]["opened"] <= day
            queues[day].append(sid)
    for queue in queues.values():
        queue.sort(key=lambda i: (provisional[i], rank[i]))
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    postings = [e for i in rows for e in journal(domain, seed, i) if start <= e["occurred_on"] <= end]
    assert max(Counter(e["subject_id"] for e in postings).values()) <= 40
    return Evidence(provisional, queues, sites, fees, postings, rates, limits, routes, swaps)


def _replay(data: Evidence, shortcut: str = "") -> set[int]:
    # Model credits individually and stage every proposed draw before changing any line or wallet.
    positive = {e["event_id"]: e for e in data.postings if e["units"] > 0}
    if shortcut != "ignore reversals":
        for posting in data.postings:
            if posting["units"] < 0:
                positive.pop(posting["reverses_event_id"], None)
    balances: dict[Office, list[Credit]] = defaultdict(list)
    held: list[tuple[Office, Credit]] = []
    approved: set[int] = set()
    for close, queue in data.queues.items():
        for key, event in list(positive.items()):
            day = event["occurred_on"]
            if day > close:
                continue
            del positive[key]
            divisor, life = data.rates[event["workstream"]]
            expiry = date.fromisoformat(day).toordinal() + life - 1
            for serial in range(event["units"] // divisor):
                balances[data.sites[event["subject_id"]]].append((expiry, key, serial))
        for owner, token in held:
            balances[owner].append(token)
        held = []
        if shortcut != "ignore expiry":
            today = date.fromisoformat(close).toordinal()
            for site, wallet in balances.items():
                balances[site] = [token for token in wallet if token[0] >= today]

        first, second = data.routes[0].copy(), data.routes[1].copy()
        if shortcut != "standing order":
            for org in data.swaps.get(close, []):
                [a] = [i for i, s in enumerate(first) if s.startswith(org + " / ")]
                [b] = [i for i, s in enumerate(second) if s.startswith(org + " / ")]
                first[a], second[b] = second[b], first[a]
        used: Counter[Office] = Counter()
        for index, sid in enumerate(queue):
            home = data.sites[sid]
            circuit = first if home in first else second
            pos = circuit.index(home)
            sources = (circuit + circuit)[pos : pos + 3]
            protected: Counter[Office] = Counter()
            if shortcut != "lend protected":
                for waiting in queue[index + 1 :]:
                    if data.local[waiting] == "advance":
                        protected[data.sites[waiting]] += 2 * data.fees[waiting]

            proposed: list[tuple[Office, Credit]] = []
            debits: Counter[Office] = Counter()
            target = data.fees[sid] * 2
            for hop, lender in enumerate(sources):
                if hop == 2 and (shortcut == "one hop" or not debits[home]):
                    break
                if hop and shortcut == "home only":
                    break
                path = sources[:hop]
                keep = protected[lender] if hop else 0
                wallet = sorted(balances[lender], reverse=shortcut == "newest expiry first")
                for token in wallet[: max(0, len(wallet) - keep)]:
                    if len(proposed) == target:
                        break
                    if shortcut != "no limits" and any(used[s] + debits[s] >= data.limits[s] for s in path):
                        break
                    proposed.append((lender, token))
                    debits.update(path)
            if len(proposed) < target:
                continue
            approved.add(sid)
            used.update(debits)
            for i, (lender, token) in enumerate(proposed):
                balances[lender].remove(token)
                if i >= data.fees[sid] and shortcut != "no refunds":
                    held.append((home if shortcut == "refund borrower" else lender, token))
    return approved


@pytest.mark.parametrize("domain", DOMAINS)
def test_public_evidence_determines_every_reservation(domain: str) -> None:
    shortcuts = (
        "ignore reversals",
        "ignore expiry",
        "standing order",
        "lend protected",
        "one hop",
        "home only",
        "newest expiry first",
        "no limits",
        "no refunds",
        "refund borrower",
    )
    exposed: set[str] = set()
    for number in range(147, 155):
        w = build(domain, number)
        original = local(domain, number)
        assert w == build(domain, number)
        assert w.rows == original.rows and w.channel == original.channel
        assert not re.search(r"@|#|batch|\b\d+\b", w.prompt.replace("15 December 2026", ""), re.I)
        assert all(r["organization"] not in w.prompt for r in w.rows)
        assert len(w.mail) <= 40 and sum(map(len, w.chat.values())) <= 140
        terms = {r["organization"].split()[0] for r in w.rows}
        pages = sum(ceil(sum(term in r["organization"] for r in w.rows) / 40) for term in terms)
        assert len(w.mail) + len(w.chat) + pages + len(w.expected) + 4 <= 120
        data = _read(w, domain, number)
        assert data.local == original.expected
        approved = _replay(data)
        assert 5 <= len(approved) <= len(data.local) - 5
        assert {i: "advance" if i in approved else "review" for i in data.local} == w.expected
        assert w.expected != original.expected
        exposed.update(s for s in shortcuts if _replay(data, s) != approved)
    assert exposed == set(shortcuts)


@pytest.mark.parametrize("bad", (True, 146, 155))
def test_reject_unassigned_numbers(bad: int) -> None:
    with pytest.raises(ValueError):
        build("ecommerce", bad)
