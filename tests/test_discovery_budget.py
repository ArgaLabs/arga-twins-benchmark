"""Read the staffing agreement, reconcile history using SQL and count feasible plans.

The local decisions are verified separately in test_discovery_crosscheck.
This solver enumerates local subsets and counts every feasible combination,
including those dominated by another choice with identical resource costs.
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from functools import cache
from itertools import product
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2 import discovery_budget
from arga_twins_benchmark.v2.discovery_budget import build
from arga_twins_benchmark.v2.discovery_evidence import build as base_world
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

_SCHEMA = """
CREATE TABLE local (sid INTEGER PRIMARY KEY, firm TEXT, branch TEXT, opened TEXT, amount INTEGER, exception INTEGER);
CREATE TABLE log (sid INTEGER, posted TEXT, units INTEGER, event INTEGER PRIMARY KEY, undoes INTEGER, stream TEXT);
CREATE TABLE thresholds (stream TEXT PRIMARY KEY, required INTEGER);
CREATE TABLE roster (firm TEXT, branch TEXT, pair INTEGER, site INTEGER, PRIMARY KEY (firm,branch));
"""

_QUOTE = """
WITH ledger AS (
    SELECT x.sid, count(y.event) AS reversals, count(DISTINCT x.stream) FILTER (WHERE y.event IS NULL) AS streams,
           count(*) FILTER (WHERE y.event IS NULL AND x.units >= t.required) AS credits
    FROM log x JOIN thresholds t USING(stream)
    LEFT JOIN log y ON y.undoes=x.event AND y.posted<=:cutoff
    WHERE x.undoes IS NULL AND x.posted BETWEEN :first AND :last
    GROUP BY x.sid
)
SELECT sid, pair, site, exception,
       max(1, 3+(amount-1)/:rate-coalesce(credits,0)) AS blocks,
       2*exception + coalesce(reversals,0) + max(1, coalesce(streams,0)) AS checks,
       amount + :weight*cast(julianday('2026-12-15')-julianday(opened) AS INTEGER) AS points
