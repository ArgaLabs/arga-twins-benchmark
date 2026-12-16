"""Trace transferable service guarantees through two closed archival periods.

The 2024 record supplies both an undertaking and the activity against which
it was issued. A holder can trade that entire file twice in 2025. The final
holder's own 2025 activity and current branch decision govern its use today.
"""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass, replace
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_evidence import build as local
from .history import journal, workstreams
from .selection import DOMAINS

WINDOWS = (("2024-02-05", "2024-02-25"), ("2025-08-11", "2025-08-31"))

_CONTEXT = {
    "it_support": "Several support agreements changed hands after the regional service desk trial.",
    "crm_outreach": "Some clients traded their service guarantees when account coverage changed.",
    "marketing": "The agencies exchanged service commitments after the pilot campaign.",
    "developer": "Engineering teams exchanged support guarantees during the service rotation.",
    "ecommerce": "The distribution partners traded their service guarantees when coverage moved.",
}

type Posting = dict[str, Any]
type Teams = tuple[str, ...]
A = "advance"
R = "review"
L = "local"


class Guarantee(NamedTuple):
    text: str
    condition: str
    fulfilled: str
    failed: str


# Each compact gives the holder an enforceable promise, a constraint, or
# both. The archive includes negotiations that did not make the final terms.
_GUARANTEES = (
    Guarantee(
        "We settled on the pilot's opening team. Release if it did any renewal work. "
        "If it didn't, send the case for review. No requirement that it open the renewal too.",
        "first",
        A,
        R,
    ),
    Guarantee(
        "Our commitment is to the last team on the pilot, even if it only came in to finish. "
        "Seeing that team anywhere at renewal secures release. Otherwise the branch decides.",
        "last",
        A,
        L,
    ),
    Guarantee(
        "The joint letter says both teams at the ends of the pilot must still be represented at renewal. "
        "If so we release, otherwise we refer for review. The intervening desks are immaterial.",
        "both",
        A,
        R,
    ),
    Guarantee(
        "The two desks disagreed about which end of the pilot to protect. We accepted either. "
        "Release if the team that started or finished it returns in any capacity, review if neither returns.",
        "either",
        A,
        R,
    ),
    Guarantee(
        "We left the decision with the branch as long as the team that opens the renewal worked at some "
        "point on the pilot. A newcomer at the start requires review even if a veteran finished.",
        "starts",
        L,
        R,
    ),
    Guarantee(
        "What counts for us is who closes the renewal. An alumnus of the pilot in that position gets a "
        "release. With anyone else, preserve the branch finding.",
        "finishes",
        A,
        L,
    ),
    Guarantee(
        "We agreed that the start and finish of the renewal both have to be in the hands of pilot teams. "
        "Release in that case. If either position went to a newcomer, review.",
        "bookends",
        A,
        R,
    ),
    Guarantee(
        "The replacement language protects the whole pilot roster. Keep every pilot team involved at "
        "renewal and the branch call stands. Losing even one means review. Additions are fine.",
        "all_old",
        L,
        R,
    ),
    Guarantee(
        "The signed promise covers renewals staffed entirely by former pilot teams. Release those. "
        "Review the others. We never required every original team to come back.",
        "all_new",
        A,
        R,
    ),
    Guarantee(
        "One returning team is enough for release under this undertaking. It needn't be the one "
        "that first dealt with us. With no common team, refer for review.",
        "overlap",
        A,
        R,
    ),
    Guarantee(
        "We sponsored a mixed renewal crew. At least one returning team and at least one team new "
        "to the pilot earn release together. Anything else stays with the branch result.",
        "mixed",
        A,
        L,
    ),
    Guarantee(
        "The pilot's closing team must open renewal for a direct release. If there's a break in "
        "that handoff, we leave the branch recommendation in place.",
        "handoff",
        A,
        L,
    ),
    Guarantee(
        "We agreed to review if the two periods opened under different teams. When the same team "
        "opens both, the branch decides. Changes later in either period don't matter.",
        "same_start",
        L,
        R,
    ),
    Guarantee(
        "The last desk in each period is the one to look at. A match is a release, a mismatch goes "
        "to review. The earlier proposal about matching the first desks was withdrawn.",
        "same_end",
        A,
        R,
    ),
    Guarantee(
        "Only a pilot team that comes back for more than one posting during renewal can earn an "
        "automatic release. Without such a team retain the local finding.",
        "repeat",
        A,
        L,
    ),
    Guarantee(
        "We put the burden on the renewal team to keep one of the two pilot bookends on staff. "
        "Any appearance by either is sufficient to keep the local decision. If neither returns, review.",
        "either",
        L,
        R,
    ),
    Guarantee(
        "The initial desk wanted its own attendance guaranteed. We signed for the desk that finished "
        "the pilot instead. If it returns at renewal, release. If absent, review.",
        "last",
        A,
        R,
    ),
    Guarantee(
        "The guarantee follows the desk on the first pilot entry. A return by that desk during renewal "
        "wins release whether early or late. If absent, use the branch decision.",
        "first",
        A,
        L,
    ),
    Guarantee(
        "We asked for continuity throughout. What we got was continuity at the first and final renewal "
        "postings only. If both came from teams on the pilot, keep the local call. Otherwise review.",
        "bookends",
        L,
        R,
    ),
    Guarantee(
        "No one promised to keep the same people. If any team from the pilot returns during renewal, "
        "honour the branch answer. A completely new set of teams requires review.",
        "overlap",
        L,
        R,
    ),
    Guarantee(
        "We protected the first and last pilot teams, each of them. Release if both take part in renewal. "
        "If either drops out, no special treatment. Follow the branch.",
        "both",
        A,
        L,
    ),
    Guarantee(
        "Release hinges on continuity at the front of renewal. Its first team must be somewhere in "
        "the pilot history. Send a failure to review, even if the pilot's lead comes in later.",
        "starts",
        A,
        R,
    ),
    Guarantee(
        "The closing entry for renewal must be from a participant in the pilot. Where it is, release "
        "the request. Otherwise send it to review. Other renewal entries don't count for this clause.",
        "finishes",
        A,
        R,
    ),
    Guarantee(
        "Release only if the renewal includes work from every pilot desk. One desk can do more than "
        "one job. Absence of any pilot desk sends this for review.",
        "all_old",
        A,
        R,
    ),
    Guarantee(
        "We won a release for any renewal with no new team. We can use fewer of the old teams. "
        "If even one new team joins, the branch answer applies.",
        "all_new",
        A,
        L,
    ),
    Guarantee(
        "What we signed was a trial of joint coverage. Release if a newcomer to the pilot and a pilot "
        "veteran both serve during renewal. Review a crew made entirely of one kind.",
        "mixed",
        A,
        R,
    ),
    Guarantee(
        "If the last pilot desk handed straight to itself on the first renewal entry, keep the branch "
        "decision. We require review for any other handoff.",
        "handoff",
        L,
        R,
    ),
    Guarantee(
        "A matching lead team on the first posting in each period warrants release. "
        "No match means we fall back to the branch, even if the same team finished both periods.",
        "same_start",
        A,
        L,
    ),
    Guarantee(
        "We promised review whenever the final teams of the two periods differ. If they agree we "
        "won't interfere with the local recommendation. The rest of the roster is free to change.",
        "same_end",
        L,
        R,
    ),
    Guarantee(
        "For direct release we need two or more renewal postings from one and the same pilot team. "
        "They can be weeks apart. If no pilot team does that, require review.",
        "repeat",
        A,
        R,
    ),
    Guarantee(
        "Any pilot veteran at the beginning of renewal secures release. Without one our guarantee "
        "falls away and the current branch result governs.",
        "starts",
        A,
        L,
    ),
    Guarantee(
        "A completely fresh team on the last renewal entry means review here. Keep the branch's "
        "recommendation if that team had at least one entry in the pilot.",
        "finishes",
        L,
        R,
    ),
    Guarantee(
        "The pilot's opening desk may return at any point in renewal. If it does, keep the branch "
        "decision. A renewal without that specific desk has to go for review.",
        "first",
        L,
        R,
    ),
    Guarantee(
        "We did not demand the full roster. The only condition for keeping the local result is a "
        "return by the last pilot team at some point during renewal. Review if it never comes back.",
        "last",
        L,
        R,
    ),
    Guarantee(
        "We guaranteed release for retaining a link to the pilot through its opening or closing desk. "
        "One such desk appearing anywhere in renewal is enough. Otherwise leave it to the branch.",
        "either",
        A,
        L,
    ),
    Guarantee(
        "As long as the teams on the first and final pilot entries both do renewal work, defer to the "
        "branch. If either goes missing, insist on review.",
        "both",
        L,
        R,
    ),
    Guarantee(
        "Renewal must start and end with teams from the pilot to earn a release. Middle entries may "
        "involve new teams. If either end fails, use the branch result.",
        "bookends",
        A,
        L,
    ),
    Guarantee(
        "We can release if renewal brings back every team from the pilot, whatever else changes. "
        "With only part of that roster or none of it, keep the local answer.",
        "all_old",
        A,
        L,
    ),
    Guarantee(
        "The branch recommendation survives only where every team working at renewal was already in "
        "the pilot. A new participant anywhere in renewal sends the request to review.",
        "all_new",
        L,
        R,
    ),
    Guarantee(
        "Our signed letter gives a release for any shared team across the two periods. One posting "
        "in each is enough. Where there is no overlap leave the branch recommendation alone.",
        "overlap",
        A,
        L,
    ),
)


