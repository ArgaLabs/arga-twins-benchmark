"""Test whether a staffing commitment can be made before afternoon demand is known."""

from __future__ import annotations

import random
from collections import Counter
from typing import Any

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
type Roster = dict[str, tuple[str, ...]]
type Forecast = tuple[tuple[str, ...], str]

_SERVICES = {
    "it_support": (
        "On-site response",
        "site visit",
        "service engineers",
        "intake diagnostics loaners identity cabling imaging storage conferencing telephony",
    ),
    "crm_outreach": (
        "Account workshop",
        "client visit",
        "account specialists",
        "onboarding training renewal procurement finance security migration adoption strategy",
    ),
    "marketing": (
        "Live event",
        "studio booking",
        "production staff",
        "audio staging streaming lighting editing capture graphics direction interpreting",
    ),
    "developer": (
        "Launch support",
        "release window",
        "release engineers",
        "build packaging runtime networking observability migration rollback integration storage",
    ),
    "ecommerce": (
        "Fulfillment relief",
        "warehouse shift",
        "handlers",
        "picking loading sorting scanning packing returns inventory inspection dispatch",
    ),
}
_OFFICES = ("Red Bay", "Reed Bay", "Cove", "Cove Hill")
_CLIENTS = ("Denton Ltd", "Denton Labs", "Havilland", "Havilland North")
_CREW = (
    "Ada West",
    "Ian Hill",
    "Eli Hart",
    "Lena Wells",
    "Omar Lee",
    "Zara Khan",
    "Jia Zhou",
    "Cal Price",
    "Ana Fox",
    "Max Park",
    "Lea Moon",
)
_ROTATIONS = ("Juniper", "Maple", "Olive", "Cypress", "Birch", "Oak", "Pine", "Cedar")
_LABELS = ("firm", "wait", "partial", "decline")


def _teams(crew: Roster, jobs: tuple[str, ...]) -> set[int]:
    """Each bit represents one member already used in a feasible assignment."""
    teams = {0}
    for job in jobs:
        qualified = [1 << i for i, skills in enumerate(crew.values()) if job in skills]
        teams = {mask | bit for mask in teams for bit in qualified if not mask & bit}
    return teams


def _decide(
    crew: Roster,
    owner: str,
    early: tuple[str, ...],
    late: tuple[str, ...],
    scenarios: tuple[Forecast, ...],
    *,
    relief_pair: bool = False,
) -> str:
    names = list(crew)
    booked = 1 << names.index(owner)
    options = [m for m in _teams(crew, early) if not m & booked]
    feasible: list[set[int]] = []
    for extra, absent in scenarios:
        exclude = booked | (1 << names.index(absent))
        relief = [m for m in _teams(crew, late + extra) if not m & exclude]
        feasible.append({team for team in options if any(not team & m for m in relief)})
    if not any(feasible):
        return "decline"
    if not all(feasible):
        return "partial"
    reliable = feasible[0].intersection(*feasible[1:])
    if relief_pair and any(a & b == 0 for a in reliable for b in reliable):
        return "backup"
    return "firm" if reliable else "wait"


def _stream(domain: str, seed: int, sid: int) -> str | None:
    recent = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
    reversed_ids = {e["reverses_event_id"] for e in recent if e["units"] < 0}
    active = [e for e in recent if e["units"] > 0 and e["event_id"] not in reversed_ids]
    return str(active[-1]["workstream"]) if active else None


