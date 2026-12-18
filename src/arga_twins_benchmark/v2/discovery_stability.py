"""Classify placements across all ratified combinations of locally stable exchanges."""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from itertools import permutations
from math import prod
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_EXCHANGES = {
    "it_support": ("Repair exchange", "repair referral", "service branches", "repair depots"),
    "crm_outreach": ("Referral exchange", "referral placement", "account teams", "channel partners"),
    "marketing": ("Campaign exchange", "campaign placement", "campaign teams", "publishing studios"),
    "developer": ("Compatibility exchange", "testing placement", "project teams", "integration labs"),
    "ecommerce": ("Collection exchange", "collection placement", "store branches", "pickup operators"),
}
_FIRMS = ("Barlow Retail", "Barlow Retail Group", "Holden Works", "Holden Workshop", "Irving Partners")
_HOSTS = ("Bridge", "Canyon", "Crest", "Glen", "Pier")
_MARKETS: tuple[str, ...] = ("East Point", "East Park", "Upper Bay", "Upper Basin")
_AGENTS = ("Jen Singh", "Jean Singh", "Lou Long", "Lia Long", "Sean Ross")
_CHOICES = ("withdrawn", "certain", "possible", "excluded")
type Pair = tuple[int, int]
type Key = tuple[str, int, int]
type Grades = dict[Pair, int]

_PAIRS = tuple((i, j) for i in range(len(_FIRMS)) for j in range(len(_HOSTS)))
_ORDERS = tuple(permutations(range(len(_HOSTS))))


@dataclass(frozen=True)
class Market:
    firms: Grades
    providers: Grades
    endorsed: set[Pair]
    withdrawn: set[Pair]


class Slate(NamedTuple):
    partners: tuple[int, ...]
    first: set[int]
    qualified: set[int]


def _stable(m: Market) -> list[Slate]:
    """Only a strict improvement on both sides can defeat a local slate."""
    best = {i: max(m.firms[i, j] for j in range(len(_HOSTS)) if (i, j) not in m.withdrawn) for i in range(len(_FIRMS))}
    eligible = [p for p in _PAIRS if p not in m.withdrawn]
    scores = {p: min(4, m.providers[p] + int(p in m.endorsed)) for p in eligible}
    slates: list[Slate] = []
    for order in _ORDERS:
        if any(order[i] == j for i, j in m.withdrawn):
            continue
        held = {j: scores[i, j] for i, j in enumerate(order)}
        if any(m.firms[i, j] > m.firms[i, order[i]] and scores[i, j] > held[j] for i, j in eligible):
            continue
        top = {i for i, j in enumerate(order) if m.firms[i, j] == best[i]}
        qualified = {j for i, j in enumerate(order) if (i, j) in m.endorsed}
        slates.append(Slate(order, top, qualified))
    return slates


class Outcome(NamedTuple):
    plans: int
    certain: set[Key]
    possible: set[Key]


def _ratify(order: list[str], choices: dict[str, list[Slate]]) -> Outcome:
    count = 0
    certain: set[Key] = set()
    possible: set[Key] = set()

    def visit(slates: list[Slate], first: set[int], qualified: set[int]) -> None:
        nonlocal count
        if len(slates) == len(order):
            if len(first) == len(_FIRMS) and len(qualified) == len(_HOSTS):
                selected = {
                    (region, i, j)
                    for region, slate in zip(order, slates, strict=True)
                    for i, j in enumerate(slate.partners)
                }
                if count == 0:
                    certain.update(selected)
                certain.intersection_update(selected)
                possible.update(selected)
                count += 1
            return
        for candidate in choices[order[len(slates)]]:
            if slates and any(a == b for a, b in zip(slates[-1].partners, candidate.partners, strict=True)):
                continue
            visit([*slates, candidate], first | candidate.first, qualified | candidate.qualified)

    visit([], set(), set())
    return Outcome(count, certain, possible)