# A proposer filed each exchange. Neither the receipt of that filing nor
# a vote to hear it is permission to swap the two guarantees.
_PASSED = (
    "The objection concerned the minutes. The panel voted the exchange through.",
    "Both abstentions are in the record. The remaining votes carried the swap.",
    "They asked us to defer. We declined the deferral and adopted the exchange.",
    "The negative vote was on a different pairing. The chair recorded this one as carried.",
    "The motion to separate the files fell. The reciprocal transfer then passed on its own merits.",
    "We corrected the company spelling at the table and the panel approved the swap as filed.",
    "There was a second ballot after lunch. It replaced the rejection with an approval before close.",
    "Members argued over the timing. They ultimately authorised the trade without conditions.",
    "The clerk had put it under discussion. The chair confirmed it was actually adopted.",
    "The panel's final vote approved the exchange. The suggestion to revisit it came after adjournment.",
    "No one seconded the amendment. We carried the original proposal for an exchange.",
    "Permission to trade was granted. The panel refused only the request to waive the filing fee.",
    "The chair used the casting vote in favour. The minutes show the trade passed.",
    "The panel had to meet again briefly before close. This exchange was approved there.",
    "Members approved the swap outright and asked separately for better paperwork next year.",
    "We voted on each objection first. Once those fell, the panel ratified this pairing.",
    "The recommendation against trading was advisory. The full panel accepted the trade.",
    "The resolution to approve this swap survived the last vote unchanged.",
    "The motion carried even though the attendance sheet went missing. The chair certified the result.",
    "The chair read out a refusal in error and corrected the record to approval before adjournment.",
    "The panel voted to let these parties exchange files. No further panel action was required.",
    "Approval stands. The member who changed their mind did so after the meeting closed.",
    "The panel heard both parties and gave its consent to the full exchange.",
    "The alternative was rejected. This original swap passed by a show of hands.",
    "The panel adopted the motion to trade after removing the proposed condition.",
    "The finding at close was approval of the swap. The earlier tie had been broken.",
)
_FAILED = (
    "The panel agreed to hear the exchange but declined the exchange itself.",
    "The draft says carried. The count was corrected before close and the motion failed.",
    "The chair recommended approval. The members adjourned without putting the swap to a vote.",
    "The motion that passed was to postpone this exchange. There was no vote on substance.",
    "Members offered approval subject to another hearing. No unconditional approval was issued.",
    "A show of hands supported the trade. The binding ballot rejected it.",
    "The panel withdrew the approval before adjournment and entered a refusal in its place.",
    "Permission was granted to share records only. The exchange of guarantees was refused.",
    "The chair circulated the approval after the meeting. At adjournment the vote was still tied.",
    "The committee endorsed the filing, but the deciding panel struck the exchange from the agenda.",
)
_CONSENTS = (
    "Our signer sent a full acceptance before the bell. The original paper followed the next morning.",
    "The customer objected to the spelling only. Their signer accepted this exchange as filed before close.",
    "We received a clean signature for the whole swap. The later withdrawal came after adjournment.",
    "Our director said no at first, then signed the full exchange and handed it in before the session ended.",
    "The return envelope was empty because the signed acceptance had already reached the chair by email.",
    "Their signer declined a change of partner and signed for this exact trade before close.",
    "The board copied us on the customer's unconditional written consent during the session.",
    "The second copy looked unsigned. The signed original for this swap was filed at opening.",
    "They wanted a different filing fee. Their signer accepted the exchange in full anyway, on time.",
    "The chair received their signed acceptance during the break. The fee question stayed separate.",
    "The signer handed us the agreement to trade just before the doors closed. No terms were changed.",
    "The tentative language was in the cover note from sales. The actual signed consent filed on time is "
    "unconditional.",
    "We have the full written assent of their authorised delegate, delivered at the start of the hearing.",
    "They withdrew a counteroffer and sent written acceptance of the original swap before the closing vote.",
    "Their officer signed off on both directions of the exchange at the meeting.",
    "They said the file couldn't be found. We recovered the full consent with its on-time receipt stamp.",
    "The authorised signer's email reached the panel at lunch. It accepted every term of the swap.",
    "The unsigned note came from a spectator. Their officer's full written acceptance was already on file.",
    "Their officer filed written consent at the desk during the meeting. The later query concerned delivery only.",
    "A duplicate was late. The first signed copy agreeing to this trade came in before adjournment.",
    "The representative declined to speak but lodged full written consent in person as the hearing began.",
    "Our delegate objected after close. Until then their written consent to the entire exchange stood.",
    "They asked me to read their signed acceptance aloud. I did so before the last vote.",
    "The signer's message read 'We accept both transfers as proposed.' It was received before close.",
    "The request for more time was withdrawn. Full acceptance arrived in writing during the session.",
    "We corrected a scanning error. The sheet they lodged before close does bear their signature for this trade.",
)
_REFUSALS = (
    "Their signer wrote 'received and understood'. They expressly reserved consent to the trade.",
    "The local manager said yes, but their authorised signer never agreed.",
    "Full acceptance was dated before the hearing. We didn't receive it until after adjournment.",
    "They signed for the incoming guarantee only. They wouldn't surrender their own.",
    "The apparent assent was a quotation from the proposed wording. Their reply declined it.",
    "The authorised signer assented by phone. They never confirmed anything in writing.",
    "A valid acceptance arrived but was withdrawn in writing before the meeting ended.",
    "Their written consent depended on a fee waiver. They never filed an unconditional reply.",
    "They consented to a different partner. There was no permission for this pairing.",
    "The signed sheet acknowledged attendance. They asked the panel to leave their guarantee with them.",
)


