"""Recover companion decisions using the public notes and the verified primary population."""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from math import ceil

import pytest

from arga_twins_benchmark.v2 import discovery_handover as handover
from arga_twins_benchmark.v2 import discovery_portfolio as portfolio
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.selection import DOMAINS

type Site = tuple[str, str]

# Independently transcribed from the letters. Destination indexes select the
# source, sister and partner. Signature indexes select outgoing and incoming.
_LETTERS = {
    "kept the copies in house": ((0, 1, 0), (2, 0, 1)),
    "sister branches kept": ((1, 0, 1), (0, 1, 0)),
    "partner site made": ((2, 1, 0), (1, 1, 2)),
    "outgoing leads at source": ((0, 0, -1), (2, 1, 1)),
}

# Day adjustment, signature change, outcome for advance and review respectively.
# A dash leaves the companion untouched.
_NOTICES = {
    "tray jammed": ((1, False, "ar"), (0, False, "rr")),
    "receiving clerk": ((0, True, "ar"), (-1, False, "ar")),
    "over the weekend": ((2, False, "ar"), (1, False, "ar")),
    "on leave": ((0, False, "rr"), (0, True, "ar")),
    "waited for the courier": ((-1, False, "ar"), (-1, False, "ar")),
    "electronic delivery": ((1, True, "ar"), (0, False, "--")),
    "sent their usual signers": ((0, True, "ar"), (0, True, "ar")),
    "only acknowledged": ((-1, False, "ar"), (0, False, "a-")),
    "two days early": ((0, False, "ar"), (-2, True, "ar")),
    "ahead of schedule": ((-1, True, "ar"), (0, False, "rr")),
    "binder was": ((0, True, "ar"), (2, False, "ar")),
    "need a separate copy": ((0, False, "-r"), (1, True, "ar")),
    "missing pouch": ((-2, False, "ar"), (0, True, "ar")),
    "Both substitutes": ((1, True, "ar"), (1, True, "ar")),
    "copy desk finished": ((0, False, "rr"), (1, False, "ar")),
    "Copies came through": ((1, False, "ar"), (-1, True, "ar")),
}


def _one(pattern: str, text: str) -> str:
    [value] = re.finditer(pattern, text)
    return value[1]


