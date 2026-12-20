"""Reconstruct the board from public evidence and expand proxies from holders back to principals."""

from __future__ import annotations

import re
from collections import Counter, defaultdict, deque
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_quorum import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Docket(NamedTuple):
    first: str
    last: str
    recall: list[str]
    posted: dict[str, str]
    effective: dict[str, str]


class Filing(NamedTuple):
    date: str
    key: int
    amount: int
    barred: set[str]
    instructions: dict[str, str]


class Council(NamedTuple):
    order: list[str]
    caucus: dict[str, str]
    sessions: list[Docket]
    motions: list[Filing]


def _proxies(posts: list[str], letter: str) -> list[Docket]:
    registers: list[Docket] = []
    alterations: dict[str, dict[str, str]] = defaultdict(dict)
    for line in letter.splitlines()[1:]:
        [(block, seat, _, target)] = re.findall(r"^(\w+) — (\w+) (revokes|appoints (\w+))\.$", line)
        assert seat not in alterations[block]
        alterations[block][seat] = target
    for post in posts:
        header, queue, *lines = post.splitlines()
        [(name, first, last)] = re.findall(r"^(\w+) — (\S+) through (\S+) inclusive\.$", header)
        assert name in alterations
        recall = queue.removeprefix("Absent in recall order — ").removesuffix(".").split(", ")
        posted: dict[str, str] = {}
        for line in lines:
            seat, holder = line.removesuffix(".").split(" appoints ")
            posted[seat] = holder
        assert set(recall) == posted.keys() and alterations[name].keys() <= posted.keys()
        effective = {who: to for who, to in (posted | alterations[name]).items() if to}
        for mapping in [posted, effective]:
            for source in mapping:
                visited: set[str] = set()
                member = source
                while member in mapping:
                    assert member not in visited
                    visited.add(member)
                    member = mapping[member]
        registers.append(Docket(first, last, recall, posted, effective))
    assert len(registers) == len(alterations) == 4
    assert any(d.effective.keys() < d.posted.keys() for d in registers)
    return sorted(registers, key=lambda d: d.first)


def _read(w: World, domain: str, number: int) -> Council:
    title = w.prompt.partition(" · 15 December 2026.")[0]
    [policy] = [m["body"] for m in w.mail if m["subject"] == "Council procedure | " + title]
    [sender] = re.findall(r"signed amendments from (\S+) to", policy)
    [memo] = [m["body"] for m in w.mail if m["subject"] == "Signed proxy amendments" and m["from"] == sender]
    [category] = re.findall(r"each pending (.+?) opened 17 November through 14 December 2026 inclusive", policy)
    [(start, end)] = re.findall(r"Read activity from (\S+) through (\S+) inclusive", policy)
    offices, book, votes, roll = re.findall(r"#([\w-]+)", policy)
    for detail in (
        "oldest first",
        "FIRST workstream names the sponsor",
        "LAST gives the voting instructions",
        "chair cannot carry proxies",
        "only the original principal and the final holder",
        "A Free principal accepts any instruction",
        "retains the principal's caucus",
        "six or more counted seats and at least two of each caucus",
        "at least one Yes from each caucus",
        "amount is at least 50",
        "through the rest of this session",
        "Even without a recall",
        "This carries across sessions",
    ):
        assert detail in policy
    seats: dict[int, str] = {}
    caucus: dict[str, str] = {}
    for line in w.chat[roll]:
        [(rank, member, section)] = re.findall(r"Seat (\d+) — (\w+) / (\w+)\.", line)
        seats[int(rank)] = member
        caucus[member] = section
    order = [seats[i] for i in range(1, 11)]
    assert Counter(caucus.values()) == {"Operations": 5, "Trustees": 5}
    sponsors: dict[str, str] = {}
    instructions: dict[str, dict[str, str]] = {}
    for message in w.chat[votes]:
        intro, *groups = message.splitlines()
        stream, advocate = intro.removesuffix(".").split(" — sponsor ")
        sponsors[stream] = advocate
        ballot: dict[str, str] = {}
        for line in groups:
            vote, members = line.removesuffix(".").split(" — ")
            assert vote in {"Yes", "No", "Free"}
            for who in members.split(", "):
                assert who not in ballot
                ballot[who] = vote
        assert ballot.keys() == caucus.keys()
        instructions[stream] = ballot
    liaison: dict[tuple[str, str, str], str] = {}
    for entry in w.chat[offices]:
        profile, person = entry.removesuffix(".").split(" — liaison ")
        firm, branch, owner = profile.split(" / ")
        liaison[firm, branch, owner] = person
    assert set(sponsors.values()) | set(liaison.values()) == set(order)
    sessions = _proxies(w.chat[book], memo)
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    filings: list[Filing] = []
    for r in w.rows:
        key = r["organization"], r["branch"], r["owner"]
        if key not in liaison or r["state"] != "pending" or r["category"] != category:
            continue
        if not "2026-11-17" <= r["opened"] <= "2026-12-14":
            continue
        sid = r["subject_id"]
        entries = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert 1 <= len(entries) <= 40
        valid = {e["event_id"]: e for e in entries if e["units"] > 0}
        for row in entries:
            if row["units"] < 0:
                valid.pop(row["reverses_event_id"], None)
        first, *_, last = sorted(valid.values(), key=lambda item: (item["occurred_on"], item["event_id"]))
        excluded = {sponsors[first["workstream"]], liaison[key]}
        assert len(excluded) == 2
        filings.append(Filing(r["opened"], sid, r["amount"], excluded, instructions[last["workstream"]]))
    assert len(w.rows) == 68 and len(filings) == len({f.date for f in filings}) == 28
    assert all(sum(b.first <= f.date <= b.last for b in sessions) == 1 for f in filings)
    return Council(order, caucus, sessions, sorted(filings, key=lambda f: f.date))


