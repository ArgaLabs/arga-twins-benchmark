"""Audit paired field trials by exact randomization with joint, step-down testing."""

from __future__ import annotations

import random
from collections import Counter
from datetime import date, timedelta
from itertools import product
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_FIRMS = (
    "Clifton Group",
    "Clifton Group West",
    "Glenmont Trading",
    "Glenmont Traders",
    "Seabank Supply",
    "Seabank Services",
)
_SITES = ("North Hall", "North Hall East", "West Park", "West Parkway")
_OFFICERS: tuple[str, ...] = ("Eli Ward", "Ellie Ward", "Sam Ng", "Sam Ngo", "Lee Bell", "Lea Bell")
_CHOICES = ("exclude", "repeat", "retain", "monitor", "inspect", "expand")
_SIGNS = tuple(product((1, -1), repeat=len(_SITES)))


class Trial(NamedTuple):
    title: str
    change: str
    success: str
    cohorts: tuple[str, ...]


_TRIALS = {
    "it_support": Trial(
        "Guided troubleshooting trial",
        "a guided troubleshooting checklist",
        "tickets resolved on first contact",
        ("Device setup", "Guest access", "Account recovery", "Room equipment"),
    ),
    "crm_outreach": Trial(
        "Partner introduction trial",
        "a shorter introduction sequence",
        "introductions resulting in a booked meeting",
        ("New accounts", "Existing clients", "Partner referrals", "Inbound enquiries"),
    ),
    "marketing": Trial(
        "Campaign signup trial",
        "a shorter signup form",
        "visitors completing registration",
        ("Webinars", "Product tours", "Field events", "Newsletter"),
    ),
    "developer": Trial(
        "Build verification trial",
        "a new build cache",
        "builds passing verification within the target time",
        ("Small patches", "Dependency updates", "Migrations", "Release builds"),
    ),
    "ecommerce": Trial(
        "Order handling trial",
        "a revised packing checklist",
        "orders accepted on the first scan",
        ("Store pickup", "Express shipping", "Standard shipping", "Exchanges"),
    ),
}

type Row = dict[str, Any]
type Key = tuple[str, str, str]  # Firm, branch, cohort.
type Window = tuple[str, str]
type Vector = tuple[int, ...]


def _test(effects: dict[str, Vector], *, joint: bool = True, step_down: bool = True) -> set[str]:
    # A branch receives one assignment shared across every cohort.
    scores = {
        name: [sum(n * s for n, s in zip(gains, signs, strict=True)) for signs in _SIGNS]
        for name, gains in effects.items()
    }
    accepted: set[str] = set()
    if not joint:
        return {k for k, row in scores.items() if sum(n >= row[0] for n in row) <= 2}
    remaining = set(scores)
    while remaining:
        best = max(scores[k][0] for k in remaining)
        reference = remaining if step_down else scores.keys()
        hits = sum(any(scores[k][i] >= best for k in reference) for i in range(len(_SIGNS)))
        if hits > 2:
            break
        accepted.update(k for k in remaining if scores[k][0] == best)
        remaining.difference_update(accepted)
    return accepted


def _decide(
    gains: dict[Key, int],
    excluded: set[Key],
    trial: Trial,
    *,
    joint: bool = True,
    step_down: bool = True,
) -> dict[Key, str]:
    result: dict[Key, str] = {}
    for firm in _FIRMS:
        effects: dict[str, Vector] = {}
        for cohort in trial.cohorts:
            keys = [(firm, site, cohort) for site in _SITES]
            if sum(k not in excluded for k in keys) >= 3:
                effects[cohort] = tuple(gains[k] if k not in excluded else 0 for k in keys)
        passed = _test(effects, joint=joint, step_down=step_down)
        for cohort in trial.cohorts:
            for site in _SITES:
                key = firm, site, cohort
                if key in excluded:
                    result[key] = "exclude"
                elif cohort not in effects:
                    result[key] = "repeat"
                elif cohort not in passed:
                    result[key] = "retain"
                elif sum(effects[cohort]) < 10:
                    result[key] = "monitor"
                else:
                    result[key] = "expand" if gains[key] > 0 else "inspect"
    return result


