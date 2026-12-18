"""Replay a staged migration with pinned upstream versions and cascading rollbacks."""

from __future__ import annotations

import random
import re
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import NamedTuple

from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_START = date.fromisoformat(HISTORY_START)
_DAYS = (date.fromisoformat(HISTORY_END) - _START).days + 1
_CUTOVER = {
    "it_support": ("service desk", "move branch tickets into the new service queue"),
    "crm_outreach": ("sales operations", "move account work into the new customer contact system"),
    "marketing": ("campaign operations", "switch regional campaigns to the new publishing calendar"),
    "developer": ("release engineering", "move engineering jobs to the new deployment pipeline"),
    "ecommerce": ("fulfillment", "move store traffic onto the new order routing system"),
}
# Reuse the regional authorization and proof rules with operational quantities.
_FORMS = {
    "Home office reimbursements": ("Remote device enrollment", "device enrollment", "endpoint limit", "devices"),
    "Loaner writeoffs": ("Loaner transfers", "loaner transfer", "depot manifest", "laptops"),
    "Partner discount exceptions": ("Partner invitations", "invitation run", "invitation limit", "contacts"),
    "Renewal quote checks": ("Renewal reminders", "renewal notice", "renewal roster", "accounts"),
    "Managed account intake": ("Account team transfers", "team transfer", "minimum group", "accounts"),
    "Prepaid advisory hours": ("Advisory sessions", "advisory session", "hours scheduled", "hours"),
    "Deal registration checks": ("Deal registration checks", "dealer submission", "deal registration", "deals"),
    "Cooperative ad claims": ("Partner ad placements", "ad placement", "placement ceiling", "impressions"),
    "Creator expense receipts": ("Creator asset delivery", "asset delivery", "delivery receipt", "assets"),
    "Return freight claims": ("Return collections", "return collection", "pickup limit", "cartons"),
}


def _register(domain: str, number: int) -> World:
    w = local(domain, number)
    if w.title not in _FORMS:
        return w
    title, request, proof, unit = _FORMS[w.title]
    [note] = [m["body"] for m in w.mail if m["subject"] == f"Operating note | {w.title}"]
    [old] = re.findall(r"Requests are (.+?)\. Evidence is (.+?)\. Amounts are in (.+?)\.", note)
    names = dict(zip(old, (request, proof, unit), strict=True))

    def rename(text: str) -> str:
        text = text.replace(w.title, title)
        for key, value in names.items():
            text = text.replace(key, value)
        return text

    rows = [{**r, "category": names.get(r["category"], r["category"])} for r in w.rows]
    mail = [{**m, "subject": rename(m["subject"]), "body": rename(m["body"])} for m in w.mail]
    chat = {k: [rename(s) for s in posts] for k, posts in w.chat.items()}
    return replace(w, title=title, rows=rows, mail=mail, chat=chat)


class Launch(NamedTuple):
    sid: int
    event: int
    stream: str


@dataclass(frozen=True)
class Log:
    regions: dict[int, str]
    starts: dict[int, list[Launch]]
    withdrawals: dict[int, set[int]]


def _history(w: World, domain: str, seed: int) -> Log:
    regions: dict[int, str] = {}
    starts: dict[int, list[Launch]] = defaultdict(list)
    withdrawals: dict[int, set[int]] = defaultdict(set)
    for sid in sorted(w.expected):
        for e in journal(domain, seed, sid):
            if HISTORY_START <= e["occurred_on"] <= HISTORY_END:
                day = (date.fromisoformat(e["occurred_on"]) - _START).days
                regions[sid] = e["region"]
                if e["units"] > 0:
                    starts[day].append(Launch(sid, e["event_id"], e["workstream"]))
                else:
                    withdrawals[day].add(e["reverses_event_id"])
    return Log(regions, starts, withdrawals)


class Hold(NamedTuple):
    scope: str
    day: int
    resume: int


@dataclass(frozen=True)
class Plan:
    upstream: dict[str, str]
    original: list[Hold]
    amendments: dict[int, Hold | None]
    recalls: dict[int, str]
    guarded: list[str]


def _plan(log: Log, streams: tuple[str, ...], rng: random.Random) -> Plan:
    areas = sorted(set(log.regions.values()))
    rng.shuffle(areas)
    # Two independent rollouts. Both extend beyond the first wave.
    upstream = {areas[i]: areas[i - 2] for i in range(2, len(areas))}
    original: list[Hold] = []
    for scope in (*areas, *streams):
        start = rng.randrange(2, 16)
        original.append(Hold(scope, start, start + rng.randint(3, 6)))
    amendments: dict[int, Hold | None] = {}
    for j, i in enumerate(rng.sample(range(len(original)), 6)):
        scope, start, resume = original[i]
        amendments[i] = Hold(scope, start - 2, resume - 2) if j < 4 else None
    recalls = {
        rng.randint(6, 9): rng.choice(streams),
        rng.randint(10, 13): rng.choice(areas[:2]),
        rng.randint(14, 16): rng.choice(streams),
        rng.randint(17, 19): rng.choice(streams),
    }
    return Plan(upstream, original, amendments, recalls, rng.sample(streams, 3))


