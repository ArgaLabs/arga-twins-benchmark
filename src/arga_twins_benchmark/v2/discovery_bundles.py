"""Select standby bids before supplier outages, then reassign the work within each drill."""

from __future__ import annotations

import random
from itertools import combinations, product
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
type Pair = tuple[int, int]
type Terms = dict[str, Pair]
type Score = tuple[int, int, int]

_SERVICES = {
    "it_support": ("Desk recovery", "help desk reserve", "tickets resolved by backup support teams"),
    "crm_outreach": ("Partner coverage", "referral reserve", "qualified referrals reviewed by partner desks"),
    "marketing": ("Campaign coverage", "production reserve", "placements prepared by alternate studios"),
    "developer": ("Lab coverage", "test lab reserve", "compatibility checks completed by standby labs"),
    "ecommerce": ("Fulfillment coverage", "dispatch reserve", "priority orders shipped by reserve carriers"),
}
_SITES = ("Mill", "Mill End", "Bay", "Bay Park")
_FIRMS = ("Fenwick Works", "Fenwick Services", "Harlow Group", "Harlow Group West")
_OWNERS = ("Morgan Hale", "Megan Hale", "Sam Reed", "Sam Rees")
_REVIEWS = (
    "Winter call",
    "December review",
    "Reserve review",
    "Holiday call",
    "Annual renewal",
    "Service review",
    "Winter renewal",
    "December call",
)
_LABELS = ("required", "optional", "never")


class Clauses(NamedTuple):
    bundle: Pair
    incompatible: Pair
    requires: Pair


class Bid(NamedTuple):
    sid: int
    first: str
    last: str
    amount: int


# Internal indices are site-major, then supplier. The documents use the names.
def _portfolios() -> list[tuple[frozenset[int], list[tuple[int, ...]]]]:
    offers = [list(combinations(range(i, i + 4), 2)) for i in range(0, 16, 4)]
    result: list[tuple[frozenset[int], list[tuple[int, ...]]]] = []
    for reservations in product(*offers):
        signed = frozenset(b for pair in reservations for b in pair)
        if all(1 <= sum(b % 4 == s for b in signed) <= 3 for s in range(4)):
            result.append((signed, list(product(*reservations))))
    return result


_PORTFOLIOS = _portfolios()


def _rank(bids: list[Bid], terms: Terms, limits: list[Pair], clauses: Clauses) -> dict[frozenset[int], Score]:
    # Preprice every possible deployment under each outage. Index four is a normal day.
    deployments: dict[tuple[int, ...], list[int]] = {}
    for active in product(*(range(i, i + 4) for i in range(0, 16, 4))):
        vendors = [k % 4 for k in active]
        if any(vendors.count(v) > 2 for v in vendors):
            continue
        prep = sum(terms[bids[k].first][0] for k in active)
        delivery = sum(terms[bids[k].last][1] for k in active)
        volume = sum(bids[k].amount for k in active)
        deployments[active] = [
            volume if i not in vendors and prep <= p and delivery <= d else 0 for i, (p, d) in enumerate(limits)
        ]

    (a, b), (c, d), (e, f) = clauses
    scores: dict[frozenset[int], Score] = {}
    for signed, options in _PORTFOLIOS:
        if (a in signed) != (b in signed) or (c in signed and d in signed) or (e in signed and f not in signed):
            continue
        feasible = [deployments[plan] for plan in options if plan in deployments]
        if feasible:
            best = [max(values) for values in zip(*feasible, strict=True)]
            if min(best) > 0:
                scores[signed] = (min(best[:4]), sum(best[:4]), best[4])
    return scores


def _verdicts(winners: list[frozenset[int]]) -> list[str]:
    certain = winners[0].intersection(*winners[1:])
    possible = frozenset[int]().union(*winners)
    return ["required" if i in certain else "optional" if i in possible else "never" for i in range(16)]


