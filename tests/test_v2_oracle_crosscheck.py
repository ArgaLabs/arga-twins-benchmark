"""Independently solve the frozen Scenario files from the evidence provided to agents.

Read the register, operational key, signed policy and superseding dispatch directly.
Enumerate choices within each pool before combining pools. The only shared data
projection is the signed posting stream tested against PostgreSQL in test_v2_history.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Iterator, Mapping
from datetime import date, datetime
from fractions import Fraction
from itertools import combinations, product
from pathlib import Path
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.cases import make_case
from arga_twins_benchmark.v2.history import history_events
from arga_twins_benchmark.v2.history import reversals as reversal_log
from arga_twins_benchmark.v2.oracle import expected

ROOT = Path(__file__).resolve().parents[1] / "benchmark" / "argabench_v2"
ROWS = json.loads((ROOT / "pool.json").read_bytes())["candidates"]

_RATES = {
    "site": r"extra (\d+) for travel",
    "territory": r"counts at (\d+)% rounded down",
    "audience": r"loses (\d+) impact to overlap",
    "service": r"consumes (\d+) extra for integration",
    "depot": r"Deduct (\d+) from total cost once per depot",
}
_RIDERS = (
    "Winter premium",
    "Continuity",
    "Second shift",
    "New intake",
    "Correction review",
    "Consolidation",
    "Retention",
    "Priority review",
    "Travel supplement",
    "Standby",
)


class Item(NamedTuple):
    subject_id: int
    pool: str
    approved: bool
    urgent: bool
    cost: int
    value: int
    linked: int | None


class Choice(NamedTuple):
    ids: frozenset[int]
    urgent: int
    cost: int
    impact: int


class Schedule(NamedTuple):
    ids: tuple[int, ...]
    cost: int
    impact: int
    priority: int
    unmet: bool


def _one(pattern: str, text: str) -> str:
    matches = list(re.finditer(pattern, text))
    assert len(matches) == 1, pattern
    return matches[0][1]


def _choices(items: list[Item], role: str, rate: int, rider: str, impacts: dict[int, int], code: str) -> list[Choice]:
    """Enumerate just one pool, including the option to leave it unserved."""
    options: list[Choice] = []
    for bits in product((False, True), repeat=len(items)):
        selected = [item for item, take in zip(items, bits, strict=True) if take]
        count = len(selected)
        if role == "territory" and count not in (1, 2):
            continue
        if rider == "Continuity" and code in {"A", "C"} and not count:
            continue
        ids = frozenset(item.subject_id for item in selected)
        cost = sum(item.cost for item in selected)
        impact = sum(impacts[i] for i in ids)
        if role == "site" and count:
            cost += rate
        if role == "territory" and count == 2:
            high, low = sorted((impacts[i] for i in ids), reverse=True)
            impact = high + math.floor(low * Fraction(rate, 100))
        if role == "audience" and count > 1:
            cost -= 2 * (count - 1)
        if role == "depot" and count >= 3:
            cost -= rate
        if rider == "Travel supplement":
            cost += 2 * math.comb(count, 2)
        if rider == "Consolidation" and code in {"B", "D"}:
            cost -= count
        options.append(Choice(ids, sum(i.urgent for i in selected), cost, impact))
    return options


def _prior_adjustment(annex: str, domain: str, seed: int, item: int, cutoff: date) -> int:
    start = date.fromisoformat(_one(r"Prior means ([\d-]+)", annex))
    end = date.fromisoformat(_one(r"through ([\d-]+) inclusive", annex))
    charge = int(_one(r"deduct (\d+) per reversed prior activity", annex))
    assert (end - start).days == 89 and "half the item's restated prior volume" in annex
    # Keep multiplicity for same-date, same-quantity postings. Corrections
    # can post outside this interval and still remove an original entry.
    activity = Counter((day, q) for day, q in history_events(domain, seed, item) if start <= day <= end and q > 0)
    cancelled = Counter(
        (day, q) for day, posted, q in reversal_log(domain, seed, item) if start <= day <= end and posted <= cutoff
    )
    assert cancelled <= activity
    return sum(q for _, q in (activity - cancelled).elements()) // 2 - cancelled.total() * charge


def _paired(normal: list[Schedule], reduced: list[Schedule], urgent: set[int], annex: str) -> tuple[Schedule, Schedule]:
    """Reconstruct every possible normal schedule from each fallback by reversing the allowed edits."""
    assert "Reserve five or six items normally." in annex
    assert "exactly one fewer item, including at most one ID outside the normal plan" in annex
    assert "three times normal impact plus twice reduced impact" in annex
    lost = int(_one(r"less (\d+) for each urgent", annex))
    new = int(_one(r"and (\d+) for each new ID", annex))
    # Bit sets keep exact lookup cheap even for thousands of approved sets.
    ids = {i for schedule in normal + reduced for i in schedule.ids}
    tag = {i: 1 << pos for pos, i in enumerate(sorted(ids))}
    urgency = sum(tag[i] for i in urgent & ids)
    lookup = {sum(tag[i] for i in option.ids): option for option in normal}

    def possible_normals(r: Schedule) -> Iterator[tuple[Schedule, int]]:
        present = [tag[i] for i in r.ids]
        mask = sum(present)
        others = [bit for bit in tag.values() if not bit & mask]
        # Reduction removed just one ID.
        for dropped in others:
            if n := lookup.get(mask | dropped):
                yield n, lost * (dropped & urgency).bit_count()
        # Reduction removed two IDs and introduced a different one.
        for x, y in combinations(others, 2):
            removed = x | y
            for added in present:
                if n := lookup.get((mask ^ added) | removed):
                    yield n, new + lost * (removed & urgency).bit_count()

    def ordered_pairs() -> Iterator[tuple[int, int, int, tuple[int, ...], tuple[int, ...], Schedule, Schedule]]:
        for r in reduced:
            for n, fee in possible_normals(r):
                utility = 3 * n.impact + 2 * r.impact - fee
                yield (-min(n.priority, r.priority), -utility, n.cost + r.cost, n.ids, r.ids, n, r)

    *_, normal_winner, reduced_winner = min(ordered_pairs())
    return normal_winner, reduced_winner


def _permissions(memo: str, batch: str, mail: list[dict[str, str]], dispatch: list[str]) -> tuple[set[int], set[int]]:
    """Reconstruct the two rosters solely from messages in scope for the signed policy."""
    issuer = _one(rf"effective notice for exactly {re.escape(batch)} from (\S+@northstar\.example)\.", memo)
    cutoff = datetime.fromisoformat(_one(r"At ([\d-]+ [\d:]+) UTC use the latest", memo))
    notices: dict[datetime, str] = {}
    for letter in mail:
        if letter["from"] != issuer:
            continue
        text = letter["body"]
        stamp = re.search(rf"Effective ([\d-]+ [\d:]+) UTC for {re.escape(batch)}\.", text)
        if stamp and (when := datetime.fromisoformat(stamp[1])) <= cutoff:
            assert when not in notices
            notices[when] = text
    terms = notices[max(notices)]
    grants: dict[str, set[str]] = {}
    for line in terms.splitlines():
        if row := re.fullmatch(r"(\S+) permits (.+)\.", line):
            assert row[1] not in grants
            grants[row[1]] = set(row[2].split(" and "))

    rows: dict[int, str] = {}
    scoped = [text for text in dispatch if f" • {batch} • " in text and "\nID " in text]
    # The ISO timestamp precedes the batch on each message. Apply revisions
    # in chronological order without clearing unmentioned assignments.
    first, correction = sorted(scoped)
    normal = _one(r"Normal uses (\w+)\.", first)
    reduced = _one(r"Reduced uses (\w+)\.", first)
    assert normal != reduced
    for note in (first, correction):
        when = datetime.fromisoformat(_one(r"^Dispatch ([\d-]+ [\d:]+) UTC", note))
        assert when <= cutoff
        for line in note.splitlines()[1:]:
            match = re.fullmatch(r"ID (\d+) uses (\S+)\.", line)
            assert match
            subject = int(match[1])
            assert (subject in rows) == (note == correction)
            rows[subject] = match[2]
    assert set(rows.values()) == set(grants)
    return (
        {sid for sid, ref in rows.items() if normal not in grants[ref]},
        {sid for sid, ref in rows.items() if reduced not in grants[ref]},
    )


def _transferred(
    memo: str,
    batch: str,
    channel: str,
    mail: list[dict[str, str]],
    dispatch: list[str],
) -> dict[int, int]:
    """Reconcile corrected current IDs with the effective per-source historical registers."""
    assert f"transfer roster in #{channel}." in memo
    cutoff = datetime.fromisoformat(_one(rf"For exactly {re.escape(batch)} at ([\d-]+ [\d:]+) UTC,", memo))
    issuer = _one(r"signed transfer lists from (\S+@northstar\.example)\.", memo)
    editions: dict[tuple[str, int], tuple[str, list[str]]] = {}
    for letter in mail:
        if letter["from"] != issuer:
            continue
        heading, *lines = letter["body"].splitlines()
        header = re.fullmatch(
            rf"Batch {re.escape(batch)}\. Source (\w+)\. Issue (\d+)\. Effective ([\d-]+ [\d:]+) UTC\. "
            rf"Signed ([\d-]+ [\d:]+) UTC by {re.escape(issuer)}\. (.+)",
            heading,
        )
        if not header or any(datetime.fromisoformat(header[i]) > cutoff for i in (3, 4)):
            continue
        key = (header[1], int(header[2]))
        assert key not in editions
        editions[key] = header[5], lines

    registers: dict[str, dict[int, int]] = {}
    # Issue order controls, even if a later issue is retroactive.
    for (source, issue), (operation, lines) in sorted(editions.items()):
        if issue == 1 or "replacement" in operation.lower():
            registers[source] = {}
        else:
            assert operation.startswith("Amendment.")
        for line in lines:
            row = re.fullmatch(r"Local (\d+) maps to historical ID (\d+)\.", line)
            assert row
            registers[source][int(row[1])] = int(row[2])

    # Dispatch revisions replace individual current IDs, never whole sources.
    roster: dict[int, tuple[str, int]] = {}
    for text in sorted(dispatch):
        first, *body = text.splitlines()
        stamp = re.match(rf"Dispatch ([\d-]+ [\d:]+) UTC • {re.escape(batch)} • ", first)
        if not stamp or datetime.fromisoformat(stamp[1]) > cutoff:
            continue
        for line in body:
            if row := re.fullmatch(r"Current ID (\d+) uses (\w+) local (\d+)\.", line):
                roster[int(row[1])] = row[2], int(row[3])
    return {sid: registers[source][local] for sid, (source, local) in roster.items()}


def _solve(identifier: str) -> list[tuple[tuple[int, ...], int, int]]:
    scenario = json.loads((ROOT / "scenarios" / f"{identifier}.json").read_bytes())
    seed = scenario["seed_config"]
    batch = _one(r"Own the ([\w-]+) decision", scenario["description"])
    channel = _one(r"latest dispatch bulletin in #([\w-]+)", scenario["description"])
    [memo] = [
        m["body"]
        for m in seed["gmail"]["messages"]
        if m["from"] == "planning@northstar.example" and m["subject"] == f"{batch} allocation • signed"
    ]
    annex = ""
    if "continuity annex" in memo:
        [annex] = [
            m["body"]
            for m in seed["gmail"]["messages"]
            if m["from"] == "planning@northstar.example"
            and m["subject"] == f"{batch} allocation • signed continuity annex"
        ]
        assert f"Continuity annex signed December 14 for {batch}." in annex
    notes = [
        m["text"]
        for ch in seed["slack"]["channels"]
        if ch["name"] == channel
        for m in ch["messages"]
        if m["user"] == "dispatch"
    ]
    [dispatch] = [text for text in notes if f"• {batch} • Revision 3 replaces" in text]
    normal = int(_one(r"Final normal allowance (\d+)", dispatch))
    reduced = int(_one(r"Reduced allowance (\d+)", dispatch))
    hold = int(_one(r"(\d+) is under", dispatch))
    role = _one(r"pool denotes (\w+)", memo)
    rate = int(_one(_RATES[role], memo))
    [rider] = [r for r in _RIDERS if f"{r}." in memo]
    start = date.fromisoformat(_one(r"units from ([\d-]+)", memo))
    end = date.fromisoformat(_one(r"through ([\d-]+) inclusive", memo))
    penalty = int(_one(r"minus (\d+) per reversal", memo))
    urgency = int(_one(r"Additionally add (\d+) if urgent", memo))
    assert "Limit each plan to six items." in memo

    sql = "\n".join(seed["supabase"]["sql"])
    domain, raw_seed = _one(r"'(\w+:\d+):' \|\| subject_id AS key", sql).split(":")
    register = _one(rf"SELECT '{re.escape(batch)}', j\.\*, false FROM jsonb_to_recordset\('([^']+)'", sql)
    items = [Item(**row) for row in json.loads(register)]
    previous = None
    if int(identifier.rsplit("-", 1)[-1]) >= 47:
        assert "signed transfer lists" in memo and "Resource permissions are checked separately" in dispatch
        previous = _transferred(memo, batch, channel, seed["gmail"]["messages"], notes)
        assert previous.keys() == {i.subject_id for i in items}
        assert len(set(previous.values())) == len(items)
        assert previous.keys().isdisjoint(previous.values())
    # Include connections to ineligible endpoints. A linked order can block
    # its eligible partner, and jobs can depend on a frozen prerequisite.
    links = [(i.subject_id, i.linked) for i in items if i.linked is not None]
    active = [i for i in items if i.approved and i.subject_id != hold]
    scores: dict[int, int] = {}
    for item in active:
        value, reversals, trend = item.value, 0, 0
        for day, qty in history_events(domain, int(raw_seed), item.subject_id):
            if start <= day <= end:
                value += qty
                if qty < 0:
                    value -= penalty
                    reversals += 1
                if (day - start).days < 30:
                    trend += qty
                if (end - day).days < 30:
                    trend -= qty
        if item.urgent:
            value += urgency
            if rider == "Winter premium":
                value += int(_one(r"Add (\d+) to each urgent", memo))
        if rider == "Standby" and reversals == 0:
            value += int(_one(r"Award (\d+) extra impact", memo))
        if rider == "Retention" and trend > 0:
            value += int(_one(r"Add (\d+) impact to each", memo))
        if rider == "Correction review" and reversals >= 2:
            value -= int(_one(r"Deduct another (\d+)", memo))
        scores[item.subject_id] = value

    def schedules(impacts: dict[int, int], budget: int, sizes: range) -> list[Schedule]:
        groups = [_choices([i for i in active if i.pool == code], role, rate, rider, impacts, code) for code in "ABCD"]
        options: list[Schedule] = []
        for pools in product(*groups):
            size = sum(len(p.ids) for p in pools)
            if size not in sizes:
                continue
            served = sum(bool(p.ids) for p in pools)
            if (role in {"site", "audience"} and served < 3) or (role in {"service", "depot"} and served > 3):
                continue
            urgent = sum(p.urgent for p in pools)
            if rider == "New intake" and urgent > 2:
                continue
            cost = sum(p.cost for p in pools)
            if size == 6 and rider == "Second shift":
                cost += 4
            if role == "service":
                cost += rate * (served - 1)
            if cost > budget:
                continue
            ids = frozenset[int]().union(*(p.ids for p in pools))
            if role == "service" and any(a in ids and b not in ids for a, b in links):
                continue
            if role == "depot" and any((a in ids) != (b in ids) for a, b in links):
                continue
            shared = sum(a in ids and b in ids for a, b in links)
            if role in {"territory", "site"} and shared:
                continue
            impact = sum(p.impact for p in pools)
            if role == "audience":
                impact -= shared * rate
            primary = min(p.impact for p in pools) if role == "site" else urgent if role == "depot" else 0
            unmet = rider == "Priority review" and not urgent
            if unmet and annex:
                assert "Each plan must include at least one urgent item" in memo
                continue
            options.append(Schedule(tuple(sorted(ids)), cost, impact, primary, unmet))
        return options

    if annex:

        def fallback_options(sources: Mapping[int, int] | None) -> list[Schedule]:
            # The transfer affects only the *origin* of activity in the prior
            # window, including reversals posted later against that activity.
            revised = {
                sid: value
                + _prior_adjustment(annex, domain, int(raw_seed), sid if sources is None else sources[sid], end)
                for sid, value in scores.items()
            }
            return schedules(revised, reduced, range(4, 6))

        normal_options = schedules(scores, normal, range(5, 7))
        reduced_options = fallback_options(previous)
        urgent_ids = {i.subject_id for i in active if i.urgent}
        if "Resource permissions are checked separately" in dispatch:
            assert f"for each plan in #{channel}." in memo
            no_normal, no_reduced = _permissions(memo, batch, seed["gmail"]["messages"], notes)
            allowed_normal = [p for p in normal_options if no_normal.isdisjoint(p.ids)]
            allowed_reduced = [p for p in reduced_options if no_reduced.isdisjoint(p.ids)]
            plans = _paired(allowed_normal, allowed_reduced, urgent_ids, annex)
            # Verify that removing either plan's restriction independently
            # changes the optimum. Both evidence sources should be necessary.
            assert plans != _paired(normal_options, allowed_reduced, urgent_ids, annex)
            assert plans != _paired(allowed_normal, reduced_options, urgent_ids, annex)
            if previous is not None:
                # The reduced plan must introduce exactly one replacement.
                assert len(set(plans[1].ids) - set(plans[0].ids)) == 1
                # Reoptimize with today's IDs for both time periods. The
                # migration must change at least one actual allocation.
                naive = [p for p in fallback_options(None) if no_reduced.isdisjoint(p.ids)]
                alternative = _paired(allowed_normal, naive, urgent_ids, annex)
                assert any(a.ids != b.ids for a, b in zip(plans, alternative, strict=True)), (
                    f"Using current IDs for prior activity does not affect {identifier}"
                )
        else:
            plans = _paired(normal_options, reduced_options, urgent_ids, annex)
    else:
        options = schedules(scores, normal, range(1, 7))

        def choose(budget: int) -> Schedule:
            return min(
                (p for p in options if p.cost <= budget), key=lambda p: (p.unmet, -p.priority, -p.impact, p.cost, p.ids)
            )

        plans = choose(normal), choose(reduced)
    return [(p.ids, p.cost, p.impact) for p in plans]


@pytest.mark.parametrize(("identifier", "domain", "number"), [(r["id"], r["domain"], r["number"]) for r in ROWS])
def test_optima_from_frozen_records(identifier: str, domain: str, number: int) -> None:
    actual = _solve(identifier)
    assert actual == [(p.ids, p.cost, p.impact) for p in expected(make_case(domain, number))]
