"""Reconstruct pilot alarms, recoveries and historical exposure across service boards."""

from __future__ import annotations

import random
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_CHANGES = {
    "it_support": ("Support pilot readiness", "a shared service desk queue", "support pilot", "workstations"),
    "crm_outreach": ("Referral pilot readiness", "automatic routing for account teams", "referral pilot", "contacts"),
    "marketing": ("Campaign pilot readiness", "a shared campaign scheduler", "campaign pilot", "placements"),
    "developer": ("Build pilot readiness", "a shared engineering job queue", "build pilot", "repositories"),
    "ecommerce": ("Fulfillment pilot readiness", "a shared dispatch scheduler", "dispatch pilot", "orders"),
}
_FIRMS = (
    "Milford Retail",
    "Milford Retail North",
    "Tolland Trading",
    "Tolland Traders",
    "Barton Works",
    "Barton Workshop",
)
_SITES = ("East Gate", "East Gate Annex", "Market Street", "Market Square")
_STAFF = ("Jan Kim", "Jean Kim", "Will King", "Will Knight", "Ami Ross", "Amy Ross")
_ROOMS = ("cedar", "pine", "maple", "larch", "birch", "willow", "alder", "oak", "spruce", "ash")
_INVESTIGATION = "Incident Response"
_QUALITY = "Evidence Quality"
_RECOVERY = "Recovery"
_RISK = "Risk Council"
_OVERSIGHT = (_INVESTIGATION, _QUALITY, _RECOVERY, _RISK)
_DAYS = tuple((date.fromisoformat(HISTORY_START) + timedelta(days=i)).isoformat() for i in range(21))
_SECOND = "2026-12-05"

type Key = tuple[str, int]


class Reading(NamedTuple):
    key: Key
    sid: int
    desk: str
    units: int


@dataclass(frozen=True)
class Gauge:
    calm: int
    high: int
    critical: int
    backup: str


@dataclass(frozen=True)
class Plan:
    initial: dict[str, Gauge]
    later: dict[str, Gauge]
    drills: dict[str, tuple[str, str]]
    acknowledgements: dict[str, set[str]]


@dataclass
class Monitor:
    recent: deque[tuple[int, bool]] = field(default_factory=lambda: deque(maxlen=2))
    exposure: dict[int, Key] = field(default_factory=dict[int, Key])
    signed: bool = False
    recovering: bool = False


class Result(NamedTuple):
    approved: set[int]
    exceptions: set[int]
    audiences: dict[str, set[int]]


def _log(ids: list[int], domain: str, seed: int) -> tuple[list[Reading], set[int]]:
    readings: list[Reading] = []
    removed = set[int]()
    for sid in ids:
        records = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
        void = {e["reverses_event_id"] for e in records if e["units"] < 0}
        for e in records:
            if e["units"] < 0:
                continue
            if e["event_id"] in void:
                removed.add(sid)
            else:
                readings.append(Reading((e["occurred_on"], e["event_id"]), sid, e["workstream"], e["units"]))
    return sorted(readings), removed


