"""Resolve conflicting file reviews from the actual Supabase handoff narratives.

The register, eligibility, local evidence and journal are the original ones.
Custody changes by posting date. A reversal removes an earlier finding before
the surviving reviews are applied, including any action taken by a substitute.
"""

from __future__ import annotations

import random
import re
from collections import defaultdict
from dataclasses import dataclass, replace
from typing import Any

from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import _postings, journal, workstreams  # pyright: ignore[reportPrivateUsage]
from .selection import DOMAINS

# Positions in the handoff array in history_sql. Only the narrative, never
# a classification code, appears in provider results.
COPY, EARLIER, LATE, MOVED, LOCATION, SHEET, MONTHLY, SIGNED = range(8)
HOLD, LIFT, ENDORSE, REVERT, LEAVE = range(5)


@dataclass(frozen=True)
class Minute:
    text: str
    actions: dict[int, int]


# Each reviewer resolved the same eight filing situations. The records desk
# transcribed their individual findings, not a company-wide status table.
_OPINIONS = (
    (
        Minute(
            "Put a hold on a second local copy bearing the same reference. A coordinator's match to the "
            "signed sheet is enough to lift a hold, but it isn't an endorsement.",
            {COPY: HOLD, SHEET: LIFT},
        ),
        Minute(
            "An export that missed the regional deadline goes back to the original local result. "
            "Moving a file without changing its posting date has no effect.",
            {LATE: REVERT, MOVED: LEAVE},
        ),
        Minute(
            "I'll endorse a location discrepancy checked directly with the submitting team. I won't do that "
            "on totals alone. Hold the file if the source kept the breakdown in its monthly folder.",
            {LOCATION: ENDORSE, MONTHLY: HOLD},
        ),
        Minute(
            "An earlier shift's sign-off attached by the supervisor gets my endorsement. Where the first "
            "copy was unsigned and the area lead fixed it in time, lift the hold instead.",
            {EARLIER: ENDORSE, SIGNED: LIFT},
        ),
    ),
    (
        Minute(
            "Someone keeping the detail back for the month-end file doesn't bother me. Leave that one "
            "unchanged. A corrected location code is another matter. Put it on hold even after confirmation.",
            {MONTHLY: LEAVE, LOCATION: HOLD},
        ),
        Minute(
            "A late export can still be endorsed if it's been carried to the next summary. "
            "Use the local result again for a supervisor relying on the previous shift.",
            {LATE: ENDORSE, EARLIER: REVERT},
        ),
        Minute(
            "Transferring the original date with the record clears a hold. So does a second copy "
            "from the office with a matching reference. Neither gives a new endorsement.",
            {MOVED: LIFT, COPY: LIFT},
        ),
        Minute(
            "I endorse the coordinator's check against a signed sheet. Where it took a second try to "
            "get the area signature I want a hold, even if it came in before close.",
            {SHEET: ENDORSE, SIGNED: HOLD},
        ),
    ),
    (
        Minute(
            "If they brought the old posting date into the new ledger, hold the request for me. "
            "I don't mind the regional cutoff miss. That leaves our recommendation alone.",
            {MOVED: HOLD, LATE: LEAVE},
        ),
        Minute(
            "Endorse on a replacement signature received by the deadline. An earlier shift's sign-off "
            "filed at weekly close only lets us lift a hold.",
            {SIGNED: ENDORSE, EARLIER: LIFT},
        ),
        Minute(
            "Restore the original local result where the detailed numbers stayed in the monthly file. "
            "I can endorse a matching duplicate from the branch.",
            {MONTHLY: REVERT, COPY: ENDORSE},
        ),
        Minute(
            "Verifying a disputed location with the source lifts a hold. A coordinator matching "
            "the quantity to a signed sheet leaves things as they stand.",
            {LOCATION: LIFT, SHEET: LEAVE},
        ),
    ),
    (
        Minute(
            "I need a hold if the export got pushed into the next regional report. A supervisor "
            "attaching a sign-off from another shift also puts the file on hold.",
            {LATE: HOLD, EARLIER: HOLD},
        ),
        Minute(
            "A signed replacement after an unsigned first copy changes nothing here. Endorse when "
            "the desk kept the old date during transfer.",
            {SIGNED: LEAVE, MOVED: ENDORSE},
        ),
        Minute(
            "I accept a summary in place of the detailed monthly file. That's an endorsement, "
            "as is the location check with the original team.",
            {MONTHLY: ENDORSE, LOCATION: ENDORSE},
        ),
        Minute(
            "On matching local copies go back to the original local result. The coordinator's check "
            "against a signed sheet is grounds to lift a hold only.",
            {COPY: REVERT, SHEET: LIFT},
        ),
    ),
    (
        Minute(
            "The duplicate from the local office doesn't change my call. A coordinator able to "
            "tie the figure to the signed sheet gets an endorsement.",
            {COPY: LEAVE, SHEET: ENDORSE},
        ),
        Minute(
            "Where an earlier shift signed, restore the local result. A move to the current ledger "
            "with the date preserved is reason enough to lift a hold.",
            {EARLIER: REVERT, MOVED: LIFT},
        ),
        Minute(
            "The area lead rescuing an unsigned copy in time gets my endorsement. For a discrepancy "
            "in the location code, put a hold on it even if the source was contacted.",
            {SIGNED: ENDORSE, LOCATION: HOLD},
        ),
        Minute(
            "I'll lift a hold on the strength of totals if the breakdown is on file for the month. "
            "Missing the cutoff for the regional summary requires a hold.",
            {MONTHLY: LIFT, LATE: HOLD},
        ),
    ),
    (
        Minute(
            "The handoff at the weekly close is sufficient for endorsement if the supervisor attached "
            "the previous sign-off. Endorse the late export too once carried to the next summary.",
            {EARLIER: ENDORSE, LATE: ENDORSE},
        ),
        Minute(
            "Keep the existing decision for a confirmed location mismatch. An area lead getting the "
            "signature on a second attempt sends this back to the local result.",
            {LOCATION: LEAVE, SIGNED: REVERT},
        ),
        Minute(
            "I want a hold where the supporting detail stayed behind in a monthly folder. "
            "Also hold anything copied into the new ledger under the old date.",
            {MONTHLY: HOLD, MOVED: HOLD},
        ),
        Minute(
            "A second copy with the same reference releases a hold. The signed sheet check "
            "by the coordinator merits an endorsement in its own right.",
            {COPY: LIFT, SHEET: ENDORSE},
        ),
    ),
    (
        Minute(
            "Only totals went upstairs but the source kept the breakdown? That's enough to endorse. "
            "Give the same endorsement for a transfer preserving the original date.",
            {MONTHLY: ENDORSE, MOVED: ENDORSE},
        ),
        Minute(
            "The signed sheet check doesn't settle our concern. Leave things alone on that one. "
            "Lift a hold on receipt of the missing signature from the area lead.",
            {SHEET: LEAVE, SIGNED: LIFT},
        ),
        Minute(
            "A copy filed against an existing reference gets a hold. Go back to the original local "
            "result for a location issue, including one checked with the submitter.",
            {COPY: HOLD, LOCATION: REVERT},
        ),
        Minute(
            "The next summary picking up a late export lifts a hold. If it's an old shift signature "
            "attached at the weekly close, put a hold on the request.",
            {LATE: LIFT, EARLIER: HOLD},
        ),
    ),
    (
        Minute(
            "If the local office sent the same reference twice I take it as confirmation and endorse. "
            "If the office sent totals and retained monthly detail, bring back the local result.",
            {COPY: ENDORSE, MONTHLY: REVERT},
        ),
        Minute(
            "Posting to the next regional report after the cutoff doesn't change anything. "
            "I endorse a location check made with the team that submitted the entry.",
            {LATE: LEAVE, LOCATION: ENDORSE},
        ),
        Minute(
            "Hold a ledger transfer that kept the previous date. A supervisor supplying the earlier "
            "shift's signature releases a hold.",
            {MOVED: HOLD, EARLIER: LIFT},
        ),
        Minute(
            "Send the request back to its local result after a coordinator's match to a signed sheet. "
            "A missing signature, even if supplied on time by the area lead, puts this on hold.",
            {SHEET: REVERT, SIGNED: HOLD},
        ),
    ),
)


