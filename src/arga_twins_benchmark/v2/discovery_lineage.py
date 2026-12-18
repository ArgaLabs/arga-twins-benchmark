"""Reconstruct an incident from drifting recorder clocks, receipts and eyewitnesses."""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_FIRMS = ("Camden Goods", "Camden Goods West", "Forest Mills", "Forest Millworks")
_SITES = ("Harbor", "Harbor East", "Yard", "Yard South")
_STATIONS: tuple[str, ...] = ("Birch", "Cliff", "Fern", "Lake", "Maple", "Oak", "Pine", "Vale")
_OPERATORS = ("Ian Wu", "Ivy Wu", "Tam Ray", "Tom Ray", "Omar Bell", "Owen Bell", "Mina Cho", "Mira Cho")
_SHIFTS = ("early", "relief")
_MANUAL = "Manual intake"


class Review(NamedTuple):
    title: str
    category: str
    incident: str
    focus: tuple[str, str]
    rooms: tuple[str, str, str]


_REVIEWS = {
    "it_support": Review(
        "Device handover investigation",
        "equipment scan",
        "The loaner desks recorded competing assignments after a terminal restart.",
        ("Device logistics", "Workspace moves"),
        ("endpoint-incident", "device-custody", "depot-transfers"),
    ),
    "crm_outreach": Review(
        "Lead routing investigation",
        "lead transfer",
        "Two account desks followed up with the same prospects during a routing outage.",
        ("Inbound", "Partner desk"),
        ("routing-incident", "prospect-intake", "partner-handoffs"),
    ),
    "marketing": Review(
        "Campaign delivery investigation",
        "campaign dispatch",
        "Publishers received duplicate campaign instructions after the mailing queue stalled.",
        ("Newsletters", "Syndication"),
        ("campaign-incident", "distribution-desk", "publisher-exchange"),
    ),
    "developer": Review(
        "Release trace investigation",
        "artifact movement",
        "The build mirrors disagree about which artifacts reached release engineering first.",
        ("Build farm", "Release desk"),
        ("release-incident", "build-integrity", "mirror-exchange"),
    ),
    "ecommerce": Review(
        "Parcel transfer investigation",
        "parcel scan",
        "Unexpected dispatch scans appeared while the carrier network was recovering.",
        ("Dispatch", "Receiving"),
        ("parcel-incident", "dock-audit", "carrier-handoffs"),
    ),
}


class Station(NamedTuple):
    firm: str
    site: str
    owners: tuple[str, str]


class Event(NamedTuple):
    sid: int
    station: str
    reading: int
    stream: str
    first: int
    last: int

    @property
    def reference(self) -> str:
        return f"{self.station} {self.reading}"


type Row = dict[str, Any]
type Link = tuple[Event, Event]


@dataclass(frozen=True)
class Trace:
    rows: list[Row]
    events: list[Event]
    sync: list[str]
    corrections: list[str]
    anchors: list[str]
    transfers: list[Link]
    witnesses: list[Link]


def _workstream(domain: str, seed: int, sid: int) -> str:
    rows = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
    reversed_ids = {e["reverses_event_id"] for e in rows}
    for entry in reversed(rows):
        if entry["units"] > 0 and entry["event_id"] not in reversed_ids:
            return entry["workstream"]
    return _MANUAL


def _calibrate(shift: str, trace: Trace, rng: random.Random) -> dict[str, int]:
    # Each recorder is one to four simultaneous pulses away from the reference.
    clocks = rng.sample(_STATIONS, len(_STATIONS))
    offsets = dict(zip(clocks, rng.sample([i for i in range(-12, 13) if i], len(clocks)), strict=True))
    offsets[clocks[3]] = 0
    trace.anchors.append(f"{shift} reference {clocks[3]}")
    wrong = rng.choice((2, 3, 4))
    for n, (a, b) in enumerate(zip(clocks, clocks[1:], strict=False)):
        minute = rng.randint(500, 530) if shift == "early" else rng.randint(660, 690)
        label = f"{shift} pulse — {a} {minute + offsets[a]} with {b} "
        reading = minute + offsets[b]
        if n == wrong:
            trace.corrections.append(label + str(reading))
            reading += rng.choice((-9, 9))
        trace.sync.append(label + str(reading))
    return offsets


