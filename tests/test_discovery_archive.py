"""Follow the original pilot files forward through the published hearings.

Independently transcribe each signed compact and both parties' minutes.
Use only the current branch determinations and the raw activity projection
as inputs besides the mailbox and Slack channels.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date
from math import ceil

import pytest

from arga_twins_benchmark.v2.discovery_archive import WINDOWS, build, history_subjects
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Roster = list[str]
type Motion = tuple[int, int, bool, bool]


def _read(text: str, pilot: Roster, renewal: Roster, local_result: str) -> str:
    # First verdict is for compliance and second for noncompliance.
    # The quoted phrases identify clauses, not hidden codes on the records.
    original, now = set(pilot), set(renewal)
    old_ends = {pilot[0], pilot[-1]}
    new_ends = {renewal[0], renewal[-1]}
    repeated = {team for team, n in Counter(renewal).items() if n >= 2}
    clauses = {
        "settled on the pilot": (pilot[0] in now, "AR"),
        "even if it only came": (pilot[-1] in now, "AL"),
        "intervening desks": (old_ends <= now, "AR"),
        "two desks disagreed": (bool(old_ends & now), "AR"),
        "newcomer at the start": (renewal[0] in original, "LR"),
        "alumnus": (renewal[-1] in original, "AL"),
        "hands of pilot teams": (new_ends <= original, "AR"),
        "Losing even one": (original <= now, "LR"),
        "staffed entirely": (now <= original, "AR"),
        "One returning": (bool(original & now), "AR"),
        "sponsored a mixed": (bool(now & original and now - original), "AL"),
        "closing team must open": (pilot[-1] == renewal[0], "AL"),
        "two periods opened": (pilot[0] == renewal[0], "LR"),
        "proposal about matching": (pilot[-1] == renewal[-1], "AR"),
        "more than one posting": (bool(repeated & original), "AL"),
        "one of the two pilot bookends": (bool(old_ends & now), "LR"),
        "initial desk wanted": (pilot[-1] in now, "AR"),
        "whether early or late": (pilot[0] in now, "AL"),
        "asked for continuity": (new_ends <= original, "LR"),
        "No one promised": (bool(original & now), "LR"),
        "each of them": (old_ends <= now, "AL"),
        "front of renewal": (renewal[0] in original, "AR"),
        "closing entry for renewal": (renewal[-1] in original, "AR"),
        "Absence of any": (original <= now, "AR"),
        "fewer of the old": (now <= original, "AL"),
        "trial of joint coverage": (bool(original & now and now - original), "AR"),
        "handed straight": (pilot[-1] == renewal[0], "LR"),
        "matching lead team": (pilot[0] == renewal[0], "AL"),
        "final teams of": (pilot[-1] == renewal[-1], "LR"),
        "weeks apart": (bool(repeated & original), "AR"),
        "guarantee falls away": (renewal[0] in original, "AL"),
        "completely fresh": (renewal[-1] in original, "LR"),
        "without that specific": (pilot[0] in now, "LR"),
        "did not demand": (pilot[-1] in now, "LR"),
        "retaining a link": (bool(old_ends & now), "AL"),
        "either goes missing": (old_ends <= now, "LR"),
        "Middle entries": (new_ends <= original, "AL"),
        "whatever else": (original <= now, "AL"),
        "new participant anywhere": (now <= original, "LR"),
        "One posting in each": (bool(original & now), "AL"),
    }
    [(met, remedies)] = [reading for cue, reading in clauses.items() if cue in text]
    return {"A": "advance", "R": "review", "L": local_result}[remedies[int(not met)]]


# Distinguish the vote on substance from a recommendation or procedural vote.
_BOARD_YES = (
    "voted the exchange through",
    "remaining votes carried",
    "declined the deferral",
    "recorded this one as carried",
    "passed on its own",
    "approved the swap as filed",
    "replaced the rejection",
    "authorised the trade",
    "actually adopted",
    "final vote approved",
    "carried the original",
    "Permission to trade was granted",
    "casting vote in favour",
    "approved there",
    "approved the swap outright",
    "ratified this pairing",
    "full panel accepted",
    "survived the last vote",
    "chair certified",
    "corrected the record to approval",
    "voted to let",
    "Approval stands",
    "consent to the full exchange",
    "passed by a show",
    "after removing",
    "tie had been broken",
)
_BOARD_NO = (
    "declined the exchange",
    "motion failed",
    "without putting",
    "to postpone",
    "subject to another hearing",
    "binding ballot rejected",
    "refusal in its place",
    "guarantees was refused",
    "vote was still tied",
    "struck the exchange",
)
_PARTNER_YES = (
    "full acceptance before the bell",
    "accepted this exchange as filed",
    "withdrawal came after",
    "handed it in before",
    "already reached the chair",
    "this exact trade",
    "unconditional written consent during",
    "signed original for this swap",
    "in full anyway",
    "during the break",
    "just before the doors closed",
    "actual signed consent",
    "assent of their authorised",
    "acceptance of the original swap",
    "both directions",
    "on-time receipt stamp",
    "accepted every term",
    "already on file",
    "later query concerned",
    "first signed copy",
    "lodged full written",
    "objected after close",
    "read their signed acceptance",
    "We accept both transfers",
    "Full acceptance arrived in writing",
    "does bear their signature",
)
_PARTNER_NO = (
    "reserved consent",
    "never agreed",
    "until after adjournment",
    "wouldn't surrender",
    "quotation",
    "by phone",
    "withdrawn in writing",
    "depended on a fee",
    "different partner",
    "acknowledged attendance",
)


def _vote(statement: str, yes: tuple[str, ...], no: tuple[str, ...]) -> bool:
    [result] = [answer for words, answer in ((yes, True), (no, False)) for word in words if word in statement]
    return result


def _meetings(w: World, by_contact: dict[str, int]) -> list[list[Motion]]:
    consents: dict[tuple[str, str], bool] = {}
    for post in w.chat["exchange-desk"]:
        opening, answer = post.split(" — ")
        month, contact = opening.split(" | ")
        assert (month, contact) not in consents
        consents[month, contact] = _vote(answer, _PARTNER_YES, _PARTNER_NO)
    meetings: list[list[Motion]] = []
    for period in ("September", "October"):
        [minutes] = [
            m["body"]
            for m in w.mail
            if m["from"] == "panel@northstar.example" and m["subject"] == f"Hearing minutes | {period} 2025"
        ]
        session: list[Motion] = []
        used: set[int] = set()
        for paragraph in minutes.split("\n\n"):
            parties, ruling = paragraph.split(" — ")
            left, right = parties.split(" with ")
            a, b = by_contact[left], by_contact[right]
            assert a != b and not {a, b} & used
            used.update((a, b))
            session.append((a, b, _vote(ruling, _BOARD_YES, _BOARD_NO), consents.pop((period, right))))
        meetings.append(session)
    assert not consents
    return meetings


def _verify(domain: str, number: int) -> Counter[str]:
    w = build(domain, number)
    before = local(domain, number)
    assert w == build(domain, number)
    assert w.rows == before.rows and w.channel == before.channel
    assert sorted(before.expected) == history_subjects(domain, number) == sorted(w.expected)
    assert not re.search(r"\d|#|batch|@", w.prompt.replace("15 December 2026", ""), re.I)
    prefix = Counter(row["organization"].split()[0] for row in w.rows)
    calls = 4 + len(w.mail) + len(w.chat) + 2 * len(w.expected) + sum(ceil(n / 40) for n in prefix.values())
    assert calls <= 140

    def scopes(world: World) -> Counter[tuple[str, str]]:
        return Counter((m["from"], s) for m in world.mail for s in re.findall(r"Signed for [^\n]+", m["body"]))

    assert scopes(w) == scopes(before)
    [policy] = [m["body"] for m in w.mail if m["from"] == "continuity@northstar.example"]
    assert tuple(re.findall(r"from ([\d-]+) through ([\d-]+)", policy)) == WINDOWS
    assert "September, then October" in policy and "Each guarantee carries" in policy
    assert all((date.fromisoformat(end) - date.fromisoformat(start)).days == 20 for start, end in WINDOWS)
    assert WINDOWS[0][1] < "2025-01-01" <= WINDOWS[1][0] < WINDOWS[1][1] < "2026-01-01"
    promises: dict[str, str] = {}
    for letter in w.mail:
        if letter["from"] == "trustees@northstar.example":
            for entry in letter["body"].split("\n\n"):
                contact, words = entry.split(" — ")
                assert contact not in promises and contact.split(" / ")[1] in letter["subject"]
                promises[contact] = words

    bulletin = "\n".join(w.chat["service-lineage"])
    team = dict(re.findall(r"After the move the (.+?) desk is staffed by the former (.+?) team\.", bulletin))
    first_dates = dict(re.findall(r"The (\w+) move starts on ([\d-]+)", bulletin))
    updated = dict(re.findall(r"Correction for (\w+)\. The actual move took effect on ([\d-]+)", bulletin))
    assert len(team) == 6 and len(first_dates) == 8 and len(updated) == 4
    dates = first_dates | updated
    seed = 200000 + (1 + DOMAINS.index(domain)) * 10000 + number
    pilot: dict[int, Roster] = {}
    renewal: dict[int, Roster] = {}
    reported: dict[int, Roster] = {}
    provisional: dict[int, Roster] = {}
    grants: dict[int, str] = {}
    closing: dict[str, int] = {}
    for sid in before.expected:
        ledger = journal(domain, seed, sid)
        for start, end in WINDOWS:
            rows = [r for r in ledger if start <= r["occurred_on"] <= end]
            assert 0 < len(rows) <= 40
            active: dict[int, tuple[str, str, str, str]] = {}
            for r in rows:
                if r["reverses_event_id"] is None:
                    contact = f"{r['operator_name']} / {r['region']} / {r['occurred_on']} / {r['units']} units"
                    active[r["event_id"]] = (contact, r["workstream"], r["occurred_on"], r["region"])
                else:
                    active.pop(r["reverses_event_id"], None)
            events = list(active.values())
            if start.startswith("2024"):
                pilot[sid] = [kind for _, kind, _, _ in events]
                grants[sid] = promises.pop(events[0][0])
            else:
                closing[events[-1][0]] = sid
                reported[sid] = [kind for _, kind, _, _ in events]
                renewal[sid] = [kind if day < dates[area] else team[kind] for _, kind, day, area in events]
                provisional[sid] = [kind if day < first_dates[area] else team[kind] for _, kind, day, area in events]
    assert not promises and len(closing) == len(grants)
    meetings = _meetings(w, closing)

    def replay(
        *,
        reverse: bool = False,
        ignore_panel: bool = False,
        ignore_consent: bool = False,
        skip: bool = False,
        records: dict[int, Roster] = renewal,
    ) -> dict[int, str]:
        # Trace each original instrument to its final custodian. In a hearing
        # every account appears in at most one motion, so use a simultaneous
        # permutation even when a certificate is moving for a second time.
        custody = {i: i for i in grants}
        for meeting in meetings[::-1] if reverse else meetings:
            moves: dict[int, int] = {}
            for a, b, passed, signed in meeting:
                if not skip and (passed or ignore_panel) and (signed or ignore_consent):
                    moves[a], moves[b] = b, a
            custody = {issuer: moves.get(holder, holder) for issuer, holder in custody.items()}
        return {
            holder: _read(grants[issuer], pilot[issuer], records[holder], before.expected[holder])
            for issuer, holder in custody.items()
        }

    final = replay()
    assert final == w.expected
    failures = {
        "untraded": replay(skip=True),
        "hearing order": replay(reverse=True),
        "no panel": replay(ignore_panel=True),
        "no signatures": replay(ignore_consent=True),
        "no translation": replay(records=reported),
        "proposal dates": replay(records=provisional),
    }
    return Counter(
        {name: sum(result[sid] != decision for sid, decision in final.items()) for name, result in failures.items()}
    )


@pytest.mark.parametrize("domain", DOMAINS)
def test_guarantees(domain: str) -> None:
    corrections = 0
    for number in range(171, 179):
        changes = _verify(domain, number)
        assert changes["untraded"] >= 7 and changes["hearing order"] >= 3
        assert min(changes["no panel"], changes["no signatures"]) >= 2
        assert changes["no translation"] >= 4
        corrections += changes["proposal dates"]
    assert corrections > 0


@pytest.mark.parametrize("number", [170, 179, True])
def test_invalid_number(number: int) -> None:
    with pytest.raises(ValueError):
        build(DOMAINS[0], number)
