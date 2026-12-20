"""Independently price an attainable plan and a guaranteed strategy from the visible evidence."""

from __future__ import annotations

import re
from collections import Counter
from functools import cache
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_options import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Agency(NamedTuple):
    fee: int
    blackout: int
    crews: str  # One letter per available crew.


type Roster = dict[str, Agency]
type Work = tuple[tuple[str, int, int], ...]
type Price = tuple[int, int, int]  # Cooperation, assurance, assurance without nominations.


class Proposal(NamedTuple):
    credits: int
    jobs: Work
    calls: dict[str, int]


class Agreement(NamedTuple):
    entries: dict[int, Proposal]
    credentials: dict[str, tuple[str, str]]
    initial: Roster
    final: Roster


def _read_roster(body: str) -> Roster:
    pattern = r"^(\w+) — fee (\d+), closed day (\d+), crews (.+?)\.$"
    suppliers: Roster = {}
    for firm, fee, day, names in re.findall(pattern, body, re.M):
        badges = names.split(", ")
        assert len(badges) == 3
        suppliers[firm] = Agency(int(fee), int(day), "".join(n[0] for n in badges))
    return suppliers


def _read(w: World, domain: str, number: int) -> Agreement:
    title = w.prompt.split(" · 15 December 2026.")[0]
    [rules] = [m["body"] for m in w.mail if m["subject"] == "Staffing assessment | " + title]
    [category] = re.findall(r"exact category '(.+?)'", rules)
    [sender] = re.findall(r"signed roster changes from (\S+) to", rules)
    [patch] = [m["body"] for m in w.mail if m["from"] == sender and m["subject"].startswith("Signed changes")]
    [(begin, end)] = re.findall(r"activity from (\S+) through (\S+) inclusive", rules)
    directory, orders, mandates, dispatch, abilities = re.findall(r"#([\w-]+)", rules)
    for condition in (
        "pending " + category + " proposal opened 1 through 12 December 2026 inclusive",
        "Test each proposal by itself",
        "first workstream for the package",
        "last for the two mandatory",
        "Booking an agency more than once is allowed",
        "day immediately after it served",
        "can choose any of them, even a poor fit",
        "one extra credit",
        "any number of days",
        "Once we see the badge",
        "Repeated jobs are separate obligations",
        "every legal dispatch",
        "cannot see future dispatches",
        "with cooperation",
    ):
        assert condition in rules

    holders = set(re.findall(r"^(.+?) / (.+?) — owner (.+?)\.$", "\n".join(w.chat[directory]), re.M))
    badge_map = {
        b[0]: (x, y) for b, x, y in re.findall(r"^(\w+) covers (.+?) and (.+?)\.$", "\n".join(w.chat[abilities]), re.M)
    }
    panel = _read_roster("\n".join(w.chat[dispatch]))
    amendments = _read_roster(patch)
    assert len(holders) == len(badge_map) == len(panel) == 4
    assert len(amendments) == 2 and amendments.keys() < panel.keys()
    assignments: dict[str, Work] = {}
    for post in w.chat[orders]:
        stream, description = post.split(" — ")
        jobs = re.findall(r"([^,]+?) days (\d+)–(\d+)", description)
        assert len(jobs) == 5
        assignments[stream] = tuple((skill.strip(), int(a), int(b)) for skill, a, b in jobs)
    rider: dict[str, dict[str, int]] = {}
    for post in w.chat[mandates]:
        stream, description = post.split(" — ")
        rider[stream] = {name: int(limit) for name, limit in re.findall(r"(\w+) by day (\d+)", description)}
        assert len(rider[stream]) == 2 and rider[stream].keys() < panel.keys()

    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    entries: dict[int, Proposal] = {}
    for row in w.rows:
        if (row["organization"], row["branch"], row["owner"]) not in holders:
            continue
        if (row["category"], row["state"]) != (category, "pending") or not "2026-12-01" <= row[
            "opened"
        ] <= "2026-12-12":
            continue
        sid = row["subject_id"]
        events = [e for e in journal(domain, seed, sid) if begin <= e["occurred_on"] <= end]
        assert 1 <= len(events) <= 40
        by_id = {e["event_id"]: e for e in events if e["units"] > 0}
        for event in events:
            if event["units"] < 0:
                by_id.pop(event["reverses_event_id"], None)
        streams = [
            item["workstream"] for item in sorted(by_id.values(), key=lambda e: (e["occurred_on"], e["event_id"]))
        ]
        assert streams[0] != streams[-1]
        entries[sid] = Proposal(row["amount"], assignments[streams[0]], rider[streams[-1]])
    assert len(entries) == 12
    return Agreement(entries, badge_map, panel, panel | amendments)


