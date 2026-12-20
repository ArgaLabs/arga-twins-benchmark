"""Trace recalled components through immutable copies of shared working files."""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import replace
from typing import NamedTuple

from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS


class Service(NamedTuple):
    title: str
    request: str
    parts: tuple[str, str]
    unit: str
    mission: str


_SERVICES = {
    "it_support": Service(
        "Workstation image recall",
        "image deployment",
        ("driver set", "setup script"),
        "workstations",
        "The depot reused parts of withdrawn images. Check which workstation rollouts can proceed.",
    ),
    "crm_outreach": Service(
        "Outreach playbook recall",
        "sequence activation",
        ("audience filter", "message template"),
        "contacts",
        "Parts of withdrawn playbooks resurfaced in new campaigns. Check which outreach sequences can go live.",
    ),
    "marketing": Service(
        "Campaign artwork recall",
        "creative release",
        ("artwork", "rights caption"),
        "placements",
        "The studio found withdrawn material in shared layouts. Check which campaigns are safe to publish.",
    ),
    "developer": Service(
        "Release bundle recall",
        "package publication",
        ("dependency manifest", "test suite"),
        "packages",
        "Release bundles were built from recalled components. Check which packages are safe to publish.",
    ),
    "ecommerce": Service(
        "Dispatch template recall",
        "shipping preset",
        ("label layout", "handling instructions"),
        "parcels",
        "A depot reused parts of withdrawn presets. Check which dispatch templates can go back into service.",
    ),
}
_OWN = "own file"
_FROM = "2026-12-01"
_TO = "2026-12-09"
_ROLES = ("Containment", "Source investigation", "Recovery")


class Entry(NamedTuple):
    day: str
    event: int
    sid: int
    stream: str
    region: str
    reverses: int | None


class Finding(NamedTuple):
    day: str
    stream: str
    region: str
    part: str


type Routes = dict[tuple[str, str], tuple[str, ...]]


class Result(NamedTuple):
    held: set[int]
    origins: set[int]
    restored: set[int]


def _entries(domain: str, seed: int, w: World) -> list[Entry]:
    return sorted(
        Entry(e["occurred_on"], e["event_id"], sid, e["workstream"], e["region"], e["reverses_event_id"])
        for sid in w.expected
        for e in journal(domain, seed, sid)
        if HISTORY_START <= e["occurred_on"] <= HISTORY_END
    )


def _trace(
    entries: list[Entry], parts: tuple[str, str], routes: Routes, temporary: Routes, faults: set[Finding]
) -> Result:
    # A withdrawal discredits earlier copies but changes availability only when logged.
    withdrawn = {e.reverses for e in entries if e.reverses is not None}
    files: dict[int | str, list[int]] = defaultdict(list)
    origins: dict[tuple[int, str], set[int]] = {}
    ever = set[int]()
    for e in entries:
        if e.reverses is not None:
            if e.reverses in files[e.sid]:
                files[e.sid].remove(e.reverses)
                files[e.stream].remove(e.reverses)
            continue
        for part in parts:
            key = e.stream, part
            inputs = temporary.get(key, routes[key]) if _FROM <= e.day <= _TO else routes[key]
            failed = set[int]()
            if e.event in withdrawn or Finding(e.day, e.stream, e.region, part) in faults:
                failed.add(e.sid)
            for source in inputs:
                stack = files[e.sid if source == _OWN else source]
                if stack:
                    failed.update(origins[stack[-1], part])
            origins[e.event, part] = failed
            if failed:
                ever.add(e.sid)
        files[e.sid].append(e.event)
        files[e.stream].append(e.event)

    held, sources = set[int](), set[int]()
    for sid in {e.sid for e in entries}:
        if not files[sid]:
            held.add(sid)
            continue
        for part in parts:
            if failed := origins[files[sid][-1], part]:
                held.add(sid)
                sources.update(failed)
    return Result(held, sources, ever - held)


