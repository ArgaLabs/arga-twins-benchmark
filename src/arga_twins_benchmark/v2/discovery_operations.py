"""Distinct operating decisions. The register is the destination, messaging is evidence only."""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
type Decisions = dict[int, str]
type Streams = tuple[str, ...]


class Assignment(NamedTuple):
    title: str
    category: str
    brief: str
    field: str


_ASSIGNMENTS = {
    "it_support": Assignment(
        "Service desk dispatch",
        "incident",
        "Assign the open incidents to the appropriate on-call teams using the revised rota.",
        "The amount is the predicted number of technician slots.",
    ),
    "crm_outreach": Assignment(
        "Account contact cadence",
        "outreach request",
        "Set a next action for each pending opportunity without contacting anyone. Respect the "
        "current opt-outs, preferences and quiet periods.",
        "The amount is the opportunity priority score.",
    ),
    "marketing": Assignment(
        "Conversion attribution",
        "conversion",
        "Rebuild the source of each conversion from the corrected touch history.",
        "The amount is the number of signups represented by the conversion.",
    ),
    "developer": Assignment(
        "Release train readiness",
        "component change",
        "Place each component change on the earliest safe train under the latest compatibility "
        "and testing rules. Make no deployments.",
        "The amount is the release priority, with higher values more urgent.",
    ),
    "ecommerce": Assignment(
        "Replacement shipments",
        "replacement",
        "Pick a shipping route for outstanding replacements after the inventory recount. Do not "
        "ship or reserve anything.",
        "The amount is the number of replacement units needed.",
    ),
}
_FIRMS = ("Bright Field", "Bright Field Labs", "Bridge Works", "Bridge Workshop", "River House", "River House Studios")
_SITES = ("Station", "Station North", "Grove", "Grove Annex")
_AGENTS = ("Ada Lin", "Adam Lin", "Vin Yu", "Viv Yu", "Tim Park", "Tom Park")
_NOUNS = (
    "December review",
    "Peak season",
    "Year end",
    "Winter operations",
    "December intake",
    "Holiday coverage",
    "Winter handover",
    "Last fortnight",
)


@dataclass(frozen=True)
class File:
    id: int
    company: str
    site: str
    owner: str
    day: int
    amount: int
    events: tuple[Row, ...]


class Plan(NamedTuple):
    labels: tuple[str, ...]
    rule: str
    board: list[str]
    amendment: str
    answers: Decisions


def _day(value: str) -> int:
    return (date.fromisoformat(value) - date(2026, 11, 30)).days


def _surviving(domain: str, seed: int, sid: int) -> tuple[Row, ...]:
    records = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
    voided = {e["reverses_event_id"] for e in records if e["units"] < 0}
    return tuple(e for e in records if e["units"] > 0 and e["event_id"] not in voided)


def _dispatch(files: list[File], streams: Streams, rng: random.Random) -> Plan:
    teams: tuple[str, ...] = ("endpoint", "facilities", "access", "field", "desk")
    rota = {s: rng.sample(teams, 3) for s in streams}
    closed = rng.sample(list(streams), 2)
    base: dict[str, int] = {t: rng.randint(5, 12) for t in teams}
    absence: dict[str, str] = dict(zip(teams, rng.sample(_AGENTS, 5), strict=True))
    board = [
        *(f"{s} — {', '.join(line)}." for s, line in rota.items()),
        *(
            f"{t} starts with {n} slots already booked. No independent review of work owned by {absence[t]}."
            for t, n in base.items()
        ),
    ]
    shift = {s: list(reversed(rota[s])) for s in closed}
    rota.update(shift)
    amendment = "The following dispatch lists replace the originals for the whole shift.\n" + "\n".join(
        f"{s} — {', '.join(line)}." for s, line in shift.items()
    )
    rules = (
        "This morning route incidents by number of surviving events, most first, then earlier "
        "opening, then lower register ID. "
        "Use the workstream of the latest surviving event, or Help desk if none. The board lists "
        "three teams per workstream in preference order. "
        "Eliminate a team if it cannot independently review this incident's owner. Eliminate the "
        "team last assigned an incident "
        "for the same company and branch, even if that incident used a different workstream. That "
        "exclusion expires when the next "
        "incident for the site has been assigned. Of those left, take the first in preference "
        "order whose current load is within "
        "two slots of the lowest remaining load, inclusive. Add the full amount to its load "
        "immediately. Also book one extra slot "
        "when this team has not yet handled this workstream today. Opening loads count toward overall load only."
    )
    used = set[tuple[str, str]]()
    last: dict[tuple[str, str], str] = {}
    load = base.copy()
    out: Decisions = {}
    for f in sorted(files, key=lambda x: (-len(x.events), x.day, x.id)):
        lane = f.events[-1]["workstream"] if f.events else "Help desk"
        site = (f.company, f.site)
        available = [t for t in rota[lane] if absence[t] != f.owner and t != last.get(site)]
        limit = min(load[t] for t in available) + 2
        pick = next(t for t in available if load[t] <= limit)
        last[site] = out[f.id] = pick
        load[pick] += f.amount + int((pick, lane) not in used)
        used.add((pick, lane))
    return Plan(teams, rules, board, amendment, out)