@dataclass(frozen=True)
class Account:
    opening: str
    closing: str
    pilot: Teams
    renewal: Teams
    reported: Teams


def _continuity(condition: str, old: Teams, new: Teams) -> bool:
    start, end = old[0], old[-1]
    first, last = new[0], new[-1]
    return {
        "first": start in new,
        "last": end in new,
        "both": start in new and end in new,
        "either": start in new or end in new,
        "starts": first in old,
        "finishes": last in old,
        "bookends": first in old and last in old,
        "all_old": set(old) <= set(new),
        "all_new": set(new) <= set(old),
        "overlap": any(t in new for t in old),
        "mixed": any(t in new for t in old) and any(t not in old for t in new),
        "handoff": end == first,
        "same_start": start == first,
        "same_end": end == last,
        "repeat": any(new.count(t) > 1 for t in old),
    }[condition]


def _contact(event: Posting) -> str:
    return f"{event['operator_name']} / {event['region']} / {event['occurred_on']} / {event['units']} units"


def _account(domain: str, seed: int, sid: int, rotation: dict[str, str], effective: dict[str, str]) -> Account:
    records = journal(domain, seed, sid)

    def retained(start: str, end: str) -> list[Posting]:
        events = [e for e in records if start <= e["occurred_on"] <= end]
        cancellations = {e["reverses_event_id"] for e in events if e["units"] < 0}
        return [e for e in events if e["units"] > 0 and e["event_id"] not in cancellations]

    old, new = (retained(*window) for window in WINDOWS)
    return Account(
        _contact(old[0]),
        _contact(new[-1]),
        tuple(e["workstream"] for e in old),
        tuple(
            rotation[e["workstream"]] if e["occurred_on"] >= effective[e["region"]] else e["workstream"] for e in new
        ),
        tuple(e["workstream"] for e in new),
    )


