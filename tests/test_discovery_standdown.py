"""Independent duty scheduler derived from the register and the signed operating terms."""

from __future__ import annotations

import re
from collections import Counter
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_standdown import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Member(NamedTuple):
    rank: int
    site: int
    core: str


class Post(NamedTuple):
    member: Member
    extended: bool
    qualifications: dict[str, int]


class Request(NamedTuple):
    due: int
    tier: int
    date: int
    site: int
    order: int
    skill: str
    follow: str


type Contract = dict[int, dict[int, Post]]
type Book = dict[int, list[Request]]


def _workbook(lines: list[str], sites: dict[str, int], last: int) -> Book:
    demands: Book = {}
    for message in lines:
        day, *rows = message.splitlines()
        date = int(day.split()[0])
        requests: list[Request] = []
        assert len(rows) == 3
        for row in rows:
            name, entries = row.removesuffix(".").split(" — ")
            for seq, item in enumerate(entries.split(", ")):
                style, skills = item.split(" ", 1)
                assert style in {"Urgent", "Standard", "Paired"}
                skill, _, extra = skills.partition(" then ")
                assert bool(extra) == (style == "Paired")
                deadline = date if style == "Urgent" else date + 1
                assert deadline + bool(extra) <= last
                requests.append(Request(deadline, 0 if style == "Urgent" else 2, date, sites[name], seq, skill, extra))
        demands[date] = requests
    assert set(demands) == set(range(15, last + 1))
    return demands


def _read(w: World, domain: str, number: int) -> tuple[Book, list[Contract]]:
    title = w.prompt.partition(" · 15 December 2026.")[0]
    [policy] = [m["body"] for m in w.mail if m["subject"] == "Day-off review | " + title]
    [(category, date_str)] = re.findall(
        r"Review each pending (.+?) booking opened 1 through (\d+) December 2026 inclusive", policy
    )
    count = int(date_str)
    assert count == (6 if number >= 715 else 7 if number >= 659 else 14)
    [sender] = re.findall(r"signed dispatch manual from (\S+)\.", policy)
    [manual] = [m["body"] for m in w.mail if m["subject"] == "Signed dispatch manual" and m["from"] == sender]
    assert f"Signed dispatch manual for 15 through {14 + count} December inclusive" in manual
    if count == 6:
        assert "one booking a day from its part-time team" in policy
        assert "In each of the two scenarios" in policy
        assert "Treat all six days as one service week" in manual
    elif count == 7:
        assert "Civic Park supplies one per day" in policy
        assert "fortnight" not in policy and "fortnight" not in w.prompt
        assert "22nd" not in manual
    else:
        assert "Keep rest restrictions and queued work" in manual
    [(start, end)] = re.findall(r"activity from (\S+) through (\S+) inclusive", policy)
    for detail in (
        "Duty is fourteen days after opening",
        "order at fixed ranks 1, 2 and 3",
        "permanent skill (rank 1)",
        "cancel just that booking, including any substitute",
        "Total each metric across all branches",
        "Use the first applicable decision",
    ):
        assert detail in policy
    for detail in (
        "morning after actual first service",
        "two days after original arrival",
        "even if they skipped regular work",
        "An evening assignment rules out the next morning",
        "40 regular hours, eight evening hours and 44 hours combined"
        if count > 6
        else "24 regular hours, eight evening hours and 28 hours combined",
        "Evening covers only stages and single jobs due that day",
        "second stages before other nonurgent work",
        "The evening shuttle permits a fresh choice",
    ):
        assert detail in manual
    directory, sickness = re.findall(r"#([\w-]+)", policy)
    book, first, second = re.findall(r"#([\w-]+)", manual)
    assert first == second == directory
    staff: dict[str, Member] = {}
    offices: set[tuple[str, str, str]] = set()
    sites: dict[str, int] = {}
    for line in w.chat[directory]:
        [entry] = re.findall(r"^Seniority (\d+) — (.+?) / (.+?) / (.+?) \(priority (\d+)\) / (.+?)\.$", line)
        rank, name, firm, site, index, core = entry
        offices.add((name, firm, site))
        sites[site] = int(index)
        staff[name] = Member(int(rank), int(index), core)
    assert {m.rank for m in staff.values()} == set(range(1, 7 if count == 6 else 10))
    assert set(sites.values()) == {1, 2, 3}
    demand = _workbook(w.chat[book], sites, 14 + count)
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    scheduled: Contract = {day: {} for day in demand}
    handovers: dict[int, str] = {}
    cutoff = f"2026-12-{count:02d}"
    for row in w.rows:
        owner = row["owner"]
        if (owner, row["organization"], row["branch"]) not in offices:
            continue
        if (row["state"], row["category"]) != ("pending", category) or not "2026-12-01" <= row["opened"] <= cutoff:
            continue
        sid = row["subject_id"]
        date = 14 + int(row["opened"][-2:])
        posts = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert 1 <= len(posts) <= 40
        originals = {e["event_id"]: e for e in posts if e["units"] > 0}
        for e in posts:
            if e["units"] < 0:
                originals.pop(e["reverses_event_id"], None)
        opening, *_, last = sorted(originals.values(), key=lambda e: (e["occurred_on"], e["event_id"]))
        handovers[sid] = last["workstream"]
        person = staff[owner]
        # Earlier ranks win if multiple endorsements name the same skill.
        skills = {handovers[sid]: 3, opening["workstream"]: 2, person.core: 1}
        scheduled[date][sid] = Post(person, row["amount"] == 12, skills)
    assert (len(handovers), len(w.rows)) == {6: (18, 36), 7: (35, 71), 14: (84, 156)}[count]
    daily_staff = {1: 1, 2: 1, 3: 1} if count == 6 else {1: 2, 2: 2, 3: 1 if count == 7 else 2}
    for roster in scheduled.values():
        assert len({p.member for p in roster.values()}) == sum(daily_staff.values())
        assert Counter(p.member.site for p in roster.values()) == daily_staff
    scenarios = [scheduled]
    for line in w.chat[sickness]:
        revised = {key: daily.copy() for key, daily in scheduled.items()}
        _, *absences = line.splitlines()
        assert len(absences) == count
        for absence in absences:
            [(date_str, out, cover)] = re.findall(r"(\d+) December — (.+?) out, cover (.+?)\.", absence)
            daily = revised[int(date_str)]
            [slot] = [key for key, person in daily.items() if person.member == staff[out]]
            del daily[slot]
            if cover != "none":
                reserve = staff[cover]
                assert reserve not in {p.member for p in daily.values()}
                daily[slot] = Post(reserve, False, {handovers[slot]: 2, reserve.core: 1})
        scenarios.append(revised)
    assert len(scenarios) == (2 if count == 6 else 3)
    return demand, scenarios