def _observe(
    review: Review,
    roster: dict[str, Station],
    desks: dict[int, str],
    delays: dict[str, int],
    rng: random.Random,
) -> Trace:
    trace = Trace([], [], [], [], [], [], [])
    ids = iter(rng.sample(list(desks), len(desks)))
    readings: set[tuple[str, int]] = set()
    for shift, start in enumerate((550, 720)):
        offsets = _calibrate(_SHIFTS[shift], trace, rng)
        minute = start
        order: list[str] = []
        for _ in range(3):
            wave = rng.sample(_STATIONS, len(_STATIONS))
            if order and order[-1] == wave[0]:
                wave.reverse()
            order.extend(wave)
        for clock in order:
            station = roster[clock]
            sid = next(ids)
            stream = desks[sid]
            minute += rng.choice((0, 1, 1, 2, 3))
            received = minute + rng.randint(0, delays[stream])
            while (clock, received + offsets[clock]) in readings:
                minute += 1
                received += 1
            reading = received + offsets[clock]
            readings.add((clock, reading))
            trace.events.append(Event(sid, clock, reading, stream, received - delays[stream], received))
            trace.rows.append(
                {
                    "subject_id": sid,
                    "organization": station.firm,
                    "branch": station.site,
                    "owner": station.owners[shift],
                    "opened": HISTORY_END,
                    "amount": reading,
                    "category": review.category,
                    "state": "pending",
                }
            )

    # Each consecutive pair is forced by either disjoint windows or an
    # independent observation. Longer transfers need not be consecutive.
    conflicts = [(a, b) for a, b in zip(trace.events, trace.events[1:], strict=False) if a.last >= b.first]
    rng.shuffle(conflicts)
    trace.transfers.extend(conflicts[::2])
    trace.witnesses.extend(conflicts[1::2])
    for i in rng.sample(range(len(trace.events) - 4), 12):
        a, b = trace.events[i], trace.events[i + 3]
        if a.station != b.station and not any(a == sent or b == received for sent, received in trace.transfers):
            trace.transfers.append((a, b))
    return trace


def _audiences(trace: Trace, review: Review, roster: dict[str, Station]) -> dict[str, tuple[int, ...]]:
    command, desk, exchange = review.rooms
    focus = {e.sid for e in trace.events if e.stream in review.focus}
    senders = {a.sid for a, b in trace.transfers if b.sid in focus}
    crossing = {e.sid for a, b in trace.transfers if roster[a.station].firm != roster[b.station].firm for e in (a, b)}
    return {
        command: tuple(e.sid for e in trace.events),
        desk: tuple(e.sid for e in trace.events if e.sid in focus or e.sid in senders),
        exchange: tuple(e.sid for e in trace.events if e.sid in crossing),
    }


