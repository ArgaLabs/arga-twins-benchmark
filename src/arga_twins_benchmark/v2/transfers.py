"""Historical identities for cases 47 onward, recoverable from signed mail and dispatch."""

from __future__ import annotations

import random
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .cases import Case

_FIRST_CASE = 47


@dataclass(frozen=True)
class _Program:
    issuer: str
    register: str
    source: str
    record: str
    names: tuple[str, ...]
    correction: str


_PROGRAMS = {
    "it_support": _Program(
        "asset-records",
        "Service history transfer",
        "service desk",
        "ticket",
        ("Alder", "Bellmont", "Fairview", "Ridgeline"),
        "The new support contractor matched asset tags to spare devices instead of the installed equipment.",
    ),
    "crm_outreach": _Program(
        "sales-ops",
        "Customer portfolio transfer",
        "partner office",
        "account",
        ("Winslow", "Keystone", "Pacific", "Grove"),
        "The territory migration carried over parent accounts where the local subsidiary held the agreement.",
    ),
    "marketing": _Program(
        "media-operations",
        "Campaign attribution transfer",
        "publisher",
        "placement",
        ("Morningstar", "Tribune", "Herald", "Beaconhill"),
        "The syndication export credited the regional reprints instead of the original placements.",
    ),
    "developer": _Program(
        "build-systems",
        "Build history transfer",
        "scheduler",
        "pipeline",
        ("Brook", "Quarry", "Granite", "Pine"),
        "The scheduler migration matched branch test pipelines to the main release history.",
    ),
    "ecommerce": _Program(
        "order-records",
        "Fulfillment history transfer",
        "warehouse",
        "order",
        ("Rockford", "Lakeside", "Ashland", "Canton"),
        "The carrier export associated replacement shipments with returns instead of the original orders.",
    ),
}


@dataclass(frozen=True)
class _Row:
    current: int
    source: int
    local: int
    prior: int
    alternate: int


