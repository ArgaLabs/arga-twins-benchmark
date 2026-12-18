"""Independently enumerate integer survey tables and every candidate visible layout."""

from __future__ import annotations

import re
from collections import Counter
from functools import cache
from itertools import combinations, product
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_suppression import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Cell(NamedTuple):
    sid: int
    amount: int
    priority: tuple[str, int, int]
    primary: bool


class Table(NamedTuple):
    cells: tuple[Cell, ...]
    companies: tuple[int, int]
    branches: tuple[int, int, int]
    mobile: tuple[int, int]


class Publication(NamedTuple):
    weeks: tuple[Table, ...]
    mobile_total: int


def _read(w: World, domain: str, number: int) -> list[Publication]:
    title = w.prompt.split(" · ")[0]
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Release review | {title}"]
    [signer] = re.findall(r"route corrections from (\S+@\w+\.\w+)\.", policy)
    [memo] = [m["body"] for m in w.mail if m["subject"] == "Signed route corrections" and m["from"] == signer]
    directory, disclosures, drafts = re.findall(r"#([\w-]+)", policy)
    category, first, last = re.findall(r"pending (.+?) records opened ([\d-]+) or ([\d-]+)", policy)[0]
    start, end = re.findall(r"journal from ([\d-]+) through ([\d-]+)", policy)[0]
    [special] = re.findall(r"latest review came from (.+?), which", policy)
    assert "integer from zero through eight" in policy
    assert "exactly one lower" in policy and "exactly one higher" in policy
    assert "first difference" in policy and "leaving that cell visible" in policy

    route = r"^(\w+) / ([\d-]+) — first company at (\w+), second at (\w+)\.$"
    posted = {(k, week): (a, b) for k, week, a, b in re.findall(route, "\n".join(w.chat[drafts]), re.M)}
    corrected = {(k, week): (a, b) for k, week, a, b in re.findall(route, memo, re.M)}
    assert len(posted) == 8 and len(corrected) == 4 and corrected.keys() < posted.keys()
    assert all(posted[key] != value for key, value in corrected.items())
    posted.update(corrected)
    margins = "\n".join(w.chat[disclosures])
    sites = ("Central", "Landing", "Station")
    books: list[Publication] = []
    for line in w.chat[directory]:
        book, a, b, owner = re.findall(r"^(\w+) — (.+?) / (.+?)\. Editor (.+?)\.$", line)[0]
        [mobile] = re.findall(rf"^{book} — mobile desk total across both weeks (\d+)\.$", margins, re.M)
        weeks: list[Table] = []
        for week in (first, last):
            amounts = re.findall(
                rf"^{book} / {week} — company totals (\d+) and (\d+)\. Central (\d+), Landing (\d+), Station (\d+)\.$",
                margins,
                re.M,
            )
            [figures] = amounts
            x, y, central, landing, station = map(int, figures)
            cells: list[Cell] = []
            for firm, site in product((a, b), sites):
                [row] = [
                    r
                    for r in w.rows
                    if r["organization"] == firm
                    and r["owner"] == owner
                    and r["branch"] == site
                    and r["opened"] == week
                    and r["category"] == category
                    and r["state"] == "pending"
                ]
                sid = row["subject_id"]
                seed = 210000 + DOMAINS.index(domain) * 10000 + number
                events = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
                assert len(events) <= 40
                active = {e["event_id"]: e for e in events if e["units"] > 0}
                for event in events:
                    if event["units"] < 0:
                        active.pop(event["reverses_event_id"], None)
                latest = max(active.values(), key=lambda e: (e["occurred_on"], e["event_id"]), default=None)
                priority = (latest["occurred_on"], latest["event_id"], -sid) if latest else ("", 0, -sid)
                private = row["amount"] == 1 or (latest is not None and latest["workstream"] == special)
                cells.append(Cell(sid, row["amount"], priority, private))
            u, v = posted[book, week]
            weeks.append(Table(tuple(cells), (x, y), (central, landing, station), (sites.index(u), 3 + sites.index(v))))
        assert sum(t.cells[i].amount for t in weeks for i in t.mobile) == int(mobile)
        books.append(Publication(tuple(weeks), int(mobile)))
    assert len(books) == 4
    return books


def _tables(table: Table, maximum: int) -> list[tuple[int, ...]]:
    # Enumerate absolute cell counts from the published margins. The lower
    # company row follows from the three branch totals.
    result: list[tuple[int, ...]] = []
    for row in product(range(maximum + 1), repeat=3):
        if sum(row) != table.companies[0]:
            continue
        other = tuple(total - n for n, total in zip(row, table.branches, strict=True))
        if sum(other) == table.companies[1] and min(other) >= 0 and max(other) <= maximum:
            result.append(row + other)
    assert tuple(c.amount for c in table.cells) in result
    return result


def _best(book: Publication, *, maximum: int = 8, linked: bool = True) -> list[frozenset[int]]:
    possible = [_tables(t, maximum) for t in book.weeks]
    cells = [c for t in book.weeks for c in t.cells]
    optional = sorted((c for c in cells if not c.primary), key=lambda c: c.priority, reverse=True)
    required = {(c.sid, c.amount + d) for c in cells if c.primary for d in (-1, 1)}

    @cache
    def alternatives(week: int, visible: tuple[int, ...]) -> dict[int, set[tuple[int, int]]]:
        # For each possible partial mobile total, collect the individual
        # protected values a reader can still obtain without changing a visible count.
        t = book.weeks[week]
        by_mobile: dict[int, set[tuple[int, int]]] = {}
        for assignment in possible[week]:
            if all(t.cells[i].amount == assignment[i] for i in visible):
                subtotal = sum(assignment[i] for i in t.mobile) if linked else 0
                by_mobile.setdefault(subtotal, set()).update(
                    (c.sid, value) for c, value in zip(t.cells, assignment, strict=True) if c.primary
                )
        return by_mobile

    target = book.mobile_total if linked else 0
    for size in range(len(optional), -1, -1):
        valid: list[frozenset[int]] = []
        for chosen in combinations(optional, size):
            visible = frozenset(c.sid for c in chosen)
            a, b = (
                alternatives(k, tuple(i for i, c in enumerate(t.cells) if c.sid in visible))
                for k, t in enumerate(book.weeks)
            )
            reachable: set[tuple[int, int]] = set()
            for subtotal in a:
                if target - subtotal in b:
                    reachable.update(a[subtotal], b[target - subtotal])
            if required <= reachable:
                valid.append(visible)
        if valid:
            return valid
    raise AssertionError("Unsafe even with complete suppression")


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(355, 363))
def test_publication_from_public_evidence(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not w.channel and w.distribution is None
    assert not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    results: dict[int, str] = {}
    tie = bound = linked = False
    for book in _read(w, domain, number):
        solutions = _best(book)
        shown = solutions[0]
        tie |= len(solutions) > 1
        bound |= _best(book, maximum=16)[0] != shown
        linked |= len(_best(book, linked=False)[0]) > len(shown)
        for week in book.weeks:
            for cell in week.cells:
                assert cell.sid not in results
                results[cell.sid] = "visible" if cell.sid in shown else "primary" if cell.primary else "secondary"
    assert tie and bound and linked
    assert len(results) == 48 and set(results.values()) == set(w.choices)
    assert results == w.expected
    pages = sum(ceil(n / 40) for n in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 3 + len(w.mail) + len(w.chat) + pages + len(results) < 100


@pytest.mark.parametrize("number", (354, 363))
def test_disclosure_range(number: int) -> None:
    with pytest.raises(ValueError, match="Suppression cases"):
        build(DOMAINS[0], number)