def _screen(
    ids: dict[Key, int], domain: str, seed: int, rng: random.Random
) -> tuple[dict[str, Window], dict[str, Window], set[Key]]:
    evidence: dict[Key, list[tuple[str, str]]] = {}
    for key, sid in ids.items():
        rows = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
        removed = {r["reverses_event_id"] for r in rows if r["units"] < 0}
        evidence[key] = [
            (r["workstream"], r["occurred_on"]) for r in rows if r["units"] > 0 and r["event_id"] not in removed
        ]

    def window() -> Window:
        start = date.fromisoformat(HISTORY_START) + timedelta(days=rng.randrange(20))
        return start.isoformat(), (start + timedelta(days=rng.randrange(2))).isoformat()

    def flagged(terms: dict[str, Window]) -> set[Key]:
        return {k for k, rows in evidence.items() if any(terms[s][0] <= d <= terms[s][1] for s, d in rows)}

    for _ in range(100):
        posted = {stream: window() for stream in workstreams(domain)}
        changes = {stream: window() for stream in rng.sample(list(posted), 4)}
        current, stale = flagged(posted | changes), flagged(posted)
        if 13 <= len(current) <= 22 and len(current - stale) >= 5 and len(stale - current) >= 5:
            return posted, changes, current
    raise ValueError("Trial must have material instrument corrections")


def _effects(trial: Trial, excluded: set[Key], rng: random.Random) -> tuple[dict[Key, int], dict[Key, str]]:
    for _ in range(200):
        gains: dict[Key, int] = {}
        for firm in _FIRMS:
            # Include subtle effects, mixed responses and adverse shifts.
            profiles = [
                [rng.randint(3, 6) for _ in _SITES],
                [rng.randint(1, 3) for _ in _SITES],
                [-1, rng.randint(3, 5), rng.randint(3, 5), rng.randint(3, 5)],
                [rng.randint(-6, 4) for _ in _SITES],
            ]
            rng.shuffle(profiles)
            for cohort, profile in zip(trial.cohorts, profiles, strict=True):
                rng.shuffle(profile)
                for site, effect in zip(_SITES, profile, strict=True):
                    gains[firm, site, cohort] = effect
        expected = _decide(gains, excluded, trial)
        counts = Counter(expected.values())
        if min(counts[c] for c in _CHOICES) < 1 or counts["monitor"] < 3 or counts["retain"] < 8:
            continue
        variants = (
            _decide(gains, excluded, trial, joint=False),
            _decide(gains, excluded, trial, step_down=False),
        )
        if all(sum(out[k] != v for k, v in expected.items()) >= 6 for out in variants):
            return gains, expected
    raise ValueError("No consequential joint test")