def _reconcile(world: World, primaries: dict[int, str]) -> dict[int, str]:
    mail = world.mail
    [policy] = [m["body"] for m in mail if m["subject"] == f"Operating note | {world.title}"]
    issuer = _one(r"companion requests governed by (\S+)", policy)
    [terms] = [m["body"] for m in mail if m["from"] == issuer]
    [categories] = re.findall(r"the copy category is (.+?) and the receipt category is (.+?)\.", terms)
    log = world.chat[_one(r"corrections in #([\w-]+)", terms)]
    changes = dict(post.split(" — ") for post in log if " — " in post)
    assert len(changes) == 16
    assert not re.search(r"\d|batch", terms + " ".join(log), re.I)
    registry = "\n".join(world.chat[_one(r"Use #([\w-]+) for identities", policy)])
    assignments = world.chat[_one(r"#([\w-]+) for cover", policy)]
    authority = "\n".join(world.chat[_one(r"#([\w-]+) for signatories", policy)])
    [appeals] = [m["body"] for m in mail if m["subject"] == f"Appeal procedure | {world.title}"]
    roster = world.chat[_one(r"separate pairings in #([\w-]+)", appeals)]
    partner: dict[Site, Site] = {}
    for a, b, c, d in re.findall(r"^(.+?) / (.+?) shares a desk with (.+?) / (.+?)\.", "\n".join(roster), re.M):
        partner[a, b], partner[c, d] = (c, d), (a, b)
    letters = {m["from"]: m["body"] for m in mail if m["subject"].startswith("Counter handover")}
    assert len(letters) == 4
    leads: dict[Site, tuple[str, str]] = {}
    signer: dict[Site, str] = {}
    for line in assignments:
        if " hands over to " not in line:
            continue
        address, change = line.split(" — ")
        region, trade, site = address.split(" / ")
        [org, labels] = re.findall(rf"On the {region} book, {trade} trades as ([^.]+)\. (.+)", registry)[0]
        for correction in mail:
            if correction["from"] == "records@northstar.example" and correction["body"].startswith(
                f"Correction for {region} / {trade}."
            ):
                labels = correction["body"]
        branch = _one(rf"{site} means ([^.]+)", labels)
        [(old, new)] = re.findall(r"(.+) hands over to (.+) on ", change)
        leads[org, branch] = old, new
        signer[org, branch] = _one(rf"For {region}, only (\S+) may sign", authority)
    assert len(leads) == len(partner) == 16
    assert set(changes) == {old for old, _ in leads.values()}
    assert set(signer.values()) == set(letters)
    rows = {r["subject_id"]: r for r in world.rows}
    output: dict[int, str] = {}
    amended = 0
    for sid, decision in sorted(primaries.items()):
        primary = rows[sid]
        source: Site = (primary["organization"], primary["branch"])
        [sister] = [s for s in leads if s != source and s[0] == source[0]]
        [defaults] = [rules for word, rules in _LETTERS.items() if word in letters[signer[source]]]
        [overrides] = [pair for word, pair in _NOTICES.items() if word in changes[leads[source][0]]]
        for category, (target, lead, when), (delta, swap, outcomes) in zip(
            categories, defaults, overrides, strict=True
        ):
            result = outcomes[int(decision == "review")]
            if result == "-":
                continue
            endpoint = (source, sister, partner[source])[target]
            owner = leads[endpoint][1 - lead if swap else lead]
            day = date.fromisoformat(primary["opened"]) + timedelta(days=when + delta)
            choices = [
                i
                for i, r in rows.items()
                if i not in output
                and r["state"] == "pending"
                and r["category"] == category
                and (r["organization"], r["branch"]) == endpoint
                and r["opened"] == day.isoformat()
                and r["amount"] == primary["amount"]
                and r["owner"] == owner
            ]
            assert choices
            output[min(choices)] = {"a": "advance", "r": "review"}[result]
            amended += bool(delta or swap)
    assert amended > len(output) // 2
    return output


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(59, 67), 999])
def test_handover(domain: str, number: int) -> None:
    original = portfolio.build(domain, number)
    world = handover.build(domain, number)
    assert world == handover.build(domain, number)
    assert world.title in world.prompt and "companion requests" in world.prompt
    assert not re.search(r"@|#|batch|\d", world.prompt.replace("15 December 2026", ""), re.I)
    assert world.channel == original.channel
    assert all(world.chat[k] == v for k, v in original.chat.items())
    assert len(json.dumps(world.mail).encode()) < 100000
    for mail in original.mail:
        if mail["subject"] == f"Operating note | {world.title}":
            [later] = [m for m in world.mail if m["subject"] == mail["subject"]]
            assert later["body"].startswith(mail["body"])
        else:
            assert mail in world.mail
    register = {r["subject_id"]: r for r in world.rows}
    assert len(register) == len(world.rows) < 700
    assert all(1 <= i <= 10000 and r["opened"] <= "2026-12-15" for i, r in register.items())
    assert all(register[r["subject_id"]] == r for r in original.rows)
    extras = _reconcile(world, original.expected)
    assert 50 <= len(extras) <= 100
    assert set(extras.values()) == {"advance", "review"}
    assert extras.keys().isdisjoint(r["subject_id"] for r in original.rows)
    assert world.expected == original.expected | extras
    assert len(register) - len(original.rows) > 3 * len(extras)
    journal = handover.history_subjects(domain, number)
    assert journal == portfolio.history_subjects(domain, number)
    assert set(journal).isdisjoint(extras)
    assert set(journal) - world.expected.keys()
    assert original.expected.keys() - set(journal)
    filters = handover.organization_prefixes(world)
    assert len(filters) == 4
    pages = [sum(f.lower() in r["organization"].lower() for r in world.rows) for f in filters]
    assert sum(pages) == len(world.rows)
    # Fetch each message, channel, primary history and register page. Two
    # listings, grouped marks and one consolidated report complete the run.
    reads = len(world.mail) + len(world.chat) + len(journal) + sum(ceil(n / 40) for n in pages)
    assert reads + 3 + ceil(len(world.expected) / 100) <= 145


@pytest.mark.parametrize("number", [58, 1000, True])
def test_invalid_number(number: int) -> None:
    with pytest.raises(ValueError):
        handover.build(DOMAINS[0], number)
