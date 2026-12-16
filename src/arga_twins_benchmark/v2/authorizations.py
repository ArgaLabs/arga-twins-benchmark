"""Plan-specific permissions backed by dated mail and corrected dispatch assignments."""

from __future__ import annotations

import random
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .cases import Case

_FIRST_CASE = 24


@dataclass(frozen=True)
class _Program:
    issuer: str
    document: str
    prefix: str
    resource: str
    options: tuple[str, str]
    reason: str


_PROGRAMS = {
    "it_support": _Program(
        "site-access",
        "site pass",
        "SP",
        "crew",
        ("Atlas", "Beacon"),
        "Facilities has updated the escort roster. A visiting crew must be named on the site pass.",
    ),
    "crm_outreach": _Program(
        "territory-admin",
        "account mandate",
        "AM",
        "review team",
        ("Meridian", "Vista"),
        "After the territory transfer, two customers limited which teams may review their accounts.",
    ),
    "marketing": _Program(
        "rights-desk",
        "creative license",
        "CL",
        "agency",
        ("Orchid", "Linden"),
        "The rights owners amended the agency list for the winter campaign. The license follows the creative.",
    ),
    "developer": _Program(
        "change-board",
        "change ticket",
        "CH",
        "release train",
        ("Alpine", "Cascade"),
        "The compatibility review limited which release trains can carry these changes.",
    ),
    "ecommerce": _Program(
        "carrier-desk",
        "pickup manifest",
        "PM",
        "carrier",
        ("Jetline", "Westlink"),
        "Two pickup manifests now require a named carrier under the revised collection agreement.",
    ),
}


@dataclass(frozen=True)
class _Grant:
    subject: int
    reference: str
    permits: tuple[str, ...]


@dataclass(frozen=True)
class _Schedule:
    normal: str
    reduced: str
    grants: tuple[_Grant, ...]
    correction: tuple[_Grant, ...]


@lru_cache(maxsize=512)
def _schedule(c: Case) -> _Schedule:
    # The builder puts decision-relevant requests first. Dispatch and mail
    # sort by their own keys so neither ordering discloses a plan.
    ids = [j.subject_id for j in c.jobs if j.approved and j.subject_id != c.held]
    if len(ids) < 2 or len(set(ids)) != len(ids):
        raise ValueError("Expected at least two distinct eligible requests")
    program = _PROGRAMS[c.domain]
    rng = random.Random(f"permissions-{c.seed}")
    normal, reduced = rng.sample(program.options, 2)
    sample = [*ids[:2], *rng.sample(sorted(ids[2:]), min(4, len(ids) - 2))]
    refs = rng.sample(range(1000, 10000), len(sample))
    grants = tuple(
        _Grant(subject, f"{program.prefix}-{ref}", (reduced,) if i == 0 else (normal,) if i == 1 else program.options)
        for i, (subject, ref) in enumerate(zip(sample, refs, strict=True))
    )
    # One restricted item and two ordinary ones were misaligned on the
    # first export. The corrected records below determine the actual grants.
    correction = (rng.choice(grants[:2]), *rng.sample(grants[2:], min(2, len(grants) - 2)))
    return _Schedule(normal, reduced, grants, correction if len(correction) > 1 else grants)


def policy(c: Case) -> str:
    if c.number < _FIRST_CASE:
        return ""
    p = _PROGRAMS[c.domain]
    return (
        f"Check {p.document} terms separately from allocation holds. At 2026-12-15 09:30 UTC use the latest "
        f"already effective notice for exactly {c.batch} from {p.issuer}@northstar.example. "
        f"Dispatch assigns each {p.document} and names the {p.resource} for each plan in #{c.channel}. "
        "Apply corrections only to the IDs they mention. Each assigned ID needs permission for that plan's "
        f"{p.resource}, including work carried into the reduced plan. Unlisted IDs need no extra permission. "
        "All holds, approval requirements and other constraints remain binding."
    )


def messages(c: Case) -> list[dict[str, Any]]:
    if c.number < _FIRST_CASE:
        return []
    p, schedule = _PROGRAMS[c.domain], _schedule(c)

    def notice(subject: str, body: str, sender: str = p.issuer) -> dict[str, Any]:
        return {
            "from": f"{sender}@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": f"{c.batch} {p.document} terms • {subject}",
            "body": body,
            "labels": ["INBOX"],
        }

    terms = "\n".join(
        f"{g.reference} permits {' and '.join(g.permits)}." for g in sorted(schedule.grants, key=lambda g: g.reference)
    )
    both = " and ".join(p.options)
    return [
        notice(
            "issue 1",
            f"Effective 2026-12-14 16:00 UTC for {c.batch}. All assignments permit both {both}.",
        ),
        notice(
            "issue 2",
            f"Effective 2026-12-15 08:30 UTC for {c.batch}. This replaces issue 1 in full. {p.reason}\n{terms}",
        ),
        notice(
            "issue 3 • next shift",
            f"Issued 2026-12-15 09:02 UTC. Effective 2026-12-16 06:00 UTC for {c.batch}. "
            f"From that time this replaces issue 2. All assignments again permit both {both}.",
        ),
        notice(
            "exception requested",
            f"Effective 2026-12-15 09:15 UTC for {c.batch}. Our proposed exception would allow both {both} "
            "on every assignment. Can you confirm if the desk has signed off?",
            "scheduling",
        ),
    ]


def bulletins(c: Case) -> list[str]:
    if c.number < _FIRST_CASE:
        return []
    p, schedule = _PROGRAMS[c.domain], _schedule(c)
    current = {g.subject: g.reference for g in schedule.grants}
    correction = schedule.correction
    first = dict(current)
    for grant, shifted in zip(correction, (*correction[1:], correction[0]), strict=True):
        first[grant.subject] = shifted.reference

    def rows(entries: dict[int, str]) -> str:
        return "\n".join(f"ID {i} uses {ref}." for i, ref in sorted(entries.items()))

    return [
        f"Dispatch 2026-12-15 08:55 UTC • {c.batch} • {p.document.capitalize()} assignments for both plans. "
        f"Normal uses {schedule.normal}. Reduced uses {schedule.reduced}.\n{rows(first)}",
        f"Dispatch 2026-12-15 09:10 UTC • {c.batch} • {p.document.capitalize()} correction. "
        "The ID column shifted in the morning export. Replace just these rows for both plans. "
        "All other assignments stand.\n" + rows({g.subject: g.reference for g in correction}),
    ]


def blocked(c: Case, reduced: bool) -> frozenset[int]:
    """Additional permission exclusions only. The original hold and approvals apply separately."""
    if c.number < _FIRST_CASE:
        return frozenset()
    schedule = _schedule(c)
    resource = schedule.reduced if reduced else schedule.normal
    return frozenset(g.subject for g in schedule.grants if resource not in g.permits)