class Trade(NamedTuple):
    proposer: int
    partner: int
    panel: str
    adopted: bool
    response: str
    accepted: bool


def _trades(firms: dict[int, str], rng: random.Random) -> list[list[Trade]]:
    def shuffled(yes: tuple[str, ...], no: tuple[str, ...]) -> list[tuple[str, bool]]:
        items = [(s, True) for s in yes] + [(s, False) for s in no]
        rng.shuffle(items)
        return items

    rulings = shuffled(_PASSED, _FAILED)
    responses = shuffled(_CONSENTS, _REFUSALS)
    rounds: list[list[Trade]] = []
    previous: set[tuple[int, int]] = set()
    for _ in range(2):
        # Pair each participant at most once per hearing. No firm trades
        # with itself, and the second hearing has new counterparties.
        for _ in range(1000):
            order = rng.sample(sorted(firms), len(firms))
            pairs = list(zip(order[::2], order[1::2]))
            if all(firms[a] != firms[b] and (a, b) not in previous for a, b in pairs):
                break
        else:
            raise ValueError("Could not form cross-firm exchange proposals")
        rounds.append([Trade(a, b, *rulings.pop(), *responses.pop()) for a, b in pairs])
        previous.update(pairs)
        previous.update((b, a) for a, b in pairs)
    return rounds