def _preferences(
    eligible: dict[str, set[Pair]], order: list[str], rng: random.Random
) -> tuple[dict[str, Market], dict[str, set[Pair]], Outcome]:
    for _ in range(400):
        markets = {
            region: Market(
                {p: rng.randint(1, 4) for p in _PAIRS},
                {p: rng.randint(1, 4) for p in _PAIRS},
                eligible[region],
                set(rng.sample(_PAIRS, 2)),
            )
            for region in order
        }
        local = {region: _stable(m) for region, m in markets.items()}
        if min(map(len, local.values())) < 3 or not 3000 <= prod(map(len, local.values())) <= 30000:
            continue
        full = _ratify(order, local)
        if not 5 <= full.plans <= 80 or len(full.certain) < 3:
            continue
        # Some guarantees must come specifically from the national rules.
        if sum(any(s.partners[i] != j for s in local[r]) for r, i, j in full.certain) < 2:
            continue
        original = _ratify([order[0], order[2], order[1], order[3]], local)
        if original[1:] == full[1:]:
            continue
        posted: dict[str, set[Pair]] = {}
        for region, m in markets.items():
            kept = rng.choice(sorted(m.withdrawn))
            restored = rng.choice([p for p in _PAIRS if p not in m.withdrawn])
            posted[region] = {kept, restored}
        old = {r: _stable(replace(m, withdrawn=posted[r])) for r, m in markets.items()}
        if _ratify(order, old)[1:] != full[1:]:
            return markets, posted, full
    raise ValueError("No consequential national placements")


def _endorsements(domain: str, seed: int, ids: dict[Key, int], practice: dict[int, list[str]]) -> dict[str, set[Pair]]:
    endorsed = {region: set[Pair]() for region in _MARKETS}
    for (region, i, j), sid in ids.items():
        records = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
        removed = {e["reverses_event_id"] for e in records if e["units"] < 0}
        positive = [e for e in records if e["units"] > 0 and e["event_id"] not in removed]
        if positive and positive[-1]["workstream"] in practice[j]:
            endorsed[region].add((i, j))
    return endorsed