class Candidate(NamedTuple):
    visiting: bool
    preference: int
    seniority: int
    slot: int
    evening: bool


type Candidates = dict[int, dict[tuple[int, str], list[Candidate]]]


def _offers(book: Book, duties: Contract) -> Candidates:
    # Compile a separate candidate list for every branch and qualification.
    needs = {(job.site, s) for jobs in book.values() for job in jobs for s in (job.skill, job.follow) if s}
    return {
        day: {
            (site, skill): [
                Candidate(site != post.member.site, post.qualifications[skill], post.member.rank, slot, post.extended)
                for slot, post in roster.items()
                if skill in post.qualifications
            ]
            for site, skill in needs
        }
        for day, roster in duties.items()
    }


class Snapshot(NamedTuple):
    waiting: list[Request]
    closed: set[Request]
    premium: int
    last_night: set[int]
    regular: list[int]
    evenings: list[int]


def _day(
    before: Snapshot,
    day: int,
    book: Book,
    people: Candidates,
    dropped: int,
    compliance: bool,
) -> Snapshot:
    max_regular, max_total = (24, 28) if len(book) == 6 else (40, 44)
    hours = [0] * 10 if day == 22 else before.regular.copy()
    paid = [0] * 10 if day == 22 else before.evenings.copy()
    pending = sorted([*before.waiting, *book[day]])
    completed = before.closed.copy()
    premium = before.premium
    new_orders: list[Request] = []
    locations: dict[int, int] = {}
    late: set[int] = set()
    for time in ("morning", "afternoon", "evening"):
        extra = time == "evening"
        if extra:
            locations.clear()
        busy: set[int] = before.last_night.copy() if compliance and time == "morning" else set()
        for job in pending.copy():
            if extra and day < job.due:
                continue
            ranked: list[tuple[bool, int, int, int]] = []
            for visiting, preference, rank, slot, extended in people[day][job.site, job.skill]:
                if slot == dropped or rank in busy or (extra and not extended):
                    continue
                if rank in locations and locations[rank] != job.site:
                    continue
                total = hours[rank] + paid[rank]
                if compliance and (total >= max_total or (paid[rank] >= 8 if extra else hours[rank] >= max_regular)):
                    continue
                ranked.append((visiting, preference, total, rank))
            if not ranked:
                continue
            worker = min(ranked)[-1]
            busy.add(worker)
            locations[worker] = job.site
            if extra:
                premium += 1
                paid[worker] += 4
                late.add(worker)
            else:
                hours[worker] += 4
            pending.remove(job)
            if job.follow:
                new_orders.append(Request(job.date + 2, 1, job.date, job.site, job.order, job.follow, ""))
            else:
                completed.add(job)
    new_orders.extend(job for job in pending if job.due > day)
    return Snapshot(new_orders, completed, premium, late, hours, paid)


