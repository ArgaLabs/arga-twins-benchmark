"""Allocate independent witnesses across workstream panels, then hear appeals.

All ledger entries belong to one panel. Within each panel we solve a packing
problem over triples of distinct requests. Only regional loads, coverage and
score cross panel boundaries. This eliminates the need for an external solver.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from datetime import date, timedelta
from functools import lru_cache
from itertools import combinations

from .discovery_assignment import (
    _CONTEXT,  # pyright: ignore[reportPrivateUsage]
    _DISTANCE,  # pyright: ignore[reportPrivateUsage]
    _ERROR,  # pyright: ignore[reportPrivateUsage]
    _PRIORITIES,  # pyright: ignore[reportPrivateUsage]
    _SIZE,  # pyright: ignore[reportPrivateUsage]
    _WAIT,  # pyright: ignore[reportPrivateUsage]
)
from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import (
    HISTORY_END,
    HISTORY_START,
    LAST_ACTIVITY,
    Interruption,
    Observation,
    _observations,  # pyright: ignore[reportPrivateUsage]
)
from .discovery_revisions import (
    _add_relief_rota,  # pyright: ignore[reportPrivateUsage]
    _amend,  # pyright: ignore[reportPrivateUsage]
    _evidence,  # pyright: ignore[reportPrivateUsage]
    _offices,  # pyright: ignore[reportPrivateUsage]
    _petitions,  # pyright: ignore[reportPrivateUsage]
)
from .history import workstreams
from .selection import DOMAINS

_REGIONS = ("North", "Central", "Coastal", "West", "Metro", "South", "East", "Highlands")
_TODAY = date(2026, 12, 15)
_CAPACITY = 4
_PANEL = 3


@dataclass(frozen=True)
class Claim:
    # A request has one bit throughout. Each offer carries its additive score
    # and the two donor bits. The recipient itself also consumes a panel slot.
    bit: int
    desk: int
    coverage: int
    offers: list[tuple[int, int]]


@dataclass(frozen=True)
class Option:
    count: int
    loads: tuple[int, int, int, int]
    coverage: int
    score: int


def _claims(
    world: World, domain: str, events: list[Observation], desks: dict[str, int]
) -> tuple[dict[str, list[Claim]], dict[int, int]]:
    rows = {r["subject_id"]: r for r in world.rows if r["subject_id"] in world.expected}
    bits = {sid: 1 << i for i, sid in enumerate(sorted(rows, reverse=True))}
    firms = {firm: 1 << (16 + i) for i, firm in enumerate(sorted({r["organization"] for r in rows.values()}))}
    sites = {s: 1 << i for i, s in enumerate(sorted({(r["organization"], r["branch"]) for r in rows.values()}))}
    latest = {r.subject: r for r in sorted(events, key=lambda x: (x.day, x.event))}
    panels: dict[str, list[Claim]] = {}
    for sid, anchor in latest.items():
        row = rows[sid]
        clean = world.expected[sid] == "advance"
        sources = [
            r
            for r in events
            if r.stream == anchor.stream
            and r.organization != anchor.organization
            and r.region != anchor.region
            and abs((r.day - anchor.day).days) <= 6
        ]
        options: dict[int, int] = {}
        for a, b in combinations(sources, 2):
            if a.organization == b.organization:
                continue
            within = min(a.units, b.units) <= anchor.units <= max(a.units, b.units)
            if not clean and not within:
                continue
            numerator = 50 * abs(a.units + b.units - 2 * anchor.units)
            metrics = {
                _ERROR: -((numerator + anchor.units - 1) // anchor.units),
                _DISTANCE: -abs((a.day - anchor.day).days) - abs((b.day - anchor.day).days),
                _SIZE: row["amount"],
                _WAIT: (_TODAY - date.fromisoformat(row["opened"])).days,
            }
            # Encode exact lexicographic sums. Even the largest objective
            # (percentage error) totals at most 16 * 11900 < 2**20. The low
            # bits prefer the smaller sorted list at fixed cardinality.
            value = int(within) * 32 + int(clean)
            for criterion in _PRIORITIES[domain]:
                value = (value << 20) + metrics[criterion]
            score = (value << len(bits)) + bits[sid]
            supply = bits[a.subject] | bits[b.subject]
            if supply not in options or score > options[supply]:
                options[supply] = score
        if options:
            coverage = firms[anchor.organization] | sites[anchor.organization, row["branch"]]
            offers = sorted(((value, mask) for mask, value in options.items()), reverse=True)
            panels.setdefault(anchor.stream, []).append(Claim(bits[sid], desks[anchor.region], coverage, offers))
    return panels, bits


def _support(requests: tuple[Claim, ...]) -> int | None:
    """Best disjoint donors for this fixed set, using an admissible suffix bound."""
    occupied = sum(r.bit for r in requests)
    menus = sorted(([(v, m) for v, m in r.offers if not occupied & m] for r in requests), key=len)
    if not menus[0]:
        return None
    ceiling = [0] * (len(menus) + 1)
    for i in range(len(menus) - 1, -1, -1):
        ceiling[i] = ceiling[i + 1] + menus[i][0][0]
    best: int | None = None

    def visit(i: int, used: int, score: int) -> None:
        nonlocal best
        if i == len(menus):
            best = score
            return
        for value, mask in menus[i]:
            if best is not None and score + value + ceiling[i + 1] <= best:
                break
            if not used & mask:
                visit(i + 1, used | mask, score + value)

    visit(0, occupied, 0)
    return best


def _panel(claims: list[Claim]) -> list[Option]:
    # Exact alternatives of at most three approvals. No source conflict can
    # cross streams because each stream signs its own observations.
    options = [Option(0, (0, 0, 0, 0), 0, 0)]
    for n in range(1, _PANEL + 1):
        for targets in combinations(claims, n):
            score = _support(targets)
            if score is None:
                continue
            loads = [0] * 4
            mask = 0
            for claim in targets:
                loads[claim.desk] += 1
                mask |= claim.coverage
            options.append(Option(n, (loads[0], loads[1], loads[2], loads[3]), mask, score))
    return options


def _solve(panels: dict[str, list[Claim]], bits: dict[int, int]) -> set[int]:
    menus = sorted((_panel(group) for group in panels.values()), key=len)
    maximum = sum(m[-1].count for m in menus)
    # Work down from the maximum possible number served. At a given total,
    # plans with equal loads and coverage have the same future possibilities.
    for quota in range(min(maximum, 4 * _CAPACITY), -1, -1):
        states = {(0, 0, 0, 0, 0): 0}
        remaining = maximum
        for menu in menus:
            remaining -= menu[-1].count
            following: dict[tuple[int, int, int, int, int], int] = {}
            for (a, b, c, d, coverage), score in states.items():
                need = quota - a - b - c - d
                for offer in menu:
                    if offer.count > need:
                        break
                    if offer.count + remaining < need:
                        continue
                    e, f, g, h = offer.loads
                    if max(a + e, b + f, c + g, d + h) > _CAPACITY:
                        continue
                    key = (a + e, b + f, c + g, d + h, coverage | offer.coverage)
                    candidate = score + offer.score
                    if key not in following or candidate > following[key]:
                        following[key] = candidate
            states = following
            if not states:
                break
        if states:
            # Coverage stores legal firms above the branch bits.
            _, _, answer = max(
                ((mask >> 16).bit_count(), (mask & 0xFFFF).bit_count(), value) for (*_, mask), value in states.items()
            )
            return {sid for sid, bit in bits.items() if bit & answer}
    raise AssertionError("The empty allocation is always feasible")


@lru_cache(maxsize=64)
def before_appeals(domain: str, number: int) -> World:
    """Generate the exchange on the original register under the signed authority."""
    if type(number) is not int or not 51 <= number <= 999:
        raise ValueError("Portfolio cases require a number from 51 through 999")
    base = local(domain, number)
    seed = 200000 + (DOMAINS.index(domain) + 1) * 10000 + number
    rng = random.Random(seed)
    room = rng.choice(("branch-exchange", "audit-partners", "mutual-assurance"))
    gaps: list[Interruption] = []
    for stream in rng.sample(workstreams(domain), 2):
        first = date.fromisoformat(HISTORY_START) + timedelta(days=rng.randint(0, 12))
        gaps.append(Interruption(stream, first, first + timedelta(days=3)))
    regions = rng.sample(_REGIONS, len(_REGIONS))
    desks = {region: i // 2 for i, region in enumerate(regions)}
    charter = [
        "The branch teams approved a broader exchange. Use these December terms in place of the local "
        "decision for final clearance. Multiple requests from the same firm or branch can go ahead.",
        "Each workstream has its own panel and can approve at most three requests. Within one panel a request "
        "can participate only once in any role. Only approvals and witnesses count. Approval uses up the "
        "request's place, and supplying a witness "
        "uses it up too, even if the same request has other entries in that workstream. In a different panel "
        "the request may help again, using a different entry from that other workstream.",
        "Both witnesses must come from organizations other than the applicant's and from different "
        "organizations than each other. Both must be outside the applicant's journal region. "
        "They can share a region with each other.",
        "The regional teams below each cover two journal regions. Each team can sign off at most four "
        "approvals across all panels combined. Use the applicant's activity region, regardless of which "
        "office signed the letter. Providing a witness does not use a regional approval.",
        *(f"{a} and {b} share one team." for a, b in zip(regions[::2], regions[1::2], strict=True)),
        "Exclude original activity imported during the confirmed gaps below. The reversal feed stayed reliable.",
        *(f"{g.stream} affected from {g.start} through {g.end} inclusive." for g in gaps),
    ]
    mail = [m.copy() for m in base.mail]
    [note] = [
        m for m in mail if m["subject"] == f"Operating note | {base.title}" and m["from"] == "policy@northstar.example"
    ]
    note["body"] += (
        "\n\nDecember amendment. The local decisions are provisional. Apply the mutual assurance agreement "
        "from standards@northstar.example. It replaces the marking instructions for all eligible requests, "
        "including local reviews. The evidence reuse rule above applies to local clearance only. "
        "Scope and reporting stay unchanged."
    )
    mail.insert(
        rng.randrange(len(mail) + 1),
        {
            "from": "standards@northstar.example",
            "to": note["to"],
            "labels": ["INBOX"],
            "subject": f"Mutual assurance agreement | {base.title}",
            "body": (
                "We can now clear exceptions where independent observations support them. Use the signed terms, "
                f"regional teams and import exceptions in #{room}. This is an internal check. Do not contact "
                "witnesses or record assignments.\n\n"
                f"Use the operational history of every eligible request. Take original activity from {HISTORY_START} "
                f"through {LAST_ACTIVITY} inclusive, regardless of request dates. Remove faulty imports and originals "
                f"reversed by {HISTORY_END} inclusive, matching each reversal to the original entry. Apply both "
                "exclusions to applicants and witnesses.\n\n"
                "Each eligible request applies in the workstream of its latest surviving entry. Break same-day ties "
                "by highest event number. Without an entry the request must stay in review. Each approval needs "
                "exactly two independent witnesses in that workstream. A witness can be any surviving entry from an "
                "eligible request, including one under review, dated within six calendar days either side of the "
                "applicant's chosen entry, including that day.\n\n"
                "A request is corroborated if its chosen unit count lies between the two witness unit counts, "
                "including equality. A local review may advance only with corroboration. A local advance still "
                "needs both witnesses but their values may fall on the same side.\n\n"
                "Plan all panels together. First maximize total approvals, then the number of distinct registered "
                "organizations approved, then the number of distinct sites approved. A site is the combination "
                "of registered organization and branch. Witnessing alone earns no coverage. Next maximize the "
                "number of corroborated approvals, then the number of approvals that were already local advances. "
                f"{_CONTEXT[domain]} To break further ties, {', then '.join(_PRIORITIES[domain])}.\n\n"
                "Compare totals across approved requests only. Waiting days run from opening to 15 December 2026 "
                "by date subtraction. Register amount is the raw request amount. Date distance adds the absolute "
                "calendar-day gaps from each witness to the chosen activity date. Percentage error is the absolute "
                "difference between the mean of the two witness unit counts and the chosen activity units, divided "
                "by the chosen activity units. Round up to a whole percentage point separately for each approval. "
                "Keep exact values until that rounding.\n\n"
                "If still tied, compare ascending numeric lists of approved request record numbers and prefer the "
                "lower number at the first difference. Any assignment yielding the same winning list works. "
                "Mark these approvals advance and every other eligible request review. Report raw register amounts."
            ),
        },
    )
    events = _observations(base, domain, seed, gaps)
    selected = _solve(*_claims(base, domain, events, desks))
    expected = {i: "advance" if i in selected else "review" for i in base.expected}
    return replace(base, mail=mail, chat={**base.chat, room: charter}, expected=expected)


def history_subjects(domain: str, number: int) -> list[int]:
    return sorted(before_appeals(domain, number).expected)


def build(domain: str, number: int) -> World:
    base = before_appeals(domain, number)
    rng = random.Random(200000 + (DOMAINS.index(domain) + 1) * 10000 + number)
    base = _add_relief_rota(base, rng)
    offices, pairs = _offices(base)
    petitions = _petitions(offices, rng)
    room = rng.choice(("appeal-minutes", "case-committee", "registrar-board"))
    mail, minutes = _evidence(base, petitions, room, rng)
    rows, expected = _amend(base, petitions, pairs, rng)
    chat = {ch: list(posts) for ch, posts in base.chat.items()}
    chat[room] = minutes
    return replace(base, mail=mail, chat=chat, rows=rows, expected=expected)