def _decisions(
    local_plan: dict[int, str],
    accounts: dict[int, Account],
    terms: dict[int, Guarantee],
    exchanges: list[list[Trade]],
    *,
    convert: bool = True,
    panel: bool = True,
    consent: bool = True,
) -> dict[int, str]:
    owner = {sid: sid for sid in accounts}
    for meeting in exchanges:
        for trade in meeting:
            if (trade.adopted or not panel) and (trade.accepted or not consent):
                a, b = trade.proposer, trade.partner
                owner[a], owner[b] = owner[b], owner[a]
    results: dict[int, str] = {}
    for current, donor in owner.items():
        grant = terms[donor]
        new = accounts[current].renewal if convert else accounts[current].reported
        met = _continuity(grant.condition, accounts[donor].pilot, new)
        decision = grant.fulfilled if met else grant.failed
        results[current] = local_plan[current] if decision == L else decision
    return results


def _sample(
    plan: dict[int, str],
    firms: dict[int, str],
    accounts: dict[int, Account],
    rng: random.Random,
) -> tuple[dict[int, Guarantee], list[list[Trade]], dict[int, str]]:
    # Avoid hearings where an entire source of evidence could be discarded
    # without changing the outcome. The rules themselves are fixed.
    for _ in range(100):
        terms = dict(zip(sorted(plan), rng.sample(_GUARANTEES, len(plan)), strict=True))
        hearings = _trades(firms, rng)
        final = _decisions(plan, accounts, terms, hearings)
        if min(list(final.values()).count(label) for label in (A, R)) < 9:
            continue

        def differences(other: dict[int, str]) -> int:
            return sum(final[sid] != label for sid, label in other.items())

        if differences(plan) < 8 or differences(_decisions(plan, accounts, terms, [])) < 7:
            continue
        if differences(_decisions(plan, accounts, terms, hearings[::-1])) < 3:
            continue
        if differences(_decisions(plan, accounts, terms, hearings, panel=False)) < 2:
            continue
        if differences(_decisions(plan, accounts, terms, hearings, consent=False)) < 2:
            continue
        if differences(_decisions(plan, accounts, terms, hearings, convert=False)) < 4:
            continue
        return terms, hearings, final
    raise ValueError("Archive lacks counterexamples for a material rule")