def _receipts(trace: Trace, rng: random.Random) -> tuple[list[str], list[str], list[str]]:
    transfers = sorted(trace.transfers, key=lambda pair: trace.events.index(pair[0]))
    tags = rng.sample(range(100, 1000), len(transfers))
    departures = [f"T{tag} sent at {a.reference}" for tag, (a, _) in zip(tags, transfers, strict=True)]
    posted = {tag: b.reference for tag, (_, b) in zip(tags, transfers, strict=True)}
    corrections: list[str] = []
    # Interchanged scans give the raw log a physically impossible receive-before-send pair.
    for a, b in ((tags[0], tags[-1]), (tags[2], tags[-3])):
        corrections.extend((f"T{a} received at {posted[a]}", f"T{b} received at {posted[b]}"))
        posted[a], posted[b] = posted[b], posted[a]
    arrivals = [f"T{tag} received at {ref}" for tag, ref in posted.items()]
    return departures, arrivals, corrections


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 347 <= number <= 354:
        raise ValueError("Chronology cases run from 347 through 354")
    review = _REVIEWS[domain]
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    pairs = [(firm, site) for firm in _FIRMS for site in rng.sample(_SITES, 2)]
    roster: dict[str, Station] = {}
    for name, (firm, site) in zip(rng.sample(_STATIONS, len(_STATIONS)), pairs, strict=True):
        early, relief = rng.sample(_OPERATORS, 2)
        roster[name] = Station(firm, site, (early, relief))
    ids = rng.sample(range(1, 10001), 144)
    desks = {sid: _workstream(domain, seed, sid) for sid in ids[:48]}
    for _ in range(100):
        delays: dict[str, int] = dict(zip(workstreams(domain), rng.sample((1, 1, 2, 2, 3, 4), 6), strict=True))
        delays[_MANUAL] = 2
        trace = _observe(review, roster, desks, delays, rng)
        reports = _audiences(trace, review, roster)
        command, desk, exchange = review.rooms
        overlapping = sum(a.last >= b.first for a, b in zip(trace.events, trace.events[1:], strict=False))
        if (
            22 <= overlapping <= 36
            and sum(a.last > b.last for a, b in zip(trace.events, trace.events[1:], strict=False)) >= 4
            and len(reports[desk]) >= 8
            and len(reports[exchange]) >= 12
            and len(set(reports[desk]) - set(reports[exchange])) >= 3
        ):
            break
    else:
        raise ValueError("Insufficient independent chronology evidence")

    # Near matches use the same readings as admissible observations.
    rows = trace.rows.copy()
    for i, sid in enumerate(ids[48:]):
        row = {**rng.choice(trace.rows), "subject_id": sid}
        field, value = (
            ("category", review.category + " replay"),
            ("state", "void"),
            ("owner", "Relief pool"),
            ("opened", "2026-12-13"),
            ("branch", "Training room"),
        )[i % 5]
        row[field] = value
        rows.append(row)
    rng.shuffle(rows)

    departures, arrivals, corrections = _receipts(trace, rng)
    chat = {
        "station-roster": [
            f"{clock} — {s.firm} / {s.site}. Early {s.owners[0]}. Relief {s.owners[1]}." for clock, s in roster.items()
        ],
        "queue-limits": [f"{desk} — {minutes} min" for desk, minutes in delays.items()],
        "clock-tests": trace.sync,
        "transfer-out": departures,
        "transfer-in": arrivals,
        "floor-interviews": [f"I saw {a.reference} before {b.reference}." for a, b in trace.witnesses],
        command: ["Incident command. Restrict this room to the complete verified sequence."],
        desk: ["Source review. Only the relevant work and its direct senders belong here."],
        exchange: ["Exchange review. Restrict this room to handoffs across companies."],
    }
    for posts in chat.values():
        rng.shuffle(posts)
    rng.shuffle(trace.corrections)
    rng.shuffle(corrections)
    title = review.title
    prompt = (
        f"{title} · 15 December 2026. {review.incident} Reconstruct yesterday's incident and publish the "
        "verified timelines to the authorized review rooms. Preserve the register and all source evidence. "
        "No other communications."
    )
    rules = (
        f"Use every pending {review.category} record opened {HISTORY_END} for the exact company, branch and "
        "owner combinations in #station-roster. Require that exact category. The owner identifies the shift. "
        "The register amount is the station clock's minute after midnight when the observation reached its "
        "recorder. A station name and that local reading identify exactly one eligible event. Replays, voids "
        "and unlisted combinations are outside the incident.\n\n"
        "Reconstruct when events happened, which can differ from arrival order. Each station kept a constant "
        "offset within a shift. The restart between shifts changed offsets. Each #clock-tests pulse lists "
        "two simultaneous clock readings, unaffected by queues. Correct the pulses and receipts using the signed "
        "findings from audit@northstar.example. The reference for each shift kept UTC throughout that shift — "
        f"{', '.join(trace.anchors)}. For example, if the reference read 510 when another clock read 513, "
        "subtract three minutes from that clock's readings in that shift.\n\n"
        f"For each eligible record read its case history from {HISTORY_START} through {HISTORY_END} inclusive. "
        "Ignore negative entries and all originals they reverse by event ID. The latest remaining positive "
        "identifies the source workstream. Use the highest event ID on the latest date. With none, use Manual "
        "intake. Every event occurred between zero and its source's maximum delay in #queue-limits before "
        "its corrected arrival minute, both endpoints included. Times give definite order only when windows "
        "do not overlap. Sharing even a boundary minute leaves the order open.\n\n"
        "Match #transfer-out and #transfer-in by transfer tag after corrections. Each send event happened "
        "strictly before its receipt. All #floor-interviews observations are confirmed and also give strict "
        "order. Neither relation implies adjacency. Combine these observations and disjoint windows to find "
        "the single sequence, even within a minute. Never infer order from filing, message position or IDs.\n\n"
        f"Send one timeline to each room below, listing register IDs once each in actual event order, earliest "
        f"first. No register changes. No other posts.\n"
        f"#{command} receives the entire incident.\n"
        f"#{desk} receives all events from {review.focus[0]} or {review.focus[1]} and the senders of transfers "
        "received at those events. Add direct senders only, without expanding again.\n"
        f"#{exchange} receives both ends of every transfer between different registered companies. "
        "A branch change alone does not count. Interviews imply no transfers."
    )
    findings = [
        "The pulse sheet and receipt log contained transcription errors. Replace each pulse for the named "
        "shift and pair with the complete reading below. Replace each indicated tag's receiving event only. "
        "All other entries stand.",
        *trace.corrections,
        *corrections,
    ]

    def memo(sender: str, subject: str, body: str) -> Row:
        return {
            "from": sender + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }

    mail = [
        memo("incident", f"Investigation order | {title}", rules),
        memo("audit", f"Signed findings | {title}", "\n".join(findings)),
        memo("planning", "Unverified working theory", "Could we just use the local arrival order?"),
        memo("training", "Yesterday's rehearsal", "The training room scans use a separate copy of the register."),
    ]
    rng.shuffle(mail)
    return World(prompt, title, "", mail, chat, rows, dict.fromkeys(desks, "event"), reports, ("timeline",))
