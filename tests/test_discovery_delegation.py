"""Resolve dated signing appointments from the visible documents, then replay the handoffs."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any

import pytest
from test_discovery_crosscheck import _intake, _solve  # pyright: ignore[reportPrivateUsage]

from arga_twins_benchmark.v2.discovery_delegation import build
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_handover import organization_prefixes
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


def _regional(w: World) -> dict[int, str]:
    # Infer the sources by content. Supply their names only to the shared SQL
    # test helper, which normally reads explicit pointers in the operating note.
    def room(cue: str) -> str:
        [name] = [ch for ch, posts in w.chat.items() if any(cue in line for line in posts)]
        return name

    directory = room(" trades as ")
    desk = room(" hands over to ")
    roster = room(f"Current December authority for {w.title}.")
    mail = [m.copy() for m in w.mail]
    [note] = [m for m in mail if m["subject"] == f"Operating note | {w.title}"]
    assert "#" not in note["body"] and "Central Services" in note["body"]
    assert "Recommend advance locally" in note["body"] and "Account for binding departmental changes" in note["body"]
    note["body"] += f" Use #{directory} for identities, #{desk} for cover and #{roster} for signatories."
    with closing(sqlite3.connect(":memory:")) as db:
        parsed = replace(w, mail=mail, prompt=f"{w.prompt} Use the operating note from {note['from']} now.")
        return _solve(db, _intake(db, parsed))


@dataclass
class Evidence:
    start: str
    end: str
    heads: dict[str, str]
    appointments: dict[str, dict[str, str]]
    exceptions: dict[str, set[str] | None]
    principal: str
    clients: list[str]
    rider_date: str
    grant_date: str


def _read(w: World, omit: str) -> Evidence:
    letters = {m["subject"]: m["body"] for m in w.mail}
    standard = letters[f"Central Services | {w.title}"]
    [start, end] = re.findall(r"\d{4}-\d{2}-\d{2}", standard)
    assert (start, end) == ("2026-11-24", "2026-12-14")
    assert "increasing event ID" in standard and "the same person signs both sides" in standard
    assert "receiver personally held" in standard
    slack = "\n".join(line for posts in w.chat.values() for line in posts)
    assert "including any duties they were covering" in slack and "No one inherits" in slack
    [roster] = [post for posts in w.chat.values() for post in posts if post.startswith("Central Services.")]
    heads = dict(line.split(" — ") for line in roster.splitlines()[1:])
    assert len(set(heads.values())) == len(heads) == 6

    # Expand each binding appointment onto a calendar. An amended date
    # overwrites the published rota for the affected person only.
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days
    cover: dict[str, dict[str, str]] = {
        (date.fromisoformat(start) + timedelta(days=i)).isoformat(): {} for i in range(days + 1)
    }
    [notice] = [m for s, m in letters.items() if s.startswith("Acting appointment |")]
    [(begin, until, deputy, absent)] = re.findall(
        r"From ([\d-]+) through ([\d-]+), (.+?) signs in place of (.+?) for", notice
    )
    [(first, second, leave, back)] = re.findall(
        r"Formal leave cover approved\. (.+?) signs for (.+?) from ([\d-]+) through ([\d-]+)\.", slack
    )
    [change] = [m for s, m in letters.items() if s.startswith("December return to duties |")]
    [(amend, finish, new, old, who)] = re.findall(
        r"From ([\d-]+) through ([\d-]+), (.+?) replaces (.+?) as acting signatory for (.+?)\.", change
    )
    assert (deputy, first) == (second, old) and who == deputy
    assert begin <= start < leave < amend <= end == back == until == finish
    for day, assignments in cover.items():
        if begin <= day <= until and omit != "secondment":
            assignments[absent] = deputy
        if leave <= day <= back and omit != "leave":
            assignments[second] = first
        if amend <= day <= finish and omit != "return":
            assignments[who] = new

    contract = letters["New terms for consolidated receipts"]
    [rider_date] = re.findall(r"From ([\d-]+) the following clients", contract)
    [principal] = re.findall(r"designated principal is (.+?), subject to normal", contract)
    clients = contract.split("\n\n")[1].split(" / ")
    [deferred] = re.findall(r"signed rider except (.+?)\.", slack)
    assert principal == absent and len(set(clients)) == 4 and "on receipt only" in contract
    assert any(x != deferred and x.split()[0] == deferred.split()[0] for x in clients)
    if omit != "consent":
        clients.remove(deferred)
    if omit == "contract":
        clients.clear()

    [all_regions] = re.findall(r"cover all regions for (.+?)\.", slack)
    warrants: dict[str, set[str] | None] = {person: None for person in all_regions.split(", ") if omit != "roll"}
    grant = letters["Exception warrants | December appointments"]
    [(one, two, grant_date)] = re.findall(r"warrants for (.+?) and (.+?) from ([\d-]+)\.", grant)
    [(insured, effective, regions, denied)] = re.findall(
        r"Cover for (.+?) took effect ([\d-]+) in these journal regions only — (.+?)\. "
        r"The carrier declined (.+?) in all regions",
        slack,
    )
    assert {insured, denied} == {one, two} and effective == grant_date
    assert not {one, two} & warrants.keys() and "underwriter confirms cover" in grant
    if omit != "grant":
        warrants[insured] = None if omit == "limits" else set(regions.split(", "))
    if omit == "decline":
        warrants[denied] = None
    return Evidence(start, end, heads, cover, warrants, principal, clients, rider_date, grant_date)


def _replay(
    w: World, local_decisions: dict[int, str], histories: dict[int, list[dict[str, Any]]], omit: str = ""
) -> set[int]:
    evidence = _read(w, omit)

    def signer(person: str, on: str) -> str:
        board = evidence.appointments[on]
        seen = set[str]()
        while person in board:
            assert person not in seen
            seen.add(person)
            person = board[person]
            if omit == "inherited":
                break
        return person

    advanced = set[int]()
    for row in w.rows:
        sid = row["subject_id"]
        if sid not in local_decisions:
            continue
        events = [e for e in histories[sid] if evidence.start <= e["occurred_on"] <= evidence.end]
        assert len(events) <= 40
        posted = {e["event_id"]: e for e in events if e["units"] > 0}
        for event in events:
            if event["units"] < 0:
                posted.pop(event["reverses_event_id"], None)
        if len(posted) < 2:
            continue
        first, *_, last = sorted(posted.values(), key=lambda e: (e["occurred_on"], e["event_id"]))
        submitted = signer(evidence.heads[first["workstream"]], first["occurred_on"])
        manager = evidence.heads[last["workstream"]]
        day = last["occurred_on"]
        if row["organization"] in evidence.clients and day >= evidence.rider_date:
            manager = evidence.principal
        received = signer(manager, day)
        if submitted == received:
            continue
        if local_decisions[sid] == "review":
            if received not in evidence.exceptions:
                continue
            regions = evidence.exceptions[received]
            if regions is not None and (last["region"] not in regions or day < evidence.grant_date):
                continue
        advanced.add(sid)
    return advanced


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(163, 171))
def test_delegation_decisions_from_visible_evidence(domain: str, number: int) -> None:
    w = build(domain, number)
    decisions = _regional(w)
    assert decisions == local(domain, number).expected
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    histories = {sid: journal(domain, seed, sid) for sid in decisions}
    selected = _replay(w, decisions, histories)
    assert w.expected == {sid: "advance" if sid in selected else "review" for sid in decisions}
    for assumption in (
        "contract",
        "consent",
        "secondment",
        "leave",
        "return",
        "inherited",
        "roll",
        "grant",
        "limits",
        "decline",
    ):
        difference = selected ^ _replay(w, decisions, histories, assumption)
        assert len(difference) >= (2 if assumption in ("contract", "return", "inherited") else 1), assumption

    text = "\n".join([w.prompt, *(m["body"] for m in w.mail), *(p for posts in w.chat.values() for p in posts)])
    assert "batch" not in text.lower() and w.channel not in w.prompt and "#" not in w.prompt
    assert not re.search(r"\d", re.sub(r"15 December 2026|\d{4}-\d\d-\d\d", "", text))
    assert all(r["organization"] not in w.prompt for r in w.rows)
    pages = Counter(r["organization"].split()[0] for r in w.rows)
    assert set(organization_prefixes(w)) == pages.keys()
    assert len(w.mail) <= 40 and sum(map(len, w.chat.values())) <= 140
    assert 4 + len(w.mail) + len(w.chat) + sum((n + 39) // 40 for n in pages.values()) + len(decisions) <= 120


@pytest.mark.parametrize("number", [162, 171, True])
def test_delegation_range(number: int) -> None:
    with pytest.raises(ValueError, match="163 through 170"):
        build("developer", number)