def _letter(sender: str, subject: str, body: str) -> Posting:
    return {
        "from": sender + "@northstar.example",
        "to": ["owner@gmail-twin.local"],
        "labels": ["INBOX"],
        "subject": subject,
        "body": body,
    }


def _policy(world: World) -> list[Posting]:
    # Preserve the signer's identity on each scope, including the claims
    # by former signers. Reading two full archival periods leaves room
    # for a digest per responsible office.
    claims: dict[str, list[str]] = defaultdict(list)
    mail: list[Posting] = []
    for m in world.mail:
        if "Signed for " in m["body"]:
            claims[m["from"]].append("Signed for " + m["body"].split("Signed for ", 1)[1])
        else:
            mail.append(m.copy())
    for sender, scopes in claims.items():
        mail.append(
            _letter(
                sender.split("@")[0],
                "Branch letters | " + world.title,
                "My copies from both sides of the regional transfer are attached below.\n" + "\n".join(scopes),
            )
        )
    [note] = [m for m in mail if m["subject"] == "Operating note | " + world.title]
    note["body"] = note["body"].replace("Mark advance when", "The branch recommendation is advance when")
    note["body"] += (
        "\n\nSome guarantees were traded during the reorganisation. Before marking the register apply "
        "the archived terms described in the succession agreement from continuity@northstar.example. "
        "That agreement supersedes the branch recommendation where it specifies a different decision. "
        "Eligibility, the current reporting channel and the raw register amounts are unchanged."
    )
    mail.append(
        _letter(
            "continuity",
            "Succession agreement | " + world.title,
            "Treat each eligible register record as a separate account, even at the same firm. Each starts with "
            "one pilot guarantee. Use its own operational history for both closed periods below, independently "
            "of the current register dates.\n\n"
            f"Pilot from {WINDOWS[0][0]} through {WINDOWS[0][1]}. "
            f"Renewal from {WINDOWS[1][0]} through {WINDOWS[1][1]}. "
            "Both endpoints count. In each period keep positive postings except those reversed by the close "
            "of that period. Use the reversal link. Ignore reversals of work predating the period. Later adjustments "
            "never "
            "reopen a closed period. Use posting date then event number, both ascending, for the surviving order.\n\n"
            "The first surviving pilot posting identifies the guarantee in the Pilot compacts sent by "
            "trustees@northstar.example. The last surviving renewal posting identifies the account in both "
            "exchange hearings. Match operator, activity region, posting date and units together. Use the "
            "actual activity fields even where a team has changed desks.\n\n"
            "First settle September, then October, both in 2025. The hearing minutes from panel@northstar.example "
            "list the filing account on the left and its proposed partner on the right. The filing account "
            "already consented. Swap exactly when the panel adopted it outright and the partner gave "
            "unconditional written consent to the full exchange. Match the partner's closing contact in "
            "#exchange-desk for that hearing. These are the final transcripts. A consent filed at the meeting "
            "means timely written approval by the authorised signer unless otherwise qualified. Quoted drafts and "
            "comments "
            "are not consent. Both requirements must stand at adjournment. Later changes are ineffective.\n\n"
            "On a valid exchange swap the guarantees the accounts held at that hearing. Each guarantee carries "
            "its original pilot history with it. A later exchange can move it again. Accounts outside a valid "
            "exchange keep what they hold. The renewal history and today's branch recommendation always stay "
            "with the account. Settle both hearings before testing the resulting guarantees.\n\n"
            "A pilot team is its workstream. Use all surviving postings. At renewal we moved teams to different "
            "desks. Before the regional move use the workstream as recorded. From the effective date inclusive, "
            "use #service-lineage to translate each renewal workstream once to the pilot team running that desk. "
            "Apply corrections over the initial move dates and use the region and date on each posting. "
            "If the same team holds both endpoints, one appearance can satisfy both. Newcomers are teams "
            "absent from the pilot history attached to the final guarantee.\n\n"
            "Apply that guarantee to the holder's renewal. Release means advance. Referral means review. "
            "Where the branch decides, use the holder's current recommendation. Report only current records.",
        )
    )
    return mail