def _monitor(ids: list[int], readings: list[Reading], removed: set[int], plan: Plan) -> Result:
    desks = {desk: Monitor() for desk in plan.initial}
    notices = {name: set[int]() for name in (*desks, *_OVERSIGHT)}
    notices[_QUALITY].update(removed)
    involved: dict[int, set[str]] = defaultdict(set)
    counts = Counter[int]()
    calm: dict[int, list[Reading]] = defaultdict(list)
    pending = deque(readings)
    for day in _DAYS:
        while pending and pending[0].key[0] == day:
            r = pending.popleft()
            desk, sid = r.desk, r.sid
            start, end = plan.drills[desk]
            if start <= day <= end:
                notices[_QUALITY].add(sid)
                continue
            gauge = (plan.later if day >= _SECOND else plan.initial)[desk]
            high = r.units >= gauge.high
            quiet = r.units <= gauge.calm
            counts[sid] += 1
            if quiet:
                calm[sid].append(r)
            state = desks[desk]
            if not state.exposure:
                if r.units < gauge.critical and not (high and any(flag for _, flag in state.recent)):
                    state.recent.append((sid, high))
                    continue
                notices[_INVESTIGATION].add(sid)
                # Context gets the opening timestamp, even if recorded earlier.
                for previous, _ in state.recent:
                    state.exposure[previous] = r.key
                    involved[previous].add(desk)
                    notices[desk].add(previous)
            elif state.signed and high:
                notices[_INVESTIGATION].add(sid)
                state.signed = False
            involved[sid].add(desk)
            notices[desk].add(sid)
            state.exposure[sid] = r.key
            if not state.signed:
                notices[gauge.backup].add(sid)
            if state.signed and quiet and state.recovering:
                notices[_RECOVERY].update(state.exposure)
                desks[desk] = Monitor()
            else:
                state.recovering = state.signed and quiet
        for desk, state in desks.items():
            if state.exposure and day in plan.acknowledgements[desk]:
                state.signed = True

    approved, exceptions = set[int](), set[int]()
    for sid in ids:
        open_cases = [state for state in desks.values() if sid in state.exposure]
        if len(involved[sid]) >= 2 or open_cases:
            notices[_RISK].add(sid)
        if any(not s.signed for s in open_cases):
            notices[_INVESTIGATION].add(sid)
        elif not open_cases:
            approved.add(sid)
        else:
            bound = max(s.exposure[sid] for s in open_cases)
            if any(r.key > bound and not desks[r.desk].exposure for r in calm[sid]):
                approved.add(sid)
                exceptions.add(sid)
        if counts[sid] < 2:
            notices[_QUALITY].add(sid)
            approved.discard(sid)
            exceptions.discard(sid)
    notices[_RECOVERY].update(exceptions)
    return Result(approved, exceptions, notices)