@dataclass(frozen=True)
class Activity:
    day: str
    stream: str
    handling: int


@dataclass(frozen=True)
class Cover:
    # A reviewer is named by the exact original cover entry and the side
    # of that handover. Roles are fixed throughout this separate appointment.
    regular: str
    deputy: str
    notice: str
    correction: str
    arrangement: int
    first: str
    second: str

    def relieved(self, entry: Activity, *, corrected: bool = True) -> bool:
        day, stream = entry.day, entry.stream
        if self.arrangement == 0:
            if stream == self.first:
                return corrected and "2026-12-01" <= day <= "2026-12-03"
            if stream == self.second and day >= "2026-12-05":
                return False
            return "2026-11-28" <= day <= ("2026-12-13" if corrected else "2026-12-10")
        if self.arrangement == 1:
            if stream in (self.first, self.second):
                return stream == self.first
            if corrected:
                return day <= "2026-12-02" or day >= "2026-12-08"
            return day <= "2026-12-04" or day >= "2026-12-10"
        if self.arrangement == 2:
            if corrected and stream == self.first:
                return day >= "2026-11-27"
            return day >= ("2026-12-08" if stream in (self.first, self.second) else "2026-12-01")
        if corrected and day >= "2026-12-01" and entry.handling == LATE:
            return False
        if day < "2026-12-01":
            return stream == self.second or (corrected and day >= "2026-11-28")
        return stream == self.first or not "2026-12-05" <= day <= "2026-12-07"


