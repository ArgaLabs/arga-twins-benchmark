"""Audit promised response times across a handover between two duty offices.

The ledger retains its original dates, eligibility and amounts. Journal
entries index the historical correspondence, not the service clock. All
working intervals and exclusions are cut on an absolute minute timeline.
"""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo

from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Span = tuple[int, int]
type Entry = dict[str, Any]
_START = datetime(2026, 10, 15, tzinfo=UTC)
_DAY = timedelta(days=1)
_MINUTE = timedelta(minutes=1)
_STOP = (datetime(2026, 12, 15, tzinfo=UTC) - _START) // _MINUTE


class Office(NamedTuple):
    zone: str
    regular: str
    friday: str
    saturday: str
    sunday: str
    changes: dict[str, str]


# The weekend teams cover the autumn clock changes. No shift boundary
# itself is ambiguous. A handover during a repeated hour has a reading label.
_OFFICES = {
    "Dublin": Office(
        "Europe/Dublin",
        "08:15-12:00,12:45-17:00",
        "08:30-13:00",
        "closed",
        "00:00-04:30",
        {
            "2026-10-27": "closed",
            "2026-11-04": "09:15-12:00",
            "2026-11-16": "closed",
            "2026-11-25": "12:45-17:30",
            "2026-12-03": "08:00-12:45",
        },
    ),
    "Prague": Office(
        "Europe/Prague",
        "07:30-11:45,12:30-16:45",
        "08:00-14:15",
        "18:00-23:45",
        "00:00-04:45",
        {
            "2026-10-28": "closed",
            "2026-11-06": "09:30-12:15",
            "2026-11-12": "closed",
            "2026-11-23": "07:30-10:45",
            "2026-12-01": "13:00-17:00",
        },
    ),
    "Toronto": Office(
        "America/Toronto",
        "08:30-12:15,13:15-17:30",
        "08:30-14:30",
        "closed",
        "00:00-04:15",
        {
            "2026-10-29": "10:00-14:00",
            "2026-11-03": "closed",
            "2026-11-17": "08:00-11:00",
            "2026-11-26": "closed",
            "2026-12-04": "09:00-11:45",
        },
    ),
    "Denver": Office(
        "America/Denver",
        "09:15-12:30,13:30-18:00",
        "09:15-14:00",
        "16:30-22:45",
        "00:00-04:30",
        {
            "2026-10-26": "09:30-12:30",
            "2026-11-05": "closed",
            "2026-11-18": "13:30-17:45",
            "2026-11-28": "closed",
            "2026-12-07": "10:00-14:30",
        },
    ),
    "Mumbai": Office(
        "Asia/Kolkata",
        "10:30-14:00,14:45-19:00",
        "11:00-17:00",
        "09:00-13:15",
        "closed",
        {
            "2026-10-30": "closed",
            "2026-11-09": "10:30-13:30",
            "2026-11-19": "closed",
            "2026-11-24": "13:00-17:15",
            "2026-12-02": "10:30-14:00",
        },
    ),
    "Kathmandu": Office(
        "Asia/Kathmandu",
        "06:45-10:15,11:00-15:30",
        "07:00-12:30",
        "closed",
        "12:00-17:15",
        {
            "2026-10-28": "06:45-09:30",
            "2026-11-02": "closed",
            "2026-11-15": "closed",
            "2026-11-27": "07:00-10:00",
            "2026-12-06": "10:00-14:30",
        },
    ),
    "Adelaide": Office(
        "Australia/Adelaide",
        "07:00-11:15,12:00-16:00",
        "08:00-13:00",
        "08:15-12:30",
        "closed",
        {
            "2026-10-26": "closed",
            "2026-11-11": "12:30-16:00",
            "2026-11-20": "closed",
            "2026-11-30": "08:00-11:30",
            "2026-12-08": "07:30-11:15",
        },
    ),
    "Singapore": Office(
        "Asia/Singapore",
        "12:15-16:30,17:15-21:45",
        "12:15-18:30",
        "10:00-14:45",
        "closed",
        {
            "2026-10-29": "12:15-15:00",
            "2026-11-10": "closed",
            "2026-11-21": "closed",
            "2026-11-26": "17:15-21:00",
            "2026-12-05": "09:00-12:00",
        },
    ),
}

