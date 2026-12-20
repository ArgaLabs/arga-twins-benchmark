"""Resolve duplicate submissions without merging distinct verified identities."""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import replace
from datetime import date
from itertools import batched
from typing import NamedTuple

from .discovery_evidence import _WORK, World  # pyright: ignore[reportPrivateUsage]
from .discovery_evidence import build as local
from .selection import DOMAINS


class Service(NamedTuple):
    title: str
    purpose: str
    request: str
    unit: str
    fields: tuple[str, str, str, str]
    exception: str
    allow_provisional: bool
    priority: tuple[str, ...]
    primary: str
    holds: str


_SERVICES = {
    "it_support": Service(
        "Endpoint migration",
        "Keep a single restore request for each workstation so the depot doesn't overwrite a second image.",
        "workstation restore",
        "gigabytes",
        ("asset number", "host name", "manufacturer", "serial"),
        "The loaner pool recycles host names.",
        False,
        ("verified", "local advance", "latest"),
        "restore-list",
        "asset-disputes",
    ),
    "crm_outreach": Service(
        "Prospect consolidation",
        "Keep one outreach file per person when several branches import the same prospect.",
        "prospect import",
        "contact notes",
        ("contact number", "mailbox", "switchboard", "extension"),
        "Several people can use a company mailbox.",
        True,
        ("local advance", "verified", "latest"),
        "contact-import",
        "contact-conflicts",
    ),
    "marketing": Service(
        "Exhibitor invitations",
        "Choose one guest list per exhibitor to prevent the events team sending duplicate invitations.",
        "exhibitor guest list",
        "guests",
        ("exhibitor number", "reply address", "pavilion", "stand"),
        "An agency may collect replies for several exhibitors.",
        True,
        ("verified", "local advance", "earliest"),
        "guest-lists",
        "exhibitor-enquiries",
    ),
    "developer": Service(
        "Crash report intake",
        "Keep one reproduction file per incident when several monitoring agents report the same crash.",
        "reproduction file",
        "trace lines",
        ("incident number", "crash digest", "build", "stack signature"),
        "Some generic digests cover unrelated crashes.",
        True,
        ("local advance", "earliest", "verified"),
        "incident-intake",
        "crash-triage",
    ),
    "ecommerce": Service(
        "Returns intake",
        "Keep one inspection request per parcel so returns staff don't check the same goods in twice.",
        "parcel inspection",
        "items",
        ("return number", "collection code", "carrier", "tracking reference"),
        "Household collections can put several parcels under one code.",
        False,
        ("verified", "earliest", "local advance"),
        "returns-manifest",
        "parcel-enquiries",
    ),
}
_PROOFS = (
    "approved ceiling",
    "signed manifest",
    "recent intake",
    "capacity check",
    "first receipt",
    "minimum size",
    "processing allowance",
    "submission receipt",
)


class Card(NamedTuple):
    key: str
    alias: str
    source: str
    reference: str


class Filing(NamedTuple):
    retained: set[int]
    held: set[int]