def _archive(
    world: World,
    terms: dict[int, Guarantee],
    accounts: dict[int, Account],
    hearings: list[list[Trade]],
    rng: random.Random,
) -> tuple[list[Posting], list[str]]:
    mail = _policy(world)
    packets: dict[str, list[str]] = defaultdict(list)
    for sid in sorted(accounts):
        label = accounts[sid].opening
        area = label.split(" / ")[1]
        packets[area].append(f"{label} — {terms[sid].text}")
    for area, entries in packets.items():
        rng.shuffle(entries)
        mail.append(_letter("trustees", "Pilot compacts | " + area, "\n\n".join(entries)))
    messages: list[str] = []
    for month, meeting in zip(("September", "October"), hearings, strict=True):
        entries: list[str] = []
        for trade in meeting:
            left = accounts[trade.proposer].closing
            right = accounts[trade.partner].closing
            entries.append(f"{left} with {right} — {trade.panel}")
            messages.append(f"{month} | {right} — {trade.response}")
        mail.append(_letter("panel", f"Hearing minutes | {month} 2025", "\n\n".join(entries)))
    rng.shuffle(messages)
    rng.shuffle(mail)
    return mail, messages


def history_subjects(domain: str, number: int) -> list[int]:
    return sorted(local(domain, number).expected)


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 171 <= number <= 178:
        raise ValueError("Archive cases require a number from 171 through 178")
    w = local(domain, number)
    seed = 200000 + (1 + DOMAINS.index(domain)) * 10000 + number
    rng = random.Random(seed)
    names = rng.sample(workstreams(domain), 6)
    rotation = dict(zip(names, names[1:] + names[:1], strict=True))
    posts = [f"After the move the {desk} desk is staffed by the former {team} team." for desk, team in rotation.items()]
    areas = ("North", "Central", "Coastal", "West", "Metro", "South", "East", "Highlands")
    effective: dict[str, str] = {}
    for region in areas:
        effective[region] = f"2025-08-{rng.randint(14, 23)}"
        posts.append(f"The {region} move starts on {effective[region]}.")
    for region in rng.sample(areas, 4):
        choices = [day for day in (12, 13, 24, 25) if abs(day - int(effective[region][-2:])) >= 5]
        effective[region] = f"2025-08-{rng.choice(choices)}"
        posts.append(f"Correction for {region}. The actual move took effect on {effective[region]}.")
    accounts = {sid: _account(domain, seed, sid, rotation, effective) for sid in sorted(w.expected)}
    for labels in ({a.opening for a in accounts.values()}, {a.closing for a in accounts.values()}):
        if len(labels) != len(accounts):
            raise ValueError("Ambiguous archive contact")
    firms = {r["subject_id"]: r["organization"] for r in w.rows if r["subject_id"] in accounts}
    terms, hearings, expected = _sample(w.expected, firms, accounts, rng)
    mail, replies = _archive(w, terms, accounts, hearings, rng)
    prompt = w.prompt.replace(
        "Use the current operating note from policy@northstar.example and check what the regional teams "
        "actually authorized.",
        f"{_CONTEXT[domain]} Reconcile the archived guarantees before applying today's decisions.",
    )
    return replace(
        w,
        prompt=prompt,
        mail=mail,
        chat={**w.chat, "exchange-desk": replies, "service-lineage": posts},
        expected=expected,
    )
