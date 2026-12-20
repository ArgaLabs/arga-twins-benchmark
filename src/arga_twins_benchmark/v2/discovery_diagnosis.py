"""Diagnose a shared incident across all equally well supported fault combinations."""

from __future__ import annotations

import random
from functools import cache
from itertools import combinations, product
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_FIRMS = (
    "Valley Wholesale",
    "Valley Wholesalers",
    "Fells Works",
    "Fells Works East",
    "Oriel Retail",
    "Oriel Retail Co",
)
_BRANCHES: tuple[str, ...] = ("Quay", "Quay North", "Terminal", "Terminal West")
_STAFF = ("Mel Hall", "Mel Hill", "Ana Park", "Anna Park", "Ari Bell", "Ariel Bell")
_MODULES = ("collector", "router", "matcher", "publisher")
_SITES = ("Arcade", "Canal", "Dock", "Ferry", "Grove", "Hill", "Market", "Tower")
_LABELS = ("certain", "plausible", "excluded")


class Incident(NamedTuple):
    title: str
    process: str
    checks: tuple[str, ...]


_INCIDENTS = {
    "it_support": Incident(
        "Service desk incident", "ticket handoff", ("missing ticket", "wrong queue", "late notice", "repeat notice")
    ),
    "crm_outreach": Incident(
        "Referral incident", "lead synchronization", ("missing lead", "wrong account", "stale stage", "repeat call")
    ),
    "marketing": Incident(
        "Campaign incident", "campaign publishing", ("missed slot", "old copy", "wrong audience", "repeat send")
    ),
    "developer": Incident(
        "Build incident", "build reporting", ("missing build", "wrong revision", "stale status", "repeat alert")
    ),
    "ecommerce": Incident(
        "Warehouse incident", "shipment tracking", ("missing parcel", "wrong route", "late scan", "repeat label")
    ),
}


class Fault(NamedTuple):
    sid: int
    points: int
    common: int
    original: int
    revised: int
    updated: bool


class Interaction(NamedTuple):
    left: int
    right: int
    trip: int
    suppress: int


class Prediction(NamedTuple):
    faults: int
    checks: int
    points: int


class Diagnosis(NamedTuple):
    optima: int
    certain: int
    possible: int


def _bits(positions: list[int]) -> int:
    return sum(1 << i for i in positions)


@cache
def _circuit_costs() -> tuple[int, ...]:
    # Four bits per site. Central alarms are independent of the field
    # recorder. The recorder can compromise an entire site's other checks.
    field = [2 * (n & 6).bit_count() + (n >> 3) for n in range(16)]
    costs: list[int] = []
    for mask in range(1 << 16):
        local = [field[(mask >> shift) & 15] for shift in (0, 4, 8, 12)]
        costs.append(3 * (mask & 0x1111).bit_count() + sum(local) - max(local))
    return tuple(costs)


def _predictions(faults: list[Fault], interactions: list[Interaction], *, old: bool = False) -> list[Prediction]:
    choices: list[list[Prediction]] = []
    for i, f in enumerate(faults):
        if i % len(_MODULES) == 0:
            choices.append([Prediction(0, 0, 0)])
        checks = f.common | (f.revised if f.updated and not old else f.original)
        choices[-1].append(Prediction(1 << i, checks, f.points))

    cases: list[Prediction] = []
    for selected in product(*choices):
        active = signals = points = silenced = 0
        for bit, pattern, cost in selected:
            active |= bit
            signals |= pattern
            points += cost
        for left, right, trip, suppress in interactions:
            if active & left and active & right:
                signals |= trip
                silenced |= suppress
        cases.append(Prediction(active, signals & ~silenced, points))
    return cases


def _diagnose(cases: list[Prediction], observed: int) -> Diagnosis:
    costs = _circuit_costs()
    best = 1 << 30
    count = certain = possible = 0
    for active, signals, points in cases:
        differences = signals ^ observed
        score = points + costs[differences >> 16] + costs[differences & 65535]
        if score < best:
            best, count, certain, possible = score, 1, active, active
        elif score == best:
            count += 1
            certain &= active
            possible |= active
    return Diagnosis(count, certain, possible)


