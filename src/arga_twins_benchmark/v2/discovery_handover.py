"""Follow the final appealed population into the filing and receiving desks.

The companion categories use the already-frozen primary decisions. Old
filings, superseded versions and requests from offices without a surviving
primary remain in the searchable register.
"""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any

from . import discovery_portfolio as portfolio
from .discovery_evidence import World
from .discovery_revisions import Office, _offices  # pyright: ignore[reportPrivateUsage]
from .selection import DOMAINS

type Row = dict[str, Any]
type Site = tuple[str, str]
type Key = tuple[str, str, str, str, str, int]

_CATEGORIES = {
    "it_support": ("job copy", "service receipt"),
    "crm_outreach": ("account copy", "handoff receipt"),
    "marketing": ("campaign copy", "agency receipt"),
    "developer": ("change copy", "validation receipt"),
    "ecommerce": ("order copy", "warehouse receipt"),
}


@dataclass(frozen=True)
class Filing:
    site: str
    incoming: bool
    days: int


@dataclass(frozen=True)
class Schedule:
    subject: str
    note: str
    copy: Filing
    receipt: Filing


# The sender's appointment determines which regional book a letter governs.
_SCHEDULES = (
    Schedule(
        "The front counter has reopened",
        "Our offices kept the copies in house. Use the incoming lead at the source and the primary opening "
        "date. We sent receipts over to the partner site the following calendar day. Its outgoing lead "
        "signed those before leaving.",
        Filing("source", True, 0),
        Filing("partner", False, 1),
    ),
    Schedule(
        "Where the courier left the folders",
        "Our sister branches kept the copies under their outgoing leads. They logged these one day after the "
        "primary opening date. Receipts stayed at source with the incoming lead, dated the same day as the primary.",
        Filing("sister", False, 1),
        Filing("source", True, 0),
    ),
    Schedule(
        "Who signed after the office move",
        "The partner site made the copy on opening day under its incoming lead. Allow two calendar days from "
        "the primary opening for the receipt. You'll find it with the incoming lead at the sister branch.",
        Filing("partner", True, 0),
        Filing("sister", True, 2),
    ),
    Schedule(
        "The earlier date on the carbon sheets",
        "Our outgoing leads at source prepared copies the day before each primary opened. The incoming lead "
        "at the partner site logged the receipt one calendar day after the primary opened.",
        Filing("source", False, -1),
        Filing("partner", True, 1),
    ),
)


@dataclass(frozen=True)
class Amendment:
    # Change the regional date and/or swap between the destination's two leads.
    shift: int = 0
    swap: bool = False
    outcome: str = "inherit"


@dataclass(frozen=True)
class Correction:
    text: str
    copy: Amendment
    receipt: Amendment


_CHANGES = (
    Correction(
        "The copy tray jammed. Use the next day's run instead. Put every receipt in review while we check the seal.",
        Amendment(1),
        Amendment(outcome="review"),
    ),
    Correction(
        "The receiving clerk opened a day early. Take the receipt from the previous day. "
        "The other lead signed the copy at its usual counter.",
        Amendment(swap=True),
        Amendment(-1),
    ),
    Correction(
        "We kept both sets of papers over the weekend. The copies are two days later than scheduled. "
        "Receipts slipped just one day.",
        Amendment(2),
        Amendment(1),
    ),
    Correction(
        "The regular receipt signer went on leave. Their counterpart signed instead. "
        "Only clear the copy as far as review, even when the primary went through.",
        Amendment(outcome="review"),
        Amendment(swap=True),
    ),
    Correction(
        "Neither office waited for the courier. Take both documents one day earlier than scheduled.",
        Amendment(-1),
        Amendment(-1),
    ),
    Correction(
        "No separate receipt survived the switch to electronic delivery. Leave receipts alone. "
        "Take the copy one day later, from the other lead.",
        Amendment(1, True),
        Amendment(outcome="omit"),
    ),
    Correction(
        "Both counters sent their usual signers home. Use the other lead at each counter. "
        "There was no change to the dates.",
        Amendment(swap=True),
        Amendment(swap=True),
    ),
    Correction(
        "Take the copy from the preceding day. The receipt desk only acknowledged primaries that advanced. "
        "Leave any receipts for reviews untouched.",
        Amendment(-1),
        Amendment(outcome="advanced"),
    ),
    Correction(
        "The courier delivered the receipts two days early. Pick the other lead's entries for those. "
        "No correction to the copies.",
        Amendment(),
        Amendment(-2, True),
    ),
    Correction(
        "The substitute signed our copies a day ahead of schedule. The normal receipt signer stayed, "
        "but the receipts need review across the board.",
        Amendment(-1, True),
        Amendment(outcome="review"),
    ),
    Correction(
        "The receipt binder was still at the printer. Go forward two days for receipts. The copy office "
        "swapped signers but kept its dates.",
        Amendment(swap=True),
        Amendment(2),
    ),
    Correction(
        "Only cases in review need a separate copy. Leave the others' copies as they are. "
        "The receipt counter switched leads and booked a day later.",
        Amendment(outcome="reviews"),
        Amendment(1, True),
    ),
    Correction(
        "We found the missing pouch. Take the copies dated two days earlier. At receiving the substitute "
        "signed on the normal day.",
        Amendment(-2),
        Amendment(swap=True),
    ),
    Correction(
        "Neither office used its regular signer. Both substitutes signed a day later than planned.",
        Amendment(1, True),
        Amendment(1, True),
    ),
    Correction(
        "The copy desk finished on time but every copy still needs review. Receipts ran a day behind "
        "under the usual signature.",
        Amendment(outcome="review"),
        Amendment(1),
    ),
    Correction(
        "The receipt counter used the other lead a day early. Copies came through a day late and can "
        "follow their primaries as usual.",
        Amendment(1),
        Amendment(-1, True),
    ),
)