_PROTOCOL = (
    "Take the pending register records opened 14 December 2026 for these exact cohorts at the firms and "
    "branches on #trial-roster. Use only the named recorder in the owner field. Exact names matter. "
    "Archived categories and records outside that scope are untouched. Each branch ran both methods, one "
    "in each period. The pilot period on the roster applies to every cohort at that branch. Apply the "
    "signed sequence corrections from the field office first.\n\n"
    "The register amount is the first period's successes out of 100. The second period's counts out of 100 "
    "are on #second-period. A branch gain is pilot successes minus usual-method successes. Higher is better. "
    "Each register record represents one paired observation. Its journal lists the operational inputs to "
    "that measurement from 2026-11-24 through 2026-12-14 inclusive, including activity before opening. "
    "Remove each positive entry reversed during that period by event ID. Ignore all negative entries. "
    "If any remaining positive falls inside the outage for its workstream, mark that record exclude. Use "
    "#instrument-log as corrected by the signed instrument report. Outage dates are inclusive. Neither units "
    "nor region matters. Without such a hit the pair is valid.\n\n"
    "Analyze each firm separately. A cohort with fewer than three valid branches cannot be tested. Mark its "
    "valid pairs repeat and leave it out of the comparison family. For each testable cohort the score is "
    "the sum of its four branch gains, using zero at excluded sites. Keep genuine zero gains valid. "
    "The observed score uses the corrected pilot assignments.\n\n"
    "The pilot order was randomized independently by branch and shared across cohorts. For the exact test "
    "list all 16 equally likely ways to keep or reverse the sign of each branch's gain. Use the SAME branch "
    "signs across all cohorts for a given assignment. Recompute each score under those signs. Include the "
    "observed assignment and count each assignment separately even when scores coincide.\n\n"
    "Start with all testable cohorts at the firm. Take the highest observed score among those remaining. "
    "Count the assignments where ANY remaining cohort's recomputed score reaches or exceeds that observed "
    "score. Count an assignment once even if several cohorts reach it. If at most two assignments qualify, "
    "pass every cohort tied at that observed score, remove them together and repeat with the rest. "
    "Otherwise stop. Every remaining cohort fails. Keep even weak or adverse responses in the comparison "
    "until this procedure removes them. Do not pool firms.\n\n"
    "For valid pairs in a failed cohort mark retain. For a passing cohort with observed score below 10 "
    "mark all valid pairs monitor. Otherwise mark each valid pair expand for a positive gain or inspect "
    "for a zero or negative gain. The practical threshold applies only after testing. Keep all exclusions. "
    "Record the findings only. No announcements or changes to live operations."
)


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 371 <= number <= 378:
        raise ValueError("Controlled trials require 371 through 378")
    trial = _TRIALS[domain]
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    keys = [(firm, site, cohort) for firm in _FIRMS for site in _SITES for cohort in trial.cohorts]
    numbers = iter(rng.sample(range(1, 10001), len(keys) * 2))
    ids = {key: next(numbers) for key in keys}
    posted, changes, excluded = _screen(ids, domain, seed, rng)
    gains, outcomes = _effects(trial, excluded, rng)
    chat: dict[str, list[str]] = {
        "trial-roster": [],
        "second-period": [],
        "instrument-log": [f"{s} — {a} through {b}" for s, (a, b) in posted.items()],
    }
    switches: list[str] = []
    rows: list[Row] = []
    for firm in _FIRMS:
        correction = rng.choice(_SITES)
        for site in _SITES:
            owner = rng.choice(_OFFICERS)
            first = rng.choice((True, False))
            posted_first = first != (site == correction)
            chat["trial-roster"].append(f"{firm} / {site} — {owner}, pilot {'first' if posted_first else 'second'}.")
            if site == correction:
                switches.append(f"{firm} / {site} — pilot {'first' if first else 'second'}.")
            returns: list[str] = []
            for cohort in trial.cohorts:
                key = firm, site, cohort
                early = rng.randint(40, 86)
                later = early + (-gains[key] if first else gains[key])
                returns.append(f"{cohort} {later}")
                row: Row = {
                    "subject_id": ids[key],
                    "organization": firm,
                    "branch": site,
                    "owner": owner,
                    "category": cohort,
                    "opened": "2026-12-14",
                    "amount": early,
                    "state": "pending",
                }
                old: Row = {**row, "subject_id": next(numbers), "amount": early + rng.choice((-5, 5))}
                match rng.randrange(4):
                    case 0:
                        old["owner"] = rng.choice([n for n in _OFFICERS if n != owner])
                    case 1:
                        old["state"] = "withdrawn"
                    case 2:
                        old["category"] = cohort + " archive"
                    case _:
                        old["opened"] = "2026-12-13"
                rows.extend((row, old))
            chat["second-period"].append(f"{firm} / {site} — {', '.join(returns)}.")
    rng.shuffle(rows)

    def letter(sender: str, subject: str, body: str) -> Row:
        return {
            "from": f"{sender}@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }

    mail = [
        letter(
            "methods",
            f"Signed protocol | {trial.title}",
            f"Cohorts — {', '.join(trial.cohorts)}. Successes are {trial.success}.\n\n" + _PROTOCOL,
        ),
        letter(
            "field",
            "Signed sequence corrections",
            "Replace the pilot period at these sites in every cohort. Recorders are unchanged.\n" + "\n".join(switches),
        ),
        letter(
            "instruments",
            "Signed instrument report",
            "Replace just these outage windows in the instrument log for the whole study.\n"
            + "\n".join(f"{s} — {a} through {b}" for s, (a, b) in changes.items()),
        ),
        letter(
            "planning", "January draft", "The next study may test cohorts individually. The current protocol stands."
        ),
    ]
    rng.shuffle(mail)
    prompt = (
        f"{trial.title} · 15 December 2026. Our field teams tested {trial.change}. "
        "Audit the results using the signed protocol and corrections. Record each finding in the register. "
        "Leave everything else untouched. No external contact or rollout."
    )
    return World(prompt, trial.title, "", mail, chat, rows, {ids[k]: v for k, v in outcomes.items()}, choices=_CHOICES)