def _prices(item: Proposal, badges: dict[str, tuple[str, str]], panel: Roster) -> Price:
    # Compute minimum required funds at each subgame, without using a
    # budget as input. Even five highest-price nominated calls cost <= 15.
    unreachable = 100
    dead_end: Price = (unreachable, unreachable, unreachable)
    names = tuple(panel)
    initial = tuple(a.crews for a in panel.values())

    @cache
    def least(jobs: Work, roster: tuple[str, ...], previous: str) -> Price:
        today = 6 - len(jobs)
        unbooked = {name for name in names if len(roster[names.index(name)]) == 3}
        if any(item.calls.get(name, 6) < today for name in unbooked):
            return dead_end
        if not jobs:
            return 0, 0, 0
        if any(deadline < today for _, _, deadline in jobs):
            return dead_end

        attainable = guaranteed = open_only = unreachable
        for i, firm in enumerate(names):
            fee, closed, _ = panel[firm]
            if firm == previous or today == closed or not roster[i]:
                continue
            # First calculate the cheapest valid response to each revealed
            # badge. There can be several distinct open jobs using one skill.
            branches: list[Price] = []
            for badge in set(roster[i]):
                left = roster[:i] + (roster[i].replace(badge, "", 1),) + roster[i + 1 :]
                options: list[Price] = [dead_end]
                for j, (kind, first, last) in enumerate(jobs):
                    if kind in badges[badge] and first <= today <= last:
                        options.append(least(jobs[:j] + jobs[j + 1 :], left, firm))
                branches.append(
                    (min(x for x, _, _ in options), min(y for _, y, _ in options), min(z for _, _, z in options))
                )
            # The cheapest cooperative branch can be open. To guarantee,
            # cover the worst dispatch or pay one credit for a chosen badge.
            attainable = min(attainable, fee + min(x for x, _, _ in branches))
            guaranteed = min(guaranteed, fee + max(y for _, y, _ in branches), fee + 1 + min(y for _, y, _ in branches))
            open_only = min(open_only, fee + max(z for _, _, z in branches))
        return attainable, guaranteed, open_only

    result = least(item.jobs, initial, "")
    least.cache_clear()
    return result


def _verdict(credits: int, prices: Price) -> str:
    best, worst, open_only = prices
    assert best <= worst <= open_only
    if credits < best:
        return "blocked"
    if credits < worst:
        return "conditional"
    return "assured"


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(483, 491))
def test_contingent_strategies_from_visible_terms(domain: str, number: int) -> None:
    w = build(domain, number)
    agreement = _read(w, domain, number)
    amounts: dict[int, set[str]] = {}
    stale: dict[int, str] = {}
    answers: dict[int, str] = {}
    financed = False
    nomination_matters = False
    for sid, item in agreement.entries.items():
        prices = _prices(item, agreement.credentials, agreement.final)
        old = _prices(item, agreement.credentials, agreement.initial)
        answers[sid] = _verdict(item.credits, prices)
        stale[sid] = _verdict(item.credits, old)
        amounts.setdefault(item.credits, set()).add(answers[sid])
        financed |= item.credits < prices[0] <= 15
        nomination_matters |= prices[1] <= item.credits < prices[2]
    assert answers == w.expected
    assert set(w.choices) == {"assured", "conditional", "blocked"} and not w.channel and w.distribution is None
    assert any(statuses == set(w.choices) for statuses in amounts.values())
    assert min(Counter(answers.values()).values()) >= 2
    assert sum(stale[sid] != label for sid, label in answers.items()) >= 2
    assert financed and nomination_matters
    pages = sum(ceil(n / 40) for n in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert len(agreement.entries) + len(w.chat) + len(w.mail) + pages + 3 < 160


@pytest.mark.parametrize(("domain", "number"), [("other", 483), ("crm_outreach", 482), ("it_support", 491)])
def test_out_of_scope_options(domain: str, number: int) -> None:
    with pytest.raises(ValueError, match="Option cases"):
        build(domain, number)
