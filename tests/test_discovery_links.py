"""Recover broken links without using planted answers or the generator's matching algorithm."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date
from itertools import combinations, permutations
from typing import Any, NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_links import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Site = tuple[str, str]
type Rows = dict[int, dict[str, Any]]
type Assignment = dict[int, int]


class Ledger(NamedTuple):
    outgoing: Rows
    incoming: Rows
    offices: dict[Site, str]
    totals: dict[Site, int]
    neighbors: dict[tuple[str, str], dict[str, int]]
    choices: dict[int, set[int]]


def _parse(w: World, domain: str, number: int) -> Ledger:
    title = w.prompt.split(" · ")[0]
    mail = {(m["from"], m["subject"]): m["body"] for m in w.mail}
    rules = mail["records@northstar.example", f"Signed instructions | {title}"]
    [outgoing] = re.findall(r"Sources are pending (.+?) records opened 1 through 10 December 2026", rules)
    [incoming] = re.findall(r"Receipts are filed (.+?) records opened 7 through 10 December 2026", rules)
    assert "every receipt must be used exactly once" in rules and "larger event ID" in rules
    [start, end] = re.findall(r"\d{4}-\d\d-\d\d", rules)
    assert (start, end) == ("2026-11-24", "2026-12-14")
    offices: dict[Site, str] = {}
    for post in w.chat["dispatch-directory"]:
        [(firm, branch, alias)] = re.findall(r"^(.+) / (.+) — (.+)$", post)
        offices[firm, branch] = alias
    corrections = mail["routing@northstar.example", "Signed routing corrections"]
    changes = re.findall(r"^(.+) / (.+) now goes to (.+)\.$", corrections, re.M)
    assert len(changes) == 6
    for firm, branch, alias in changes:
        assert offices[firm, branch] != alias
        offices[firm, branch] = alias
    receiving = {
        (firm, branch): alias
        for post in w.chat["intake-directory"]
        for alias, firm, branch in re.findall(r"^(.+) — (.+) / (.+)$", post)
    }
    assert set(receiving.values()) == set(offices.values()) and len(receiving) == 6
    terms = {
        stream: (int(days), int(missing))
        for post in w.chat["acceptance-terms"]
        for stream, days, missing in re.findall(r"^(.+) — up to (\d+) days later and up to (\d+) missing\.$", post)
    }
    assert len(terms) == 7
    controls = mail["reconciliation@northstar.example", "Signed control totals"]
    assert "raw receipt amounts" in controls and "owner on the source" in controls
    totals = {
        (firm, branch): int(n)
        for post in w.chat["dispatch-controls"]
        for firm, branch, n in re.findall(r"^(.+) / (.+) — (\d+) received\.$", post)
    }
    assert totals.keys() == offices.keys()
    neighbors: dict[tuple[str, str], dict[str, int]] = {}
    for post in w.chat["joint-controls"]:
        names, sums = post.removesuffix(".").split(" — ")
        a, b = names.split(" + ")
        neighbors[a, b] = {text.rsplit(" ", 1)[0]: int(text.rsplit(" ", 1)[1]) for text in sums.split(", ")}
    assert len(neighbors) == 5

    sources: Rows = {}
    receipts: Rows = {}
    for r in w.rows:
        key = r["organization"], r["branch"]
        if r["category"] == outgoing and r["state"] == "pending" and key in offices:
            if "2026-12-01" <= r["opened"] <= "2026-12-10":
                sources[r["subject_id"]] = r
        if r["category"] == incoming and r["state"] == "filed" and key in receiving:
            if "2026-12-07" <= r["opened"] <= "2026-12-10":
                receipts[r["subject_id"]] = r
    assert len(sources) == len(receipts) == 72 and not sources.keys() & receipts.keys()

    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    choices: dict[int, set[int]] = {}
    for sid, source in sources.items():
        events = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert len(events) <= 40
        live = {e["event_id"]: e for e in events if e["units"] > 0}
        for e in events:
            if e["units"] < 0:
                live.pop(e["reverses_event_id"], None)
        stream = "No activity"
        if live:
            stream = max(live.values(), key=lambda e: (e["occurred_on"], e["event_id"]))["workstream"]
        lag, loss = terms[stream]
        office = offices[source["organization"], source["branch"]]
        choices[sid] = {
            tid
            for tid, target in receipts.items()
            if receiving[target["organization"], target["branch"]] == office
            and 0 <= (date.fromisoformat(target["opened"]) - date.fromisoformat(source["opened"])).days <= lag
            and 0 <= source["amount"] - target["amount"] <= loss
        }
    return Ledger(sources, receipts, offices, totals, neighbors, choices)


class Solution(NamedTuple):
    links: Assignment
    accepted: Counter[str]


def _local(book: Ledger, office: str) -> list[Solution]:
    groups: dict[Site, list[int]] = defaultdict(list)
    for sid, source in book.outgoing.items():
        site = source["organization"], source["branch"]
        if book.offices[site] == office:
            groups[site].append(sid)
    available = {t for group in groups.values() for s in group for t in book.choices[s]}
    assert len(available) == 12
    # Work backwards from the receipt totals. First find subsets of
    # receipts with the right sum, then assign those to individual sources.
    plans = [Solution({}, Counter())]
    for site, group in groups.items():
        next_plans: list[Solution] = []
        for subset in combinations(available, len(group)):
            if sum(book.incoming[t]["amount"] for t in subset) != book.totals[site]:
                continue
            for perm in permutations(subset):
                links = dict(zip(group, perm, strict=True))
                if any(t not in book.choices[s] for s, t in links.items()):
                    continue
                totals = Counter[str]()
                for source, receipt in links.items():
                    totals[book.outgoing[source]["owner"]] += book.incoming[receipt]["amount"]
                for previous, accepted in plans:
                    if set(previous.values()).isdisjoint(subset):
                        next_plans.append(Solution(previous | links, accepted + totals))
        plans = next_plans
    return plans


def _resolve(book: Ledger) -> Assignment:
    candidates = {office: _local(book, office) for office in sorted(set(book.offices.values()))}
    assert min(map(len, candidates.values())) >= 4
    # Remove a local assignment only when no assignment in its neighboring
    # office could coexist with it. Singleton domains prove global uniqueness.
    changed = True
    while changed:
        changed = False
        for (a, b), sums in book.neighbors.items():
            for left, right in ((a, b), (b, a)):
                possible = {tuple(c.accepted[k] for k in sums) for c in candidates[right]}
                valid = [c for c in candidates[left] if tuple(n - c.accepted[k] for k, n in sums.items()) in possible]
                assert valid
                if len(valid) < len(candidates[left]):
                    candidates[left] = valid
                    changed = True
    assert all(len(options) == 1 for options in candidates.values())
    return {s: t for [solution] in candidates.values() for s, t in solution.links.items()}


def _alternative_without_limits(book: Ledger, links: Assignment) -> bool:
    # Exchanging two preparers' receipts within each of several sites
    # preserves both control sheets if their subtotals across those sites
    # agree. The journal limits must rule out at least one resulting link.
    sites: dict[Site, dict[str, int]] = defaultdict(dict)
    for sid, row in book.outgoing.items():
        sites[row["organization"], row["branch"]][row["owner"]] = sid
    for office in set(book.offices.values()):
        local = [row for site, row in sites.items() if book.offices[site] == office]
        for a, b in combinations(local[0], 2):
            for n in range(2, len(local) + 1):
                for group in combinations(local, n):
                    first = sum(book.incoming[links[r[a]]]["amount"] for r in group)
                    second = sum(book.incoming[links[r[b]]]["amount"] for r in group)
                    if first == second:
                        return any(
                            links[r[a]] not in book.choices[r[b]] or links[r[b]] not in book.choices[r[a]]
                            for r in group
                        )
    return False


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(331, 339))
def test_signed_reconciliation(domain: str, number: int) -> None:
    w = build(domain, number)
    assert w.choices == ("link",) and w.distribution is None
    assert not re.search(r"[#@\d]|batch", w.prompt.replace("15 December 2026", ""))
    assert not any(r["organization"] in w.prompt for r in w.rows)
    assert len(w.rows) == len({r["subject_id"] for r in w.rows})
    book = _parse(replace(w, expected={}), domain, number)
    assert min(map(len, book.choices.values())) >= 2
    assert all(sum(t in options for options in book.choices.values()) >= 2 for t in book.incoming)
    links = _resolve(book)
    assert _alternative_without_limits(book, links)
    assert links.keys() == book.outgoing.keys()
    assert set(links.values()) == book.incoming.keys()
    assert w.expected == {k: str(v) for k, v in links.items()}
    pages = Counter(r["organization"].split()[0] for r in w.rows)
    searches = sum((n + 39) // 40 for n in pages.values())
    assert 3 + len(w.mail) + len(w.chat) + len(links) + searches < 110


@pytest.mark.parametrize("number", [330, 339, True])
def test_link_range(number: int) -> None:
    with pytest.raises(ValueError, match="Broken links"):
        build("developer", number)