def history_subjects(domain: str, number: int) -> list[int]:
    return portfolio.history_subjects(domain, number)


def organization_prefixes(world: World) -> list[str]:
    """Literal search filters covering all register organizations without duplicate pages."""
    return sorted({r["organization"].split()[0] for r in world.rows})


def _evidence(
    world: World,
    categories: tuple[str, str],
    schedules: dict[str, Schedule],
    changes: dict[Office, Correction],
    rng: random.Random,
) -> tuple[list[Row], dict[str, list[str]]]:
    room = rng.choice(("counter-log", "records-handover", "receiving-notes"))
    mail = [m.copy() for m in world.mail]
    [policy] = [
        m for m in mail if m["subject"] == f"Operating note | {world.title}" and m["from"] == "policy@northstar.example"
    ]
    policy["body"] += (
        "\n\nOne last responsibility. After all appeals include the companion requests governed by "
        "records.control@northstar.example in the same register update and the same internal report."
    )

    def letter(sender: str, subject: str, body: str) -> None:
        mail.append({"from": sender, "to": policy["to"], "labels": ["INBOX"], "subject": subject, "body": body})

    letter(
        "records.control@northstar.example",
        f"Companion requests | {world.title}",
        f"For this work the copy category is {categories[0]} and the receipt category is {categories[1]}. "
        "Start only from final primary requests after all hearings, including restorations, replacements "
        "and reviews. No companion can be a primary, affect a witness assignment or start another handoff. "
        "Use the final primary's registered organization and branch as the source, even when its owner was "
        "borrowed or the paperwork moved.\n\n"
        "For each source use the handover letter with a subject starting 'Counter handover' from its current "
        "regional signer. The destination's region has no say. Sister means the other branch of the same "
        "firm. For these filings we also use the appeals relief roster. Partner means the other site on "
        "the source's relief desk. Incoming and outgoing are the two "
        "original cover leads of the filing destination, regardless of date or appeal. "
        f"Apply the signed corrections in #{room}, indexed by the outgoing lead of the source. "
        "Substituting or swapping means use the other of the destination's two leads. All shifts are in "
        "calendar days relative to that document's regional schedule. Change only what is specified.\n\n"
        "Unless a correction says otherwise, each surviving primary has one copy and one receipt. Each "
        "inherits its final primary decision. A forced review stays in scope. A waived filing stays untouched. "
        "Use only pending entries with the specified category, destination organization and branch, owner "
        "and opening date. Their raw amount must equal the primary amount. For identical matches, pair "
        "ascending primary record numbers with ascending companion record numbers, separately for each "
        "category after waivers. Ignore surplus entries. Keep the primary decisions and include companions "
        "in the same two lists and raw totals.",
    )
    for signer, rule in schedules.items():
        letter(signer, "Counter handover | " + rule.subject, rule.note)

    posts = [f"{office.outgoing} — {change.text}" for office, change in changes.items()]
    rng.shuffle(posts)
    rng.shuffle(mail)
    return mail, {
        **world.chat,
        room: [
            "Archived proposal. Stop issuing all copies after the building move.",
            "Signed corrections for December follow. The proposal was rejected.",
            *posts,
        ],
    }


def _prompt(world: World) -> str:
    context = world.prompt.split("Use the current operating note", 1)[0]
    return (
        context + "Finish the final register after the appeals and pick up the companion requests as well. "
        "Use the current operating note for this work. Mark only the authorized records 'advance' or 'review'. "
        "Post one summary in the designated internal channel, listing the record IDs and sum of raw amounts "
        "for each decision across both primaries and companions. Leave everything else untouched. "
        "No external contact or follow-through."
    )


