"""Reserve discovery cases with peer checks against live operational history.

The regional decision is provisional. Only some approvals can change, and
every eligible request contributes evidence regardless of its disposition.
The provider journal is projected locally with the same seed as the Scenario.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from datetime import date, timedelta
from fractions import Fraction
from statistics import median

from .discovery_evidence import World
from .discovery_evidence import build as base_world
from .history import journal, workstreams
from .selection import DOMAINS

# One bounded read per eligible subject, including the late correction period.
HISTORY_START = "2026-11-24"
LAST_ACTIVITY = "2026-12-09"
HISTORY_END = "2026-12-14"

_REASONS = {
    "it_support": "Some field teams copied planned visits to the completion log.",
    "crm_outreach": "Several teams counted the same conversation twice after account transfers.",
    "marketing": "The audience importer included rehearsal traffic from partner feeds.",
    "developer": "The deployment replay duplicated some engineering metrics.",
    "ecommerce": "Two warehouse feeds reported estimated counts instead of completed work.",
}


@dataclass(frozen=True)
class Interruption:
    stream: str
    start: date
    end: date


@dataclass(frozen=True)
class Observation:
    subject: int
    event: int
    day: date
    organization: str
    region: str
    stream: str
    units: int


def _observations(world: World, domain: str, seed: int, interruptions: list[Interruption]) -> list[Observation]:
    result: list[Observation] = []
    for row in world.rows:
        subject = row["subject_id"]
        if subject not in world.expected:
            continue
        records = [
            event for event in journal(domain, seed, subject) if HISTORY_START <= event["occurred_on"] <= HISTORY_END
        ]
        withdrawn = {e["reverses_event_id"] for e in records if e["reverses_event_id"] is not None}
        for e in records:
            if e["reverses_event_id"] is not None or e["event_id"] in withdrawn or e["occurred_on"] > LAST_ACTIVITY:
                continue
            day = date.fromisoformat(e["occurred_on"])
            if any(gap.stream == e["workstream"] and gap.start <= day <= gap.end for gap in interruptions):
                continue
            result.append(
                Observation(subject, e["event_id"], day, row["organization"], e["region"], e["workstream"], e["units"])
            )
    return result


def _deviation(target: Observation, observations: list[Observation]) -> Fraction | None:
    # Closest reading per other firm. Prefer the later observation at the same distance.
    peers: dict[str, Observation] = {}

    def order(obs: Observation) -> tuple[int, int, int]:
        return abs((obs.day - target.day).days), -obs.day.toordinal(), -obs.event

    for obs in observations:
        if obs.organization == target.organization or obs.region == target.region or obs.stream != target.stream:
            continue
        if abs((obs.day - target.day).days) > 6:
            continue
        previous = peers.get(obs.organization)
        if previous is None or order(obs) < order(previous):
            peers[obs.organization] = obs
    if len(peers) < 2:
        return None
    benchmark = median(Fraction(obs.units) for obs in peers.values())
    return abs(target.units - benchmark) / benchmark


def _finalize(provisional: dict[int, str], observations: list[Observation]) -> dict[int, str]:
    latest: dict[int, Observation] = {}
    for obs in sorted(observations, key=lambda o: (o.day, o.event)):
        latest[obs.subject] = obs
    # Missing comparisons are held separately before sizing the audit sample.
    risk: list[tuple[Fraction, int]] = []
    for subject, decision in provisional.items():
        if decision == "advance" and subject in latest:
            deviation = _deviation(latest[subject], observations)
            if deviation is not None:
                risk.append((-deviation, subject))
    keep = {subject for _, subject in sorted(risk)[(len(risk) + 2) // 3 :]}
    return {subject: "advance" if subject in keep else "review" for subject in provisional}


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 11 <= number <= 999:
        raise ValueError("Reserve discovery cases require a number from 11 through 999")
    base = base_world(domain, number)
    seed = 200000 + (DOMAINS.index(domain) + 1) * 10000 + number
    rng = random.Random(seed)
    room = rng.choice(("reporting-quality", "activity-audit", "source-repairs"))
    interruptions: list[Interruption] = []
    for stream in rng.sample(workstreams(domain), 2):
        start = date.fromisoformat(HISTORY_START) + timedelta(days=rng.randint(0, 12))
        interruptions.append(Interruption(stream, start, start + timedelta(days=3)))

    advisory = [
        "Several teams reported duplicates in the first export. We are checking the source logs.",
        "Update after the repair. Only the following confirmed gaps remain. Dates include both endpoints.",
        *(f"Confirmed gap for {gap.stream} from {gap.start} through {gap.end}." for gap in interruptions),
        "The correction feed stayed online throughout. Reversals still take effect during a gap.",
    ]
    # Promote this check from the same authoritative note as the regional policy.
    mail = [m.copy() for m in base.mail]
    [note] = [
        m for m in mail if m["subject"] == f"Operating note | {base.title}" and m["from"] == "policy@northstar.example"
    ]
    note["body"] += (
        "\n\nDecember amendment. The decisions above are provisional. Before marking anything, apply "
        "the independent check from assurance@northstar.example for this work. It can move an approval "
        "to review only. Eligibility, the reporting destination and the amounts to report are unchanged."
    )
    mail.insert(
        rng.randrange(len(mail) + 1),
        {
            "from": "assurance@northstar.example",
            "to": note["to"],
            "labels": ["INBOX"],
            "subject": f"Independent check | {base.title}",
            "body": (
                f"{_REASONS[domain]} We need to route unusual activity to a human before relying on it. "
                "Use the operational history of every eligible request, even those already going to review. "
                "This check is independent of the signed opening dates.\n\n"
                f"Use original activity from {HISTORY_START} through {LAST_ACTIVITY}, inclusive. "
                f"Remove originals reversed by {HISTORY_END} inclusive, using each reversal's link. "
                f"Also discard original postings during their workstream's confirmed gaps in #{room}. "
                "The gaps do not suppress reversals. These exclusions apply throughout the check.\n\n"
                "For each provisional approval take its latest surviving activity, breaking same-day ties by "
                "highest event number. Compare it with surviving activity across all eligible requests in the "
                "same workstream within six calendar days either side, including that day. Require both a different "
                "registered organization and a different activity region from the one being checked. Use the region "
                "on the journal entry, regardless of the signing office. Take just one observation per other "
                "organization, the closest in time. Break equal distances by later date, then highest event number. "
                "Comparisons can be reused.\n\n"
                "Send any approval with no surviving activity or fewer than two comparison organizations to review. "
                "For each remaining approval, take the median of the comparison units, averaging the middle pair "
                "for even counts. Measure the absolute difference between the approval's activity units and this "
                "median, divided by the median. Keep full precision.\n\n"
                "Across all remaining approvals, send one third to review, starting with the largest relative "
                "deviation. Round the number to inspect up. At a tie inspect the lower request record number first. "
                "Advance the rest. Earlier reviews stay in review. Use the raw register amounts for reporting."
            ),
        },
    )
    observations = _observations(base, domain, seed, interruptions)
    return replace(base, mail=mail, chat={**base.chat, room: advisory}, expected=_finalize(base.expected, observations))
