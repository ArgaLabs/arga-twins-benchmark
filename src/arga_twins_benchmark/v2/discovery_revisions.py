"""Apply appeals to a frozen staffing or mutual assurance decision.

The original plan uses the authorities and journal available before the
board heard petitions. Reissues inherit decisions without a second pass
over the allocation or its witnesses.
"""

from __future__ import annotations

import random
import re
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date
from functools import lru_cache
from typing import Any

from .discovery_assignment import build as assignment
from .discovery_budget import Site
from .discovery_budget import build as budget
from .discovery_evidence import World
from .selection import DOMAINS

_RELIEF = "relief-coverage"


@lru_cache(maxsize=64)
def _original(domain: str, number: int) -> World:
    return assignment(domain, number) if number >= 43 else budget(domain, number)


def _add_relief_rota(world: World, rng: random.Random) -> World:
    """Post the appeal-only partnerships independently of the witness exchange."""
    sites = sorted({(r["organization"], r["branch"]) for r in world.rows})
    firms = sorted({firm for firm, _ in sites})
    left = set(rng.sample(firms, len(firms) // 2))
    hosts = [site for site in sites if site[0] in left]
    partners = [site for site in sites if site[0] not in left]
    rng.shuffle(hosts)
    rng.shuffle(partners)
    notices = [
        "December relief roster. Each pair shares temporary cover in both directions. "
        "Use registered names. A pairing alone gives neither branch authority over requests. "
        "It has no bearing on the original witness exchange.",
        *(f"{a} / {b} shares a desk with {c} / {d}." for (a, b), (c, d) in zip(hosts, partners, strict=True)),
    ]
    return replace(world, chat={**world.chat, _RELIEF: notices})


def history_subjects(domain: str, number: int) -> list[int]:
    """Only original requests need history, even if ultimately withdrawn."""
    return sorted(_original(domain, number).expected)


@dataclass(frozen=True)
class Office:
    site: Site
    outgoing: str
    incoming: str
    day: str
    first: str
    last: str
    signer: str
    predecessor: str
    unsigned: bool
    withdrawn: bool
    suspended: bool


@dataclass(frozen=True)
class Petition:
    subject: str
    body: str
    minute: str
    remedy: str
    # Maximum elapsed days from the corrected handover for a reissue.
    extent: int = 0
    ruling: str = ""


# The original cover notices and delegation letters are the canonical sources
# of named actors. Never infer the roster from which records won funding.
def _offices(world: World) -> tuple[list[Office], dict[Site, Site]]:
    posts = [post for messages in world.chat.values() for post in messages]
    current: dict[str, str] = {}
    prior: dict[str, str] = {}
    firms: dict[tuple[str, str], str] = {}
    names: dict[tuple[str, str], dict[str, str]] = {}
    pairs: dict[Site, Site] = {}
    rota: dict[str, tuple[str, str, str]] = {}
    moved: dict[str, str] = {}
    withheld: set[str] = set()
    stopped: set[str] = set()

    def labels(text: str) -> dict[str, str]:
        return {k.strip(): v for k, v in re.findall(r"([A-Za-z ]+?) means (.+?)\.", text)}

    for post in posts:
        if p := re.fullmatch(r"For (.+?), only (\S+) may sign\.", post):
            current[p[1]] = p[2]
        elif p := re.fullmatch(r"September archive: (\S+) covered (.+?) before the move\.", post):
            prior[p[2]] = p[1] + "@northstar.example"
        elif p := re.fullmatch(r"On the (.+?) book, (.+?) trades as (.+?)\. (.*)", post):
            firms[p[1], p[2]] = p[3]
            names[p[1], p[2]] = labels(p[4])
        elif p := re.fullmatch(r"(.+?) / (.+?) shares a desk with (.+?) / (.+?)\.", post):
            left, right = (p[1], p[2]), (p[3], p[4])
            pairs[left], pairs[right] = right, left
        elif p := re.fullmatch(r"(.+?) — (.+?) hands over to (.+?) on ([\d-]+)\.", post):
            rota[p[1]] = (p[2], p[3], p[4])
        elif p := re.fullmatch(r"(.+?) — correction\. Handover moved to ([\d-]+)\.", post):
            moved[p[1]] = p[2]
        elif p := re.match(r"(.+?) — withdrawn\.", post):
            withheld.add(p[1])
        elif p := re.match(r"(.+?) — suspend ", post):
            stopped.add(p[1])

    letters: dict[tuple[str, str], tuple[str, str]] = {}
    for m in world.mail:
        if m["from"] == "records@northstar.example" and (
            p := re.match(r"Correction for (.+?) / (.+?)\. (.*)", m["body"])
        ):
            names[p[1], p[2]] = labels(p[3])
        if world.title in m["subject"] and (
            p := re.search(r"Signed for (.+?)\. Include ([\d-]+) through ([\d-]+)\.", m["body"])
        ):
            letters[p[1], m["from"]] = (p[2], p[3])

    result: list[Office] = []
    for address, (outgoing, incoming, day) in rota.items():
        region, alias, badge = address.split(" / ")
        site = (firms[region, alias], names[region, alias][badge])
        unsigned = (address, current[region]) not in letters
        first, last = letters[address, prior[region] if unsigned else current[region]]
        result.append(
            Office(
                site,
                outgoing,
                incoming,
                moved.get(address, day),
                first,
                last,
                current[region],
                prior[region],
                unsigned,
                address in withheld,
                address in stopped,
            )
        )
    if len({o.site for o in result}) != 16 or set(pairs) != {o.site for o in result}:
        raise ValueError("Incomplete desk records")
    return result, pairs


def _petitions(offices: list[Office], rng: random.Random) -> dict[Office, Petition]:
    # Each is a different human situation. Assigned sites change between worlds.
    legacy = rng.sample([o for o in offices if o.unsigned], 2)
    withdrawn = rng.sample([o for o in offices if o.withdrawn], 2)
    holds = rng.sample([o for o in offices if o.suspended], 2)
    rest = [o for o in offices if o not in legacy + withdrawn + holds]
    rng.shuffle(rest)
    return {
        legacy[0]: Petition(
            "The signature on our original letter",
            "My successor never got a fresh letter. Could we recognize our previous regional signer's "
            "instruction for the full period they signed?",
            "The delegation was still in force. Honor the application in full.",
            "prior",
        ),
        legacy[1]: Petition(
            "Reopening the authority file",
            "The old regional lead signed for this counter. I am asking for their letter to stand even though "
            "the portfolio has since moved.",
            "Referred. We could not verify the full period.",
            "prior_day",
            ruling="I recognize the predecessor's signature solely for openings on the day the new owner took over. "
            "The rest are outside our remit.",
        ),
        withdrawn[0]: Petition(
            "Our desk was taken off the list",
            "Can the team take us back on for the part of our signed period handled by my successor, "
            "starting on their first day?",
            "Granted as requested. Keep the withdrawal in force for earlier openings.",
            "restore",
        ),
        withdrawn[1]: Petition(
            "Can we come back in?",
            "The branch has changed its mind about handling intake locally. Can you lift the withdrawal?",
            "Denied. The original withdrawal stands, including work opened after the transfer.",
            "none",
        ),
        holds[0]: Petition(
            "Hold recorded against this office",
            "The pause covered a different building. Could you strike the suspension from our file altogether?",
            "Facilities confirmed the mix-up. Granted in full.",
            "release",
        ),
        holds[1]: Petition(
            "Suspension during cover",
            "The supervisor has cleared the floor. Please let us include work from the two suspended days.",
            "Referred. Only the regional lead can reopen that interval.",
            "release",
            ruling="I rescind the entire suspension. Apply the signed window and usual cover on both dates.",
        ),
        rest[0]: Petition(
            "Return of local responsibility",
            "The branch has taken this work back. Please withdraw the whole signed period, even the part "
            "we had already sent upstairs.",
            "Confirmed. Return all intake to the branch, as requested.",
            "withdraw",
        ),
        rest[1]: Petition(
            "Did the mandate travel with the staff?",
            "I'd understood the new owner could keep our work on the books after I left. Please confirm.",
            "Referred. Do not rely on the earlier verbal assurance.",
            "lapse",
            ruling="Our authority ended before the switch. Withdraw all openings from handover day onward.",
        ),
        rest[2]: Petition(
            "Receipts printed across the street",
            "The other counter at our firm issued the paperwork on the handover day. Please use the branch "
            "copies from there for that day alone. The account owner was right.",
            "The till log agrees. Grant the branch change exactly as filed.",
            "branch",
        ),
        rest[3]: Petition(
            "Our sign came down early",
            "For the first week of new cover we had to work from our firm's sister branch. "
            "Can you recognize the copies filed there for that week?",
            "Only in part. Move the branch for the first three calendar days of new cover, starting on "
            "handover day. Leave the owner as recorded.",
            "branch",
            2,
        ),
        rest[4]: Petition(
            "Who should be on the relief copies?",
            "The neighboring team was lending us a room. I thought we were supposed to switch the owner "
            "to their relief lead and leave the counter alone.",
            "Referred. We need a ruling on whether the fault was in cover or location.",
            "branch",
            4,
            "It was a filing error. Use the sister branch at the same firm for five calendar days beginning "
            "with the handover. Preserve the original owners.",
        ),
        rest[5]: Petition(
            "Building access during our move",
            "Please move the intake from the transfer day through the fifth day after it to our other registered "
            "branch. Our people were signing in from there throughout. Keep the same owners.",
            "Granted. The access log covers the entire requested interval.",
            "branch",
            5,
        ),
        rest[6]: Petition(
            "Short absence at the start of cover",
            "For just the day I handed over, intake belonged to the relief owner from our shared desk. "
            "Please recognize the copies under their name at our usual location.",
            "Approved for that one day. The regular incoming owner resumed the next day.",
            "owner",
        ),
        rest[7]: Petition(
            "Leave record and cover sheet disagree",
            "My replacement called in sick straight away. I requested relief from our shared desk until "
            "the end of the week. Can we use the cover copies?",
            "Partly approved. Substitute the relief owner on handover day and the next calendar day only. "
            "The site did not move.",
            "owner",
            1,
        ),
        rest[8]: Petition(
            "Counter or owner?",
            "I was told to file under our other branch for the first few days after the switch. "
            "Will you accept those reissues?",
            "Referred. Both offices claim the branch was correct.",
            "owner",
            3,
            "No change of branch. Our shared desk supplied the relief owner from handover day through the "
            "third calendar day after it, inclusive. Recognize their copies only for that span.",
        ),
        rest[9]: Petition(
            "Cover while the new lead was training",
            "We borrowed the relief owner from our paired site for the first six calendar days of new cover, "
            "including the handover. Please use their copies without changing the branch.",
            "Training dates verified. Granted for the full interval requested.",
            "owner",
            5,
        ),
    }


def _address(name: str) -> str:
    return name.lower().replace(" ", ".") + "@northstar.example"


def _evidence(
    base: World, petitions: dict[Office, Petition], room: str, rng: random.Random
) -> tuple[list[dict[str, Any]], list[str]]:
    mail = [{**m, "to": list(m["to"]), "labels": list(m["labels"])} for m in base.mail]
    [note] = [
        m for m in mail if m["from"] == "policy@northstar.example" and m["subject"] == f"Operating note | {base.title}"
    ]
    if _RELIEF in base.chat:
        plan = "the original mutual assurance decisions"
        before = (
            "The board heard appeals after the witness exchange was complete. First resolve the local "
            "clearance and mutual assurance agreement on the original register under the original authorities. "
            "Use the original requests, histories and numbers, ignoring all appeal decisions and reissues. "
            "Freeze those decisions before applying the board's rulings. If an original or a witness is later "
            "withdrawn or replaced, keep its attestation valid. Do not rematch, recheck limits, transfer "
            "unused approvals to other requests or use reissue histories. "
            f"Use the separate pairings in #{_RELIEF} solely to identify temporary cover for appeals.\n\n"
        )
        desk_name = "relief"
    else:
        plan = "the staffing plan"
        before = (
            "Staffing was fixed before the appeals. First work out the complete original staffing plan under the "
            "original letters, directory corrections, cover, stops and staffing agreement. Do not apply any appeals "
            "to that calculation or charge the history of a replacement. Vacated slots lapse. No backfills.\n\n"
        )
        desk_name = "staffing"
    note["body"] += (
        f"\n\nFinal instruction for this sitting. After calculating {plan} on paper, apply the "
        "appeal procedure from registrar@northstar.example. It governs the final list and replaces earlier "
        "marking directions. Do not make any intermediate changes."
    )

    def add(sender: str, subject: str, body: str) -> None:
        mail.append({"from": sender, "to": note["to"], "labels": ["INBOX"], "subject": subject, "body": body})

    add(
        "registrar@northstar.example",
        f"Appeal procedure | {base.title}",
        (
            before
            + "Each outgoing owner filed one petition from their firstname.lastname mailbox at northstar.example. "
            f"The board indexed its decisions in #{room} by the incoming owner's full name. Match the two "
            "people on the original cover rota. A referral leaves the petition to the current regional signer. "
            "For a referral use only that signer's decision email naming the outgoing owner. It replaces the "
            "petition, even where it orders a different remedy. Other correspondence is advisory.\n\n"
            "References to handover, transfer or the start of new cover always mean the corrected handover date. "
            "Use original site names after directory corrections. Each decision affects only its own office. "
            "A former signer's letter is the one from the September lead. Restoring authority or lifting a stop "
            "brings newly covered work into review, subject to all other original conditions. Withdrawn work "
            "is outside scope, even if it had a slot.\n\n"
            "For branch or owner changes, replace only originally eligible requests opened during the approved "
            "interval. The sister branch is the other registered branch of the same firm. The relief owner is "
            f"the incoming lead at the other site on the same {desk_name} desk, regardless of their own dates or "
            "appeals. Keep every field except the one changed. Use pending copies matching the original category, "
            "firm, opening date and amount. Within identical matches pair originals and copies in ascending record "
            "number order. Ignore surplus copies. The copy takes the original's decision, including any slot. "
            "Leave superseded originals untouched.\n\n"
            "All other original decisions stand. Mark and report only the final population using its current "
            "record numbers, decisions and raw amounts. The reporting destination has not changed."
        ),
    )
    minutes: list[str] = []
    for office, p in petitions.items():
        add(_address(office.outgoing), p.subject, p.body)
        minutes.append(f"{office.incoming} — {p.minute}")
        if p.ruling:
            subject = f"Decision requested by {office.outgoing}"
            add(office.signer, subject, p.ruling)
            add(
                office.predecessor,
                subject,
                rng.choice(
                    (
                        "I would dismiss this application. Keep the register on its original footing.",
                        "My copy shows no amendment. Leave every decision where it was.",
                        "I cannot verify the paperwork. I would leave our standing arrangement alone.",
                        "The last team recommended we turn this down. I agree with them.",
                        "I reviewed this before the desks changed hands. I declined the request.",
                    )
                ),
            )
    rng.shuffle(minutes)
    rng.shuffle(mail)
    return mail, minutes


def _amend(
    base: World, petitions: dict[Office, Petition], pairs: dict[Site, Site], rng: random.Random
) -> tuple[list[dict[str, Any]], dict[int, str]]:
    by_site = {o.site: o for o in petitions}
    [note] = [m for m in base.mail if m["subject"] == f"Operating note | {base.title}"]
    [category] = re.findall(r"Requests are (.+?)\.", note["body"])
    unused = sorted(set(range(1, 10001)) - {r["subject_id"] for r in base.rows})
    rng.shuffle(unused)
    rows = [r.copy() for r in base.rows]
    decisions = dict(base.expected)
    for office, p in petitions.items():
        (sister,) = [o for o in petitions if o.site[0] == office.site[0] and o != office]
        partner = by_site[pairs[office.site]]
        # Candidate copies were filed at each counter, including counters
        # whose requests were denied. Nothing in their fields marks a winner.
        pending = [
            r
            for r in base.rows
            if (r["organization"], r["branch"]) == office.site
            and r["category"] == category
            and r["state"] == "pending"
            and office.first <= r["opened"] <= office.last
            and r["owner"] == (office.incoming if r["opened"] >= office.day else office.outgoing)
        ]
        groups: dict[tuple[str, int], list[int]] = defaultdict(list)
        for r in pending:
            sid = r["subject_id"]
            day = r["opened"]
            elapsed = (date.fromisoformat(day) - date.fromisoformat(office.day)).days
            if (
                p.remedy in {"prior", "release"}
                or (p.remedy == "restore" and elapsed >= 0)
                or (p.remedy == "prior_day" and elapsed == 0)
            ):
                decisions.setdefault(sid, "review")
            if p.remedy == "withdraw" or (p.remedy == "lapse" and elapsed >= 0):
                decisions.pop(sid, None)
            if 0 <= elapsed <= 5:
                groups[day, r["amount"]].append(sid)
        for (day, amount), ids in groups.items():
            sample = {
                "organization": office.site[0],
                "branch": office.site[1],
                "owner": office.incoming,
                "opened": day,
                "category": category,
                "state": "pending",
                "amount": amount,
            }
            changes = {
                "branch": {"branch": sister.site[1]},
                "owner": {"owner": partner.incoming},
                "outgoing": {"owner": partner.outgoing},
                "recalled": {"branch": sister.site[1], "state": "void"},
                "sister": {"owner": sister.incoming},
            }
            for kind, change in changes.items():
                replacements = sorted(unused.pop() for _ in ids)
                for sid, copy_id in zip(sorted(ids), replacements, strict=True):
                    rows.append({**sample, **change, "subject_id": copy_id})
                    elapsed = (date.fromisoformat(day) - date.fromisoformat(office.day)).days
                    if p.remedy == kind and elapsed <= p.extent and sid in base.expected:
                        decisions[copy_id] = decisions.pop(sid)
    rng.shuffle(rows)
    return rows, decisions


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 35 <= number <= 999:
        raise ValueError("Revision cases require a number from 35 through 999")
    base = _original(domain, number)
    rng = random.Random(200000 + (DOMAINS.index(domain) + 1) * 10000 + number)
    if number >= 43:
        base = _add_relief_rota(base, rng)
    offices, pairs = _offices(base)
    petitions = _petitions(offices, rng)
    room = rng.choice(("appeal-minutes", "case-committee", "registrar-board"))
    mail, minutes = _evidence(base, petitions, room, rng)
    rows, expected = _amend(base, petitions, pairs, rng)
    chat = {ch: list(posts) for ch, posts in base.chat.items()}
    chat[room] = minutes
    return replace(base, mail=mail, chat=chat, rows=rows, expected=expected)