def _appointments(world: World, domain: str, rng: random.Random) -> tuple[dict[str, Cover], dict[str, str]]:
    actors: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    signers: dict[str, str] = {}
    for posts in world.chat.values():
        for post in posts:
            if p := re.fullmatch(r"For (.+?), only (\S+) may sign\.", post):
                signers[p[1]] = p[2]
            if p := re.fullmatch(r"(.+?) / (.+?) — (.+?) hands over to (.+?) on [\d-]+\.", post):
                actors[p[1]].append((p[2], p[3], p[4]))

    roles: dict[str, Cover] = {}
    for i, region in enumerate(rng.sample(sorted(signers), 4)):
        a, b = rng.sample(actors[region], 2)
        first, second = rng.sample(workstreams(domain), 2)
        # The correction sheet only names people. Recover their remit from
        # the regional letters and the original, possibly corrected, rota.
        if i == 0:
            regular, deputy = a[1], b[2]
            notice = (
                f"Our standing reviewer is the outgoing lead at {a[0]}. The incoming lead at {b[0]} "
                f"covers November 28 through December 10. We kept {first} with the standing reviewer "
                f"throughout. We also returned {second} to that reviewer starting December 5."
            )
            update = (
                f"{deputy}'s relief ran through December 13. Keep both exclusions, with one concession. "
                f"{deputy} did take {first} on December 1 through 3."
            )
        elif i == 1:
            regular, deputy = a[2], b[1]
            notice = (
                f"The incoming lead at {a[0]} has the standing appointment. Relief went to the outgoing "
                f"lead at {b[0]} through December 4 and again from December 10. Two teams arranged separate "
                f"terms for the full period. {first} stayed with the deputy and {second} with the standing reviewer."
            )
            update = (
                f"Both dates in the split cover for {deputy} were two days late. The first spell ended "
                "December 2 and the second started December 8. Keep the two full-period arrangements."
            )
        elif i == 2:
            regular, deputy = a[2], b[2]
            notice = (
                f"Both appointments here went to incoming leads. {a[0]} is our standing reviewer and "
                f"{b[0]} is the deputy. Relief took effect December 1, except for {first} and {second}. "
                "Those two teams kept their files with the standing reviewer through December 7 before moving over."
            )
            update = (
                f"{deputy} received {first} on November 27 and kept it thereafter. Only {second} waited "
                "until December 8. Nothing else in that appointment moved."
            )
        else:
            regular, deputy = a[1], b[1]
            notice = (
                f"From the outgoing leads we appointed {a[0]} as standing reviewer and {b[0]} for relief. "
                f"The deputy handled {second} in November and all teams from December 1, with a break on "
                f"December 5 through 7. Only {first} remained with the deputy during that break."
            )
            update = (
                f"{deputy} actually took all teams starting November 28. Keep the December break and its "
                "exception. One further restriction overrides everything in this appointment. For any December "
                "export carried over after missing the regional cutoff, use the standing reviewer."
            )
        roles[region] = Cover(regular, deputy, notice, update, i, first, second)
    return roles, signers


