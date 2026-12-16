"""Joint assignment of scarce branch attestations for discovery cases.

After local decisions and ledger restatement, each provisionally cleared
request competes for two independent sample sites. A site may witness one
request globally. Assignments are internal to the oracle; only dispositions
and the usual reporting totals are requested from the candidate.
"""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import date, timedelta
from itertools import combinations

from .discovery_evidence import World
from .discovery_evidence import build as base_world
from .discovery_history import (
    HISTORY_END,
    HISTORY_START,
    LAST_ACTIVITY,
    Interruption,
    Observation,
    _observations,  # pyright: ignore[reportPrivateUsage]
)
from .history import workstreams
from .selection import DOMAINS

_TODAY = date(2026, 12, 15)

# Compare additive priorities in the published order after count and bracketing.
_WAIT = "maximize waiting days"
_SIZE = "maximize register amount"
_DISTANCE = "minimize date distance"
_ERROR = "minimize percentage error"
_PRIORITIES = {
    "it_support": (_WAIT, _ERROR, _DISTANCE),
    "crm_outreach": (_SIZE, _WAIT, _ERROR),
    "marketing": (_DISTANCE, _SIZE, _ERROR),
    "developer": (_ERROR, _DISTANCE, _WAIT),
    "ecommerce": (_SIZE, _DISTANCE, _WAIT),
}
_CONTEXT = {
    "it_support": "Support wants to reduce long waits.",
    "crm_outreach": "Account leads want larger commitments covered.",
    "marketing": "Our campaign data ages quickly.",
    "developer": "Engineering wants the smallest discrepancies between reporting systems.",
    "ecommerce": "The warehouse wants the largest orders covered with the freshest matching evidence.",
}

type Site = tuple[str, str]
type Score = tuple[int, int, int, int, int, tuple[int, ...]]
type Choices = dict[str, dict[int, Score]]


