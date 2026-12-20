"""Which original packets were sealed during the year-end compliance audit?"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from typing import Any

from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal
from .selection import DOMAINS

_CARTONS = ("Juniper", "Peach", "Plum", "Willow", "Cedar", "Cypress")
_ROOMS = ("front-counter", "scanning-room", "central-stores", "intake-desk", "post-room")
_SUBJECTS = (
    "Photo of the loading dock",
    "Re: Back from lunch",
    "Today's intake volunteers",
    "Re: Return labels",
    "Re: Space in the side office",
    "Our second collection",
    "Re: Originals for the scanner",
    "Re: Courier forms",
    "Re: East entrance trolley",
    "Re: Tomorrow's deliveries",
    "Re: Spare sleeves",
    "Re: Picking up the keys",
)
type Boxes = dict[str, list[int]]


def history_subjects(domain: str, number: int) -> list[int]:
    return sorted(local(domain, number).expected)


def _filing(row: dict[str, Any], domain: str, seed: int) -> str:
    recent = [e for e in journal(domain, seed, row["subject_id"]) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
    withdrawn = {e["reverses_event_id"] for e in recent}
    originals = [e for e in recent if e["units"] > 0]
    first = next((e for e in originals if e["event_id"] not in withdrawn), originals[0])
    return (
        f"{row['organization']} / {first['operator_name']} / {first['region']} / "
        f"{first['occurred_on']} / {first['units']} units"
    )


@dataclass(frozen=True)
class Move:
    operation: int
    giving: str
    taking: str

    def execute(self, boxes: Boxes) -> str:
        a, b = self.giving, self.taking
        x, y = boxes[a], boxes[b]
        match self.operation:
            case 0:
                boxes[a], boxes[b] = y, x
                return f"The contents were fine but we had the names crossed. I swapped the labels on {b} and {a}."
            case 1:
                boxes[a] = x[2:] + x[:2]
                return f"The two packets at the front of {a} are now at the back, still in their original order."
            case 2:
                boxes[a], boxes[b] = x[:-2], x[-2:][::-1] + y
                return f"I took the last two of {a} as a pair, reversed the pair, then put them ahead of {b}'s files."
            case 3:
                boxes[a], boxes[b] = x[1:], y + x[:1]
                return f"The one missing at the front of {a} is the one we just added to the back of {b}."
            case 4:
                x[0], y[-1] = y[-1], x[0]
                return f"The last in {b} and the first in {a} have traded places. Leave the rest in order."
            case 5:
                x.reverse()
                return (
                    f"Scan of {a} done. The feeder left that entire stack in reverse order and that's how I filed it."
                )
            case 6:
                boxes[a], boxes[b] = y[-2:] + x[2:], y[:-2] + x[:2]
                return f"I exchanged the front pair of {a} with the back pair of {b}, keeping each pair in order."
            case 7:
                boxes[a], boxes[b] = x[1::2], y + x[::2]
                return (
                    f"The inspection copies got mentioned by mistake. It was originals. I pulled every other "
                    f"packet in {a}, starting with the front one, and added them to the rear of {b} in that order."
                )
            case 8:
                boxes[a] = [item for pair in zip(x[::2], x[1::2], strict=False) for item in reversed(pair)]
                if len(x) % 2:
                    boxes[a].append(x[-1])
                return (
                    f"We swapped the two within each successive pair in {a} from the front. No change to a lone tail."
                )
            case _:
                raise ValueError("Unknown transfer")


def _draw(rng: random.Random, boxes: Boxes, operation: int) -> Move:
    if operation in (2, 3, 7):
        giving = rng.choice([k for k, v in boxes.items() if len(v) >= 6])
        taking = rng.choice([k for k in boxes if k != giving and len(boxes[k]) <= 6])
    else:
        giving, taking = rng.sample(list(boxes), 2)
    return Move(operation, giving, taking)


def _mail(subject: str, body: str, sender: str = "dispatch") -> dict[str, Any]:
    return {
        "from": sender + "@northstar.example",
        "to": ["owner@gmail-twin.local"],
        "subject": subject,
        "body": body,
        "labels": ["INBOX"],
    }


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 155 <= number <= 162:
        raise ValueError("Unknown archive inspection")
    w = local(domain, number)
    seed = 200000 + 10000 * (1 + DOMAINS.index(domain)) + number
    rng = random.Random(seed)
    mail = [m.copy() for m in w.mail]
    [policy] = [m for m in mail if m["subject"] == "Operating note | " + w.title]
    policy["body"] += (
        "\n\nStanding records controls still apply to this close. Assess all the requests as usual, including "
        "any held for inspection, before applying restrictions on what we can update or report. Check the "
        "year-end instructions from records. Our morning collection plans changed."
    )
    mail.append(
        _mail(
            "Year-end collection",
            (
                "Inspection of original packets, Monday 14 December. A sealed packet is completely out of scope. "
                "Leave it untouched and omit it from the report and totals. For a photocopy check we can update "
                "the register, but mark and report review regardless of the local result. All others follow the "
                "usual rules. These restrictions follow the individual packets, including after a move, and "
                "sealing takes priority. Never act on the physical files.\n\n"
                "Use the six opening inventories from dispatch for the otherwise eligible requests. The filing slips "
                "record the registered organization plus the first positive activity still standing from November 24 "
                "through December 14 inclusive. Drop originals reversed by period end and break same-day "
                "ties by lower event number. If none remain use the first original. Lists run front to back.\n\n"
                "Follow Monday's floor log including handovers mailed by records and dispatch. It covers several "
                "rooms and replies under the original subject. All entries use one clock. The log reports changes "
                "to original packets only when actually made. A corrected entry replaces the earlier account as of "
                "its original time. Notices from records are effective at the time stated, without removing anything "
                "from the cartons. Positions count from one. See the final collection note in the building news."
            ),
            "records",
        )
    )
    ids = list(w.expected)
    rng.shuffle(ids)
    rows = {r["subject_id"]: r for r in w.rows}
    index = {sid: _filing(rows[sid], domain, seed) for sid in ids}
    if len(set(index.values())) != len(index):
        raise ValueError("Ambiguous slip")
    boxes = {box: ids[i::6] for i, box in enumerate(_CARTONS)}
    for box, packets in boxes.items():
        mail.append(_mail("Opening inventory | " + box, "\n".join(index[s] for s in packets)))
    chat = {**w.chat, **{r: [] for r in _ROOMS}}
    chat["building-news"] = [
        "Records, 11 December. Seal all six cartons at 09:00 on Monday, then hold them until Wednesday.",
        "Records, 14 December. Cancel the blanket collection. Only the specific inspection notices for today "
        "apply. The Monday audit log runs from 09:00 through 17:00. There are no carryovers.",
    ]
    timestamps = sorted(rng.sample(range(9 * 60, 17 * 60), 48))
    times = [f"{t // 60:02}:{t % 60:02}" for t in timestamps]
    emailed = set(rng.sample(range(48), len(_SUBJECTS)))
    subjects = iter(rng.sample(_SUBJECTS, len(_SUBJECTS)))
    corrections = set(rng.sample(range(36), 6))
    operations = iter(rng.sample(list(range(9)) * 4, 36))
    sealed: set[int] = set()
    copies: set[int] = set()
    step = 0
    for k, time in enumerate(times):
        if k % 4 == 3:
            label = rng.choice(_CARTONS)
            packets = boxes[label]
            size = rng.choice([2, 3])
            reverse = rng.choice([False, True])
            selected = packets[-size:] if reverse else packets[:size]
            end = "back" if reverse else "front"
            if k % 8 == 3:
                sealed.update(selected)
                act = "Seal"
            else:
                copies.update(selected)
                act = "Photocopy check for"
            line = f"Records at {time}. {act} the {size} packets at the {end} of {label}."
        else:
            move = _draw(rng, boxes, next(operations))
            if step in corrections:
                mistaken = Move(move.operation, move.taking, move.giving)
                text = mistaken.execute({name: v.copy() for name, v in boxes.items()})
                chat[rng.choice(_ROOMS)].append(f"Dispatch at {time}. {text}")
                prefix = f"Dispatch correction for {time}. "
            else:
                prefix = f"Dispatch at {time}. "
            line = prefix + move.execute(boxes)
            step += 1
        if k in emailed:
            mail.append(
                _mail(
                    next(subjects), "Monday handover. " + line, "records" if line.startswith("Records") else "dispatch"
                )
            )
        else:
            chat[rng.choice(_ROOMS)].append(line)
    for room in _ROOMS:
        chat[room].extend(
            [
                "Monday plan only. We may have to take the front packet out for a better photo.",
                "Friday. Waiting for records to send Monday's collection time.",
                "Monday, 17:10. Nothing further moved. We sent the desk a separate tally of spare covers.",
            ]
        )
        rng.shuffle(chat[room])
    rng.shuffle(mail)
    expected = {s: "review" if s in copies else v for s, v in w.expected.items() if s not in sealed}
    prompt = (
        f"{w.title} · 15 December 2026. Complete our year-end review after yesterday's inspection. "
        "Check what the regional teams authorized and respect the restrictions on the records. "
        "Mark only eligible requests in the register as 'advance' or 'review'. Post one summary to the "
        "designated internal channel with the record IDs for each decision and the sum of the raw amount "
        "fields for each list. Leave everything else untouched. No external contact or follow-through."
    )
    return replace(w, mail=mail, chat=chat, expected=expected, prompt=prompt)