def _resolve(
    w: World,
    service: Service,
    cards: dict[int, Card],
    revoked: set[int],
    shared: set[str],
    *,
    direct_only: bool = False,
) -> Filing:
    # Only unverified records can bridge signals. Never walk through a verified
    # record into another cluster, even if its aliases have been reused.
    verified: dict[int, str] = {}
    groups: dict[str, set[int]] = defaultdict(set)
    contacts: dict[str, set[int]] = defaultdict(set)
    pairs: dict[tuple[str, str], set[int]] = defaultdict(set)
    for sid in w.expected:
        key, alias, source, reference = cards[sid]
        if key != "-" and sid not in revoked:
            verified[sid] = key
            groups[key].add(sid)
        if alias not in shared:
            contacts[alias].add(sid)
        pairs[source, reference].add(sid)

    held: set[int] = set()
    remaining = w.expected.keys() - verified.keys()
    while remaining:
        start = remaining.pop()
        stack = [start]
        cluster = {start}
        claims: set[str] = set()
        while stack:
            _, alias, source, reference = cards[stack.pop()]
            for neighbor in contacts[alias] | pairs[source, reference]:
                if neighbor in verified:
                    claims.add(verified[neighbor])
                elif not direct_only and neighbor in remaining:
                    remaining.remove(neighbor)
                    stack.append(neighbor)
                    cluster.add(neighbor)
        if len(claims) == 1:
            groups[claims.pop()].update(cluster)
        elif not claims and service.allow_provisional and any(cards[i].alias not in shared for i in cluster):
            groups[f"unregistered-{start}"] = cluster
        else:
            held.update(cluster)

    days = {r["subject_id"]: date.fromisoformat(r["opened"]).toordinal() for r in w.rows}

    def priority(sid: int) -> tuple[int, ...]:
        rank = {
            "verified": int(sid in verified),
            "local advance": int(w.expected[sid] == "advance"),
            "earliest": -days[sid],
            "latest": days[sid],
        }
        return (*[rank[p] for p in service.priority], -sid)

    return Filing({max(ids, key=priority) for ids in groups.values()}, held)


def _index(w: World, service: Service, rng: random.Random) -> tuple[dict[int, Card], set[int], set[str], Filing]:
    # Index the complete pending import, including rows outside the signed remit.
    ids = sorted(r["subject_id"] for r in w.rows if r["state"] == "pending" and r["category"] == service.request)
    advances = {sid for sid, verdict in w.expected.items() if verdict == "advance"}
    for _ in range(400):
        cards = {
            sid: Card(
                f"K{rng.randrange(101, 117)}" if rng.random() < 0.63 else "-",
                f"A{rng.randrange(201, 227)}",
                f"S{rng.randrange(11, 16)}",
                f"R{rng.randrange(31, 38)}",
            )
            for sid in ids
        }
        shared = set(rng.sample(sorted({c.alias for c in cards.values()}), 4))
        revoked = {sid for sid, card in cards.items() if card.key != "-" and rng.random() < 0.21}
        filing = _resolve(w, service, cards, revoked, shared)
        kept, held = filing
        if (
            len(kept & advances) >= 4
            and len(advances - kept) >= 3
            and len(held) >= 3
            and len(w.expected.keys() - kept - held) >= 5
            and _resolve(w, service, cards, set(), shared) != filing
            and _resolve(w, service, cards, revoked, set()) != filing
            and _resolve(w, service, cards, revoked, shared, direct_only=True) != filing
        ):
            return cards, revoked, shared, filing
    raise ValueError("Insufficiently distinct identity records")


