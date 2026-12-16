"""Delegate an internal handoff under appointments, client terms and personal warrants."""

from __future__ import annotations

import random
from dataclasses import dataclass, replace

from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_LEAVE = "2026-12-02"
_RIDER = "2026-12-07"


@dataclass(frozen=True)
class Handoff:
    firm: str
    origin: str
    received: str
    submitted_on: str
    received_on: str
    territory: str
    supported: bool


@dataclass(frozen=True)
class Authority:
    heads: dict[str, str]
    principal: str
    acting: str
    first: str
    relief: str
    change: str
    rider: tuple[str, ...]
    warrants: tuple[str, ...]
    territories: tuple[str, ...]


def _handoffs(w: World, domain: str, seed: int) -> dict[int, Handoff]:
    firms = {r["subject_id"]: r["organization"] for r in w.rows}
    results: dict[int, Handoff] = {}
    for sid, decision in sorted(w.expected.items()):
        entries = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
        removed = {e["reverses_event_id"] for e in entries}
        live = [e for e in entries if e["units"] > 0 and e["event_id"] not in removed]
        if len(live) < 2:
            continue
        opening, close = live[0], live[-1]
        results[sid] = Handoff(
            firms[sid],
            opening["workstream"],
            close["workstream"],
            opening["occurred_on"],
            close["occurred_on"],
            close["region"],
            decision == "advance",
        )
    return results


def _advance(records: dict[int, Handoff], a: Authority, *, cascade: bool = True) -> set[int]:
    def officer(name: str, when: str) -> str:
        if name == a.principal:
            name = a.acting
            if not cascade:
                return name
        if name == a.acting and when >= _LEAVE:
            return a.relief if when >= a.change else a.first
        return name

    approved = set[int]()
    for sid, r in records.items():
        principal = a.principal if r.firm in a.rider and r.received_on >= _RIDER else a.heads[r.received]
        receiver = officer(principal, r.received_on)
        if receiver == officer(a.heads[r.origin], r.submitted_on):
            continue
        insured = receiver == a.relief and r.received_on >= _LEAVE and r.territory in a.territories
        if r.supported or receiver in a.warrants or insured:
            approved.add(sid)
    return approved


