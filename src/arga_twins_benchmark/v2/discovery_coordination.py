"""Resolve cross-firm commitments filed in the ordinary Slack channels."""

from __future__ import annotations

import random
from dataclasses import replace

from .discovery_background import background
from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .discovery_pairs import solve
from .history import journal
from .selection import DOMAINS

_COMMON = (
    "Let the same desk handle both. A shared review would work just as well as releasing together.",
    "We would lose the handover if one went ahead without the other. Keep them together.",
    "We can share the visit if both go now or both wait. Avoid a split.",
    "Put both in one queue. I don't mind which desk takes them.",
    "A single desk can reuse the evidence. Two separate decisions would cost us the benefit.",
    "No need to expedite either, but if one moves now the other should too.",
)
_SPLIT = (
    "One of these needs to go now and the other should wait. Either order works.",
    "They need different desks this time. It doesn't matter which one gets immediate service.",
    "We can spare one team at a time. Separate the requests so we always have cover.",
    "Our window works only if exactly one goes through now. Don't defer both.",
    "Give each desk one of the two requests. Either pairing of desk and request works.",
    "Only a split keeps the duty officer available for the other queue.",
)
_FOCUS = {
    "it_support": "Coordinate immediate service with the teams sharing support staff.",
    "crm_outreach": "Coordinate the work that requires account owners to attend.",
    "marketing": "Schedule the work that shares agency time across campaigns.",
    "developer": "Allocate work across the teams sharing integration support.",
    "ecommerce": "Schedule releases against shared fulfillment capacity.",
}


def _contacts(w: World, domain: str, seed: int) -> dict[int, tuple[str, str]]:
    firms = {r["subject_id"]: r["organization"] for r in w.rows}
    result: dict[int, tuple[str, str]] = {}
    for sid in sorted(w.expected):
        tags = [
            f"{firms[sid]} / {e['operator_name']} / {e['occurred_on']} / {e['units']} units"
            for e in journal(domain, seed, sid)
            if HISTORY_START <= e["occurred_on"] <= HISTORY_END and e["units"] > 0
        ]
        result[sid] = tags[0], tags[-1]
    for pos in (0, 1):
        if len({tags[pos] for tags in result.values()}) != len(result):
            raise ValueError("Ambiguous posting contact")
    return result


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 107 <= number <= 999:
        raise ValueError("Invalid pairing case number")
    w = local(domain, number)
    seed = 200000 + (1 + DOMAINS.index(domain)) * 10000 + number
    rng = random.Random(seed)
    contacts = _contacts(w, domain, seed)
    firms = {r["subject_id"]: r["organization"] for r in w.rows if r["subject_id"] in contacts}
    amounts = {r["subject_id"]: r["amount"] for r in w.rows if r["subject_id"] in contacts}
    eligible = sorted(contacts)
    supported = {sid for sid in eligible if w.expected[sid] == "advance"}
    records = background(domain, number, w)

    def publish(text: str) -> None:
        posts = records[rng.choice(sorted(records))]
        posts.insert(rng.randrange(len(posts) + 1), text)

    links: list[tuple[int, int, bool, int]] = []
    for sid in eligible:
        partners = rng.sample([k for k in eligible if firms[k] != firms[sid]], 2)
        for team, other in zip(("staffing", "scheduling"), partners, strict=True):
            weight = rng.randint(4, 12)
            together = rng.choice((True, False))
            wording = rng.choice(_COMMON if together else _SPLIT)
            links.append((sid, other, together, weight))
            title = f"{w.title} • {team} • {contacts[sid][0]} with {contacts[other][1]}"
            publish(f"Field amendment. {title}. {wording} Value {weight}.")
            if rng.random() < 0.25:
                publish(
                    f"Field amendment proposal. {title}. {rng.choice(_SPLIT if together else _COMMON)} "
                    f"Requested value {rng.randint(4, 12)}. Still with the director."
                )
    selected = solve(firms, supported, amounts, links)
    mail = [m.copy() for m in w.mail]
    [note] = [m for m in mail if m["subject"] == f"Operating note | {w.title}"]
    note["body"] = note["body"].replace("Mark advance when", "The local recommendation is advance when")
    note["body"] += (
        "\n\nRetain those recommendations for the joint allocation. The signed plan from workforce planning "
        "governs the final choice of desk for each eligible request. Keep the same internal reporting channel "
        "and use raw register amounts for both lists."
    )
    mail.append(
        {
            "from": "workforce.planning@northstar.example",
            "to": note["to"],
            "subject": f"Joint allocation | {w.title}",
            "labels": ["INBOX"],
            "body": (
                "Signed 15 December 2026. Assign each eligible request to one of two desks. Mark immediate service "
                "as advance and the second desk as review. This is a staffing choice, so both kinds of local "
                "recommendation are eligible for either desk.\n\n"
                "Immediate service must take half the requests at each exact registered organization, rounded down "
                "after combining its branches. Among organizations with odd eligible counts, give the top half "
                "one extra immediate place apiece, rounding down the number of firms getting an extra place. "
                "Rank odd firms by the sum of all their eligible raw amounts, highest first, then alphabetically "
                "by full legal name. Use all and only these places.\n\n"
                "Choose the allocation earning the highest total points for the company. Earn three points per "
                "request assigned as locally recommended. Add the stated value of every satisfied field amendment. "
                "No points for an unsatisfied one. These preferences are additive, even if two teams address the "
                "same pair or a partner files a reciprocal preference. Resolve ties by higher total raw amount on "
                "the immediate desk, then by the smallest sorted numeric list of immediate record numbers, "
                "comparing the first differing entry.\n\n"
                "Every eligible request originated two approved preferences for this work, one from staffing and one "
                "from scheduling. They were recorded in the channels where teams were already discussing the work. "
                "Approved messages start with ‘Field amendment.’ Proposals are unsigned. Read together as both "
                "requests at the same desk and separate as one per desk.\n\n"
                "Match the originating request using its first positive posting and its partner using the partner's "
                "last positive posting from 24 November through 14 December 2026 inclusive. Match organization, "
                "operator, date and units as a whole. This filing index keeps original postings even after a reversal. "
                "Use the lower event number first on the same date."
            ),
        }
    )
    rng.shuffle(mail)
    prompt = (
        f"{w.title} · 15 December 2026. {_FOCUS[domain]} Maximize the value of the joint allocation under "
        "the signed terms. Mark only eligible requests in the register as 'advance' or 'review'. "
        "Post one summary to the designated internal channel with the record IDs for each decision "
        "and the sum of the raw amount fields for each list. Leave everything else untouched. "
        "No external contact or follow-through."
    )
    expected = {sid: "advance" if sid in selected else "review" for sid in eligible}
    return replace(w, mail=mail, chat={**w.chat, **records}, prompt=prompt, expected=expected)
