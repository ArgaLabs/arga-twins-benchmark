"""Independently tally council elections from the visible directory, ballots and journals."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_ballots import build
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Candidate(NamedTuple):
    sid: int
    score: int
    day: int
    advisor: str


class Docket(NamedTuple):
    applicants: dict[str, Candidate]
    rankings: dict[str, str]
    absent: dict[str, str]
    posted: str
    denied: str


def _documents(w: World, domain: str, number: int) -> list[Docket]:
    title = w.prompt.split(" · ")[0]
    mail = {(m["from"], m["subject"]): m["body"] for m in w.mail}
    rules = mail["council@northstar.example", f"Signed procedure | {title}"]
    assert "pending application opened 2 through 13 December 2026" in rules
    assert "preceding two hearings" in rules and "fewer than five represented seats" in rules
    assert "2026-11-24 through 2026-12-14" in rules and "before the shortlist" in rules
    assert "first three letters as printed" in rules and "four standing firms" in rules
    assert "preceding round's order among ties" in rules and "last eliminated alternate" in rules
    directory: dict[str, tuple[str, str]] = {}
    for line in w.chat["council-directory"]:
        code, site = line.split(" — ")
        firm, branch = site.split(" / ")
        directory[firm] = code, branch
    changes = mail["records@northstar.example", "Signed branch corrections"]
    updates = re.findall(r"^(.+?) now stands at (.+?)\.$", changes, re.M)
    for firm, branch in updates:
        code, listed = directory[firm]
        assert listed != branch
        directory[firm] = code, branch
    assert len(directory) == 8 and len(updates) == 4

    agenda = sorted(
        (int(index), topic) for p in w.chat["council-agenda"] for index, topic in re.findall(r"Hearing (\d+) — (.+)", p)
    )
    assert [n for n, _ in agenda] == list(range(1, 13))
    members = {p.split(" — ")[0]: p.split(" — ")[1] for p in w.chat["panel-register"]}
    ballots: dict[str, dict[str, str]] = {}
    for post in w.chat["panel-ballots"]:
        topic, *lines = post.splitlines()
        ballots[topic] = dict(re.findall(r"^(\w+) — ([A-Z]+)$", "\n".join(lines), re.M))
        assert ballots[topic].keys() == members.keys() and len(members) == 10
        assert all("".join(sorted(rank)) == "ABCDEFGH" for rank in ballots[topic].values())

    notices = mail["council@northstar.example", "Signed certification changes"]
    replacements = dict(re.findall(r"^(.+?) — deny ([A-Z])\.$", notices, re.M))
    assert len(replacements) == 6
    original: dict[str, str] = {}
    proxies: dict[str, dict[str, str]] = {}
    for p in w.chat["roll-call"]:
        topic, rest = p.split(" — deny ")
        original[topic] = rest[0]
        proxies[topic] = dict(re.findall(r"(\w+) appoints (\w+)\.", rest))
        assert proxies[topic].keys() & set(proxies[topic].values())
    assert replacements.keys() < original.keys() == ballots.keys()
    assert all(old != original[t] for t, old in replacements.items())

    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    hearings: list[Docket] = []
    for _, topic in agenda:
        applicants: dict[str, Candidate] = {}
        for r in w.rows:
            if r["category"] != topic or r["state"] != "pending" or not "2026-12-02" <= r["opened"] <= "2026-12-13":
                continue
            code, branch = directory[r["organization"]]
            if r["branch"] != branch:
                continue
            sid = r["subject_id"]
            events = [e for e in journal(domain, seed, sid) if "2026-11-24" <= e["occurred_on"] <= "2026-12-14"]
            assert len(events) <= 40
            entries = {e["event_id"]: (e["occurred_on"], e["event_id"], e["workstream"]) for e in events}
            for e in events:
                if e["units"] < 0:
                    del entries[e["event_id"]]
                    entries.pop(e["reverses_event_id"], None)
            advisor = ""
            if entries:
                [advisor] = [name for name, lane in members.items() if lane == max(entries.values())[2]]
            assert code not in applicants
            applicants[code] = Candidate(sid, r["amount"], int(r["opened"][-2:]), advisor)
        assert set(applicants) == set("ABCDEFGH")
        denied = replacements.get(topic, original[topic])
        hearings.append(Docket(applicants, ballots[topic], proxies[topic], original[topic], denied))
    return hearings


def _recount(hearings: list[Docket], *, omit: str = "") -> dict[int, str]:
    results: dict[int, str] = {}
    sit_out: dict[str, int] = {}
    for day, h in enumerate(hearings, 1):
        barred = h.posted if omit == "correction" else h.denied
        live: dict[str, Candidate] = {}
        for code, c in h.applicants.items():
            if code == barred or sit_out.get(code, 0) >= day:
                results[c.sid] = "ineligible"
            else:
                live[code] = c
        conflicts = {r.advisor for r in live.values()} if omit != "recusal" else set[str]()
        absent = h.absent if omit != "proxy" else {}

        # A present member carries their seat and every unbroken line of
        # delegations ending there. Count incoming lines from the holder back.
        def weight(member: str) -> int:
            if member in conflicts:
                return 0
            return 1 + sum(weight(other) for other, destination in absent.items() if destination == member)

        ranks = {rank: weight(name) for name, rank in h.rankings.items() if name not in absent}
        assert len(ranks) == len(h.rankings) - len(absent)
        if sum(ranks.values()) < 5:
            results.update((c.sid, "deferred") for c in live.values())
            continue

        # Each successive tally adds the newest vote count to the front
        # of a complete countback key. Only losing ballots are transferred.
        keys: dict[str, tuple[int, ...]] = {}
        for code, c in live.items():
            endorsements = sum(n for rank, n in ranks.items() if rank.index(code) < 3)
            keys[code] = endorsements, c.score, -c.day, -c.sid
        short = sorted(live, key=keys.__getitem__)[-4:]
        piles: dict[str, list[str]] = {code: [] for code in short}
        transfer = list(ranks) if omit != "runoff" else []
        while True:
            for rank in transfer:
                top = min(piles, key=rank.index)
                piles[top].append(rank)
            for code, votes in piles.items():
                keys[code] = (sum(ranks[r] for r in votes), *keys[code])
            loser = min(piles, key=keys.__getitem__)
            if len(piles) == 2:
                break
            transfer = piles.pop(loser)
            if omit == "transfers":
                transfer.clear()
        [winner] = [code for code in piles if code != loser]
        if omit != "rotation":
            sit_out[winner] = day + 2
        results.update((c.sid, "declined") for c in live.values())
        results[live[winner].sid] = "selected"
        results[live[loser].sid] = "alternate"
    return results


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(323, 331))
def test_council_recount(domain: str, number: int) -> None:
    w = build(domain, number)
    visible = replace(w, expected={}, choices=())
    assert not re.search(r"[@#\d]|batch", w.prompt.replace("15 December 2026", ""))
    assert all(r["organization"] not in w.prompt for r in w.rows)
    meetings = _documents(visible, domain, number)
    decisions = _recount(meetings)
    assert len(decisions) == 96 and decisions == w.expected
    assert set(w.choices) == set(decisions.values()) and w.distribution is None
    totals = Counter(decisions.values())
    assert 8 <= totals["selected"] == totals["alternate"] <= 11
    for shortcut in ("rotation", "correction", "proxy", "recusal", "runoff"):
        other = _recount(meetings, omit=shortcut)
        assert other != decisions, shortcut
    pages = Counter(r["organization"].split()[0] for r in w.rows)
    searches = sum((n + 39) // 40 for n in pages.values())
    assert 3 + len(w.mail) + len(w.chat) + searches + len(decisions) <= 125


@pytest.mark.parametrize("domain", DOMAINS)
def test_ranked_transfers_can_change_results(domain: str) -> None:
    for number in range(323, 331):
        w = build(domain, number)
        meetings = _documents(replace(w, expected={}, choices=()), domain, number)
        if _recount(meetings, omit="transfers") != w.expected:
            return
    pytest.fail("No losing ballot changes an outcome in this domain")


@pytest.mark.parametrize("number", [322, 331, True])
def test_council_range(number: int) -> None:
    with pytest.raises(ValueError, match="Council ballots"):
        build("ecommerce", number)