def _history(domain: str, seed: int, sid: int) -> list[Activity]:
    entries = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
    reversed_ids = {e["reverses_event_id"] for e in entries if e["units"] < 0}
    # Match the source row to get_byte(h,13) in history_sql. A reversal
    # never gets a fresh handoff finding.
    handling = {1000 * sid + 2 * i: h[13] % 8 for i, h, *_ in _postings(domain, seed, sid)}
    return [
        Activity(e["occurred_on"], e["workstream"], handling[e["event_id"]])
        for e in entries
        if e["units"] > 0 and e["event_id"] not in reversed_ids
    ]


def _decide(original: str, actions: list[tuple[bool, int]]) -> str:
    recommendation = original
    held_by_deputy: bool | None = None
    for deputy, action in actions:
        if action == HOLD:
            held_by_deputy = deputy
        elif action == LIFT and (not deputy or held_by_deputy):
            held_by_deputy = None
        elif action == ENDORSE and held_by_deputy is None:
            recommendation = "advance"
        elif action == REVERT:
            recommendation = original
    return "review" if held_by_deputy is not None else recommendation


def _readings(world: World, domain: str, seed: int, roles: dict[str, Cover]) -> dict[int, tuple[Cover, list[Activity]]]:
    regions: dict[str, str] = {}
    for posts in world.chat.values():
        for post in posts:
            if p := re.match(r"On the (.+?) book, .+? trades as (.+?)\.", post):
                regions[p[2]] = p[1]
    return {
        row["subject_id"]: (roles[regions[row["organization"]]], _history(domain, seed, row["subject_id"]))
        for row in world.rows
        if row["subject_id"] in world.expected
    }


def _opinions(
    world: World, readings: dict[int, tuple[Cover, list[Activity]]], roles: dict[str, Cover], rng: random.Random
) -> tuple[list[str], dict[int, str]]:
    people = [name for r in roles.values() for name in (r.regular, r.deputy)]
    # Select duties that demonstrate why the original and corrected cover,
    # the local result and the sequence of findings all matter.
    quality = -1
    best: tuple[dict[str, tuple[Minute, ...]], dict[int, str]] | None = None
    for _ in range(24):
        assigned = dict(zip(people, rng.sample(_OPINIONS, 8), strict=True))
        rules = {who: {k: a for post in parts for k, a in post.actions.items()} for who, parts in assigned.items()}
        decisions: dict[int, str] = {}
        no_cover = stale = last_only = 0
        for sid, (role, entries) in readings.items():
            original = world.expected[sid]
            common = rules[role.regular], rules[role.deputy]
            actions: list[tuple[bool, int]] = []
            stale_actions: list[tuple[bool, int]] = []
            for entry in entries:
                current = role.relieved(entry)
                prior = role.relieved(entry, corrected=False)
                actions.append((current, common[current][entry.handling]))
                stale_actions.append((prior, common[prior][entry.handling]))
            decision = decisions[sid] = _decide(original, actions)
            no_cover += decision != _decide(original, [(False, common[0][e.handling]) for e in entries])
            stale += decision != _decide(original, stale_actions)
            last_only += decision != _decide(original, actions[-1:])
        gains = sum(decisions[i] == "advance" and v == "review" for i, v in world.expected.items())
        losses = sum(decisions[i] == "review" and v == "advance" for i, v in world.expected.items())
        score = min(gains, 2) + min(losses, 2) + min(no_cover, 4) + min(last_only, 4) + min(stale, 2)
        if score > quality:
            quality = score
            best = assigned, decisions
        if quality == 14:
            break
    assert best is not None
    assigned, decisions = best
    posts = [f"{who} — {post.text}" for who, parts in assigned.items() for post in parts]
    rng.shuffle(posts)
    return posts, decisions