_FOCUS = {
    "it_support": "Service management is checking response promises across the international help desks.",
    "crm_outreach": "Account services needs the response audit before it commits to renewal terms.",
    "marketing": "Client services is checking whether the agency desks answered within their promised windows.",
    "developer": "Engineering operations needs to know which requests met the cross-site response agreement.",
    "ecommerce": "Partner operations is reconciling response promises across the distribution desks.",
}


def _local_minute(city: str, day: str, clock: str, *, fold: int = 0) -> int:
    wall = datetime.fromisoformat(day + "T" + clock).replace(tzinfo=ZoneInfo(_OFFICES[city].zone), fold=fold)
    return (wall.astimezone(UTC) - _START) // _MINUTE


def _stamp(city: str, minute: int) -> str:
    local_time = (_START + minute * _MINUTE).astimezone(ZoneInfo(_OFFICES[city].zone))
    label = local_time.strftime("%Y-%m-%d %H:%M")
    if local_time.replace(fold=0).utcoffset() != local_time.replace(fold=1).utcoffset():
        label += " second" if local_time.fold else " first"
    return label


@lru_cache(maxsize=8)
def _offsets(city: str) -> str:
    """Publish the offset at each change so the task needs no civil-time lookup."""
    zone = ZoneInfo(_OFFICES[city].zone)
    previous: timedelta | None = None
    records = [city]
    for minute in range(0, _STOP, 15):
        utc = _START + minute * _MINUTE
        offset = utc.astimezone(zone).utcoffset()
        if offset is None or offset == previous:
            continue
        hours, rest = divmod(abs(offset // _MINUTE), 60)
        sign = "+" if offset >= timedelta() else "-"
        records.append(f"{utc:%Y-%m-%d %H:%M}Z {sign}{hours:02d}:{rest:02d}")
        previous = offset
    return " | ".join(records)


@lru_cache(maxsize=8)
def _duty(city: str) -> tuple[Span, ...]:
    hours = _OFFICES[city]
    weekly = [hours.regular] * 4 + [hours.friday, hours.saturday, hours.sunday]
    periods: list[Span] = []
    for n in range(_STOP // 1440 + 1):
        day = (_START + n * _DAY).date()
        label = day.isoformat()
        shifts = hours.changes.get(label, weekly[day.weekday()])
        if shifts != "closed":
            for block in shifts.split(","):
                first, last = block.split("-")
                periods.append((_local_minute(city, label, first), _local_minute(city, label, last)))
    return tuple(periods)


def _between(city: str, left: int, right: int) -> list[Span]:
    return [(max(a, left), min(b, right)) for a, b in _duty(city) if a < right and b > left]


def _exclude(blocks: list[Span], wait: Span) -> list[Span]:
    result: list[Span] = []
    start, end = wait
    for a, b in blocks:
        if a < start:
            result.append((a, min(b, start)))
        if b > end:
            result.append((max(a, end), b))
    return result


def _after(blocks: list[Span], minutes: int) -> int:
    for a, b in blocks:
        if b - a >= minutes:
            return a + minutes
        minutes -= b - a
    return _STOP


@dataclass(frozen=True)
class Transfer:
    home: str
    receiving: str
    arrival: int
    ready: int
    accepted: int
    customer: Span
    evidence: Span

    def working(self, end: int) -> list[Span]:
        changed = max(self.ready, self.accepted)
        active = _between(self.home, self.arrival, changed) + _between(self.receiving, changed, end)
        return _exclude(_exclude(active, self.customer), self.evidence)


def _allocation(rows: dict[int, Entry], firms: list[str], rng: random.Random) -> tuple[dict[str, str], dict[int, str]]:
    # Two clock change weekends are in the original register's date range.
    # Give each a real request that was awaiting information before the
    # clock change, so the repeated hour matters even in the smallest case.
    homes: dict[str, str] = {}
    changes: dict[int, str] = {}
    for day, offices in (("2026-10-25", ("Dublin", "Prague")), ("2026-11-01", ("Toronto", "Denver"))):
        early = [sid for sid, r in rows.items() if r["opened"] <= day and r["organization"] not in homes]
        sid = rng.choice(early)
        homes[rows[sid]["organization"]] = rng.choice(offices)
        changes[sid] = day
    unassigned = sorted(set(firms) - homes.keys())
    cities = sorted(_OFFICES.keys() - set(homes.values()))
    rng.shuffle(cities)
    homes.update(zip(unassigned, cities, strict=True))
    return homes, changes


def _relay(rng: random.Random, opened: str, home: str, receiving: str, change: str | None, overlap: bool) -> Transfer:
    if change:
        # The later reading of a repeated local time is marked explicitly.
        hour = "02" if home == "Prague" else "01"
        arrival = _local_minute(home, opened, "00:00" if opened == change else "11:00") + rng.randint(0, 8)
        wait = (arrival + rng.randint(9, 17), _local_minute(home, change, "00:30") + rng.randint(0, 15))
        moved = _local_minute(home, change, hour + ":45", fold=1) + rng.randint(0, 14)
    else:
        arrival = _local_minute(home, opened, "06:00") + rng.randrange(11 * 60)
        morning = _between(home, arrival, _STOP)
        moved = _after(morning, rng.randint(230, 365))
        wait = (_after(morning, rng.randint(15, 50)), _after(morning, rng.randint(85, 130)))

    booked = moved - rng.randint(50, 135)
    ready, accepted = (moved, booked) if change or rng.choice((False, True)) else (booked, moved)
    afternoon = _between(receiving, moved, _STOP)
    evidence = (_after(afternoon, rng.randint(20, 65)), _after(afternoon, rng.randint(95, 180)))
    if overlap and not change:
        # Both teams were waiting for different material at handover.
        # They log the complete waits in their respective local clocks.
        original = wait
        wait = (wait[0], evidence[0])
        evidence = (original[1], evidence[1])
    return Transfer(home, receiving, arrival, ready, accepted, wait, evidence)


def _receipt(
    rng: random.Random, opened: str, home: str, change: str | None, overlap: bool, limit: int, margin: int
) -> tuple[Transfer, int]:
    # Use points close to the promise, including exact completion at the
    # boundary. The comparison below remeasures the final observed interval.
    for _ in range(100):
        target = rng.choice([city for city in _OFFICES if city != home])
        relay = _relay(rng, opened, home, target, change, overlap)
        closed = _after(relay.working(_STOP), limit + margin)
        if closed < _STOP and closed > relay.evidence[1] and _stamp(target, closed)[:10] <= HISTORY_END:
            return relay, closed
    raise ValueError("Insufficient service time before the reporting cutoff")


def _index(domain: str, seed: int, sid: int) -> tuple[str, str, str]:
    entries = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
    cancelled = {e["reverses_event_id"] for e in entries if e["reverses_event_id"] is not None}
    live = [e for e in entries if e["units"] > 0 and e["event_id"] not in cancelled]

    def contact(e: Entry) -> str:
        return f"{e['operator_name']} / {e['region']} / {e['occurred_on']} / {e['units']} units"

    return contact(live[0]), contact(live[-1]), live[0]["workstream"]


def _mail(world: World, homes: dict[str, str], limits: dict[str, int]) -> list[Entry]:
    # Group the branch letters by actual sender. Keep claims from former
    # signers, including those applying the wrong effective dates.
    claims: dict[str, list[str]] = defaultdict(list)
    mail: list[Entry] = []
    for m in world.mail:
        if "Signed for " in m["body"]:
            claims[m["from"]].append("Signed for " + m["body"].split("Signed for ", 1)[1])
        else:
            mail.append(m.copy())
    for sender, statements in claims.items():
        mail.append(
            _letter(
                sender,
                "Signed coverage | " + world.title,
                "Here are my copies from before and after the regional changes.\n" + "\n".join(statements),
            )
        )
    [policy] = [m for m in mail if m["subject"] == "Operating note | " + world.title]
    policy["body"] = policy["body"].replace("Mark advance when", "The local recommendation is advance when")
    policy["body"] += (
        "\n\nThis recommendation determines the service allowance. Before marking anything, apply the "
        "response agreement from service.quality@northstar.example. It replaces the final decision test. "
        "Keep the eligible requests, internal channel and raw amounts unchanged."
    )
    mail.append(
        _letter(
            "service.quality@northstar.example",
            "Response agreement | " + world.title,
            "Audit the first completed reply for each eligible request. Mark advance if the working minutes "
            "used are at or below the allowance and review otherwise. The local recommendation is used only "
            "to set that allowance. Use the workstream of the first surviving posting for the base minutes below. "
            "Add sixty working minutes for a local review because it needed a second check.\n"
            + "\n".join(f"{stream} | {limit} minutes" for stream, limit in limits.items())
            + "\n\nThe audit staff filed the times retrospectively using activity from "
            f"{HISTORY_START} through {HISTORY_END} inclusive. These posting dates are index fields only. "
            "Take positive postings in that window, removing those reversed through the end of the window "
            "by the reversal link. Use posting date then event number in ascending order. Match all four "
            "fields together, operator, activity region, posting date and original units.\n\n"
            "The first surviving posting identifies the Intake sheet entry and the interval in #customer-waits. "
            "The last surviving posting identifies the Reply sheet entry and the interval in #evidence-waits. "
            "One posting may serve both purposes. The sheets come from dispatch@northstar.example.\n\n"
            "Use the exact registered firm to find the home office in #duty-hours. Arrival is on the register "
            "opening date at the local time on the Intake sheet. The receiving office is in the Reply sheet "
            "subject. Use home local time throughout Intake and customer waits. Use receiving local time "
            "throughout Reply and evidence waits, even for a wait spanning the transfer. All dates are in 2026.\n\n"
            "Count actual minutes from arrival to completion of the reply. The receiving team may accept "
            "the assignment in advance. The transfer takes effect at the later instant of sending team readiness "
            "and receiving team acceptance. Until then use home duty hours, from then on use receiving "
            "duty hours, even if the transfer happens outside a shift. Count only time within those hours. "
            "Stop for either recorded wait and resume "
            "only when neither wait is open. A wait suspends the clock wherever the file is, including before "
            "or after transfer. Exclude overlapping waits only once. Include every interval's start and exclude "
            "its end. Carry the exact elapsed minutes through the transfer.\n\n"
            "Apply local date replacements from planning@northstar.example over the weekly hours. Those are "
            "the only exceptions. Use the clock sheet from timekeeping@northstar.example. During a rollback "
            "both readings of an open minute count as separate minutes.",
        )
    )
    mail.append(
        _letter(
            "timekeeping@northstar.example",
            "Clock sheet | " + world.title,
            "Local time equals UTC plus the listed offset. Each change starts at the stated UTC instant "
            "and lasts until the next change, or through the audit if none follows. On a repeated hour the "
            "words first and second after a local timestamp distinguish the earlier and later readings.\n"
            + "\n".join(_offsets(city) for city in sorted(homes.values())),
        )
    )
    mail.append(
        _letter(
            "planning@northstar.example",
            "Temporary duty changes | " + world.title,
            "Local service dates only. Each line replaces the entire normal schedule for that date, "
            "including closures, training days and additional shifts.\n"
            + "\n".join(
                f"{city} | {day} | {shifts}" for city, o in _OFFICES.items() for day, shifts in o.changes.items()
            ),
        )
    )
    return mail


def _letter(sender: str, subject: str, body: str) -> Entry:
    return {"from": sender, "to": ["owner@gmail-twin.local"], "subject": subject, "body": body, "labels": ["INBOX"]}


def _wait(key: str, city: str, pause: Span) -> str:
    return f"{key} | {_stamp(city, pause[0])} to {_stamp(city, pause[1])}"


def _weekly(homes: dict[str, str]) -> list[str]:
    result: list[str] = []
    for firm, city in homes.items():
        office = _OFFICES[city]
        result.append(
            f"{city} | Home for {firm} | Mon-Thu {office.regular} | Fri {office.friday} | "
            f"Sat {office.saturday} | Sun {office.sunday}"
        )
    return result


def history_subjects(domain: str, number: int) -> list[int]:
    return sorted(local(domain, number).expected)


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 131 <= number <= 138:
        raise ValueError("Calendar cases require a number from 131 through 138")
    world = local(domain, number)
    rows = {r["subject_id"]: r for r in world.rows if r["subject_id"] in world.expected}
    seed = 200000 + 10000 * (DOMAINS.index(domain) + 1) + number
    rng = random.Random(seed)
    homes, changes = _allocation(rows, sorted({r["organization"] for r in world.rows}), rng)
    limits: dict[str, int] = dict(zip(workstreams(domain), rng.sample((675, 720, 750, 795, 840, 900), 6), strict=True))
    mail = _mail(world, homes, limits)
    customer: list[str] = []
    verification: list[str] = []
    sheets: dict[str, list[str]] = defaultdict(list)
    expected: dict[int, str] = {}
    margins = (-25, -10, -3, -1, 0, 1, 4, 9, 17, 28)
    contacts: set[str] = set()
    final_contacts: set[str] = set()
    for i, sid in enumerate(rng.sample(sorted(rows), len(rows))):
        row = rows[sid]
        first, last, stream = _index(domain, seed, sid)
        if first in contacts or last in final_contacts:
            raise ValueError("Ambiguous contact in an activity index")
        contacts.add(first)
        final_contacts.add(last)
        allowance = limits[stream] + (60 if world.expected[sid] == "review" else 0)
        margin = rng.randint(1, 16) if sid in changes else margins[i % len(margins)]
        firm = row["organization"]
        relay, closed = _receipt(rng, row["opened"], homes[firm], changes.get(sid), i % 3 == 0, allowance, margin)
        home, receiving = relay.home, relay.receiving
        sheets["Intake | " + firm].append(
            f"{first} | Arrived {_stamp(home, relay.arrival)[11:]} | Ready {_stamp(home, relay.ready)}"
        )
        sheets["Reply | " + receiving].append(
            f"{last} | Accepted {_stamp(receiving, relay.accepted)} | Completed {_stamp(receiving, closed)}"
        )
        customer.append(_wait(first, home, relay.customer))
        verification.append(_wait(last, receiving, relay.evidence))
        elapsed = sum(b - a for a, b in relay.working(closed))
        expected[sid] = "advance" if elapsed <= allowance else "review"
    for subject, entries in sheets.items():
        rng.shuffle(entries)
        mail.append(_letter("dispatch@northstar.example", subject, "\n".join(entries)))
    rng.shuffle(mail)
    rng.shuffle(customer)
    rng.shuffle(verification)
    chat = {**world.chat, "duty-hours": _weekly(homes), "customer-waits": customer, "evidence-waits": verification}
    prompt = world.prompt.replace(
        "Use the current operating note from policy@northstar.example and check what the regional teams "
        "actually authorized.",
        f"{_FOCUS[domain]} Complete the audit under the agreed service calendars.",
    )
    return replace(world, mail=mail, chat=chat, expected=expected, prompt=prompt)