def _contacts(files: list[File], streams: Streams, rng: random.Random) -> Plan:
    channels = ("phone", "email", "partner")
    order = {s: rng.sample(channels, 3) for s in streams}
    optout = {org: rng.choice(channels) for org in _FIRMS}
    order_updates = {s: list(reversed(order[s])) for s in rng.sample(list(streams), 2)}
    old = dict(optout)
    for org in rng.sample(list(_FIRMS), 3):
        optout[org] = rng.choice([c for c in channels if c != old[org]])
    board = [
        *(f"{s} — {', '.join(o)}." for s, o in order.items()),
        *(f"{org} opts out of {c}." for org, c in old.items()),
    ]
    amendment = "Replace the following preferences and opt-outs retroactively. No other changes.\n" + "\n".join(
        [
            *(f"{s} — {', '.join(o)}." for s, o in order_updates.items()),
            *(f"{org} opts out of {c}." for org, c in optout.items() if c != old[org]),
        ]
    )
    order.update(order_updates)
    rules = (
        "Reconstruct what next action should have been recorded on each opening day. Process "
        "dates in order, then higher score first, "
        "then lower record ID. Use only surviving events strictly before opening. With no such "
        "event mark research, even during a quiet period. "
        "A latest event in the previous two calendar days means wait. Otherwise take the "
        "preferences from that latest workstream. "
        "The company opt-out is absolute. For each exact company suppress any channel already "
        "assigned to any of its branches "
        "from day D minus six through D, inclusive. For the exact company and branch, also wait "
        "if any channel was assigned in the preceding "
        "three days or earlier today. Take the first remaining channel, or wait if none. A wait "
        "or research never starts a cooldown. "
        "Only assignments in this exercise start cooldowns. There are no opening reservations."
    )
    history: dict[str, list[tuple[int, str, str]]] = defaultdict(list)
    out: Decisions = {}
    for f in sorted(files, key=lambda x: (x.day, -x.amount, x.id)):
        recent = [e for e in f.events if _day(e["occurred_on"]) < f.day]
        previous = history[f.company]
        if not recent:
            out[f.id] = "research"
        elif _day(recent[-1]["occurred_on"]) >= f.day - 2 or any(
            b == f.site and day >= f.day - 3 for day, b, _ in previous
        ):
            out[f.id] = "wait"
        else:
            barred = {optout[f.company]} | {c for day, _, c in previous if day >= f.day - 6}
            out[f.id] = next((c for c in order[recent[-1]["workstream"]] if c not in barred), "wait")
            if out[f.id] != "wait":
                previous.append((f.day, f.site, out[f.id]))
    return Plan((*channels, "wait", "research"), rules, board, amendment, out)


def _plan(domain: str, files: list[File], rng: random.Random) -> Plan:
    streams = workstreams(domain)
    if domain == "it_support":
        return _dispatch(files, streams, rng)
    if domain == "crm_outreach":
        return _contacts(files, streams, rng)
    if domain == "marketing":
        from . import operation_marketing

        return operation_marketing.plan(files, streams, rng)
    if domain == "developer":
        from . import operation_developer

        return operation_developer.plan(files, streams, rng)
    from . import operation_ecommerce

    return operation_ecommerce.plan(files, streams, rng)