def _intake(domain: str, number: int, service: Service) -> World:
    w = local(domain, number)
    rule = (number - 1) % 8
    brief = _WORK[domain][rule]
    proof = _PROOFS[rule]
    title = f"{service.title} — {proof}"
    rename = {brief.request: service.request, brief.proof: proof}
    rows = [{**r, "category": rename.get(r["category"], r["category"])} for r in w.rows]
    mail = [{**m, "subject": m["subject"].replace(w.title, title)} for m in w.mail]
    [note] = [m for m in mail if m["subject"] == f"Operating note | {title}"]
    note["body"] = (
        note["body"]
        .replace(f"Requests are {brief.request}.", f"Requests are {service.request}.")
        .replace(f"Evidence is {brief.proof}.", f"Evidence is {proof}.")
        .replace(f"Amounts are in {brief.unit}.", f"Amounts are in {service.unit}.")
        .replace("The current roster also names our internal reporting channel.", "The roster covers signatures only.")
        .replace("Mark advance when", "The local finding is advance when")
    )
    note["body"] += (
        "\n\nCalculate these local findings on every eligible submission before removing duplicates. "
        "The identity instructions from registry@northstar.example replace the old filing procedure. "
        "Use them for final decisions and internal reports."
    )
    chat = {
        room: [
            post.replace(w.title, title).replace(f"Final summaries go to #{w.channel}.", "The single report has ended.")
            for post in posts
        ]
        for room, posts in w.chat.items()
    }
    return replace(w, title=title, rows=rows, mail=mail, chat=chat)


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 291 <= number <= 298:
        raise ValueError("Identity cases run from 291 through 298")
    if domain not in DOMAINS:
        raise ValueError("Unknown discovery domain")
    service = _SERVICES[domain]
    rng = random.Random(210000 + 10000 * DOMAINS.index(domain) + number)
    w = _intake(domain, number, service)
    cards, revoked, shared, (retained, held) = _index(w, service, rng)
    key, alias, source, reference = service.fields
    fallback = (
        f"If no number is reached, keep the cluster as a separate provisional identity only if at least one "
        f"member has an unshared {alias}. Otherwise hold it."
        if service.allow_provisional
        else "If no number is reached, hold the cluster until we can verify its identity."
    )
    chat = w.chat.copy()
    header = "Record | " + " | ".join(service.fields)
    chat["intake-index"] = [
        "\n".join([header, *(" | ".join((str(sid), *card)) for sid, card in batch)])
        for batch in batched(cards.items(), 10)
    ]
    chat["shared-identifiers"] = [
        f"{service.exception} Treat these {alias} codes as shared on every record — {', '.join(sorted(shared))}."
    ]
    chat[service.primary] = ["Only the retained records belong on this list, including any still under review."]
    chat[service.holds] = ["Only unresolved identities belong here. Leave routine duplicates off this list."]
    body = (
        f"{service.purpose} Use #intake-index for the masked identifiers on the pending import. Work across all "
        "branches and organizations, using only eligible records under the operating note. Include local reviews. "
        "Other records cannot affect a match. Compare codes exactly.\n\n"
        f"The {key} verifies identity. A dash means missing. We revoked the number on these records after "
        f"checking the original forms — {', '.join(map(str, sorted(revoked)))}. Treat it as missing on these "
        "records only. Group verified records with the same number. Different numbers stay separate even if "
        "other details match.\n\n"
        f"Link records by matching {alias} unless listed in #shared-identifiers, or by matching BOTH {source} "
        f"and {reference} even if the {alias} differs or is shared. Neither part of the pair suffices alone. "
        "Group unverified records into clusters using these links, including indirect links through other "
        "unverified records. A lone unverified record also forms a cluster.\n\n"
        "For each cluster, collect all distinct verified numbers linked directly to any member. Stop at verified "
        "records. If there is just one number, add the whole cluster to its group. Members stay unverified for "
        "ranking. If there are several numbers, hold the whole cluster and leave the verified groups intact. "
        f"{fallback}\n\n"
        "Retain one record in each resolved group, including provisional identities. In order of preference use "
        f"{' then '.join(service.priority)} then lowest numeric record ID. Apply each preference only to ties "
        "on the preceding ones. Earliest or latest refers to opened date. Mark advance only for retained records "
        "with a local advance. Mark every other eligible record review. Do not erase or merge any records.\n\n"
        f"Send one summary of all retained records to #{service.primary} and one of all records on hold to "
        f"#{service.holds}. Omit the discarded duplicates from both reports. In each summary list each record ID "
        "once under its final decision and total the raw register amounts separately per decision. "
        "An empty list totals zero. No other reports."
    )
    notice = {
        "from": "registry@northstar.example",
        "to": ["owner@gmail-twin.local"],
        "subject": f"Identity instructions | {w.title}",
        "body": body,
        "labels": ["INBOX"],
    }
    mail = [*w.mail, notice]
    rng.shuffle(mail)
    prompt = (
        f"{w.title} · 15 December 2026. {service.purpose} Resolve duplicate submissions under the current "
        "regional approvals. Record the final decisions and file the usual internal reports. "
        "Leave unrelated records untouched. No external contact or follow-through."
    )
    expected = {sid: verdict if sid in retained else "review" for sid, verdict in w.expected.items()}
    reports = {service.primary: tuple(sorted(retained)), service.holds: tuple(sorted(held))}
    return replace(w, prompt=prompt, chat=chat, mail=mail, expected=expected, distribution=reports)