FROM local JOIN roster USING(firm,branch) LEFT JOIN ledger USING(sid)
"""


class Item(NamedTuple):
    sid: int
    pair: int
    site: int
    exception: int
    blocks: int
    checks: int
    points: int


class Quote(NamedTuple):
    items: list[Item]
    work: int
    audits: int
    setup: int


def _quote(domain: str, number: int) -> Quote:
    base = base_world(domain, number)
    w = build(domain, number)
    assert w.prompt == base.prompt and w.channel == base.channel and w.rows == base.rows
    assert w.expected.keys() == base.expected.keys()
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Operating note | {w.title}"]
    [sender] = re.findall(r"capacity agreement from (\S+)", policy)
    [terms] = [m["body"] for m in w.mail if m["from"] == sender]
    [channel] = re.findall(r"#([\w-]+)", terms)
    bulletin = "\n".join(w.chat[channel])
    assert "at most three selected requests" in bulletin and "only one of those sites" in bulletin
    assert not re.search(r"batch|subject_id|record number\s*\d", terms + bulletin, re.I)
    [first, last, cutoff] = re.findall(r"\d{4}-\d{2}-\d{2}", terms)
    [rate] = re.findall(r"started (\d+) units", terms)
    [weight] = re.findall(r"plus (\d+) points per waiting day", terms)
    [setup] = re.findall(r"Add (\d+) work block", terms)
    [(work, audits)] = re.findall(r"Final staffing\. We have (\d+) work blocks and (\d+) checks", bulletin)
    streams = re.findall(r"^(.+?) requires (\d+) units\.", terms, re.M)
    pairs = re.findall(r"^(.+?) / (.+?) shares a desk with (.+?) / (.+?)\.", bulletin, re.M)
    assert len(pairs) == 8 and len(streams) == 6
    seed = 200000 + 10000 * (1 + DOMAINS.index(domain)) + number
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(_SCHEMA)
        db.executemany("INSERT INTO thresholds VALUES (?,?)", streams)
        for i, (a, b, c, d) in enumerate(pairs):
            assert a != c
            db.executemany("INSERT INTO roster VALUES (?,?,?,?)", [(a, b, i, 0), (c, d, i, 1)])
        assert set(db.execute("SELECT firm,branch FROM roster")) == {(r["organization"], r["branch"]) for r in w.rows}
        for row in w.rows:
            sid = row["subject_id"]
            if sid not in base.expected:
                continue
            db.execute(
                "INSERT INTO local VALUES (:subject_id,:organization,:branch,:opened,:amount,:exception)",
                {**row, "exception": base.expected[sid] == "review"},
            )
            events = [e for e in journal(domain, seed, sid) if first <= e["occurred_on"] <= cutoff]
            assert len(events) <= 40
            db.executemany(
                "INSERT INTO log VALUES (:subject_id,:occurred_on,:units,:event_id,:reverses_event_id,:workstream)",
                events,
            )
        bind = {"rate": int(rate), "weight": int(weight), "first": first, "last": last, "cutoff": cutoff}
        items = [Item(*row) for row in db.execute(_QUOTE, bind)]
    pages = sum(
        (sum(firm in r["organization"] for r in w.rows) + 39) // 40 for firm in {r["organization"] for r in w.rows}
    )
    assert 4 + len(w.mail) + len(w.chat) + pages + len(items) <= 160
    return Quote(items, int(work), int(audits), int(setup))


def _solve(quote: Quote, *, allow_both: bool = False) -> tuple[set[int], int]:
    ids = sorted((i.sid for i in quote.items), reverse=True)
    groups: list[list[tuple[int, int, int]]] = []
    for pair in sorted({i.pair for i in quote.items}):
        local = [i for i in quote.items if i.pair == pair]
        menu: list[tuple[int, int, int]] = []
        for subset in product((False, True), repeat=len(local)):
            if sum(subset) > 3:
                continue
            chosen = [i for i, take in zip(local, subset, strict=True) if take]
            if not allow_both and len({i.site for i in chosen if i.exception}) > 1:
                continue
            cost = sum(i.blocks for i in chosen) + quote.setup * len({i.site for i in chosen})
            audits = sum(i.checks for i in chosen)
            # At most 37 jobs. Each resource total fits in ten bits and the
            # final bit vector represents the sorted-list tie rule.
            value = sum(i.points for i in chosen) * 64 + len(chosen)
            value = value * 64 - sum(i.exception for i in chosen)
            value = (value * 1024 - cost) * 1024 - audits
            value = (value << len(ids)) + sum(1 << ids.index(i.sid) for i in chosen)
            menu.append((cost, audits, value))
        groups.append(menu)
    groups.sort(key=len, reverse=True)

    @cache
    def best(group: int, work: int, audits: int) -> tuple[int, int]:
        if group == len(groups):
            return 0, 1
        result = ways = 0
        for w, c, v in groups[group]:
            if w <= work and c <= audits:
                subtotal, n = best(group + 1, work - w, audits - c)
                ways += n
                result = max(result, subtotal + v)
        return result, ways

    score, count = best(0, quote.work, quote.audits)
    best.cache_clear()
    return {sid for i, sid in enumerate(ids) if score & (1 << i)}, count


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(27, 35), 999])
def test_two_independent_limits(domain: str, number: int) -> None:
    quote = _quote(domain, number)
    selected, feasible = _solve(quote)
    assert feasible >= 1_000_000
    expected = {r.sid: "advance" if r.sid in selected else "review" for r in quote.items}
    assert build(domain, number).expected == expected
    assert 10 <= len(selected) <= 21


@pytest.mark.parametrize("number", [26, 1000, True])
def test_outside_range(number: int) -> None:
    with pytest.raises(ValueError):
        build("developer", number)


@pytest.mark.parametrize("domain", DOMAINS)
def test_missing_a_resource_or_prior_work_changes_the_plan(domain: str, monkeypatch: pytest.MonkeyPatch) -> None:
    quote = _quote(domain, 27)
    chosen, _ = _solve(quote)
    assert chosen != _solve(quote._replace(work=999))[0]
    assert chosen != _solve(quote._replace(audits=999))[0]
    assert chosen != _solve(quote._replace(setup=0))[0]
    assert chosen & {i.sid for i in quote.items if i.exception}
    assert {i.sid for i in quote.items if not i.exception} - chosen

    def omit(d: str, seed: int, subject: int) -> list[dict[str, object]]:
        return []

    monkeypatch.setattr(discovery_budget, "journal", omit)
    without_journal = build(domain, 27)
    assert {sid for sid, label in without_journal.expected.items() if label == "advance"} != chosen


def test_conflicting_exceptions_cannot_share_a_desk() -> None:
    quote = _quote("ecommerce", 27)
    chosen, _ = _solve(quote)
    relaxed, _ = _solve(quote, allow_both=True)
    assert chosen != relaxed
    conflicts = [i for i in quote.items if i.sid in relaxed and i.exception]
    assert any(a.pair == b.pair and a.site != b.site for a, b in product(conflicts, repeat=2))
