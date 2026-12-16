"""Independently reconcile petitions against the signed terms and visible copies.

Separate budget and assignment crosschecks certify the pre-appeal plans. This
test rebuilds their population on the expanded register and joins the outgoing
applicants to the incoming recipients of the board's decisions.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date, timedelta
from typing import Any

import pytest

from arga_twins_benchmark.v2.cases import ROOT, scenario
from arga_twins_benchmark.v2.discovery import make_discovery
from arga_twins_benchmark.v2.discovery_assignment import build as assignment
from arga_twins_benchmark.v2.discovery_budget import build as budget
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_revisions import build, history_subjects
from arga_twins_benchmark.v2.selection import DOMAINS

type Row = dict[str, Any]
type Site = tuple[str, str]


def _one(pattern: str, s: str) -> str:
    [v] = re.finditer(pattern, s)
    return v[1]


def _read(world: World, planned: dict[int, str]) -> dict[int, str]:
    mail = world.mail
    [policy] = [m["body"] for m in mail if m["subject"] == f"Operating note | {world.title}"]
    request = _one(r"Requests are ([^.]+)", policy)
    registrar = _one(r"appeal procedure from (\S+?)\. It", policy)
    [terms] = [m["body"] for m in mail if m["from"] == registrar]
    board = _one(r"decisions in #([\w-]+)", terms)
    minutes = dict(post.split(" — ") for post in world.chat[board])
    assert len(minutes) == 16 and sum(x.startswith("Referred") for x in minutes.values()) == 5
    assert not re.search(r"\d|batch", terms + " ".join(minutes.values()), re.I)
    directory = world.chat[_one(r"Use #([\w-]+) for identities", policy)]
    cover = world.chat[_one(r"#([\w-]+) for cover", policy)]
    signers = "\n".join(world.chat[_one(r"#([\w-]+) for signatories", policy)])
    desk = "\n".join(t for posts in world.chat.values() for t in posts)
    if "mutual assurance" in terms:
        relief = _one(r"separate pairings in #([\w-]+)", terms)
        assert relief != board
        assert "Freeze those decisions" in terms and "Do not rematch" in terms
        roster = "\n".join(world.chat[relief])
        partnerships = re.findall(r"^(.+?) / (.+?) shares a desk with (.+?) / (.+?)\.", roster, re.M)
        assert len(partnerships) == 8 and all(a != c for a, _, c, _ in partnerships)
        members = [site for a, b, c, d in partnerships for site in ((a, b), (c, d))]
        assert len(set(members)) == 16
        assert set(members) == {(r["organization"], r["branch"]) for r in world.rows}
    else:
        roster = desk
    actors: dict[Site, tuple[str, str, str, str]] = {}
    for entry in cover:
        if " hands over to " not in entry:
            continue
        key, line = entry.split(" — ")
        [region, alias, site] = key.split(" / ")
        [filing] = [text for text in directory if f"{region} book, {alias} trades" in text]
        firm = _one(r"trades as ([^.]+)", filing)
        [labels] = [
            m["body"]
            for m in mail
            if m["from"] == "records@northstar.example" and m["body"].startswith(f"Correction for {region} / {alias}.")
        ] or [filing]
        location = (firm, _one(rf"{site} means ([^.]+)", labels))
        [change] = [p for p in cover if p.startswith(f"{key} — correction")] or [line]
        [(outgoing, incoming)] = re.findall(r"(.+) hands over to (.+) on ", line)
        actors[location] = (key, outgoing, incoming, _one(r"([\d-]+)\.", change))
    assert len(actors) == 16
    before: set[int] = set()
    final: dict[int, str] = {}
    amendments = Counter[str]()
    for (firm, branch), (key, old, new, handover) in actors.items():
        region = key.split(" / ")[0]
        current = _one(rf"For {region}, only (\S+) may sign", signers)
        previous = _one(rf"archive: (\S+) covered {region} ", signers) + "@northstar.example"
        signatures = {m["from"]: m["body"] for m in mail if f"Signed for {key}." in m["body"]}
        authorized = current in signatures
        letter = signatures[current] if authorized else signatures[previous]
        [(start, end)] = re.findall(r"Include ([\d-]+) through ([\d-]+)", letter)
        suspended = re.findall(rf"{key} — suspend ([\d-]+) through ([\d-]+)", desk)
        revoked = f"{key} — withdrawn." in desk
        candidates = [
            r
            for r in world.rows
            if (r["organization"], r["branch"]) == (firm, branch)
            and r["state"] == "pending"
            and r["category"] == request
            and start <= r["opened"] <= end
            and r["owner"] == (old if r["opened"] < handover else new)
        ]
        regular = [
            r
            for r in candidates
            if authorized and not revoked and not any(first <= r["opened"] <= last for first, last in suspended)
        ]
        prior = {r["subject_id"] for r in regular}
        before.update(prior)
        [petition] = [m for m in mail if m["from"] == old.lower().replace(" ", ".") + "@northstar.example"]
        minute = minutes[new]
        assert not re.search(r"\d|batch", petition["body"] + petition["subject"], re.I)
        body = petition["body"]
        if minute.startswith("Referred"):
            responses = {m["from"]: m["body"] for m in mail if m["subject"] == "Decision requested by " + old}
            assert set(responses) == {current, previous}
            body = responses[current]
            assert body != responses[previous]
        revised = {sid: planned[sid] for sid in prior}
        effect = ""
        if not authorized:
            assert "signature solely" in body or "full period they signed" in body
            revised = {r["subject_id"]: "review" for r in candidates if "solely" not in body or r["opened"] == handover}
            effect = "former authority"
        elif revoked:
            if minute.startswith("Granted"):
                assert "starting on their first day" in body
                revised = {r["subject_id"]: "review" for r in candidates if r["opened"] >= handover}
                effect = "partial restoration"
            else:
                assert minute.startswith("Denied")
        elif "strike the suspension" in body or "rescind the entire suspension" in body:
            assert suspended
            revised = {r["subject_id"]: planned.get(r["subject_id"], "review") for r in candidates}
            effect = "stop lifted"
        elif "withdraw the whole signed period" in body:
            revised = {}
            effect = "withdrawal"
        elif "Withdraw all openings" in body:
            revised = {r["subject_id"]: planned[r["subject_id"]] for r in regular if r["opened"] < handover}
            effect = "lapse"
        else:
            # The application controls only where the board accepted it verbatim.
            [days] = [
                n
                for marker, n in {
                    "that day alone": 1,
                    "first three calendar days": 3,
                    "five calendar days": 5,
                    "fifth day after": 6,
                    "just the day I handed over": 1,
                    "next calendar day only": 2,
                    "third calendar day after": 4,
                    "first six calendar days": 6,
                }.items()
                if marker in body + " " + minute
            ]
            until = (date.fromisoformat(handover) + timedelta(days=days)).isoformat()
            if "relief owner" in body + " " + minute:
                pair = _one(
                    rf"({firm} / {branch} shares a desk with [^.]+|[^.\n]+ shares a desk with "
                    rf"{firm} / {branch})\.",
                    roster,
                )
                [other] = [s for s in pair.split(" shares a desk with ") if s != f"{firm} / {branch}"]
                partner, site = other.split(" / ")
                target_branch = branch
                target_owner = actors[partner, site][2]
                effect = "relief"
            else:
                [target_branch] = [b for f, b in actors if f == firm and b != branch]
                target_owner = new
                effect = "location"
            for row in sorted(regular, key=lambda r: r["subject_id"]):
                if not handover <= row["opened"] < until:
                    continue
                match = {**row, "branch": target_branch, "owner": target_owner}
                del match["subject_id"]
                sid = min(
                    r["subject_id"] for r in world.rows if r["subject_id"] not in revised and match.items() <= r.items()
                )
                assert sid not in planned and sid not in final
                revised[sid] = revised.pop(row["subject_id"])
        if effect:
            assert prior != revised.keys(), effect
            amendments[effect] += 1
        assert final.keys().isdisjoint(revised)
        final.update(revised)
    assert before == planned.keys()
    assert amendments == {
        "relief": 4,
        "location": 4,
        "former authority": 2,
        "partial restoration": 1,
        "stop lifted": 2,
        "withdrawal": 1,
        "lapse": 1,
    }
    return final


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(35, 51), 999])
def test_appeal_population_and_replay(domain: str, number: int) -> None:
    w = build(domain, number)
    if number < 43:
        plan = budget(domain, number)
        case = make_discovery(domain, number)
        fixture = ROOT / "discovery" / "scenarios" / (case.id + ".json")
        assert json.loads(fixture.read_bytes()) == scenario(case)
    else:
        plan = assignment(domain, number)
        # Every original hearing input stays available, including evidence
        # from a witness whose own request may subsequently be withdrawn.
        assert all(w.chat[k] == posts for k, posts in plan.chat.items())
        for m in plan.mail:
            if m["subject"] == f"Operating note | {w.title}":
                [amended] = [msg for msg in w.mail if msg["subject"] == m["subject"]]
                assert amended["body"].startswith(m["body"])
            else:
                assert m in w.mail
        assert not any("Capacity agreement" in m["subject"] for m in w.mail)
        rows = {r["subject_id"]: r for r in w.rows}
        assert all(rows[r["subject_id"]] == r for r in plan.rows)
    assert w.prompt == plan.prompt and w.channel == plan.channel
    assert history_subjects(domain, number) == sorted(plan.expected)
    assert w.expected == _read(w, plan.expected)
    assert len(plan.expected.keys() ^ w.expected.keys()) >= 24
    assert build(domain, number) == w
    assert len(w.mail) <= 95 and len(json.dumps(w.mail).encode()) < 100_000
    assert len({r["subject_id"] for r in w.rows}) == len(w.rows) <= 500
    assert all(len(posts) <= 100 for posts in w.chat.values())
    firms = {row["organization"] for row in w.rows}
    pages = sum((sum(f in row["organization"] for row in w.rows) + 39) // 40 for f in firms)
    assert len(w.mail) + len(w.chat) + pages + len(plan.expected) + 4 <= 160


@pytest.mark.parametrize("number", [True, 34, 1000])
def test_revisions_range(number: int) -> None:
    with pytest.raises(ValueError):
        build("marketing", number)