def _replay(book: Book, scenarios: list[Contract], *, compliance: bool = True) -> tuple[dict[int, str], int]:
    # Freeze each morning of the full roster. A cancellation can only change
    # assignments from its own day forward, even across the weekly reset.
    severity = {k: 0 for daily in scenarios[0].values() for k in daily}
    stop = max(book) + 1
    distant = 0
    for plan, roster in enumerate(scenarios):
        people = _offers(book, roster)
        history = {15: Snapshot([], set(), 0, set(), [0] * 10, [0] * 10)}
        for date in range(15, stop):
            history[date + 1] = _day(history[date], date, book, people, 0, compliance)
        normal = history[stop]
        for date, shifts in roster.items():
            for slot, post in shifts.items():
                current = history[date]
                for later in range(date, stop):
                    current = _day(current, later, book, people, slot, compliance)
                added = current.closed - normal.closed
                lost = normal.closed - current.closed
                urgent_delta = sum(req.tier == 0 for req in added) - sum(req.tier == 0 for req in lost)
                if any(r.site != post.member.site and r.date > date for r in (lost | added)):
                    distant += 1
                if current.premium > normal.premium:
                    severity[slot] = max(severity[slot], 1)
                if len(lost) > len(added):
                    severity[slot] = max(severity[slot], 2)
                if urgent_delta < 0:
                    severity[slot] = max(severity[slot], 3 if plan else 4)
    labels = ("approve", "overtime", "replace", "conditional", "decline")
    return {k: labels[v] for k, v in severity.items()}, distant


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(571, 579), *range(619, 627), *range(659, 667), *range(715, 723)])
def test_standdown_from_visible_evidence(domain: str, number: int) -> None:
    w = build(domain, number)
    book, rosters = _read(w, domain, number)
    actual, distant = _replay(book, rosters)
    assert actual == w.expected
    min_spillover, min_count, min_impact, limit = {
        6: (2, 1, 2, 36),
        7: (3, 2, 1, 55),
        14: (1, 3, 14, 120),
    }[len(book)]
    assert distant >= min_spillover
    assert not w.channel and w.distribution is None
    assert set(w.choices) == set(actual.values()) == {"approve", "overtime", "replace", "conditional", "decline"}
    assert min(Counter(actual.values()).values()) >= min_count
    unrestricted, _ = _replay(book, rosters, compliance=False)
    assert sum(actual[k] != v for k, v in unrestricted.items()) >= min_impact
    pages = sum(ceil(n / 40) for n in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert len(actual) + len(w.mail) + len(w.chat) + pages + 3 < limit


@pytest.mark.parametrize(
    ("domain", "number"),
    [
        ("other", 571),
        ("developer", 570),
        ("ecommerce", 579),
        ("crm_outreach", 658),
        ("marketing", 667),
        ("ecommerce", 714),
        ("it_support", 723),
    ],
)
def test_rejects_out_of_scope_standdowns(domain: str, number: int) -> None:
    with pytest.raises(ValueError, match="Stand-down cases"):
        build(domain, number)