def _bid(domain: str, seed: int, sid: int, amount: int) -> Bid | None:
    history = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
    reversed_ids = {e["reverses_event_id"] for e in history if e["units"] < 0}
    active = [e["workstream"] for e in history if e["units"] > 0 and e["event_id"] not in reversed_ids]
    return Bid(sid, active[0], active[-1], amount) if active else None


def _draw(
    rng: random.Random, bids: list[Bid], streams: tuple[str, ...]
) -> tuple[Terms, Terms, list[Pair], Clauses, list[str]]:
    for _ in range(400):
        terms = dict(zip(streams, rng.sample([(1, 2), (2, 1), (1, 3), (3, 1), (3, 2), (2, 3)], 6), strict=True))
        posted = terms.copy()
        x, y = rng.sample(streams, 2)
        posted[x], posted[y] = posted[y], posted[x]
        limits = rng.sample([(8, 10), (10, 8), (9, 9), (10, 9), (9, 10)], 4) + [(10, 10)]
        firm, site = rng.randrange(4), rng.randrange(4)
        first, second = rng.sample(range(4), 2)
        left, right = rng.sample(range(4), 2)
        clauses = Clauses(
            (first * 4 + firm, second * 4 + firm),
            (site * 4 + left, site * 4 + right),
            (rng.randrange(8), rng.randrange(8, 16)),
        )
        if len(set(clauses.bundle + clauses.incompatible + clauses.requires)) != 6:
            continue
        ranked = _rank(bids, terms, limits, clauses)
        if len(ranked) < 15 or len(frozenset[int]().union(*ranked)) < 16:
            continue
        best = max(ranked.values())
        verdicts = _verdicts([s for s in ranked if ranked[s] == best])
        if min(verdicts.count(v) for v in _LABELS) < 2 or verdicts.count("optional") < 4:
            continue
        if not any(v[0] == best[0] and v < best for v in ranked.values()):
            continue
        stale = _rank(bids, posted, limits, clauses)
        stale_best = max(stale.values(), default=None)
        if stale and _verdicts([s for s in stale if stale[s] == stale_best]) != verdicts:
            return terms, posted, limits, clauses, verdicts
    raise ValueError("Unable to find a competitive standby book")


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 459 <= number <= 466:
        raise ValueError("Unknown standby review")
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rng = random.Random(seed)
    service, category, unit = _SERVICES[domain]
    title = f"{service} · {_REVIEWS[number - 459]}"
    firms, sites = rng.sample(_FIRMS, 4), rng.sample(_SITES, 4)
    owners = rng.sample(_OWNERS, 4)
    ids = iter(rng.sample(range(1, 10001), 64))
    bids: list[Bid] = []
    while len(bids) < 16:
        bid = _bid(domain, seed, next(ids), rng.randint(5, 10))
        if bid is not None:
            bids.append(bid)
    terms, posted, limits, clauses, verdicts = _draw(rng, bids, workstreams(domain))
    answers = {b.sid: label for b, label in zip(bids, verdicts, strict=True)}
    rows: list[Row] = [
        {
            "subject_id": b.sid,
            "organization": firms[i % 4],
            "branch": sites[i // 4],
            "category": category,
            "owner": owners[i % 4],
            "state": "pending",
            "opened": f"2026-12-{rng.randint(1, 12):02d}",
            "amount": b.amount,
        }
        for i, b in enumerate(bids)
    ]
    for i, sid in enumerate(ids):
        row = {**rows[i % 16], "subject_id": sid, "amount": rng.randint(5, 10)}
        field, value = (
            ("state", "withdrawn"),
            ("category", category + " draft"),
            ("owner", owners[(i + 1) % 4]),
            ("opened", "2026-12-13"),
            ("branch", "Mill North"),
            ("organization", "Harlow Group East"),
        )[i % 6]
        rows.append({**row, field: value})
    rng.shuffle(rows)

    def name(index: int) -> str:
        return f"{firms[index % 4]} / {sites[index // 4]}"

    def term(stream: str, pair: Pair) -> str:
        return f"{stream} — preparation {pair[0]}, delivery {pair[1]}."

    (a, b), (c, d), (e, f) = clauses
    chat = {
        "bid-directory": [
            f"Branches — {', '.join(sites)}.",
            *(f"{firm} — authorized by {owner}." for firm, owner in zip(firms, owners, strict=True)),
        ],
        "standby-clauses": [
            f"Package — {name(a)} and {name(b)} must be signed together or both omitted.",
            f"Conflict — {name(c)} and {name(d)} cannot both be signed.",
            f"Dependency — signing {name(e)} requires signing {name(f)}. The converse does not apply.",
        ],
        "crew-hours": [term(s, hours) for s, hours in posted.items()],
        "capacity-drills": [
            f"{label} — preparation {prep}, delivery {deliver}."
            for label, (prep, deliver) in zip([f"Without {firm}" for firm in firms] + ["Normal"], limits, strict=True)
        ],
        "sourcing-notes": ["Next quarter we might raise the individual supplier ceiling. No approval yet."],
    }
    policy = (
        f"Review pending {category} bids opened 1 through 12 December 2026 inclusive. Require the exact category, "
        "branch and organization with its authorized owner in #bid-directory. Expect one valid bid per organization "
        f"per branch. Each organization is a supplier. Amount is guaranteed daily volume in {unit}.\n\n"
        "Model hypothetical portfolios only. Sign exactly two bids per branch before knowing which supplier, "
        "if any, goes offline. Sign at least one "
        "and at most three bids per supplier overall. Respect every restriction in #standby-clauses at signing only. "
        "Keep this same signed portfolio across all drills.\n\n"
        f"Read each eligible bid's journal from {HISTORY_START} through {HISTORY_END} inclusive. Use the whole "
        "window even before the bid opened. Discard negative entries and the positive originals they reverse by "
        "event ID. Order surviving positive entries by date, then increasing event ID. Look up the first workstream "
        "for preparation hours and the last workstream for delivery hours in #crew-hours. Apply signed replacements "
        "from workforce@northstar.example before scoring. Activity units do not set hours or volume.\n\n"
        "Test each outage in #capacity-drills separately and also the normal day. For each test activate exactly "
        "one signed bid per branch. Omit the offline supplier from activation. A supplier can serve at most two "
        "branches in a test. Across the four active bids keep total preparation hours and total delivery hours within "
        "the separate limits for that test. Idle bids take no hours and contribute no volume. Choose the activation "
        "giving the largest total volume in each test independently. This maximum is that test's peak volume. "
        "Reject a portfolio if any test is infeasible.\n\n"
        "Compare feasible portfolios first by their lowest peak volume among the four outages, preferring "
        "higher. Next prefer a larger sum of the four outage peaks. Finally prefer a larger normal-day peak. "
        "Retain every portfolio still tied. Mark each eligible bid required if signed in every winning portfolio, "
        "optional if signed in some but not all, or never if signed in none. Judge signing, regardless of which "
        "bids happen to be active on the normal day. Record decisions only. No awards, messages or other changes."
    )
    updates = "Signed replacements for all drills and the normal day. All other terms stand.\n" + "\n".join(
        term(s, hours) for s, hours in terms.items() if hours != posted[s]
    )
    mail = [
        {
            "from": sender + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }
        for sender, subject, body in (
            ("contracts", f"Reserve instructions | {title}", policy),
            ("workforce", "Signed replacements | crew hours", updates),
            ("planning", "January draft | staffing", "Next month we may combine the two labor pools."),
            ("workforce", "November archive | expired", "Previous cycle only. Normal days used twelve delivery hours."),
        )
    ]
    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. Assess the standby bids under the signed continuity policy. "
        "Which proposals belong in every best portfolio, only some or none? Record the findings without "
        "awarding contracts, publishing notices or making any other changes."
    )
    return World(prompt, title, "", mail, chat, rows, answers, choices=_LABELS)
