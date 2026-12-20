"""Reconstruct the service calendar and simulate dispatch from the visible maintenance records."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_maintenance import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Asset = tuple[str, str]
type Dates = tuple[int, int]
type Promise = tuple[int, str, str]


class Condition(NamedTuple):
    faults: dict[int, Asset]
    short: set[int]
    turnaround: int


class Book(NamedTuple):
    rank: dict[str, int]
    allowance: dict[str, int]
    life: dict[Asset, int]
    installed: dict[Asset, int]
    spares: dict[Asset, int]
    amendments: dict[Asset, int]
    calendar: dict[Asset, Dates]
    conditions: list[Condition]
    filings: dict[int, tuple[Asset, Dates]]
    technicians: int


def _read(w: World, domain: str, number: int) -> Book:
    title, _ = w.prompt.split(" · 15 December 2026.")
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Preventive review | {title}"]
    [category] = re.findall(r"Take pending (.+?) proposals opened 1 through 12 December 2026 inclusive", policy)
    notes = {m["subject"]: m["body"] for m in w.mail if m["from"] == "fleet.control@northstar.example"}
    manual = notes["Dispatch manual | December"]
    district = 667 <= number <= 674
    local = 643 <= number <= 650 or district
    [first] = re.findall(r"journal from (\d+) through 14 December inclusive", policy)
    assert int(first) == (8 if local else 1)
    [(normal, short)] = re.findall(r"three days and (\w+) technicians.*reduces the team to (\w+) only", manual)
    assert (normal, short) == (("two", "one") if local else ("three", "two"))
    technicians = {"two": 2, "three": 3}[normal]
    for clause in (
        "first workstream supplies the interval and the last supplies the module",
        "opening",
        "Replace both preventive dates",
        "current plan",
        "two independent promises",
        "two consecutive closed days",
        "even at other branches",
        "first matching verdict",
        "any loss under normal service, even with gains",
        "both losses and gains, even across different conditions",
    ):
        assert clause in policy
    for clause in (
        "16 to 30 December inclusive",
        "own local spare",
        "installed module before dispatch",
        "one technician for the day",
        "failed modules, then working modules scheduled for today",
        "longer consecutive closure through yesterday first, then lower branch rank, then power before control",
        "Missed preventive dates lapse",
        "spare at its existing age",
        "at age zero",
        "On closed days neither ages",
    ):
        assert clause in manual
    desk, codes, workshop, drills = dict.fromkeys(re.findall(r"#([\w-]+)", policy))
    rank: dict[str, int] = {}
    allowance: dict[str, int] = {}
    scope: set[tuple[str, str, str]] = set()
    for line in w.chat[desk]:
        [(firm, site, owner, order, days)] = re.findall(
            r"^(.+?) / (.+?) / (.+?) — rank (\d+), allowance (\d+) days\.$", line
        )
        rank[site] = int(order)
        allowance[site] = int(days)
        scope.add((firm, site, owner))
    assert len(rank) == len(scope) == (5 if district else 6 if local else 8)
    assert set(rank.values()) == set(range(1, len(rank) + 1))
    rules: dict[str, tuple[str, int]] = {}
    for line in w.chat[codes]:
        [(stream, kind, gap)] = re.findall(r"^(.+?) — (power|control), interval (\d+) days\.$", line)
        rules[stream] = (kind, int(gap))
    assert len(rules) == 6

    life: dict[Asset, int] = {}
    installed: dict[Asset, int] = {}
    spares: dict[Asset, int] = {}
    calendar: dict[Asset, Dates] = {}
    for line in w.chat[workshop]:
        pattern = (
            r"^(.+?) / (power|control) — installed (\d+), spare (\d+), limit (\d+)\. "
            r"Preventive dates (\d+) and (\d+) December\.$"
        )
        [(site, kind, active, spare, limit, a, b)] = re.findall(pattern, line)
        asset = (site, kind)
        life[asset] = int(limit)
        installed[asset] = int(active)
        spares[asset] = int(spare)
        calendar[asset] = (int(a), int(b))
        assert 16 <= int(a) < int(b) <= 30 and max(installed[asset], spares[asset]) < life[asset]
    assert len(w.chat[workshop]) == 2 * len(rank)
    assert set(life) == {(site, kind) for site in rank for kind in ("power", "control")}
    amendments: dict[Asset, int] = {}
    pattern = r"^(.+?) / (power|control) — spare (\d+)\.$"
    for site, kind, age in re.findall(pattern, notes["Signed spare age corrections | December"], re.M):
        asset = (site, kind)
        assert int(age) != spares[asset] and int(age) < life[asset]
        amendments[asset] = int(age)
    assert len(amendments) == (3 if local else 5)
    conditions = [Condition({}, set(), 3)]
    for line in w.chat[drills]:
        pattern = (
            r"^Faults (.+?) / (power|control) on (\d+) and (.+?) / (power|control) on (\d+)\. "
            r"Short team on (\d+) and (\d+)\. Turnaround (\d+) days\.$"
        )
        [(one, m, d, two, n, e, u, v, delay)] = re.findall(pattern, line)
        faults = {int(d): (one, m), int(e): (two, n)}
        assert len(faults) == 2 and set(faults.values()) < set(life)
        conditions.append(Condition(faults, {int(u), int(v)}, int(delay)))
    assert len(conditions) == (4 if local else 7)

    filings: dict[int, tuple[Asset, Dates]] = {}
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    journal_start = f"2026-12-{int(first):02d}"
    for r in w.rows:
        if (
            r["state"] != "pending"
            or r["category"] != category
            or (r["organization"], r["branch"], r["owner"]) not in scope
        ):
            continue
        if not "2026-12-01" <= r["opened"] <= "2026-12-12":
            continue
        sid = r["subject_id"]
        entries = [e for e in journal(domain, seed, sid) if journal_start <= e["occurred_on"] <= "2026-12-14"]
        assert 0 < len(entries) <= 40
        valid = {e["event_id"]: (e["occurred_on"], e["event_id"], e["workstream"]) for e in entries if e["units"] > 0}
        for e in entries:
            if e["units"] < 0:
                valid.pop(e["reverses_event_id"], None)
        gap = rules[min(valid.values())[2]][1]
        asset = (r["branch"], rules[max(valid.values())[2]][0])
        dates = (r["amount"], r["amount"] + gap)
        assert 16 <= dates[0] < dates[1] <= 30 and dates != calendar[asset]
        filings[sid] = (asset, dates)
    assert len(filings) == len(set(filings.values())) == (15 if district else 30 if local else 80)
    assert Counter(a[0] for a, _ in filings.values()) == dict.fromkeys(rank, 3 if district else 5 if local else 10)
    return Book(rank, allowance, life, installed, spares, amendments, calendar, conditions, filings, technicians)


def _breaches(book: Book, dates: dict[Asset, Dates], spare_ages: dict[Asset, int]) -> set[Promise]:
    scheduled: dict[int, set[Asset]] = defaultdict(set)
    for asset, visits in dates.items():
        for day in visits:
            scheduled[day].add(asset)
    failures: set[Promise] = set()
    for trial, condition in enumerate(book.conditions):
        # Model remaining service life and actual workshop return events.
        running = {a: life - book.installed[a] for a, life in book.life.items()}
        stores = {a: life - spare_ages[a] for a, life in book.life.items()}
        returns: dict[int, list[Asset]] = defaultdict(list)
        outages: dict[str, list[int]] = {site: [] for site in book.rank}
        last_open = dict.fromkeys(book.rank, 15)
        for day in range(16, 31):
            for a in returns[day]:
                stores[a] = book.life[a]
            if day in condition.faults:
                running[condition.faults[day]] = 0
            dead = {a for a, remaining in running.items() if not remaining}
            for _ in range(book.technicians - 1 if day in condition.short else book.technicians):
                eligible = (dead | scheduled[day]) & stores.keys()
                if not eligible:
                    break
                # An earlier last opening gives a longer closure streak.
                chosen = min(eligible, key=lambda a: (a not in dead, last_open[a[0]], book.rank[a[0]], a[1] != "power"))
                running[chosen] = stores.pop(chosen)
                returns[day + condition.turnaround].append(chosen)
            for site in book.rank:
                p = site, "power"
                c = site, "control"
                if running[p] and running[c]:
                    running[p] -= 1
                    running[c] -= 1
                    last_open[site] = day
                else:
                    outages[site].append(day)
        for site, closed in outages.items():
            if len(closed) > book.allowance[site]:
                failures.add((trial, site, "total"))
            if any(day - 1 in closed for day in closed):
                failures.add((trial, site, "consecutive"))
    return failures


def _solve(book: Book, spares: dict[Asset, int]) -> tuple[dict[int, str], int, int, int, int]:
    reference = _breaches(book, book.calendar, spares)
    remote = reversals = precedence = opposed = 0
    decisions: dict[int, str] = {}
    for sid, (asset, visits) in book.filings.items():
        trial = _breaches(book, book.calendar | {asset: visits}, spares)
        gains = reference - trial
        losses = trial - reference
        remote += any(s != asset[0] for _, s, _ in gains | losses)
        reversals += bool({(s, p) for _, s, p in gains} & {(s, p) for _, s, p in losses})
        if any(t == 0 for t, _, _ in losses):
            decisions[sid] = "regression"
            precedence += bool(gains)
        elif losses:
            decisions[sid] = "tradeoff" if gains else "risk"
            # Match the same branch promise won and lost across distinct non-normal conditions.
            opposed += bool({(s, p) for t, s, p in gains if t} & {(s, p) for t, s, p in losses if t})
        elif any(t == 0 for t, _, _ in gains):
            decisions[sid] = "restore"
        else:
            decisions[sid] = "strengthen" if gains else "steady"
    return decisions, remote, reversals, precedence, opposed


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(579, 587), *range(627, 635), *range(643, 651), *range(667, 675)])
def test_preventive_service(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"\d|#|batch|@", w.prompt.replace("15 December 2026", ""), re.I)
    assert not w.channel and w.distribution is None
    district = 667 <= number <= 674
    local = 643 <= number <= 650 or district
    assert len(w.rows) == len({r["subject_id"] for r in w.rows}) == (33 if district else 78 if local else 176)
    book = _read(w, domain, number)
    answers, remote, reversals, precedence, opposed = _solve(book, book.spares | book.amendments)
    assert answers == w.expected
    counts = Counter(answers.values())
    assert set(counts) == set(w.choices) and precedence > 0
    if district:
        assert max(counts.values()) <= 8 and remote >= 4 and opposed >= 1
        assert (1 + len(answers)) * len(book.conditions) == 64
    elif local:
        assert max(counts.values()) <= 16 and remote >= 8 and reversals >= 2
        assert (1 + len(answers)) * len(book.conditions) == 124
    else:
        assert min(counts.values()) >= 2 and max(counts.values()) <= 42
        assert remote >= 25 and reversals >= 7
    stale, *_ = _solve(book, book.spares)
    assert sum(stale[sid] != decision for sid, decision in answers.items()) >= (3 if district else 6 if local else 12)
    # Search by each listed firm so ordinary warehouse rows do not crowd the pages.
    firms = {line.split(" / ")[0] for line in w.chat["branch-desk"]}
    assert len(firms) == 4
    pages = sum(ceil(sum(firm in row["organization"] for row in w.rows) / 40) for firm in firms)
    assert 2 + len(w.chat) + len(w.mail) + pages + len(answers) + 1 <= (31 if district else 48 if local else 100)


@pytest.mark.parametrize(
    "domain,number",
    [
        ("marketing", 578),
        ("developer", 587),
        ("unknown", 579),
        ("marketing", 642),
        ("it_support", 651),
        ("ecommerce", 666),
        ("it_support", 675),
    ],
)
def test_invalid_maintenance_case(domain: str, number: int) -> None:
    with pytest.raises(ValueError, match="Unknown maintenance review"):
        build(domain, number)