def _schedule(
    ids: list[int], readings: list[Reading], removed: set[int], streams: tuple[str, ...], rng: random.Random
) -> tuple[Plan, dict[str, set[str]], Result]:
    for _ in range(500):
        order = rng.sample(streams, len(streams))
        initial: dict[str, Gauge] = {}
        later: dict[str, Gauge] = {}
        drills: dict[str, tuple[str, str]] = {}
        posted: dict[str, set[str]] = {}
        final: dict[str, set[str]] = {}
        for i, desk in enumerate(order):
            initial[desk] = Gauge(rng.randint(56, 68), rng.randint(82, 92), rng.randint(103, 115), order[i - 1])
            later[desk] = replace(initial[desk], high=rng.randint(71, 81), backup=order[i - 2])
            start = rng.randrange(20)
            drills[desk] = _DAYS[start], _DAYS[start + 1]
            posted[desk] = set(rng.sample(_DAYS, 12))
            final[desk] = (
                posted[desk]
                ^ set(rng.sample(sorted(posted[desk]), 3))
                ^ set(rng.sample(sorted(set(_DAYS) - posted[desk]), 3))
            )
        plan = Plan(initial, later, drills, final)
        result = _monitor(ids, readings, removed, plan)
        groups = result.audiences
        if not 14 <= len(result.approved) <= 40 or len(result.exceptions) < 2:
            continue
        if sum(map(len, groups.values())) < 205 or min(map(len, groups.values())) < 6:
            continue
        if len(set(map(frozenset, groups.values()))) != len(groups) or max(map(len, groups.values())) == len(ids):
            continue
        if any(not (scope & result.approved) or not (scope - result.approved) for scope in groups.values()):
            continue
        alternatives = (
            replace(plan, acknowledgements=posted),
            replace(plan, later=initial),
            replace(plan, drills={s: ("", "") for s in streams}),
        )
        if all(len(result.approved ^ _monitor(ids, readings, removed, alt).approved) >= 2 for alt in alternatives):
            return plan, posted, result
    raise ValueError("No consequential pilot review")


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not (411 <= number <= 418 or 547 <= number <= 554):
        raise ValueError("Pilot reviews require 411–418 or 547–554")
    title, change, category, unit = _CHANGES[domain]
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    ids = iter(rng.sample(range(1, 10001), 162))
    rows: list[dict[str, Any]] = []
    eligible: list[int] = []
    roster: list[str] = []
    for firm in _FIRMS:
        for site in rng.sample(_SITES, 3):
            lead = rng.choice(_STAFF)
            roster.append(f"{firm} / {site} — {lead}")
            for i, day in enumerate(rng.sample(range(2, 14), 9)):
                sid = next(ids)
                row = {
                    "subject_id": sid,
                    "organization": firm,
                    "branch": site,
                    "owner": lead,
                    "category": category + (" archive" if i in (3, 4) else ""),
                    "state": "suspended" if i in (5, 6) else "pending",
                    "opened": f"2026-12-{day:02d}",
                    "amount": rng.randint(12, 160),
                }
                if i < 3:
                    eligible.append(sid)
                elif i >= 7:
                    row["owner"] = rng.choice([name for name in _STAFF if name != lead])
                rows.append(row)
    rng.shuffle(rows)
    streams = workstreams(domain)
    readings, removed = _log(eligible, domain, seed)
    plan, posted, result = _schedule(eligible, readings, removed, streams, rng)
    boards = {name: f"pilot-{room}" for name, room in zip((*streams, *_OVERSIGHT), rng.sample(_ROOMS, 10), strict=True)}
    chat: dict[str, list[str]] = {
        "pilot-sites": roster,
        "load-controls": [
            f"{s} — calm through {g.calm}, high from {g.high}, critical from {g.critical}, backup {g.backup}."
            for s, g in plan.initial.items()
        ],
        "desk-drills": [f"{s} — {a} through {b}" for s, (a, b) in plan.drills.items()],
        "duty-log": [f"{s} — {', '.join(sorted(days))}" for s, days in posted.items()],
        "pilot-boards": [f"{team} — #{room}" for team, room in boards.items()],
    }
    for room in boards.values():
        chat[room] = ["Restricted pilot board. Only the incident disclosures in the current procedure are authorized."]

    def letter(sender: str, subject: str, body: str) -> dict[str, Any]:
        return {
            "from": f"{sender}@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }

    mail = [
        letter(
            "operations",
            f"Pilot procedure | {title}",
            f"Take pending {category} records opened 2 through 13 December 2026 inclusive at the exact "
            "organizations and branches in #pilot-sites under the listed owners. Match category and names "
            f"exactly. Ignore archives. Register amounts are planned {unit} for the next stage.\n\n"
            "Each eligible pilot has been providing background traffic even before it applied. Use only "
            f"these pilots' activity from {HISTORY_START} through {HISTORY_END} inclusive. Each positive "
            "posting is one load reading for its workstream desk. Use its own units. Before assessing load, "
            "drop every positive reversed within the period by event ID. Ignore negatives, including those "
            "for earlier originals. Also drop all positives on the desk's inclusive #desk-drills dates.\n\n"
            "Combine the remaining readings across all pilots at each desk, earlier dates first, then lower "
            "numeric event ID. Start each desk clear with no previous readings. Use #load-controls and the "
            "signed second-stage order. Thresholds are inclusive. Critical readings are also high. Between "
            "calm and high a reading is neutral. Carry each reading's original classification across changes.\n\n"
            "While clear, open an alert on a critical reading, or on a high reading if either of the previous "
            "two readings since the last closure at that desk was high. Include the opening reading and "
            "up to two previous readings since closure as context, regardless of level. Exposure begins at "
            "opening for all of them. Include every subsequent reading there through the one closing the "
            "alert. Every pilot contributing an included reading is affected. Never open a second alert "
            "at the same desk while one is open.\n\n"
            "An alert starts unacknowledged. After all readings each day, acknowledge any alert still open "
            "on a desk whose lead signed that day in the corrected #duty-log. Apply even on quiet days. "
            "A signature before opening never carries forward. A repeat signature changes nothing. "
            "After acknowledgement, close on two consecutive calm readings. A neutral reading breaks "
            "the streak. A high reading cancels acknowledgement and breaks the streak, requiring a new "
            "signature. An unacknowledged alert earns no recovery readings. There is no reset at midnight. "
            "After closure start fresh, forgetting even the closing reading.\n\n"
            "For readiness and distribution use both signed notices from assurance@northstar.example.",
        ),
        letter(
            "operations",
            "Signed second-stage order",
            f"From {_SECOND} inclusive replace just the high thresholds and backup desks as follows. "
            "Keep the original calm and critical limits. Keep open alerts, prior readings and recovery "
            "progress across the change.\n"
            + "\n".join(f"{s} — high from {g.high}, backup {g.backup}." for s, g in plan.later.items()),
        ),
        letter(
            "duty",
            "Signed corrections to the duty log",
            "For each desk remove the first set of dates from #duty-log and add the second. "
            "All other signatures stand.\n"
            + "\n".join(
                f"{s} — remove {', '.join(sorted(posted[s] - plan.acknowledgements[s]))} | "
                f"add {', '.join(sorted(plan.acknowledgements[s] - posted[s]))}"
                for s in streams
            ),
        ),
        letter(
            "assurance",
            "Signed readiness decisions",
            "After the final day's signatures, mark review for any pilot with fewer than two retained "
            "readings across all desks. Otherwise mark advance if no still-open alert affects it. "
            "Any other pilot stays review unless it qualifies for the confirmation exception.\n\n"
            "The exception requires acknowledgement on every still-open alert affecting this pilot. "
            "For each such alert take the later of its opening and the pilot's last included reading. "
            "Find one calm reading for that pilot strictly after all those times, using date then numeric "
            "event ID. Its desk must have no open alert at the end. That desk's earlier status is immaterial. "
            "If both conditions hold mark advance without closing any alert.",
        ),
        letter(
            "assurance",
            "Signed incident disclosures",
            "Post one private Slack summary in each room in #pilot-boards, with exactly the register records "
            "authorized below. Split each list by the final decisions advance and review and total the raw "
            "register amounts in each list. Count a pilot only once per room. A pilot may reach several rooms. "
            "An empty list has total zero. No further posts.\n\n"
            "Each workstream board receives every pilot affected by any alert on its desk, even context or "
            "closed alerts. Include a reading's pilot in the summary for the backup desk in effect on its "
            "date if an alert is unacknowledged at the source desk immediately after processing that reading, "
            "before any end-of-day signature. Include openings and cancellations. No retrospective forwarding "
            "of context. Backup copies are for reporting only. They never enter the receiving desk's monitor "
            "or count as alert exposure.\n\n"
            "Incident Response receives every pilot whose reading opened an alert or cancelled an "
            "acknowledgement, plus everyone affected by an alert still unacknowledged at the end.\n"
            "Evidence Quality receives pilots with any discarded positive reading in the period and those "
            "with fewer than two retained readings.\n"
            "Recovery receives all pilots affected by any closed alert and every advance by confirmation exception.\n"
            "Risk Council receives everyone affected by an alert still open at the end, including exceptions, "
            "and everyone affected across at least two distinct desks at any time.",
        ),
    ]
    if number >= 547:
        # The assurance team needs to decide which pilots to put on a separate desk.
        # No bulletin is required or permitted in this version.
        mail.pop()
        mail[0]["body"] = mail[0]["body"].partition("For readiness and distribution")[0] + (
            "Apply the signed readiness rules from assurance@northstar.example in each simulation. "
            "Advance and review describe simulated readiness only. Record the isolation decision instead."
        )
        mail[-1]["body"] = mail[-1]["body"].replace("mark ", "classify as ")
        mail.append(
            letter(
                "assurance",
                "Signed isolation review",
                "Establish readiness with everyone present. Then simulate placing each eligible pilot on "
                "a separate desk, one pilot at a time. Remove all of that pilot's readings. Replay the shared "
                "monitors from the start with the same signatures, drills and thresholds. Compare every OTHER "
                "pilot's final readiness with the original.\n\n"
                "Mark the pilot you removed isolate if anyone else moves from review to advance and nobody "
                "moves from advance to review, protect for the reverse, tradeoff if both directions occur, "
                "or independent if no one else changes. Changing the reason alone makes no difference. "
                "Restore the full history before the next simulation. No actual moves or messages.",
            )
        )
        rng.shuffle(mail)
        prompt = (
            f"{title} · 15 December 2026. We are considering dedicated desks for pilots testing {change}. "
            "Record the effects of isolating each pilot on the others under the current monitoring policy. "
            "Keep the live configuration and all other records intact."
        )
        decisions: dict[int, str] = {}
        for sid in eligible:
            previous = result.approved - {sid}
            trial = _monitor(eligible, [r for r in readings if r.sid != sid], removed, plan).approved - {sid}
            if previous - trial:
                decisions[sid] = "tradeoff" if trial - previous else "protect"
            else:
                decisions[sid] = "isolate" if trial - previous else "independent"
        return World(
            prompt, title, "", mail, chat, rows, decisions, choices=("isolate", "protect", "tradeoff", "independent")
        )

    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. Our teams are testing {change}. Review the monitoring history and "
        "decide which pilots can proceed. Record the decisions and send the required private board summaries. "
        "Leave all other records untouched. No external contact or changes to the pilot."
    )
    expected = {sid: "advance" if sid in result.approved else "review" for sid in eligible}
    distribution = {boards[name]: tuple(sorted(group)) for name, group in result.audiences.items()}
    return World(prompt, title, "", mail, chat, rows, expected, distribution)