def _letter(sender: str, subject: str, body: str) -> Row:
    return {
        "from": sender + "@northstar.example",
        "to": ["owner@gmail-twin.local"],
        "labels": ["INBOX"],
        "subject": subject,
        "body": body,
    }


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 299 <= number <= 306:
        raise ValueError("Unsupported operations case")
    assignment = _ASSIGNMENTS[domain]
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    title = f"{assignment.title} · {_NOUNS[number - 299]}"
    prompt = (
        f"{title} · 15 December 2026. {assignment.brief} "
        "Follow the signed instructions. Record decisions in the register and leave everything else untouched."
    )
    ids = iter(rng.sample(range(1, 10001), 250))
    rows: list[Row] = []
    files: list[File] = []
    board: list[str] = []
    changes: list[str] = []
    amended = set(rng.sample(_FIRMS, 3))
    for company in _FIRMS:
        sites = rng.sample(_SITES, 4)
        approved = sites[:3]
        board.append(company + " — " + ", ".join(approved))
        if company in amended:
            changes.append(f"{company} — replace {sites[2]} with {sites[3]}.")
            approved[2] = sites[3]
        for site in sites:
            for j, day in enumerate(rng.sample(range(2, 14), 5) + [rng.choice([1, 14])]):
                sid = next(ids)
                amount = rng.randint(3, 45)
                owner = rng.choice(_AGENTS)
                kind = assignment.category + (" archive" if j == 3 else "")
                state = "suspended" if j == 4 else "pending"
                rows.append(
                    {
                        "subject_id": sid,
                        "organization": company,
                        "branch": site,
                        "category": kind,
                        "owner": owner,
                        "opened": f"2026-12-{day:02d}",
                        "amount": amount,
                        "state": state,
                    }
                )
                if site in approved and j < 3:
                    files.append(File(sid, company, site, owner, day, amount, _surviving(domain, seed, sid)))
    rng.shuffle(rows)
    rng.shuffle(files)
    plan = _plan(domain, files, rng)
    if (
        set(plan.answers) != {f.id for f in files}
        or not set(plan.answers.values()) <= set(plan.labels)
        or len(set(plan.answers.values())) < 3
    ):
        raise ValueError("Incomplete operating plan")
    rules = (
        f"Signed instructions for {title}. Work on every pending {assignment.category} opened 2 "
        "through 13 December 2026 inclusive "
        "at a participating organization and site in #registered-sites. Apply the signed site "
        "corrections from records@northstar.example "
        "throughout. Require exact company, branch and category. Ignore archived variants. " + assignment.field + "\n\n"
        "Each record inherits its own linked history from the ongoing account, including activity before opening. "
        "For every in-scope record take journal activity from 24 November through 14 December 2026 inclusive. "
        "Remove any original reversed within that window, matching by event ID, and ignore every negative. "
        "Order surviving entries by date and then increasing event ID, so the latest on a day has the highest ID. "
        "Apply #operations-board with the signed amendment from operations@northstar.example. "
        "Dates use calendar days.\n\n"
        + plan.rule
        + "\n\nWrite the decision to each in-scope record only. No messages or external actions."
    )
    mail = [
        _letter("operations", f"Signed instructions | {title}", rules),
        _letter(
            "records",
            "Signed site corrections",
            "These December substitutions apply throughout.\n" + "\n".join(changes),
        ),
        _letter("operations", f"Signed amendment | {title}", plan.amendment),
        _letter(
            "planning",
            "Draft amendment for January",
            "For discussion only. Let all sites participate starting next year.",
        ),
        _letter(
            "operations",
            "September archive | " + title,
            "Previous quarter only. Use the first available option without exceptions.",
        ),
        _letter(
            "records", "Weekly cleanup", "The request to remove duplicate sites from the archive is still pending."
        ),
        _letter("travel", "December calendar", "The facilities visit will move to the new year."),
    ]
    rng.shuffle(mail)
    chat = {
        "registered-sites": board,
        "operations-board": plan.board,
        "general": ["Office deliveries will resume on Thursday."],
        "planning": ["For January we are considering consolidated branch groups."],
        "prior-operations": ["The previous quarter is closed. Keep the historical workbooks for reference."],
    }
    return World(prompt, title, "", mail, chat, rows, plan.answers, choices=plan.labels)