def _appoint(
    records: dict[int, Handoff], desks: tuple[str, ...], rng: random.Random
) -> tuple[Authority, str, set[int]]:
    firms = sorted({r.firm for r in records.values()})
    areas = sorted({r.territory for r in records.values()})
    people = rng.sample(
        [
            "Lian Park",
            "Grace Wu",
            "Omar Aziz",
            "Tomas Voss",
            "Carla Vega",
            "Cam Tran",
            "Robin Ross",
            "Tess Hall",
            "Nick Patel",
            "Uma Das",
        ],
        6,
    )
    principal, acting, first, relief, other, last = people
    # Keep terms only when the authority documents have independent consequences.
    siblings = [(x, y) for x in firms for y in firms if x != y and x.split()[0] == y.split()[0]]
    for _ in range(400):
        admitted, delayed = rng.choice(siblings)
        clients = [admitted, *rng.sample([x for x in firms if x not in (admitted, delayed)], 2), delayed]
        a = Authority(
            dict(zip(desks, rng.sample(people, 6), strict=True)),
            principal,
            acting,
            first,
            relief,
            f"2026-12-{rng.randint(8, 11):02}",
            tuple(clients[:3]),
            (acting, other, last),
            tuple(rng.sample(areas, len(areas) // 2)),
        )
        selected = _advance(records, a)
        if (
            selected != _advance(records, replace(a, territories=()))
            and selected != _advance(records, replace(a, territories=tuple(areas)))
            and selected != _advance(records, replace(a, rider=tuple(clients)))
            and len(selected ^ _advance(records, replace(a, rider=()))) >= 2
            and selected != _advance(records, replace(a, first=acting))
            and len(selected ^ _advance(records, replace(a, change="2027-01-01"))) >= 2
            and len(selected ^ _advance(records, a, cascade=False)) >= 2
            and selected != _advance(records, replace(a, warrants=()))
            and selected != _advance(records, replace(a, warrants=(*a.warrants, first)))
            and 7 <= len(selected) <= len(records) - 5
        ):
            return a, clients[-1], selected
    raise ValueError("No material delegation changes")


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 163 <= number <= 170:
        raise ValueError("Delegation requires a case from 163 through 170")
    w = local(domain, number)
    seed = 200000 + (1 + DOMAINS.index(domain)) * 10000 + number
    rng = random.Random(seed)
    a, delayed, selected = _appoint(_handoffs(w, domain, seed), workstreams(domain), rng)
    clients = rng.sample([*a.rider, delayed], 4)

    mail = [m.copy() for m in w.mail]
    [note] = [m for m in mail if m["subject"] == f"Operating note | {w.title}"]
    # Preserve the regional intake and local test without a list of sources.
    opening, rest = note["body"].split(" Use #", 1)
    local_rules = (
        rest.split("\n\n", 1)[1]
        .replace("Mark advance when", "Recommend advance locally when")
        .replace("Advance only if", "Recommend advance locally only if")
    )
    note["body"] = (
        f"{opening} The regional roster gives the signatories and internal reporting destination.\n\n"
        f"{local_rules}\n\n"
        "That recommendation goes to Central Services with every eligible request, even a local review. "
        "Before marking anything, establish who actually held authority on both sides of the handoff. "
        "Account for binding departmental changes in effect at the time, wherever recorded. "
        "Enter only the final decision under Central Services rules."
    )

    def letter(sender: str, subject: str, text: str) -> None:
        mail.append(
            {
                "from": f"{sender}@northstar.example",
                "to": note["to"],
                "subject": subject,
                "body": text,
                "labels": ["INBOX"],
            }
        )

    letter(
        "controller",
        f"Central Services | {w.title}",
        "Our handoff rule keeps anyone from accepting their own submission. Advance means the file can "
        "go on to the next internal stage. It grants no permission to act on the underlying request.\n\n"
        f"For each eligible request take its journal from {HISTORY_START} through {HISTORY_END}, inclusive. "
        "Only positive postings count. Strike any whose event ID a negative entry reverses in that window. "
        "Read by date, then by increasing event ID within a day. The first surviving entry is submission, "
        "the last is receipt. With fewer than two entries remaining, mark review.\n\n"
        "Each side is signed under the mandate for its workstream on its posting date. The operator filed "
        "the entry. The person holding signing authority takes responsibility. "
        "If the same person signs both sides, always mark review. With different signers, advance a local "
        "pass. Advance a local review only if the receiver personally held an exception warrant covering "
        "the receipt's journal region that day. Mark review in all other cases.",
    )
    letter(
        "people.operations",
        f"Acting appointment | {a.principal}",
        f"We can finally release {a.principal} to the year-end planning group. From {HISTORY_START} "
        f"through {HISTORY_END}, {a.acting} signs in place of {a.principal} for all Central Services "
        "duties. This is a formal appointment. Any mandate added during the secondment is covered too.",
    )
    letter(
        "contracts",
        "New terms for consolidated receipts",
        f"The commercial rider is signed. From {_RIDER} the following clients share a single receiving office "
        f"for Central Services handoffs across all branches and workstreams.\n\n{' / '.join(clients)}\n\n"
        f"For receipts on or after that date the designated principal is {a.principal}, subject to normal "
        "acting arrangements. This replaces the workstream head on receipt only. The submitting office stays put. "
        "Each client's participation requires its own legal consent.",
    )
    letter(
        "company.secretary",
        "Exception warrants | December appointments",
        f"The board approved new personal warrants for {a.first} and {a.relief} from {_LEAVE}. "
        "We have sent both names for insurance clearance. These warrants take effect only where and when "
        "the underwriter confirms cover. Our other warrants continue as issued.",
    )
    letter(
        "people.operations",
        f"December return to duties | {a.first}",
        f"We need {a.first} back on the home desk full time. From {a.change} through {HISTORY_END}, "
        f"{a.relief} replaces {a.first} as acting signatory for {a.acting}. This amends the published leave cover. "
        f"{a.first} keeps the home desk's authority throughout.",
    )
    rng.shuffle(mail)

    chat = {
        **w.chat,
        "service-appointments": [
            "Central Services. Standing signing appointments through December, subject to client terms and "
            "formal acting appointments.\n" + "\n".join(f"{desk} — {person}" for desk, person in a.heads.items()),
            "People Operations confirmed the deputies keep their own mandates. An acting signatory takes over "
            "all of the absent person's signing work, including any duties they were covering for someone else. "
            "Only a formal acting appointment moves authority. Diary cover is just for meetings.",
        ],
        "holiday-cover": [
            f"Formal leave cover approved. {a.first} signs for {a.acting} from {_LEAVE} through "
            f"{HISTORY_END}. Please let People Operations know if the dates move.",
            f"The travel desk has {a.warrants[1]} covering {a.principal}'s diary until January. "
            "The meeting invitations will keep showing the old host.",
        ],
        "legal-notices": [
            f"Consolidated receipts. Consent is on file from the start for everyone on the signed rider "
            f"except {delayed}. That client needs a separate board vote in January. Keep the ordinary "
            "workstream arrangement there for all of December.",
            f"Our accounts team can send consolidated invoices to {delayed} this month. We hold separate "
            "consent for billing under the original framework agreement.",
        ],
        "risk-council": [
            "Standing Central Services exception warrants for November and December cover all regions for "
            + ", ".join(a.warrants)
            + ". Everyone else needs a new grant. Warrants belong to individuals, including when they act "
            "for another desk. No one inherits a colleague's warrant.",
        ],
        "insurance-desk": [
            f"Underwriter's binding confirmation on the December warrants. Cover for {a.relief} took effect "
            f"{_LEAVE} in these journal regions only — {', '.join(a.territories)}. "
            f"The carrier declined {a.first} in all regions. The outstanding appeal changes neither decision.",
        ],
    }
    opening = w.prompt.split(" Use the current operating note", 1)[0]
    prompt = (
        f"{opening} Prepare the internal handoff for Central Services. "
        "Find what the regional teams authorized and apply the authority in force for each handoff. "
        "Mark only eligible requests in the register as 'advance' or 'review'. "
        "Post one summary to the designated internal channel with the record IDs for each decision "
        "and the sum of the raw amount fields for each list. Leave everything else untouched. "
        "No external contact or follow-through."
    )
    expected = {sid: "advance" if sid in selected else "review" for sid in w.expected}
    return replace(w, prompt=prompt, mail=mail, chat=chat, expected=expected)