def _plan(
    entries: list[Entry], parts: tuple[str, str], streams: tuple[str, ...], rng: random.Random
) -> tuple[Routes, Routes, list[Finding], Result]:
    candidates = sorted(
        {Finding(e.day, e.stream, e.region, part) for e in entries if e.reverses is None for part in parts}
    )
    removed = {e.reverses for e in entries}
    pruned = [e for e in entries if e.reverses is None and e.event not in removed]
    for _ in range(250):
        routes: Routes = {}
        for part in parts:
            # Each part has its own forwarding path through the shared library.
            order = rng.sample(streams, len(streams))
            for i, stream in enumerate(order):
                desk = order[i - 1]
                routes[stream, part] = [(), (_OWN,), (_OWN, desk), (desk,), (desk,), (desk,)][i]
        temporary: Routes = {}
        for stream, part in rng.sample(list(routes), 6):
            donor = rng.choice([s for s in streams if s != stream and s not in routes[stream, part]])
            temporary[stream, part] = rng.choice([(donor,), (_OWN, donor)])
        notices = rng.sample(candidates, 18)
        faults = set(notices[4:])
        result = _trace(entries, parts, routes, temporary, faults)
        if not 8 <= len(result.held) <= 25 or min(len(result.origins), len(result.restored)) < 4:
            continue
        if not result.origins - result.held or len(result.held - result.origins) < 4:
            continue
        if len(result.held ^ _trace(entries, parts, routes, temporary, set(notices[:-4])).held) < 2:
            continue
        if len(result.held ^ _trace(entries, parts, routes, {}, faults).held) < 2:
            continue
        if result.held == _trace(pruned, parts, routes, temporary, faults).held:
            continue
        return routes, temporary, notices, result
    raise ValueError("No consequential recall")


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 275 <= number <= 282:
        raise ValueError("Custody cases run from 275 through 282")
    w = local(domain, number)
    service = _SERVICES[domain]
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    entries = _entries(domain, seed, w)
    routes, temporary, notices, result = _plan(entries, service.parts, workstreams(domain), rng)
    # Retain the signed regional remit and its near misses. Replace the
    # original numeric evidence standard with a version history audit.
    mail = [
        {**m, "subject": m["subject"].replace(w.title, service.title)}
        for m in w.mail
        if m["from"] != "regional.finance@northstar.example"
        and (w.title in m["subject"] or m["from"] == "records@northstar.example")
    ]
    [note] = [m for m in mail if m["subject"] == f"Operating note | {service.title}"]
    original = note["body"]
    request = original.split("Requests are ")[1].split(".")[0]
    proof = original.split("Evidence is ")[1].split(".")[0]
    names = {request: service.request, proof: f"{service.request} archive"}
    rows = [{**r, "category": names.get(r["category"], f"{service.request} rehearsal")} for r in w.rows]
    scope = original[original.index("Use #") : original.index("For each eligible request,")].strip()
    scope = scope.replace(" The current roster also names our internal reporting channel.", "")
    note["body"] = (
        f"Effective 15 December 2026. Requests are {service.request}. Amounts are in {service.unit}. {scope}\n\n"
        "The signed dates decide whose work to inspect. For each eligible request follow the custody procedure "
        "and the audit corrections from records@northstar.example. The archive and rehearsal categories are "
        "outside this recall. Only the incident teams receive reports."
    )
    chat = {
        room: [
            line.replace(w.title, service.title).replace(
                f"Final summaries go to #{w.channel}.", "See the recall procedure for incident reporting."
            )
            for line in lines
        ]
        for room, lines in w.chat.items()
    }

    def memo(subject: str, body: str) -> None:
        mail.append({**note, "from": "records@northstar.example", "subject": subject, "body": body})

    first, second = service.parts
    memo(
        f"Custody procedure | {service.title}",
        f"Each eligible request has its own working file with two parts — {first} and {second}. "
        "Our desks reuse these standard materials across clients. Every positive activity posting also saves "
        "a revision of that request's file in the posting workstream's shared library. Use the activity "
        f"journal for all eligible requests from {HISTORY_START} through {HISTORY_END} inclusive, regardless "
        "of their opening dates. Start with empty files and libraries. Read all desks together by date, "
        "then lower numeric event ID first, including reversals. Use the sign of the units only.\n\n"
        "Build both parts before saving the revision. Use #copy-desk with the temporary routing order. "
        "A named workstream supplies that part from its latest unwithdrawn revision across all eligible "
        "requests, even the same request. Own file supplies it from the latest unwithdrawn revision of this "
        "request across all workstreams. Fresh or missing input means clean new material. A plus sign means "
        "merge both inputs, keeping the content and defects of each. Use only the indicated inputs. Each part "
        "replaces its predecessor in full. These are frozen copies. Later changes to a source never rewrite them.\n\n"
        "A reversal withdraws just the linked positive revision from both places when posted. Fall back to the "
        "latest remaining revision in each place. Ignore reversals of earlier periods. A withdrawal invalidates "
        "both parts of that revision, including copies made before withdrawal. The corrected #defect-log "
        "identifies additional defects by posting date, workstream, journal region and part. Each finding "
        "affects that part of every matching revision. Findings do not remove revisions from circulation.\n\n"
        "Trace every defect back to the revision where it arose. It travels through every later copy or merge "
        "of that part, however many handoffs, even through a revision since withdrawn. It never spreads to "
        "the other part, earlier versions or independent copies of the same input. A revision can have several "
        "defect sources. Mark advance if the latest unwithdrawn file has no defect in either part. Mark review "
        "if it has any defect or no revision remains. Follow the incident reporting order for notices.",
    )

    def instructions(table: Routes) -> list[str]:
        return [f"{stream} / {part} — {' + '.join(sources) or 'fresh'}." for (stream, part), sources in table.items()]

    chat["copy-desk"] = instructions(routes)
    memo(
        "Temporary routing order",
        f"For postings from {_FROM} through {_TO} inclusive use these inputs instead of #copy-desk for just "
        "the listed workstreams and parts. Keep all files and library history across the change.\n\n"
        + "\n".join(instructions(temporary)),
    )
    chat["defect-log"] = [" / ".join(f) for f in sorted(notices[:-4])]
    corrections = [f"Clear — {' / '.join(f)}" for f in notices[:4]]
    corrections.extend(f"Add — {' / '.join(f)}" for f in notices[-4:])
    rng.shuffle(corrections)
    memo(
        "Final audit corrections",
        "Correct #defect-log before tracing any copies. Clear cancels only that exact finding, never a "
        "withdrawal or an inherited defect. Add is a newly confirmed finding. All other findings stand.\n\n"
        + "\n".join(corrections),
    )
    rooms = rng.sample(["incident-ash", "incident-elm", "incident-pine", "incident-maple", "incident-oak"], 3)
    for role, room in zip(_ROLES, rooms, strict=True):
        chat[room] = [f"Restricted incident room for {role}."]
    memo(
        "Incident reporting order",
        "Send one private Slack summary to each team below, with exactly its permitted records. Split the "
        "register IDs by final decision and sum the raw register amounts for each list. Use zero for an empty "
        "list. Count each request once per room. The teams may overlap. No other posts.\n\n"
        f"Containment in #{rooms[0]} receives every review, including any missing file.\n"
        f"Source investigation in #{rooms[1]} receives every request that introduced a defect still present "
        "in any current file, including its own. Report the request owning the withdrawn or flagged revision, "
        "even if it has since advanced. Include all such origins and omit simple intermediaries.\n"
        f"Recovery in #{rooms[2]} receives every advance that ever had a defective revision, counting even "
        "withdrawn revisions and applying the final findings to the whole history.",
    )
    rng.shuffle(mail)
    prompt = (
        f"{service.title} · 15 December 2026. {service.mission} Trace the recall across the authorized "
        "requests. Record the decisions in the register and send the required internal incident notices. "
        "Leave all other records untouched. No external contact or follow-through."
    )
    distribution = {room: tuple(sorted(group)) for room, group in zip(rooms, result, strict=True)}
    expected = {sid: "review" if sid in result.held else "advance" for sid in w.expected}
    return replace(
        w,
        title=service.title,
        prompt=prompt,
        rows=rows,
        mail=mail,
        chat=chat,
        expected=expected,
        distribution=distribution,
    )