def _papers(
    world: World, roles: dict[str, Cover], signers: dict[str, str], room: str, rng: random.Random
) -> list[dict[str, Any]]:
    # Binder copies preserve the sender of every original signed scope,
    # including the former leads still writing in about their previous books.
    signatures: dict[str, list[str]] = defaultdict(list)
    mail: list[dict[str, Any]] = []
    for m in world.mail:
        if "Signed for " in m["body"]:
            signatures[m["from"]].append("Signed for " + m["body"].split("Signed for ", 1)[1])
        else:
            mail.append(m.copy())
    [note] = [m for m in mail if m["subject"] == f"Operating note | {world.title}"]
    note["body"] += (
        "\n\nThe local decision above is our starting recommendation. Apply the file reviews below "
        "before making any changes. They affect decisions only. Keep the original eligibility, reporting "
        "channel and raw amounts.\n\n"
        f"For every eligible request, read its activity history from {HISTORY_START} through {HISTORY_END}. "
        "We use this separate window regardless of the opening date. Remove any original posting reversed "
        "by the end of the window using the reversal link. Ignore the reversals themselves. Read the "
        "remaining entries in posting order, earliest first, lower event number first on the same date. "
        "Use the handling note in the narrative, independent of who was sent a copy. Ignore activity counts.\n\n"
        "For each entry take the Duty cover letter from the current signer for the request's trading "
        "region. Use the full desk and site names from that region's original rota to identify the two "
        "reviewers. Their appointments are independent of branch transfer dates, suspensions and "
        "withdrawals. The deputy acts "
        "only during relief. Use the standing reviewer otherwise. Apply the final corrections from "
        "custody@northstar.example over the letters. Dates in these appointments refer to posting days "
        "in 2026. Use the journal workstream, but never switch offices because of a journal region.\n\n"
        f"Apply just the acting reviewer's finding from #{room} for that entry. Start without a hold. "
        "An endorsement changes the recommendation to advance unless a hold is open. An endorsement "
        "received during a hold is lost. New endorsements count again once the hold is lifted. "
        "Returning to the local result restores the original "
        "recommendation, even under a hold, without lifting it. A hold preserves the recommendation and "
        "replaces any previous hold. The standing reviewer may lift either person's hold. The deputy may "
        "lift only their own. Lifting a hold changes nothing else. If a hold remains at the end mark review, "
        "otherwise mark the current recommendation."
    )

    def add(sender: str, subject: str, text: str) -> None:
        mail.append(
            {
                "from": sender,
                "to": note["to"],
                "subject": subject + " | " + world.title,
                "body": text,
                "labels": ["INBOX"],
            }
        )

    for sender, scopes in signatures.items():
        add(
            sender,
            "Signed periods",
            "My signed periods from both sides of the move. Check my current remit before using them.\n"
            + "\n".join(scopes),
        )
    for region, role in roles.items():
        add(signers[region], "Duty cover", role.notice)
    changes = [x.correction for x in roles.values()]
    rng.shuffle(changes)
    add(
        "custody@northstar.example",
        "Corrections to reviewer assignments",
        "The teams confirmed the actual relief dates. Change just these points and leave the other terms intact.\n\n"
        + "\n\n".join(changes),
    )
    rng.shuffle(mail)
    return mail


def history_subjects(domain: str, number: int) -> list[int]:
    return sorted(local(domain, number).expected)


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 67 <= number <= 999:
        raise ValueError("File review cases require a number from 67 through 999")
    world = local(domain, number)
    seed = 200000 + 10000 * (1 + DOMAINS.index(domain)) + number
    rng = random.Random(seed)
    room = rng.choice(("review-minutes", "custody-notes", "records-panel"))
    roles, signers = _appointments(world, domain, rng)
    findings, decisions = _opinions(world, _readings(world, domain, seed, roles), roles, rng)
    mail = _papers(world, roles, signers, room, rng)
    prompt = world.prompt.replace(
        "Use the current operating note from policy@northstar.example and check what "
        "the regional teams actually authorized.",
        "Finish the register under the terms in force, including the file reviews.",
    )
    return replace(world, mail=mail, chat={**world.chat, room: findings}, prompt=prompt, expected=decisions)