_RULES = (
    "The branch is the regional market, the organization is the applicant, and the owner represents "
    "the provider in #provider-directory. Consider every pending {category} entry opened 2 through 13 "
    "December 2026 inclusive with those exact names, the applicants in #applicant-grades and the regions "
    "on the tour. Match the category exactly. Ignore archive entries. These are offers for a possible "
    "placement. Do not choose or make any actual appointments.\n\n"
    "Use #offer-withdrawals and apply the signed substitutions from records@northstar.example first. "
    "Mark each final withdrawn offer withdrawn. It cannot be used and neither side can use it to challenge "
    "an assignment. Restored offers stand in full. Every remaining offer is acceptable.\n\n"
    "The applicant's regional grade for a provider comes from #applicant-grades. The provider's starting "
    "grade for that applicant is the raw register amount. Higher is better on both sides. Each offer "
    "has its own service history. To check the provider's endorsement take the journal from 2026-11-24 "
    "through 2026-12-14 inclusive, regardless of opening date. Remove each positive reversed in that "
    "window by event ID and ignore all negatives. Use the latest remaining positive, later date first "
    "then higher event ID. An offer is endorsed if that entry's workstream is one of the two named for "
    "its provider in #provider-directory. No entry means no endorsement. Add one to the provider's grade "
    "for an endorsed offer, capped at four. Even at the cap the endorsement stands. Never break a grade "
    "tie on either side.\n\n"
    "Each region must match every applicant to one provider and every provider to one applicant. "
    "Reject a regional assignment if any standing pair would BOTH strictly prefer one another to their "
    "assigned partners there. Indifference on either side prevents a challenge. Apply this test locally, "
    "even when changing to that pair might violate a national term. Keep all stable regional alternatives.\n\n"
    "National ratification requires one stable assignment in each region and all of the following together. "
    "On the final tour in #market-tour as corrected by scheduling@northstar.example, the same applicant "
    "and provider cannot pair in consecutive stops. The tour does not wrap around. Nonconsecutive repeats "
    "are allowed. Each applicant must receive a highest-graded standing provider in at least one region. "
    "Assess that applicant's grade against all of its standing offers in that region, including offers "
    "absent from every stable assignment. A tie for highest qualifies. Each provider must receive at least "
    "one endorsed placement somewhere on the tour.\n\n"
    "There is at least one ratified national plan. For each standing offer mark certain if included in "
    "every ratified plan, possible if in some but not all, or excluded if in none. No preferred plan or "
    "additional ranking is authorized. Record the findings only. No notices or external action."
)


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 427 <= number <= 434:
        raise ValueError("Placement audits require 427 through 434")
    title, category, applicants, providers = _EXCHANGES[domain]
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    streams = workstreams(domain)
    ids = iter(rng.sample(range(1, 10001), 200))
    filings = {(r, i, j): next(ids) for r in _MARKETS for i, j in _PAIRS}
    order = rng.sample(_MARKETS, len(_MARKETS))
    contacts = rng.sample(_AGENTS, len(_HOSTS))
    practice = {j: rng.sample(streams, 2) for j in range(len(_HOSTS))}
    endorsed = _endorsements(domain, seed, filings, practice)
    markets, old, outcome = _preferences(endorsed, order, rng)
    rows: list[dict[str, Any]] = []
    expected: dict[int, str] = {}
    for key, sid in filings.items():
        region, i, j = key
        row: dict[str, Any] = {
            "subject_id": sid,
            "branch": region,
            "organization": _FIRMS[i],
            "owner": contacts[j],
            "category": category,
            "state": "pending",
            "opened": f"2026-12-{rng.randint(2, 13):02d}",
            "amount": markets[region].providers[i, j],
        }
        other: dict[str, Any] = {**row, "subject_id": next(ids), "amount": rng.randint(1, 4)}
        match rng.randrange(3):
            case 0:
                other["state"] = "suspended"
            case 1:
                other["category"] = category + " archive"
            case _:
                other["opened"] = "2026-12-14"
        rows.extend((row, other))
        if (i, j) in markets[region].withdrawn:
            expected[sid] = "withdrawn"
        elif key in outcome.certain:
            expected[sid] = "certain"
        else:
            expected[sid] = "possible" if key in outcome.possible else "excluded"
    rng.shuffle(rows)
    original = [order[0], order[2], order[1], order[3]]
    chat = {
        "market-tour": ["Opening order — " + " then ".join(original) + "."],
        "provider-directory": [
            f"{host} — {contacts[j]} — {' and '.join(practice[j])}" for j, host in enumerate(_HOSTS)
        ],
        "applicant-grades": [
            f"{region} / {firm} — " + ", ".join(f"{h} {m.firms[i, j]}" for j, h in enumerate(_HOSTS))
            for region, m in markets.items()
            for i, firm in enumerate(_FIRMS)
        ],
        "offer-withdrawals": [
            f"{region} / {_FIRMS[i]} / {_HOSTS[j]} withdrawn."
            for region, pairs in old.items()
            for i, j in sorted(pairs)
        ],
    }
    substitutions: list[str] = []
    for region, m in markets.items():
        [(a, b)] = old[region] - m.withdrawn
        [(c, d)] = m.withdrawn - old[region]
        substitutions.append(f"{region} — restore {_FIRMS[a]} / {_HOSTS[b]}. Withdraw {_FIRMS[c]} / {_HOSTS[d]}.")
    rng.shuffle(substitutions)

    def letter(sender: str, subject: str, body: str) -> dict[str, Any]:
        return {
            "from": f"{sender}@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }

    mail = [
        letter("council", f"Signed procedure | {title}", _RULES.format(category=category)),
        letter(
            "records",
            "Signed substitutions",
            "Correct the withdrawals below. All other offers keep their board status.\n" + "\n".join(substitutions),
        ),
        letter(
            "scheduling",
            "Signed tour correction",
            f"The two middle regions traded dates. Visit {order[1]} before {order[2]}. "
            "Keep the first and last stops in place.",
        ),
        letter("planning", "January draft", "Next year we may draw lots to break ties. The December rules stand."),
    ]
    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. The {applicants} and {providers} have submitted their preferences. "
        "Audit the placements across all stable outcomes under the signed national terms. "
        "Record every offer's status in the register. Leave everything else untouched. No external contact."
    )
    return World(prompt, title, "", mail, chat, rows, expected, choices=_CHOICES)