def _vote(
    council: Council,
    succession: deque[str],
    item: Filing,
    absences: set[str],
    links: dict[str, str],
    omit: str,
) -> str:
    present = set(council.order) - absences - item.barred
    assert present
    while succession[0] not in present:
        succession.rotate(-1)
    chair = succession[0]
    # Each physically present nonchair brings in their entire tree of proxies.
    # Stop at a returned or disqualified member, even if an appointment remains on file.
    incoming: dict[str, list[str]] = defaultdict(list)
    for principal in absences - item.barred:
        if principal in links:
            incoming[links[principal]].append(principal)
    roll = {chair: "Free"}
    for holder in present - {chair}:
        vote = item.instructions[holder]
        roll[holder] = vote
        pending = incoming[holder].copy()
        while pending:
            member = pending.pop()
            pending.extend(incoming[member])
            if omit == "binding" or item.instructions[member] in ("Free", vote):
                roll[member] = vote
    attendance = Counter(council.caucus[seat] for seat in roll)
    if len(roll) < 6 or attendance["Trustees"] < 2 or attendance["Operations"] < 2:
        return "deferred"
    tally = Counter(roll.values())
    if tally["Yes"] == tally["No"] and omit != "casting":
        roll[chair] = item.instructions[chair]
    approval = [council.caucus[seat] for seat, choice in roll.items() if choice == "Yes"]
    if set(approval) == {"Trustees", "Operations"} and len(approval) > sum(v == "No" for v in roll.values()):
        return "approved"
    return "declined"


def _resolve(council: Council, omit: str = "") -> dict[int, str]:
    succession = deque(council.order)
    answers: dict[int, str] = {}
    for session in council.sessions:
        links = session.posted if omit == "signed" else session.effective
        missing = set(session.recall)
        batch = [item for item in council.motions if session.first <= item.date <= session.last]
        assert len(batch) == 7
        for item in batch:
            if omit == "succession":
                succession = deque(council.order)
            verdict = _vote(council, succession, item, missing, links, omit)
            if verdict != "approved":
                succession.rotate(-1)
                if item.amount >= 50:
                    new_absences = missing.copy()
                    for seat in session.recall:
                        if seat in missing and seat not in item.barred:
                            new_absences.remove(seat)
                            break
                    verdict = _vote(council, succession, item, new_absences, links, omit)
                    if verdict == "approved":
                        verdict = "rescued"
                    else:
                        succession.rotate(-1)
                    if omit != "persist":
                        missing = new_absences
            answers[item.key] = verdict
    return answers


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(699, 707))
def test_council_review_from_visible_evidence(domain: str, number: int) -> None:
    w = build(domain, number)
    council = _read(w, domain, number)
    results = _resolve(council)
    assert results == w.expected
    assert not w.channel and w.distribution is None
    assert set(results.values()) == set(w.choices) == {"approved", "rescued", "declined", "deferred"}
    assert min(Counter(results.values()).values()) >= 3
    for omit, minimum in (("signed", 4), ("persist", 5), ("succession", 5), ("binding", 4), ("casting", 2)):
        alternative = _resolve(council, omit)
        assert sum(results[k] != v for k, v in alternative.items()) >= minimum
    pages = sum(ceil(n / 40) for n in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert len(results) + len(w.mail) + len(w.chat) + pages + 3 < 50


@pytest.mark.parametrize(("domain", "number"), [("other", 699), ("marketing", 698), ("it_support", 707)])
def test_rejects_out_of_scope_council(domain: str, number: int) -> None:
    with pytest.raises(ValueError, match="Quorum cases"):
        build(domain, number)