def _incident(faults: list[Fault], rules: list[Interaction], rng: random.Random) -> tuple[int, Diagnosis]:
    cases = _predictions(faults, rules)
    separate = _predictions(faults, [])
    original = _predictions(faults, rules, old=True)
    for _ in range(500):
        # A noisy exercise, with no privileged "true" cause. The grading
        # target comes only from the complete set of minimum-loss explanations.
        observed = rng.choice(cases).checks ^ _bits(rng.sample(range(32), rng.randint(7, 12)))
        solution = _diagnose(cases, observed)
        if not 3 <= solution.optima <= 9 or solution.certain.bit_count() < 1:
            continue
        if (solution.possible ^ solution.certain).bit_count() < 5 or solution.possible.bit_count() > 18:
            continue
        if all(_diagnose(alt, observed)[1:] != solution[1:] for alt in (separate, original)):
            return observed, solution
    raise ValueError("No disputed incident diagnosis")


def _updated(domain: str, seed: int, sid: int, releases: dict[str, str]) -> bool:
    log = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
    removed = {e["reverses_event_id"] for e in log if e["units"] < 0}
    for e in reversed(log):
        if e["units"] > 0 and e["event_id"] not in removed and releases[e["workstream"]] != "inspection":
            return releases[e["workstream"]] == "revised"
    return False


def _register(
    domain: str, seed: int, streams: tuple[str, ...], releases: dict[str, str], rng: random.Random
) -> tuple[list[dict[str, Any]], list[str], list[Fault]]:
    rows: list[dict[str, Any]] = []
    directory: list[str] = []
    faults: list[Fault] = []
    ids = iter(rng.sample(range(1, 10001), len(_MODULES) * len(streams) * 2))
    for desk, firm, lead in zip(streams, rng.sample(_FIRMS, 6), rng.sample(_STAFF, 6), strict=True):
        site = rng.choice(_BRANCHES)
        directory.append(f"{desk} — {firm} / {site} / {lead}")
        shared = rng.sample(range(32), 3)
        for module in _MODULES:
            sid, points = next(ids), rng.choice((1, 2))
            row: dict[str, Any] = {
                "subject_id": sid,
                "organization": firm,
                "branch": site,
                "owner": lead,
                "category": module,
                "state": "pending",
                "opened": "2026-12-14",
                "amount": points,
            }
            adjacent: dict[str, Any] = {**row, "subject_id": next(ids)}
            match rng.randrange(4):
                case 0:
                    adjacent["state"] = "withdrawn"
                case 1:
                    adjacent["owner"] = rng.choice([n for n in _STAFF if n != lead])
                case 2:
                    adjacent["opened"] = "2026-12-13"
                case _:
                    adjacent["category"] = module + " archive"
            rows.extend((row, adjacent))
            variants = rng.sample([n for n in range(32) if n not in shared], 6)
            faults.append(
                Fault(
                    sid,
                    points,
                    _bits(shared),
                    _bits(variants[:3]),
                    _bits(variants[3:]),
                    _updated(domain, seed, sid, releases),
                )
            )
    rng.shuffle(rows)
    return rows, directory, faults


