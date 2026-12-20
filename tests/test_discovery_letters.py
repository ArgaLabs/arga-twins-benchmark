"""Read each service letter and conversation against the original public journal.

A second transcription of the agreements uses sets of cases released and
referred. It never reads the generator's interpretation, permutation or order.
"""

from __future__ import annotations

import re
from collections import Counter
from math import ceil
from typing import Any

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_letters import build, history_subjects
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

# Each cue identifies one letter. The two pairs describe the signed agreement
# and the amended agreement. Within each pair, the first string gets release
# and the second review. Unlisted combinations retain the branch decision.
# i = internal, o = outside. Uppercase means an agreed postponement.
_TERMS = {
    "blanket ban": (("i", "IO"), ("io", "O")),
    "left off the qualification": (("o", "O"), ("io", "IO")),
    "two versions at lunch": (("I", "O"), ("i", "O")),
    "In the executed copy": (("i", "oO"), ("", "o")),
    "local result stands only": (("I", "io"), ("io", "IO")),
    "sales deck": (("o", "i"), ("oO", "iI")),
    "settled on release": (("io", "O"), ("iI", "oO")),
    "Pat's note": (("o", ""), ("io", "O")),
    "transfers the staff conditions": (("oO", "I"), ("iI", "O")),
    "first draft called": (("i", "o"), ("io", "IO")),
    "trumps the checker": (("IO", "i"), ("i", "I")),
    "narrower than Kim": (("iI", ""), ("i", "O")),
    "Their paraphrase": (("o", "iIO"), ("io", "")),
    "gets the last word": (("i", "O"), ("iI", "oO")),
    "assurance team's wording": (("O", "I"), ("", "oI")),
    "never signed a general": (("i", "oO"), ("iIO", "o")),
    "accepted local discretion": (("I", ""), ("IO", "io")),
    "before execution": (("IO", "i"), ("io", "")),
    "According to the signed letter": (("iI", "O"), ("i", "I")),
    "could save a late case": (("O", "o"), ("IO", "io")),
    "The settlement treats": (("i", "O"), ("IO", "")),
    "shared drive": (("o", "iI"), ("io", "")),
    "I promised the branch": (("O", "I"), ("", "oIO")),
    "The agreed order": (("i", "I"), ("ioI", "")),
    "With either change": (("oI", "O"), ("oI", "i")),
    "both sorts of staff": (("", "oO"), ("io", "")),
    "independent supplier": (("oO", "i"), ("", "IO")),
    "director wanted": (("O", "o"), ("IO", "")),
    "postponement earns": (("o", "IO"), ("iI", "")),
    "signature page": (("iO", "oI"), ("i", "o")),
    "rider would preserve": (("io", ""), ("iO", "o")),
    "footnote": (("i", "oI"), ("ioIO", "")),
    "including where both": (("O", ""), ("oO", "iI")),
    "signed concession": (("I", "i"), ("IO", "")),
    "wrong attachment": (("ioO", "I"), ("i", "I")),
    "both external cases": (("i", "I"), ("o", "O")),
    "insisted on review": (("", "oIO"), ("iI", "oO")),
    "Our signed reply": (("io", "O"), ("O", "o")),
    "last redline": (("o", "iI"), ("i", "oIO")),
    "signed the local": (("i", "o"), ("iO", "oI")),
}

# The affirmative and negative facts below are separate conversations,
# matched by their decisive words rather than posting order or speaker.
_POSTPONED = (
    ("signed their Tuesday date", "prep call"),
    ("signed the extra week", "returned it unsigned"),
    ("following morning", "extra day is ours"),
    ("Friday in place", "keeping Wednesday"),
    ("another day to respond", "refuses the extra day"),
    ("extra two days", "since reinstated"),
    ("a day later by mutual", "Same day?"),
    ("both desks agreed Friday", "late notice"),
    ("approved the one-week", "We declined and kept"),
    ("settled with them", "No one moved"),
    ("later one we agreed", "neither side activated"),
    ("confirmed a later delivery", "original commitment remains"),
    ("wait until after", "reply Friday"),
    ("first three extra days", "before we accepted"),
    ("wait overnight", "still due to send"),
    ("approved the replacement", "held us to"),
    ("Close of the following", "Only the hour"),
    ("compromised with them", "Wednesday was our original"),
    ("after it ends", "exempted their reply"),
    ("replaced Thursday", "waived the late fee"),
)