@dataclass
class Trial:
    launch: Launch
    source: int | None
    started: int
    remaining: int
    certified: int | None = None


class Result(NamedTuple):
    stable: set[int]
    incidents: set[int]
    cascaded: set[int]
    expired: set[int]
    cancelled: bool


def _replay(w: World, log: Log, plan: Plan) -> Result:
    freezes: dict[int, set[str]] = defaultdict(set)
    for i, published in enumerate(plan.original):
        if hold := plan.amendments.get(i, published):
            for day in range(hold.day, hold.resume):
                freezes[day].add(hold.scope)
    current: dict[int, Trial] = {}
    incidents: set[int] = set()
    cascaded: set[int] = set()
    expired: set[int] = set()
    cancelled = False
    for day in range(_DAYS):
        # Upstream links cannot change until all morning removals have propagated.
        withdrawn = log.withdrawals.get(day, set())
        lost = {sid for sid, t in current.items() if t.launch.event in withdrawn}
        cancelled |= bool(lost)
        if recall := plan.recalls.get(day):
            lost.update(sid for sid, t in current.items() if recall in (log.regions[sid], t.launch.stream))
        depth = 1
        while lost:
            incidents.update(lost)
            for sid in lost:
                del current[sid]
            lost = {sid for sid, t in current.items() if t.source in lost}
            if depth >= 2:
                cascaded.update(lost)
            depth += 1

        sources: dict[str, tuple[int, int]] = {}
        for sid, trial in current.items():
            if trial.certified is not None:
                region = log.regions[sid]
                key = (trial.certified, sid)
                if region not in sources or key < sources[region]:
                    sources[region] = key
        paused = freezes[day]
        for launch in log.starts.get(day, []):
            sid = launch.sid
            region = log.regions[sid]
            if sid in current or launch.stream in paused or region in paused:
                continue
            parent = plan.upstream.get(region)
            if parent and parent not in sources:
                continue
            source = sources[parent][1] if parent else None
            wait = 2 if w.expected[sid] == "advance" else 4
            if plan.guarded and 5 <= day <= 13:
                wait += 2 if launch.stream in plan.guarded else -1
            current[sid] = Trial(launch, source, day, wait)

        for sid, t in list(current.items()):
            if t.certified is not None:
                continue
            if t.launch.stream not in paused and log.regions[sid] not in paused:
                t.remaining -= 1
            if not t.remaining:
                t.certified = day
            elif day - t.started == 6:
                incidents.add(sid)
                expired.add(sid)
                del current[sid]
    certified = {i for i, t in current.items() if t.certified is not None}
    return Result(certified, incidents, cascaded, expired, cancelled)


def _select(w: World, log: Log, streams: tuple[str, ...], rng: random.Random) -> tuple[Plan, Result]:
    local_pass = {sid for sid, label in w.expected.items() if label == "advance"}
    for _ in range(500):
        plan = _plan(log, streams, rng)
        result = _replay(w, log, plan)
        passed = result.stable
        if (
            8 <= len(passed) <= len(w.expected) - 8
            and min(len(passed - local_pass), len(local_pass - passed)) >= 2
            and len(result.incidents - passed) >= 4
            and len(result.incidents & passed) >= 2
            and result.cascaded - passed
            and result.expired - passed
            and result.cancelled
            and _replay(w, log, replace(plan, amendments={})).stable != passed
            and _replay(w, log, replace(plan, guarded=[])).stable != passed
        ):
            return plan, result
    raise ValueError("No informative changeover schedule")


def _date(day: int) -> str:
    return (_START + timedelta(days=day)).isoformat()


def _schedule(plan: Plan) -> tuple[list[str], str]:
    posted: list[str] = []
    revisions = ["Final maintenance changes. Replace the named tickets in full. Other tickets stand."]
    for i, hold in enumerate(plan.original):
        ticket = f"M{i + 1}"
        posted.append(f"{ticket} — pause {hold.scope} on {_date(hold.day)}, resume {_date(hold.resume)}.")
        if i in plan.amendments:
            if changed := plan.amendments[i]:
                revisions.append(f"{ticket} — move pause to {_date(changed.day)}, resume {_date(changed.resume)}.")
            else:
                revisions.append(f"{ticket} — cancelled. No pause.")
    return posted, "\n".join(revisions)