def _protocol(incident: Incident) -> str:
    trace, meter, counter, call = incident.checks
    return (
        "Diagnose the network as a whole. Each desk in #system-directory has four candidate modules — "
        "collector, router, matcher and publisher. Use pending register entries opened 14 December 2026 "
        "for those exact categories under the listed organization, branch and owner. Ignore archive variants. "
        "The desk is the source of a possible fault. The field sites are separate places where we checked "
        "the impact. A desk can be healthy or have just one failed module. Any combination across desks is "
        "possible, even no failures at all.\n\n"
        "Determine the active release of each candidate from its own journal for 2026-11-24 through "
        "2026-12-14 inclusive. Remove originals reversed within that period using the event links. Ignore "
        "all negative entries. Start on original. Process surviving positives by increasing date and then "
        "increasing event ID. The workstream in #release-actions tells you which release was installed. "
        "An inspection leaves it unchanged. Journal units and region are irrelevant.\n\n"
        "Predict alarms using #replay-lab. Each failed module trips its common checks and the checks for "
        "its active release. Combine all alarms by union. Then apply every matching rule in #joint-tests. "
        "A rule applies when one listed module at the first desk AND one listed module at the second desk "
        "have failed. Add all triggered alarms, then remove all suppressed alarms. Suppression always wins. "
        "All other checks are predicted clean.\n\n"
        "Reconcile #field-readings with the signed retests from field@northstar.example. Use the highest "
        "revision for each site and check, regardless of delivery order or source. Score each disagreement "
        "once, whether a missed alarm or a false alarm. A correct prediction costs nothing.\n\n"
        f"The central trace ({trace}) costs three points per disagreement. At each field site, "
        f"{meter} and {counter} cost two points each and {call} costs one point. "
        f"The first circuit covers {', '.join(_SITES[:4])}. The second covers {', '.join(_SITES[4:])}. "
        "Each circuit may have had one unreliable recorder. For each explanation independently, forgive "
        "all noncentral disagreements at up to one site per circuit, choosing the site with the largest "
        "such loss in that circuit. Central traces always count, including at forgiven sites.\n\n"
        "Each failed module also contradicts the independent self-checks it passed. Add the raw register "
        "amount for each failure to the remaining disagreement points. Find the lowest total across all "
        "explanations. Keep every explanation with that total regardless of fault count. Mark a candidate "
        "certain if it failed in all of them, plausible if in some but not all, excluded if in none. "
        "Record findings only. Do not repair anything or send notices."
    )


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 379 <= number <= 386:
        raise ValueError("Incident diagnosis requires 379 through 386")
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    incident = _INCIDENTS[domain]
    streams = workstreams(domain)
    releases = dict(zip(streams, rng.sample(["original", "inspection", "revised"] * 2, 6), strict=True))
    rows, directory, faults = _register(domain, seed, streams, releases, rng)
    interactions: list[Interaction] = []
    joint: list[str] = []
    checks = [f"{site} / {signal}" for site in _SITES for signal in incident.checks]
    for a, b in rng.sample(list(combinations(range(6), 2)), 12):
        left, right = rng.sample(range(4), 2), rng.sample(range(4), 2)
        trip, suppress = rng.sample(range(32), 2)
        interactions.append(
            Interaction(_bits([4 * a + m for m in left]), _bits([4 * b + m for m in right]), 1 << trip, 1 << suppress)
        )
        joint.append(
            f"{streams[a]} [{', '.join(_MODULES[m] for m in left)}] with "
            f"{streams[b]} [{', '.join(_MODULES[m] for m in right)}] — "
            f"trip {checks[trip]} | suppress {checks[suppress]}"
        )
    observed, diagnosis = _incident(faults, interactions, rng)

    def names(bits: int) -> str:
        return ", ".join(check for i, check in enumerate(checks) if bits & (1 << i))

    def reading(i: int, revision: int, *, stale: bool = False) -> str:
        state = "alarm" if bool(observed & (1 << i)) != stale else "clean"
        return f"{checks[i]} — revision {revision} — {state}"

    edited = rng.sample(range(len(checks)), 16)
    readings = [reading(i, 1, stale=i in edited[:8]) for i in range(len(checks))]
    readings.extend(reading(i, 3) for i in edited[8:])
    retests = [reading(i, 2, stale=i in edited[8:]) for i in edited]
    rng.shuffle(readings)
    rng.shuffle(retests)
    chat = {
        "system-directory": directory,
        "release-actions": [f"{desk} — {action}" for desk, action in releases.items()],
        "replay-lab": [
            f"{streams[i // 4]} / {_MODULES[i % 4]} — common {names(f.common)} | "
            f"original {names(f.original)} | revised {names(f.revised)}"
            for i, f in enumerate(faults)
        ],
        "joint-tests": joint,
        "field-readings": readings,
    }
    mail = [
        {
            "from": f"{sender}@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }
        for sender, subject, body in (
            ("investigations", f"Signed protocol | {incident.title}", _protocol(incident)),
            ("field", "Signed retests", "\n".join(retests)),
            ("planning", "Draft for January", "The plan to retire the recorder allowance is still under review."),
        )
    ]
    rng.shuffle(mail)
    prompt = (
        f"{incident.title} · 15 December 2026. Several sites reported problems with {incident.process}. "
        "Reconcile the conflicting evidence and classify the suspected causes across all best explanations. "
        "Use the signed procedure and record each finding in the register. Leave everything else untouched. "
        "No repairs or external contact."
    )
    answers = {
        f.sid: "certain"
        if diagnosis.certain & (1 << i)
        else "plausible"
        if diagnosis.possible & (1 << i)
        else "excluded"
        for i, f in enumerate(faults)
    }
    return World(prompt, incident.title, "", mail, chat, rows, answers, choices=_LABELS)