def _mail(sender: str, subject: str, body: str) -> Row:
    return {
        "from": sender + "@northstar.example",
        "to": ["owner@gmail-twin.local"],
        "subject": subject,
        "body": body,
        "labels": ["INBOX"],
    }


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not (475 <= number <= 482 or 515 <= number <= 522):
        raise ValueError("Invalid reserve drill")
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    title, category, staff, skill_names = _SERVICES[domain]
    paired = number >= 515
    title += " · " + _ROTATIONS[number - (515 if paired else 475)] + (" relief plan" if paired else " desk")
    labels = ("backup", *_LABELS) if paired else _LABELS
    size = 40 if paired else 14
    skills = skill_names.split()
    streams = workstreams(domain)
    # Each proposal uses one forecast table, selected by confirmed history.
    ids = rng.sample(range(1, 10001), 240)
    subjects = [(sid, _stream(domain, seed, sid)) for sid in ids[:120]]
    for _ in range(480 if paired else 80):
        crew = {name: tuple(rng.sample(skills, rng.randint(3, 5))) for name in _CREW}
        if min(sum(s in q for q in crew.values()) for s in skills) < 2:
            continue
        early = {c: tuple(rng.sample(skills, 3)) for c in _CLIENTS}
        late = {site: tuple(rng.sample(skills, 3)) for site in _OFFICES}
        forecasts = {s: tuple((tuple(rng.sample(skills, 2)), name) for name in rng.sample(_CREW, 4)) for s in streams}
        accepted: list[Row] = []
        expected: dict[int, str] = {}
        counts: Counter[str] = Counter()
        ceilings = {label: rng.randint(11, 18) if paired else rng.randint(4, 7) for label in labels}
        profiles: set[tuple[str, str, str, str]] = set()
        selected: set[str] = set()
        for sid, stream in subjects:
            if not stream:
                continue
            client, branch, owner = rng.choice(_CLIENTS), rng.choice(_OFFICES), rng.choice(_CREW)
            profile = (client, branch, owner, stream)
            if paired and profile in profiles:
                continue
            profiles.add(profile)
            verdict = _decide(crew, owner, early[client], late[branch], forecasts[stream], relief_pair=paired)
            if counts[verdict] >= ceilings[verdict]:
                continue
            counts[verdict] += 1
            selected.add(stream)
            expected[sid] = verdict
            accepted.append(
                {
                    "subject_id": sid,
                    "organization": client,
                    "branch": branch,
                    "owner": owner,
                    "opened": f"2026-12-{rng.randint(1, 12):02d}",
                    "category": category,
                    "state": "tentative",
                    "amount": rng.randint(10, 70),
                }
            )
            if len(accepted) == size:
                break
        if (
            len(accepted) == size
            and counts["wait"] >= 2
            and counts["firm"] >= 2
            and counts["partial"] >= 2
            and (not paired or counts["backup"] >= 3 and counts["wait"] >= 3 and counts["firm"] >= 3)
            and len(selected) >= 4
        ):
            break
    else:
        raise ValueError("Insufficient distinct capacity outcomes")

    rows = list(accepted)
    for sid, row in zip(ids[120:], accepted):
        change = rng.choice(
            (
                {"state": "cancelled"},
                {"category": category + " extension"},
                {"opened": "2026-11-30"},
                {"branch": "Cove West"},
            )
        )
        rows.append({**row, **change, "subject_id": sid})
    rng.shuffle(rows)
    # The signed roster update removes obsolete qualifications and grants the current ones.
    retired = crew.copy()
    changed = rng.sample(_CREW, 3)
    for who in changed:
        retired[who] = tuple(s for s in skills if s not in crew[who])
    chat = {
        "qualifications": [f"{who} | {', '.join(q)}" for who, q in retired.items()],
        "morning-requests": [f"{name} | {', '.join(jobs)}" for name, jobs in early.items()],
        "branch-requests": [f"{name} | {', '.join(jobs)}" for name, jobs in late.items()],
        "late-cover": [
            f"{s} | {', '.join(jobs)} | {name}" for s, scenarios in forecasts.items() for jobs, name in scenarios
        ],
        "next-quarter": ["Finance expects to allow double shifts in January. No approval yet."],
    }
    for messages in chat.values():
        rng.shuffle(messages)
    instructions = (
        f"Evaluate every tentative {category} opened 1–12 December 2026 inclusive for a client listed in "
        "#morning-requests at a branch in #branch-requests. Match all names and categories exactly. "
        f"These are alternative proposals. Start with a fresh pool of {staff} for each proposal. "
        "Use the signed replacements from training@northstar.example over #qualifications. The proposal owner "
        "is coordinating and cannot fill a duty. Everyone else can fill at most one duty over the whole day, "
        "and only with the exact qualification. Repeated duties need different people. Amounts are planning "
        "estimates with no effect on coverage.\n\n"
        "Fill the client's three morning duties. After lunch fill all three branch duties plus both additional "
        "duties in whichever late forecast occurs. Locate the applicable forecast group by the workstream of "
        f"the latest positive activity in {HISTORY_START} through {HISTORY_END} inclusive that was not reversed "
        "in that window. Reversals cancel the linked event by event number. Higher event number is later on "
        "a date. For that workstream, each line of #late-cover gives two extra duties and the person absent "
        "for the afternoon only. Exactly one of these four alternatives will occur. Someone absent after lunch "
        "can still work in the morning. Afternoon duties can be assigned after the forecast is revealed.\n\n"
        "Mark firm if one fixed morning assignment can be extended to cover every forecast, wait if all four "
        "can be covered separately but no single morning assignment works for all, partial if some but not "
        "all forecasts can be covered, and decline if none can. Record decisions only. Never book staff."
    )
    if paired:
        instructions += (
            "\n\nRelief amendment for this desk. For every otherwise firm proposal test for a separate backup. "
            "If there are two morning assignments sharing no morning worker, each of which on its own "
            "can be extended to cover every late forecast, mark backup instead of firm. "
            "The owner never works a duty and does not count towards overlap. The morning assignments are "
            "alternatives, not simultaneous shifts. Whichever morning team is chosen, its afternoon crew can "
            "use anyone who did not work that morning, subject to the usual rules. Leave wait, partial and "
            "decline classifications unchanged."
        )
    mail = [
        _mail("operations", f"Capacity review | {title}", instructions),
        _mail(
            "training",
            f"Signed replacements | {title}",
            "These qualifications replace the full rows.\n"
            + "\n".join(f"{name} | {', '.join(crew[name])}" for name in changed),
        ),
        _mail("planning", "November archive", "We allowed two duties per person only on last month's open house."),
    ]
    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. Check which tentative proposals we can commit to before "
        "the late forecast arrives. Record the coverage decisions under the current staffing policy. "
        "No bookings or outreach."
    )
    return World(prompt, title, "", mail, chat, rows, expected, choices=labels)