@lru_cache(maxsize=512)
def _rows(seed: int, subjects: tuple[int, ...]) -> tuple[_Row, ...]:
    # Each supplier starts its own book of local numbers. Neither job order nor
    # authorization changes can change predecessor identity for a given seed.
    if (
        len(subjects) != 20
        or len(set(subjects)) != 20
        or any(type(i) is not int or not 1 <= i <= 10000 for i in subjects)
    ):
        raise ValueError("A transfer requires 20 distinct register IDs between 1 and 10000")
    rng = random.Random(f"transfers-{seed}")
    current = rng.sample(subjects, 20)
    sources = rng.sample(range(4), 4)
    first = rng.randrange(100, 996)
    # At most 20 of 60 distinct draws can be current. Reserve 20 more for
    # withdrawn, superseded and prospective entries from other batches.
    history = [i for i in rng.sample(range(1, 10001), 60) if i not in subjects]
    return tuple(
        _Row(subject, sources[i // 5], first + i % 5, history[i], history[i + 20]) for i, subject in enumerate(current)
    )


def _register(c: Case) -> tuple[_Row, ...]:
    return _rows(c.seed, tuple(sorted(j.subject_id for j in c.jobs)))


def predecessors(c: Case) -> dict[int, int]:
    """Return the effective prior-period ID for each current ID, including held jobs."""
    if c.number < _FIRST_CASE:
        return {}
    return {r.current: r.prior for r in _register(c)}


def policy(c: Case) -> str:
    if c.number < _FIRST_CASE:
        return ""
    p = _PROGRAMS[c.domain]
    return (
        f"{p.register}. For exactly {c.batch} at 2026-12-15 09:30 UTC, use Dispatch's transfer roster in "
        f"#{c.channel}. Apply later corrections only to the current IDs they name. Each {p.source} numbers "
        f"its own {p.record}s. Match both source and local number to the signed transfer lists from "
        f"{p.issuer}@northstar.example. Within each source apply issues already effective by the cutoff "
        "in issue order. A replacement cancels that source's entire earlier list. An amendment changes just "
        "its named rows. The resulting historical ID supplies all prior-period activity and reversal figures "
        "for the continuity annex, including later reversals through December 14. Use only today's ID for "
        "current-period postings, permissions, reservations and the handoff. Historical IDs are read-only."
    )


def messages(c: Case) -> list[dict[str, Any]]:
    if c.number < _FIRST_CASE:
        return []
    p, rows = _PROGRAMS[c.domain], _register(c)
    sender = f"{p.issuer}@northstar.example"

    def notice(
        entries: tuple[_Row, ...],
        issue: int,
        signed: str,
        effective: str,
        explanation: str,
        *,
        alternate: tuple[_Row, ...] = (),
        batch: str = c.batch,
        issuer: str = sender,
    ) -> dict[str, Any]:
        source = p.names[entries[0].source]
        assignments = "\n".join(
            f"Local {r.local} maps to historical ID {r.alternate if r in alternate else r.prior}." for r in entries
        )
        return {
            "from": issuer,
            "to": ["owner@gmail-twin.local"],
            "subject": f"{batch} • {p.register} • {source} • issue {issue}",
            "body": (
                f"Batch {batch}. Source {source}. Issue {issue}. Effective {effective} UTC. "
                f"Signed {signed} UTC by {issuer}. {explanation}\n{assignments}"
            ),
            "labels": ["INBOX"],
        }

    replaced, amended, future, proposed = (rows[i : i + 5] for i in range(0, 20, 5))
    corrections = (amended[0], amended[3])
    original = [
        notice(
            group,
            1,
            "2026-12-13 15:00",
            "2026-12-14 00:00",
            f"Opening list for the {p.source}. Apply these links to the entire prior period.",
            alternate=(*replaced, *corrections),
        )
        for group in (replaced, amended, future, proposed)
    ]
    return [
        *original,
        notice(
            replaced,
            2,
            "2026-12-15 08:40",
            "2026-12-14 00:00",
            f"Retroactive replacement. Revoke issue 1 in full for this source. {p.correction}",
        ),
        notice(
            corrections,
            2,
            "2026-12-15 08:55",
            "2026-12-15 09:00",
            "Amendment. The import included duplicate files. Revoke and replace just the links below "
            "for the entire prior period. The remaining links stand.",
        ),
        notice(
            future,
            2,
            "2026-12-15 09:05",
            "2026-12-16 00:00",
            "Replacement for tomorrow's migration. The existing list stands until cutover.",
            alternate=future,
        ),
        notice(
            replaced,
            3,
            "2026-12-15 09:14",
            "2026-12-15 09:15",
            "Replacement for the regional pilot after manual reconciliation.",
            alternate=replaced,
            batch=c.batch + "-R",
        ),
        notice(
            proposed,
            2,
            "2026-12-15 09:20",
            "2026-12-15 09:25",
            "Proposed replacement from the import team. Waiting on registry approval.",
            alternate=proposed,
            issuer="imports@northstar.example",
        ),
    ]


def bulletins(c: Case) -> list[str]:
    if c.number < _FIRST_CASE:
        return []
    p, rows = _PROGRAMS[c.domain], _register(c)
    # A lost source column affected matching local numbers at two suppliers.
    # A separate correction reconciles two local numbers within one source.
    source_fix = (rows[2], rows[12], rows[4], rows[14])
    local_fix = (rows[6], rows[9])
    original = {r.current: r for r in rows}
    for a, b in ((rows[2], rows[12]), (rows[4], rows[14]), local_fix):
        original[a.current], original[b.current] = b, a

    def roster(entries: dict[int, _Row]) -> str:
        return "\n".join(
            f"Current ID {i} uses {p.names[r.source]} local {r.local}." for i, r in sorted(entries.items())
        )

    return [
        f"Dispatch 2026-12-15 08:50 UTC • {c.batch} • {p.register} roster. "
        f"The local numbers come from each {p.source}'s own records.\n" + roster(original),
        f"Dispatch 2026-12-15 09:07 UTC • {c.batch} • Transfer correction. "
        f"The export lost the {p.source} column for these entries. Replace only these rows.\n"
        + roster({r.current: r for r in source_fix}),
        f"Dispatch 2026-12-15 09:18 UTC • {c.batch} • Transfer correction. "
        f"The source confirmed two transposed {p.record} numbers. Replace only these rows.\n"
        + roster({r.current: r for r in local_fix}),
    ]
