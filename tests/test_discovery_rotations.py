"""Solve the published rota using local wall clocks and inverse seat permutations."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_rotations import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Step(NamedTuple):
    at: datetime
    kind: str
    sid: int
    firm: str
    work: str


class Order(NamedTuple):
    city: str
    x: int
    y: int
    first: int
    last: int


@dataclass(frozen=True)
class Review:
    events: list[Step]
    offices: dict[str, tuple[timezone, list[str], list[str]]]
    certified: dict[str, set[str]]
    original: dict[int, Order]
    final: dict[int, Order]


def _read(w: World, domain: str, number: int) -> Review:
    title = w.prompt.split(" · 15 December 2026")[0]
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Signed duty review | {title}"]
    clocks, roster, orders, skills = re.findall(r"#([\w-]+)", policy)
    [category] = re.findall(r"every pending (.+?) opened 3 through 12 December 2026 inclusive", policy)
    [issuer] = re.findall(r"signed corrections from (\S+@\w+\.\w+)\.", policy)
    [corrections] = [
        m["body"]
        for m in w.mail
        if m["from"] == issuer and m["subject"] == "Signed corrections | December seat exchanges"
    ]
    assert "Intake is at 09:00" in policy and "escalations before intakes" in policy
    assert "previous 36 elapsed hours" in policy and "same seat number" in policy
    assert "Intake needs the first" in policy and "Escalation needs the last" in policy
    branches: dict[tuple[str, str], tuple[str, str]] = {}
    for row in w.chat[clocks]:
        [(firm, site, owner, offset)] = re.findall(r"^(.+?) / (.+?) — (.+?) at UTC([+-]\d\d:\d\d)\.$", row)
        branches[firm, site] = (owner, offset)
    first, last = re.findall(r"\d{4}-\d{2}-\d{2}", policy)
    events: list[Step] = []
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    missed: Counter[str] = Counter()
    for r in w.rows:
        firm = r["organization"]
        owner, offset = branches[firm, r["branch"]]
        eligible = {
            "owner": owner == r["owner"],
            "category": r["category"] == category,
            "status": r["state"] == "pending",
            "date": "2026-12-03" <= r["opened"] <= "2026-12-12",
        }
        if not all(eligible.values()):
            [failed] = [k for k, ok in eligible.items() if not ok]
            missed[failed] += 1
            continue
        sid = r["subject_id"]
        journal_page = [e for e in journal(domain, seed, sid) if first <= e["occurred_on"] <= last]
        assert len(journal_page) <= 40
        live: dict[int, str] = {}
        for entry in sorted(journal_page, key=lambda e: (e["occurred_on"], e["event_id"])):
            if entry["units"] > 0:
                live[entry["event_id"]] = entry["workstream"]
            else:
                live.pop(entry["reverses_event_id"], None)
        work = list(live.values()) or [""]
        arrival = datetime.fromisoformat(f"{r['opened']}T09:00{offset}").astimezone(UTC)
        events.append(Step(arrival, "intake", sid, firm, work[0]))
        events.append(Step(arrival + timedelta(minutes=r["amount"]), "escalation", sid, firm, work[-1]))
    assert len(events) == 128 and len(missed) == 4

    certified: dict[str, set[str]] = {}
    for notice in w.chat[skills]:
        name, topics = notice.removesuffix(".").split(" covers ")
        certified[name] = set(topics.split(", "))
    offices: dict[str, tuple[timezone, list[str], list[str]]] = {}
    rota = "\n".join(w.chat[roster])
    assert "08:00 inclusive to 18:00 exclusive" in rota and "first three are on duty" in rota
    pattern = r"^(\w+) UTC([+-]\d+):00\. Odd days — (.+?)\. Even days — (.+?)\.$"
    for city, hours, odd, even in re.findall(pattern, rota, re.M):
        offices[city] = (timezone(timedelta(hours=int(hours))), odd.split(", "), even.split(", "))
    assert len(offices) == 3 and len(certified) == 12
    original: dict[int, Order] = {}
    change = r"^Order (\d+) — (\w+) swaps seats (\d) and (\d) from (\d+) through (\d+) December\.$"
    for key, city, x, y, start, stop in re.findall(change, "\n".join(w.chat[orders]), re.M):
        original[int(key)] = Order(city, int(x), int(y), int(start), int(stop))
    revised = original.copy()
    for key, start, stop in re.findall(r"Order (\d+) — replace dates with (\d+) through (\d+) December", corrections):
        revised[int(key)] = original[int(key)]._replace(first=int(start), last=int(stop))
    for order_number in re.findall(r"Order (\d+) — cancelled in full", corrections):
        del revised[int(order_number)]
    assert len(original) == 12 and len(revised) == 9
    assert sum(original[key] != revised[key] for key in revised) == 3
    return Review(sorted(events), offices, certified, original, revised)


def _duty(review: Review, event: Step, orders: dict[int, Order]) -> list[tuple[int, int, str]]:
    eligible: list[tuple[int, int, str]] = []
    for office, (zone, odd, even) in review.offices.items():
        clock = event.at.astimezone(zone)
        if not 8 <= clock.hour < 18:
            continue
        lineup = odd if clock.day % 2 else even
        # Trace the occupant of each active seat back through that day's signed exchanges.
        for seat in range(1, 4):
            source = seat
            for key in sorted(orders, reverse=True):
                trade = orders[key]
                if trade.city == office and trade.first <= clock.day <= trade.last:
                    source = {trade.x: trade.y, trade.y: trade.x}.get(source, source)
            specialist = lineup[source - 1]
            if event.work in review.certified[specialist]:
                eligible.append((clock.hour * 60 + clock.minute, seat, specialist))
    # All shifts start at 08:00 local. The desk with the earlier local clock opened more recently.
    return sorted(eligible)


def _solve(review: Review, omit: str = "") -> dict[int, str]:
    orders = review.original if omit == "amendment" else review.final
    book: dict[str, dict[int, tuple[int, datetime, str, int]]] = defaultdict(dict)
    assigned: dict[int, str] = {}
    for index, event in enumerate(review.events):
        options = _duty(review, event, orders)
        people = {name: seat for _, seat, name in options}
        prior = max(
            (
                saved
                for other, saved in book[event.firm].items()
                if other != event.sid and event.at - saved[1] <= timedelta(hours=36)
            ),
            default=None,
        )
        preferred: list[str] = []
        if event.kind == "escalation" and omit != "intake":
            preferred.append(assigned[event.sid])
        if prior and omit != "continuity":
            preferred.append(prior[2])
            if omit != "seat":
                preferred.extend(name for name, seat in people.items() if seat == prior[3])
        winner = next((name for name in [*preferred, *people] if name in people), "supervisor")
        assigned[event.sid] = winner
        if winner in people:
            book[event.firm][event.sid] = (index, event.at, winner, people[winner])
    return assigned


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(307, 315))
def test_rotations(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not w.channel and w.distribution is None
    assert not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    review = _read(w, domain, number)
    result = _solve(review)
    assert len(result) == 64 and result == w.expected
    assert set(result.values()) == set(w.choices) == review.certified.keys() | {"supervisor"}
    for omission, minimum in (("amendment", 8), ("continuity", 8), ("intake", 1), ("seat", 1)):
        alternate = _solve(review, omission)
        assert sum(result[i] != alternate[i] for i in result) >= minimum, omission
    pages = sum(ceil(k / 40) for k in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 3 + len(w.mail) + len(w.chat) + len(result) + pages < 100


@pytest.mark.parametrize("number", [306, 315])
def test_rotation_range(number: int) -> None:
    with pytest.raises(ValueError, match="duty rotation"):
        build(DOMAINS[0], number)
