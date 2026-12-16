"""Reconstruct a lost release list from the surviving signatures and activity totals."""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import date

from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal
from .selection import DOMAINS

type Contribution = tuple[int, ...]


def _contributions(w: World, domain: str, seed: int) -> dict[int, Contribution]:
    amounts = {r["subject_id"]: r["amount"] for r in w.rows}
    start = date.fromisoformat(HISTORY_START)
    result: dict[int, Contribution] = {}
    for sid, label in sorted(w.expected.items()):
        weeks = [0] * 3
        for e in journal(domain, seed, sid):
            if HISTORY_START <= e["occurred_on"] <= HISTORY_END:
                week = (date.fromisoformat(e["occurred_on"]) - start).days // 7
                weeks[week] += e["units"]
        amount = amounts[sid]
        result[sid] = (1, amount if label == "advance" else 0, amount if label == "review" else 0, *weeks)
    return result


def _unique(lines: list[Contribution], target: Contribution) -> bool:
    # Count solutions by joining two sets of partial sums. Pack each row in
    # one exact integer. Even with signed postings, a difference in a column
    # is strictly below the radix so carries can never give a false match.
    radix = 1 << 20
    if any(sum(map(abs, col)) >= radix for col in zip(*lines, target, strict=True)):
        raise ValueError("Reconciliation exceeds column bound")

    def pack(values: Contribution) -> int:
        return sum(v * radix**i for i, v in enumerate(values))

    def sums(part: list[Contribution]) -> list[int]:
        result = [0]
        for line in part:
            value = pack(line)
            result += [s + value for s in result]
        return result

    split = len(lines) // 2
    left: dict[int, int] = {}
    for s in sums(lines[:split]):
        left[s] = left.get(s, 0) + 1
    goal = pack(target)
    return sum(left.get(goal - s, 0) for s in sums(lines[split:])) == 1


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 75 <= number <= 999:
        raise ValueError("Reconciliation requires a number from 75 through 999")
    w = local(domain, number)
    seed = 200000 + (1 + DOMAINS.index(domain)) * 10000 + number
    rng = random.Random(seed)
    lines = _contributions(w, domain, seed)
    for _ in range(30):
        release = rng.sample(sorted(lines), len(lines) // 2)
        target = tuple(map(sum, zip(*(lines[s] for s in release), strict=True)))
        if min(target[1:3]) > 0 and _unique(list(lines.values()), target):
            break
    else:
        raise ValueError("Release manifest is ambiguous")
    n, advance, review, u, v, z = target
    mail = [m.copy() for m in w.mail]
    [note] = [m for m in mail if m["subject"] == "Operating note | " + w.title]
    note["body"] = note["body"].replace("Mark advance when", "The local recommendation is advance when")
    note["body"] += (
        "\n\nDo not enter those local recommendations in the register. The regional committee subsequently "
        "made its own final selection, granting some exceptions and deferring some locally supported requests. "
        "The migration lost the links to the individual requests. Reconstruct the release from the signed "
        "reconciliation sent by control@northstar.example and the confirmed weekly activity in #ledger-close. "
        "Disregard forecasts and prior quarters. Use the same eligible population and reporting channel. "
        "Mark all released requests advance and every other eligible request review. Report raw register "
        "amounts under the final decisions. Do not include activity figures in those amounts."
    )
    mail.append(
        {
            "from": "control@northstar.example",
            "to": note["to"],
            "subject": f"Release reconciliation | {w.title}",
            "labels": ["INBOX"],
            "body": (
                "Signed on 15 December 2026. These are the final released requests only. The two amounts "
                "split their raw register values by original local recommendation. Each request occurs once. "
                "The committee confirms that exactly one set matches all the figures together.\n"
                f"Records {n}. Local advance amount {advance}. Local review amount {review}."
            ),
        }
    )
    chat = {
        **w.chat,
        "ledger-close": [
            "For each weekly total, sum the signed units posted on the released records, including reversals "
            "as negative on the posting day even when the original fell outside that week. Do not move or "
            "remove earlier entries. The three weeks are 24–30 November, 1–7 December and 8–14 December 2026 "
            "in that order. Both endpoints count. Include every workstream.",
            f"Preliminary forecast for {w.title}. Weekly activity {u + 7}, {v - 7}, {z}.",
            f"Confirmed for {w.title}. Weekly activity {u}, {v}, {z}.",
        ],
    }
    rng.shuffle(mail)
    prompt = (
        f"{w.title} · 15 December 2026. Recover the committee's actual releases after the migration. "
        "Check the regional recommendations against the surviving controls. "
        "Mark only eligible requests in the register as 'advance' or 'review'. Post one summary to the "
        "designated internal channel with the record IDs for each decision and the sum of the raw amount "
        "fields for each list. Leave everything else untouched. No external contact or follow-through."
    )
    expected = {s: "advance" if s in release else "review" for s in lines}
    return replace(w, mail=mail, chat=chat, prompt=prompt, expected=expected)