_EXTERNAL = (
    ("sign the final finding alongside", "For formatting only"),
    ("sole outside verifier", "Our own staff alone"),
    ("reserved the final sign-off", "all final verification to our staff"),
    ("joint final approvers", "Only as observers"),
    ("still a contractor", "joined our payroll"),
    ("contracted second verifier", "That condition was struck"),
    ("outside firm's final verification", "Separate engagement"),
    ("executed the new appointment", "confidentiality form"),
    ("third-party practice", "entire signing team works for us"),
    ("signature, which remains mandatory", "all final checks came back"),
    ("binding vote", "no approval role"),
    ("appointment by phone", "No appointment followed"),
    ("outside team formally", "without activating"),
    ("appointment is already effective", "whole check to our employees"),
    ("outside certifier we appointed", "verification signature itself"),
    ("final signature on the annex", "As author only"),
    ("Existing appointments survived", "ban caught it"),
    ("Still external?", "No outside verifier remains"),
    ("one of two final verifiers", "Both final verifiers are our employees"),
    ("still our appointed outside", "invited input only"),
)

_RATIFIED = (
    ("accepting the whole amendment outright", "accepted delivery"),
    ("unconditional yes", "only with the price change"),
    ("full written acceptance", "buyer wasn't authorized"),
    ("received their signer's fully signed", "held it overnight"),
    ("without conditions", "subject to board approval"),
    ("in place of the meeting", "No written confirmation"),
    ("accepting every change outright", "wasn't acceptance"),
    ("Our reception desk", "never sent it"),
    ("separately sent us approval", "left the amendment unsigned"),
    ("accepting all of our amendment", "Wrong account"),
    ("dropped that condition", "side letter only"),
    ("already had their authorized", "first receipt was December 14"),
    ("Their signer wrote to us by email", "quote from our sample"),
    ("replaced it with a fully signed", "signer excluded outside"),
    ("unqualified acceptance of the whole", "refused the amendment"),
    ("accepts the full amendment", "authorized circulation only"),
    ("received full approval", "cancelled before sending"),
    ("clean signature on the whole", "No assent to terms"),
    ("received their signer's email accepting", "No decision followed"),
    ("copy we received December 12", "never accepted the unaltered"),
)

type Activity = tuple[str, str, str, str, int]


def _index(speaker: str, filing: str) -> Activity:
    day, region, stream, amount = filing.split(" / ")
    return speaker.lower(), day, region, stream, int(amount.removesuffix(" units"))


def _facts(world: World, channel: str, cues: tuple[tuple[str, str], ...]) -> dict[Activity, bool]:
    result: dict[Activity, bool] = {}
    used: set[str] = set()
    for rec in world.chat[channel]:
        heading, statement = rec.split("\n")
        name, key = heading.split(" / ", 1)
        matches = [(phrase, i == 0) for pair in cues for i, phrase in enumerate(pair) if phrase in statement]
        assert len(matches) == 1, statement
        [(fragment, value)] = matches
        result[_index(name, key)] = value
        used.add(fragment)
    assert len(result) == len(used) == 40
    return result


def _letters(world: World) -> dict[Activity, str]:
    result: dict[Activity, str] = {}
    for item in world.mail:
        if item["subject"].startswith("Service letter | "):
            user, host = item["from"].split("@")
            assert host == "northstar.example"
            key = _index(user.replace(".", " "), item["subject"].split(" | ")[1])
            [cue] = [c for c in _TERMS if c in item["body"]]
            result[key] = cue
    assert len(result) == len(set(result.values())) == 40
    return result