def _options(domain: str, world: World, records: list[Observation]) -> Choices:
    sites: dict[int, Site] = {
        r["subject_id"]: (r["organization"], r["branch"]) for r in world.rows if r["subject_id"] in world.expected
    }
    bits = {site: 1 << i for i, site in enumerate(sorted(set(sites.values())))}
    latest = {r.subject: r for r in sorted(records, key=lambda r: (r.day, r.event))}
    choices: Choices = {}
    for row in world.rows:
        subject = row["subject_id"]
        if world.expected.get(subject) != "advance" or subject not in latest:
            continue
        target = latest[subject]
        peers = [
            p
            for p in records
            if p.organization != target.organization
            and p.stream == target.stream
            and p.region != target.region
            and abs((p.day - target.day).days) <= 6
        ]
        for a, b in combinations(peers, 2):
            if a.organization == b.organization:
                continue
            mask = bits[sites[a.subject]] | bits[sites[b.subject]]
            bracket = min(a.units, b.units) <= target.units <= max(a.units, b.units)
            # Percentage difference between target and the mean, rounded upward
            # separately per approval. Do not round the mean itself.
            numerator = 50 * abs(a.units + b.units - 2 * target.units)
            metrics = {
                _WAIT: (_TODAY - date.fromisoformat(row["opened"])).days,
                _SIZE: row["amount"],
                _DISTANCE: -abs((a.day - target.day).days) - abs((b.day - target.day).days),
                _ERROR: -((numerator + target.units - 1) // target.units),
            }
            first, second, third = _PRIORITIES[domain]
            score: Score = (1, int(bracket), metrics[first], metrics[second], metrics[third], (-subject,))
            # Same receiving firm and donor sites imply identical future choices.
            by_site = choices.setdefault(target.organization, {})
            by_site[mask] = max(score, by_site.get(mask, score))
    return choices


def _assign(choices: Choices) -> set[int]:
    # Process each receiving organization once. Retaining the best solution
    # for a used-site mask is exact because future firms see the same supplies.
    states: dict[int, Score] = {0: (0, 0, 0, 0, 0, ())}
    for offers in choices.values():
        following = states.copy()
        for used, best in states.items():
            for supply, offer in offers.items():
                if used & supply:
                    continue
                combined: Score = (
                    best[0] + 1,
                    best[1] + offer[1],
                    best[2] + offer[2],
                    best[3] + offer[3],
                    best[4] + offer[4],
                    tuple(sorted(best[5] + offer[5], reverse=True)),
                )
                total = used | supply
                if total not in following or combined > following[total]:
                    following[total] = combined
        states = following
    return {-n for n in max(states.values())[5]}


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 19 <= number <= 999:
        raise ValueError("Assignment cases require a number from 19 through 999")
    base = base_world(domain, number)
    seed = 200000 + (DOMAINS.index(domain) + 1) * 10000 + number
    rng = random.Random(seed)
    room = rng.choice(("branch-exchange", "audit-partners", "mutual-assurance"))
    gaps: list[Interruption] = []
    for stream in rng.sample(workstreams(domain), 2):
        first = date.fromisoformat(HISTORY_START) + timedelta(days=rng.randint(0, 12))
        gaps.append(Interruption(stream, first, first + timedelta(days=3)))

    charter = [
        "Planning draft. We asked whether each branch could certify two comparisons.",
        "Signed exchange terms for December replace the draft. A site means the exact registered organization "
        "and branch together. Each site can supply just one witness across the entire plan, even if the site "
        "has several eligible requests. Two branches of one firm have separate allowances.",
        "Each approval needs two witnesses from different organizations, both outside the organization being "
        "approved. Each witness must come from a different journal region than the approval. They may share "
        "a region with each other. Use activity regions regardless of the signing office.",
        "Approve at most one request per registered organization. Receiving approval does not consume the "
        "right to witness for another firm. Its chosen activity may serve as a witness elsewhere. Reciprocal "
        "support is allowed.",
        "We confirmed the following import faults. Exclude these original postings even if now corrected. "
        "All reversals still apply.",
        *(f"{g.stream} affected from {g.start} through {g.end} inclusive." for g in gaps),
    ]
    mail = [m.copy() for m in base.mail]
    [note] = [
        m for m in mail if m["subject"] == f"Operating note | {base.title}" and m["from"] == "policy@northstar.example"
    ]
    note["body"] += (
        "\n\nDecember amendment. These are provisional decisions. Before marking anything, apply the "
        "mutual assurance agreement from standards@northstar.example. It can only move an approval to review. "
        "The evidence reuse rule above applies to local clearance only. Scope and reporting stay unchanged."
    )
    mail.insert(
        rng.randrange(len(mail) + 1),
        {
            "from": "standards@northstar.example",
            "to": note["to"],
            "labels": ["INBOX"],
            "subject": f"Mutual assurance agreement | {base.title}",
            "body": (
                "We have fewer independent signers than expected. Use the signed terms and import exceptions in "
                f"#{room} to decide which local approvals can go ahead. This is an internal check. Do not contact "
                "witnesses or record assignments.\n\n"
                f"Use the operational history of every eligible request. Take original activity from {HISTORY_START} "
                f"through {LAST_ACTIVITY} inclusive, regardless of the request dates. Remove faulty imports and "
                f"originals reversed by {HISTORY_END} inclusive, matching each reversal to its original entry. "
                "Apply these exclusions both to requests and to witnesses.\n\n"
                "For each provisional approval use its latest surviving entry, highest event number on the same date. "
                "Without one it needs review. A witness is any surviving entry from an eligible request, including "
                "one under review, in the same workstream as the approval's chosen entry and within six calendar "
                "days either side, including the day itself. Assign exactly two witnesses per final approval.\n\n"
                "Choose the entire plan together. First maximize the number approved. Then maximize how many of "
                "those have activity units between their two witness values inclusive. A pair on the same side "
                f"is allowed. {_CONTEXT[domain]} To break remaining ties, "
                f"{', then '.join(_PRIORITIES[domain])}.\n\n"
                "Compare plan totals across final approvals only. Waiting days run from opening to 15 December 2026 "
                "by date subtraction. Register amount is the raw request amount. Date distance adds the absolute "
                "calendar-day gaps from each witness to the chosen activity date. Percentage error is the absolute "
                "difference between the mean of the two witness unit counts and the chosen activity units, divided "
                "by the chosen activity units. Round up to a whole percentage point separately for each approval. "
                "Keep exact values until that rounding.\n\n"
                "If still tied, compare the ascending numeric lists of approved request record numbers and prefer "
                "the smaller number at the first difference. Any assignment yielding the same winning list works. "
                "Mark these approvals advance and every other eligible request review. Report raw register amounts."
            ),
        },
    )
    observations = _observations(base, domain, seed, gaps)
    chosen = _assign(_options(domain, base, observations))
    decisions = {subject: "advance" if subject in chosen else "review" for subject in base.expected}
    return replace(base, chat={**base.chat, room: charter}, mail=mail, expected=decisions)