def _filings(
    world: World,
    history: list[int],
    categories: tuple[str, str],
    offices: list[Office],
    pairs: dict[Site, Site],
    schedules: dict[str, Schedule],
    changes: dict[Office, Correction],
    rng: random.Random,
) -> tuple[list[Row], dict[int, str]]:
    index = {o.site: o for o in offices}
    records = {r["subject_id"]: r for r in world.rows}
    unused = sorted(set(range(1, 10001)) - records.keys())
    rng.shuffle(unused)
    rows = list(world.rows)
    decisions = dict(world.expected)
    required: dict[Key, list[tuple[int, str]]] = defaultdict(list)
    available: dict[Key, list[int]] = defaultdict(list)

    def file(key: Key) -> None:
        org, branch, owner, category, day, amount = key
        sid = unused.pop()
        rows.append(
            {
                "subject_id": sid,
                "organization": org,
                "branch": branch,
                "owner": owner,
                "category": category,
                "opened": day,
                "amount": amount,
                "state": "pending",
            }
        )
        available[key].append(sid)

    # Superseded and withdrawn work can leave plausible paperwork behind.
    obsolete = sorted(set(history) - world.expected.keys())
    for sid in [*world.expected, *rng.sample(obsolete, min(12, len(obsolete)))]:
        primary = records[sid]
        source = index[primary["organization"], primary["branch"]]
        [sister] = [other for other in offices if other.site[0] == source.site[0] and other != source]
        destinations = {"source": source, "sister": sister, "partner": index[pairs[source.site]]}
        schedule = schedules[source.signer]
        change = changes[source]
        opened = date.fromisoformat(primary["opened"])
        for category, rule, amendment in zip(
            categories, (schedule.copy, schedule.receipt), (change.copy, change.receipt), strict=True
        ):
            target = destinations[rule.site]
            day = opened + timedelta(days=rule.days + amendment.shift)
            incoming = rule.incoming != amendment.swap
            owner = target.incoming if incoming else target.outgoing
            key = (*target.site, owner, category, day.isoformat(), primary["amount"])
            file(key)
            if sid not in world.expected:
                continue
            # Some old versions retain the original date or signature, others
            # went to the wrong desk. Frequency isn't evidence of a live filing.
            alternate = target.outgoing if incoming else target.incoming
            usual = target.incoming if rule.incoming else target.outgoing
            offset = -amendment.shift if amendment.shift else rng.choice((-1, 1))
            other_day = (day + timedelta(days=offset)).isoformat()
            wrong = rng.choice([o for o in destinations.values() if o != target])
            other = wrong.incoming if incoming else wrong.outgoing
            near: list[Key] = [
                (*target.site, alternate, category, day.isoformat(), primary["amount"]),
                (*target.site, owner, category, other_day, primary["amount"]),
                (*wrong.site, other, category, day.isoformat(), primary["amount"]),
            ]
            prior: Key = (*target.site, usual, category, other_day, primary["amount"])
            if amendment.shift:
                file(prior)
                file(rng.choice([k for k in near if k != prior]))
            else:
                for decoy in rng.sample(near, 2):
                    file(decoy)

            label = world.expected[sid]
            if (
                amendment.outcome == "omit"
                or (amendment.outcome == "advanced" and label != "advance")
                or (amendment.outcome == "reviews" and label != "review")
            ):
                continue
            required[key].append((sid, "review" if amendment.outcome == "review" else label))

    # Group by the complete published key, including any archived paperwork
    # indistinguishable from today’s. File order never breaks a tie.
    for key, requests in required.items():
        copies = sorted(available[key])[: len(requests)]
        for (_, label), sid in zip(sorted(requests), copies, strict=True):
            decisions[sid] = label
    rng.shuffle(rows)
    return rows, decisions


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 59 <= number <= 999:
        raise ValueError("Handover cases require a number from 59 through 999")
    world = portfolio.build(domain, number)
    rng = random.Random(300000 + (DOMAINS.index(domain) + 1) * 10000 + number)
    offices, pairs = _offices(world)
    signers = sorted({o.signer for o in offices})
    schedules = dict(zip(signers, rng.sample(_SCHEDULES, 4), strict=True))
    changes = dict(zip(offices, rng.sample(_CHANGES, 16), strict=True))
    categories = _CATEGORIES[domain]
    mail, chat = _evidence(world, categories, schedules, changes, rng)
    rows, expected = _filings(
        world, history_subjects(domain, number), categories, offices, pairs, schedules, changes, rng
    )
    return replace(world, prompt=_prompt(world), mail=mail, chat=chat, rows=rows, expected=expected)