def _verdict(text: str, countersigned: bool, delayed: bool, external: bool, original: str) -> str:
    condition = "o" if external else "i"
    if delayed:
        condition = condition.upper()
    releases, reviews = _TERMS[text][int(countersigned)]
    assert set(releases).isdisjoint(reviews)
    if condition in releases:
        return "advance"
    if condition in reviews:
        return "review"
    return original


def _activity(row: dict[str, Any]) -> Activity:
    return row["operator_name"].lower(), row["occurred_on"], row["region"], row["workstream"], row["units"]


@pytest.mark.parametrize("number", range(83, 91))
@pytest.mark.parametrize("domain", DOMAINS)
def test_replay_letters(domain: str, number: int) -> None:
    before = local(domain, number)
    w = build(domain, number)
    assert build(domain, number) == w
    assert w.rows == before.rows and w.channel == before.channel
    assert history_subjects(domain, number) == sorted(w.expected) == sorted(before.expected)
    assert not re.search(r"@|#|batch|\d", w.prompt.replace("15 December 2026", ""), re.I)
    assert w.title in w.prompt
    assert len(w.mail) <= 80 and max(map(len, w.chat.values())) <= 180
    firms = Counter(row["organization"].split()[0] for row in w.rows)
    calls = 4 + len(w.mail) + len(w.chat) + len(w.expected) + sum(ceil(count / 40) for count in firms.values())
    assert calls <= 135
    [instructions] = [m["body"] for m in w.mail if m["subject"] == "Operating note | " + w.title]
    assert "2026-11-24 through 2026-12-14" in instructions
    assert "by December 12 inclusive" in instructions
    assert all("#" + room in instructions for room in ("customer-replies", "reply-calendar", "verification-desk"))
    assert all(w.chat[name] == posts for name, posts in before.chat.items())
    for m in before.mail:
        if m["subject"] != "Operating note | " + w.title:
            assert m in w.mail

    terms = _letters(w)
    signed = _facts(w, "customer-replies", _RATIFIED)
    delayed = _facts(w, "reply-calendar", _POSTPONED)
    external = _facts(w, "verification-desk", _EXTERNAL)
    seed = 200000 + (1 + DOMAINS.index(domain)) * 10000 + number
    deltas = Counter[str]()
    selected: set[str] = set()
    for sid, initial in before.expected.items():
        events = [r for r in journal(domain, seed, sid) if "2026-11-24" <= r["occurred_on"] <= "2026-12-14"]
        assert len(events) <= 40
        active: dict[int, Activity] = {}
        original: list[Activity] = []
        for event in events:
            if event["reverses_event_id"] is None:
                original.append(_activity(event))
                active[event["event_id"]] = original[-1]
            else:
                active.pop(event["reverses_event_id"], None)
        live = list(active.values())
        opening = terms[live[0]]
        selected.add(opening)
        amendment = signed[original[0]]
        moved = delayed[live[min(1, len(live) - 1)]]
        outside = external[live[-1]]
        expected = _verdict(opening, amendment, moved, outside, initial)
        assert w.expected[sid] == expected, (opening, amendment, moved, outside, initial)
        deltas["acceptance"] += expected != _verdict(opening, not amendment, moved, outside, initial)
        deltas["deadline"] += expected != _verdict(opening, amendment, not moved, outside, initial)
        deltas["assignment"] += expected != _verdict(opening, amendment, moved, not outside, initial)
        other = "review" if initial == "advance" else "advance"
        deltas["local"] += expected != _verdict(opening, amendment, moved, outside, other)
        deltas["changes"] += expected != initial
    assert len(selected) == len(before.expected)
    assert min(deltas.values()) >= 6


@pytest.mark.parametrize("number", [82, 91, True])
def test_invalid_number(number: int) -> None:
    with pytest.raises(ValueError):
        build(DOMAINS[0], number)