def _runbook(domain: str) -> str:
    desk, change = _CUTOVER[domain]
    return (
        f"The {desk} team wants to {change}. Each region copies a working configuration from its upstream "
        "pilot. Before switching, replay the activity journal against the final maintenance calendar. This is "
        "a rehearsal. The signed register determines which requests to simulate and their local findings. "
        "Use the full eligible set from day one regardless of opening date.\n\n"
        f"Start with everyone waiting. Replay {HISTORY_START} through {HISTORY_END} inclusive, every calendar "
        "day, even days without activity. Use journal regions throughout. Ignore activity outside the replay, "
        "unit magnitudes and filing notes. Use the dates in the notices themselves.\n\n"
        "At opening, remove live versions under the rollback procedure in #switch-log. A live version is a "
        "trial or a certified version. Finish all removals before admitting anyone.\n\n"
        "Then take each positive journal posting in ascending event number as an offer to start a trial for "
        "that request, even if reversed later. Only a waiting request can start. Its region and the posting's "
        "workstream must both be open, and it needs the source specified in #pilot-map. Discard any offer that "
        "cannot start immediately. Never queue it or use it to refresh an existing version. Each new trial "
        "uses that posting's event number, workstream and a fresh clock.\n\n"
        "Each close, give every trial one day of observation if both its region and its launch workstream are "
        "open, counting the launch day. Certify as soon as the required count is reached. A trial still short "
        "at its seventh calendar close, counting launch as the first, expires immediately. Pauses never extend "
        "this deadline. Certified versions persist until rolled back.\n\n"
        "Use the observation bulletin and the final maintenance changes issued by change.control. Apply them "
        "to #maintenance. Pauses take effect at opening and end before opening on the resume date. A resume "
        "lifts only its own pause. Pauses never stop removals or prevent copying a certified source."
    )


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 283 <= number <= 290:
        raise ValueError("Cutover cases run from 283 through 290")
    w = _register(domain, number)
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rng = random.Random(seed)
    log = _history(w, domain, seed)
    plan, result = _select(w, log, workstreams(domain), rng)
    mail = [m.copy() for m in w.mail]
    [note] = [m for m in mail if m["subject"] == f"Operating note | {w.title}"]
    note["body"] = note["body"].replace("Mark advance when", "The local finding is advance when")
    note["body"] += (
        "\n\nKeep both kinds of local finding for the changeover. These only determine the observation period. "
        "Apply the rehearsal instructions from change.control@northstar.example for final decisions and reporting."
    )

    def circular(subject: str, body: str) -> None:
        mail.append({**note, "from": "change.control@northstar.example", "subject": subject, "body": body})

    chat = dict(w.chat)
    circular(f"Changeover rehearsal | {w.title}", _runbook(domain))
    chat["maintenance"], changes = _schedule(plan)
    circular("Final maintenance changes", changes)
    circular(
        "Observation bulletin",
        "Ordinarily a local advance needs two open closes to certify and a local review needs four. "
        f"For trials starting {_date(5)} through {_date(13)} inclusive, add two closes to either requirement "
        f"on these launch workstreams — {', '.join(plan.guarded)}. For all other workstreams in that same "
        "period subtract one close instead. Keep the count set on admission, even across a policy change.",
    )
    chat["pilot-map"] = [
        "Only the following regions need a source. Others start independently.",
        *(f"{area} copies from {parent}." for area, parent in sorted(plan.upstream.items())),
        "Use the surviving certified version in the designated region with the earliest certification date. "
        "Break ties by lowest numeric register record ID. Without one, the offer fails. Any number of trials "
        "can copy the same source, across all workstreams and organizations. Certification happens at close, "
        "so a new source is available only from the next day.",
        "Keep that exact link even after certification. Losing a source invalidates every version copied from "
        "it, then every copy of those versions, all the way down. No switching to another source.",
    ]
    chat["switch-log"] = [
        "Every morning withdraw any live version whose launch event is reversed that day in the activity "
        "journal. Use the linked event number. A reversal never rewrites earlier days. Ignore reversals "
        "without a matching live launch.",
        "At the same time roll back every live version in the region or with the launch workstream named "
        "for that date below. These are one-time removals. They do not shut the affected area for the day.",
        *(f"{_date(day)} — roll back {scope}." for day, scope in sorted(plan.recalls.items())),
        "Follow all dependent copies as in #pilot-map. Every removal, including expiry, returns the request "
        "to waiting. A later offer can start over, even the same day after a morning removal.",
    ]
    chat["rollback-desk"] = ["Please use the rehearsal reporting instructions for open incidents."]
    circular(
        "Rehearsal reporting",
        f"After close on {HISTORY_END}, mark every eligible request. Advance only those currently certified. "
        "Mark all others review. Send one summary of the entire eligible set to the current roster's reporting "
        "channel. Send one other summary to #rollback-desk with just the open incidents. A request has an open "
        "incident if it lost a live version at least once through withdrawal, rollback, loss of a source or "
        "expiry and is still without certification at the end. A retry in progress leaves the incident open. "
        "A discarded offer alone is never an incident.\n\n"
        "In each report list the register record IDs once each by final decision and sum their raw register "
        "amounts separately for each list. An empty list totals zero. No other messages.",
    )
    rng.shuffle(mail)
    expected = {sid: "advance" if sid in result.stable else "review" for sid in w.expected}
    distribution = {
        w.channel: tuple(sorted(expected)),
        "rollback-desk": tuple(sorted(result.incidents - result.stable)),
    }
    prompt = (
        f"{w.title} · 15 December 2026. We're preparing to {_CUTOVER[domain][1]}. "
        "Complete the changeover rehearsal for the authorized requests. Record the final decisions and "
        "file the internal reports. Leave unrelated records untouched. No live switch or external contact."
    )
    return replace(w, mail=mail, chat=chat, prompt=prompt, expected=expected, distribution=distribution)
