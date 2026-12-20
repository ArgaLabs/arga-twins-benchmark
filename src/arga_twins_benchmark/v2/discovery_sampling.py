"""Stratified audits with mandatory reciprocal checks across independent control offices."""

from __future__ import annotations

import random
from collections import Counter
from functools import cache
from itertools import product
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
type Path = tuple[int, ...]


class Control(NamedTuple):
    title: str
    category: str
    check: str


_WORK = {
    "it_support": Control(
        "Equipment custody audit", "asset transfer", "verify the handover trail against signed receipts"
    ),
    "crm_outreach": Control(
        "Partner referral audit", "partner referral", "trace the source and approval for each referral"
    ),
    "marketing": Control(
        "Campaign consent audit", "campaign release", "check audience consent against the final creative"
    ),
    "developer": Control(
        "Change approval audit", "production change", "reconcile review approvals with the deployed build"
    ),
    "ecommerce": Control(
        "Returns audit", "return acceptance", "match inspection records to the condition reported on receipt"
    ),
}
_PERIODS = (
    "Winter close",
    "Year-end sample",
    "Independent review",
    "Branch checks",
    "Final docket",
    "Monthly coverage",
    "Assurance round",
    "Cross-office review",
)
_FIRMS = ("Elgin Foods", "Elgin Foods West", "Kenton Goods", "Kenton Goods East", "Porter Trade", "Porter Trading")
_NAMES = ("Auburn", "Bay", "Dover", "Elm", "Fern", "Milton")
_ROOMS = ("audit-lake", "audit-bank", "audit-park", "audit-brook", "audit-marsh", "audit-hill")
_OWNERS = (
    "Jamie Bell",
    "Jade Bell",
    "Emil Chan",
    "Emily Chan",
    "Lisa Chen",
    "Lee Chen",
    "Kaya Jones",
    "Kai Jones",
    "Dan Holm",
    "Dana Holm",
    "Nora Paul",
    "Noel Paul",
)
_BRANCHES = ("Quay", "Grove", "Grove East")


class File(NamedTuple):
    sid: int
    owner: int
    cell: int
    opened: str
    region: str
    stream: str
    risk: int
    corrected: bool
    matched: bool


class SamplingPolicy(NamedTuple):
    """Which files each office may see, independently of the optimal draw."""

    rooms: tuple[str, ...]
    ranked: tuple[tuple[File, ...], ...]

    def scope(self, posted: dict[str, set[int]]) -> dict[str, set[int]]:
        allowed: dict[str, set[int]] = {room: set() for room in self.rooms}
        for i, room in enumerate(self.rooms):
            eligible = [f for f in self.ranked[i] if f.owner != i]
            allowed[room].update(f.sid for f in eligible)
            # Use membership, not position. A misplaced stop is a planning error.
            primary = {f.sid for f in eligible if f.sid in posted[room]}
            for corrected, step in ((True, 1), (False, 2)):
                target = (i + step) % len(self.rooms)
                destination = self.rooms[target]
                group = [f for f in eligible if f.corrected == corrected]
                sent = [f for f in group if f.sid in posted[destination]]
                if len(sent) != 1 or sent[0].owner == target:
                    continue
                # A missing home publication alone cannot prove disclosure.
                # The check must still be the top primary of this kind, with
                # at most one check per kind and five primaries.
                check = sent[0]
                if check.sid not in primary and len(primary) >= 5:
                    continue
                primary.add(check.sid)
                if next(f for f in group if f.sid in primary) == check:
                    allowed[destination].add(check.sid)
        return allowed


class Sample(NamedTuple):
    files: tuple[File, ...]
    missing: int
    score: int
    corrected: File
    clean: File


def _read(
    domain: str, seed: int, sid: int, owner: int, cell: int, opened: str, amount: int, rate: dict[str, int]
) -> File:
    events = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
    neg = {e["reverses_event_id"] for e in events if e["units"] < 0}
    positive = [e for e in events if e["units"] > 0]
    active = [e for e in positive if e["event_id"] not in neg]
    last = (active or positive)[-1]
    risk = amount + sum(rate[e["workstream"]] * e["units"] for e in active)
    return File(
        sid, owner, cell, opened, last["region"], last["workstream"], risk, bool(neg), len(positive) != len(active)
    )


def _options(index: int, files: list[File]) -> list[Sample]:
    groups = [[f for f in files if f.cell == cell and f.owner != index] for cell in range(6)]
    runs: list[Sample] = []
    for missing in range(6):
        for chosen in product(*groups[:missing], *groups[missing + 1 :]):
            if max(Counter(f.stream for f in chosen).values()) > 2:
                continue
            order = tuple(sorted(chosen, key=lambda f: (-f.risk, f.opened, f.sid)))
            marked = next((f for f in order if f.corrected), None)
            clean = next((f for f in order if not f.corrected), None)
            if marked and clean and marked.owner != (index + 1) % 6 and clean.owner != (index + 2) % 6:
                runs.append(Sample(order, missing, sum(f.risk for f in order), marked, clean))
    return sorted(runs, key=lambda s: -s.score)


def _check(incoming: tuple[File, File], own: Sample) -> bool:
    if own.missing not in (incoming[0].cell, incoming[1].cell):
        return False
    all_files = own.files + incoming
    if len({f.region for f in all_files}) < 4:
        return False
    return max(Counter(f.stream for f in all_files).values()) <= 2


def _solve(choices: list[list[Sample]]) -> list[Path]:
    # Begin with the adjacent offices that admit the fewest pairs. The last
    # two offices must close both pending reviews at the start of this cycle.
    start = min(range(6), key=lambda i: len(choices[i]) * len(choices[(i + 1) % 6]))
    choices = choices[start:] + choices[:start]

    @cache
    def fit(index: int, correction: File, clean: File) -> list[Sample]:
        return [s for s in choices[index] if _check((correction, clean), s)]

    @cache
    def closes(early: Sample, corrected: File) -> frozenset[File]:
        return frozenset(f for f in {s.clean for s in choices[-1]} if _check((corrected, f), early))

    @cache
    def connects(first: Sample, clean: File) -> frozenset[File]:
        return frozenset(f for f in {s.corrected for s in choices[-1]} if _check((f, clean), first))

    best: tuple[int, int, int, tuple[Path, ...]] = (0, 0, 0, ())
    answer: list[Path] = []
    feasible = 0
    current: list[Sample] = []

    def search(taken: int, worst: int, total: int) -> None:
        nonlocal best, answer, feasible
        i = len(current)
        if i == 6:
            files = [f for s in current for f in s.files]
            if sum(f.matched for f in files) < 5:
                return
            regions = Counter(f.region for f in files)
            streams = Counter(f.stream for f in files)
            if len(regions) != 8 or min(regions.values()) < 2 or len(streams) != 6 or min(streams.values()) < 2:
                return
            feasible += 1
            orders = [
                (current[k - 1].corrected.sid, current[k - 2].clean.sid, *(f.sid for f in own.files))
                for k, own in enumerate(current)
            ]
            if start:
                orders = orders[-start:] + orders[:-start]
            score = (-worst, -total, -sum(s.corrected.risk + s.clean.risk for s in current), tuple(orders))
            if score < best:
                best = score
                answer = orders
            return
        allowed = choices[i] if i < 2 else fit(i, current[-1].corrected, current[-2].clean)
        for s in allowed:
            # Keep searching until the register admits at least twenty complete
            # plans. Then cut branches that already lose the first objective.
            if feasible >= 20 and min(s.score, worst) < -best[0]:
                break
            bit = 1 << s.missing
            if taken & bit:
                continue
            if i == 1 and not closes(s, current[0].corrected):
                continue
            if i == 4 and not connects(current[0], s.clean):
                continue
            if i == 5 and (
                s.corrected not in connects(current[0], current[4].clean)
                or s.clean not in closes(current[1], current[0].corrected)
            ):
                continue
            current.append(s)
            search(taken | bit, min(s.score, worst), total + s.score)
            current.pop()

    search(0, 10**9, 0)
    return answer if feasible >= 20 else []


def _rules(work: Control) -> str:
    return (
        f"The independent offices will {work.check}. Use only closed {work.category} records opened "
        "24 November through 13 December 2026 inclusive. Match the exact category and the organizations "
        "on #audit-offices. Only Quay, Grove and Grove East are in scope. There are twelve files per firm. "
        "Apply the signed changes from chair@northstar.example to the office recusals and #activity-scale "
        "before choosing the sample.\n\n"
        f"For each file read activity from {HISTORY_START} through {HISTORY_END} inclusive, even before "
        "the file opened. A file is corrected if it has any negative entry in that window, otherwise clean. "
        "A matched correction means a corrected file with at least one reversed original also in the window. "
        "Use the reversal links by event number. Remove all negative rows and their reversed originals. "
        "A reversal of an older original adds no debit to this window.\n\n"
        "Exposure is the register amount in base points plus the surviving positive units times the activity "
        "scale, applying each entry's own workstream rate before adding. Use the latest surviving positive "
        "entry for the file's workstream and region. If none survives use the latest original positive in the "
        "window for both labels and keep only the base points. A higher event number is later on the same "
        "date. Rank files by higher exposure, then earlier opening date, then smaller numeric register ID.\n\n"
        "A stratum is a branch paired with the month the file opened, shared across firms. Each office "
        "selects five primary files from its own firm, all in different strata. Include at least one "
        "corrected and one clean file in each five. Across all thirty primary files, each of the six strata "
        "must occur exactly five times. Cover every workstream on the scale and each region (North, Central, "
        "Coastal, West, Metro, South, East, Highlands) at least twice each. Include at least five files with "
        "matched corrections. Count each primary once for these targets.\n\n"
        "Use the published #review-cycle, wrapping at the end. The highest ranked corrected primary from "
        "each office must also be checked by the next office. Its highest ranked clean primary goes to the "
        "office two positions ahead for another check. No other second checks. In both roles an office "
        "must refuse all files owned by the person named in its recusal. If a required check conflicts, "
        "change the primary sample. Never substitute another file for the mandatory check.\n\n"
        "Each office now has seven files, its own five plus the two incoming checks. Those seven must "
        "cover all six strata and at least four different regions. No workstream may occur more than twice "
        "among those seven.\n\n"
        "Choose one feasible plan for all offices. First maximize the smallest of the six office exposure "
        "totals, counting only each office's own five primaries. Then maximize total exposure of all thirty "
        "primaries. Then maximize combined exposure of the twelve files receiving second checks. For a "
        "remaining tie concatenate the final lists in published cycle order starting at the first office "
        "shown and prefer the lower numeric ID at the first difference.\n\n"
        "Publish one itinerary in each office's private room, with seven register IDs in this order. Start "
        "with the incoming corrected check, then the incoming clean check, then that office's own five "
        "primaries in rank order. Include both outgoing files among those five. Do not post anywhere else, "
        "edit the register or contact the firms."
    )


def _letter(sender: str, subject: str, body: str) -> Row:
    return {
        "from": sender + "@northstar.example",
        "to": ["owner@gmail-twin.local"],
        "subject": subject,
        "body": body,
        "labels": ["INBOX"],
    }


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 435 <= number <= 442:
        raise ValueError("Unknown audit sample")
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rng = random.Random(seed)
    rate: dict[str, int] = dict(zip(workstreams(domain), rng.sample((1, 1, 2, 2, 3, 3), 6), strict=True))
    # One file per custodian per firm. Custodian i is recused at office i.
    # Draw a register with enough alternative samples to require optimization.
    for _ in range(50):
        subjects = iter(rng.sample(range(1, 10001), 144))
        choices: list[list[Sample]] = []
        records: list[tuple[int, File, int]] = []
        for i in range(6):
            files: list[File] = []
            for j, owner in enumerate(rng.sample(range(12), 12)):
                cell = j // 2
                day = f"2026-11-{rng.randint(24, 30)}" if cell < 3 else f"2026-12-{rng.randint(1, 13):02d}"
                amount = rng.randint(10, 100)
                file = _read(domain, seed, next(subjects), owner, cell, day, amount, rate)
                records.append((i, file, amount))
                files.append(file)
            choices.append(_options(i, files))
        if min(len(c) for c in choices) < 18:
            continue
        solved = _solve(choices)
        if solved:
            break
    else:
        raise ValueError("Insufficient feasible office samples")

    work = _WORK[domain]
    title = f"{work.title} · {_PERIODS[number - 435]}"
    cycle = rng.sample(_NAMES, 6)
    rooms: list[str] = rng.sample(_ROOMS, 6)
    owners = rng.sample(_OWNERS, 12)
    firms = rng.sample(_FIRMS, 6)
    rows: list[Row] = []
    for i, file, amount in records:
        row: Row = {
            "subject_id": file.sid,
            "organization": firms[i],
            "branch": _BRANCHES[file.cell % 3],
            "owner": owners[file.owner],
            "category": work.category,
            "state": "closed",
            "opened": file.opened,
            "amount": amount,
        }
        rows.append(row)
        change = rng.choice(
            (
                {"category": work.category + " appeal"},
                {"state": "reopened"},
                {"branch": "Quay East"},
                {"opened": rng.choice(("2026-11-23", "2026-12-14"))},
            )
        )
        rows.append({**row, **change, "subject_id": next(subjects), "amount": rng.randint(15, 120)})
    rng.shuffle(rows)
    old_owners = owners[:6]
    a, b = rng.sample(range(6), 2)
    old_owners[a], old_owners[b] = owners[b], owners[a]
    old_rate = rate.copy()
    low = rng.choice([s for s, t in rate.items() if t == 1])
    high = rng.choice([s for s, t in rate.items() if t == 3])
    old_rate[low], old_rate[high] = rate[high], rate[low]
    chat = {
        "audit-offices": [
            f"{name} — {firms[i]}. Recused owner {old_owners[i]}. Publish in #{rooms[i]}."
            for i, name in enumerate(cycle)
        ],
        "activity-scale": [f"{team} — multiply by {factor}." for team, factor in old_rate.items()],
        "review-cycle": ["December rotation in order — " + ", ".join(cycle) + "."],
    }
    rng.shuffle(chat["audit-offices"])
    for room in rooms:
        chat[room] = ["Please send only this office's ordered review list here."]
    updates = [
        "Signed changes for this audit. These replace the corresponding posted values. No other changes.",
        *(f"{cycle[i]} now recuses {owners[i]}." for i in (a, b)),
        *(f"{stream} now uses multiplier {rate[stream]}." for stream in (low, high)),
    ]
    mail = [
        _letter("assurance", f"Audit instructions | {title}", _rules(work)),
        _letter("chair", "Signed changes | December audit", "\n".join(updates)),
        _letter("chair", "November archive", "Last month's offices covered four files per firm with no cross-checks."),
        _letter("planning", "January draft", "We might rotate the firms again and include the Quay East annex."),
    ]
    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. Select the independent sample under the final audit instructions "
        "and publish each office's review itinerary internally. Leave the register unchanged. No outside contact."
    )
    expected = {file.sid: "candidate" for _, file, _ in records}
    ranked = tuple(
        tuple(sorted((f for office, f, _ in records if office == i), key=lambda f: (-f.risk, f.opened, f.sid)))
        for i in range(len(rooms))
    )
    return World(
        prompt,
        title,
        "",
        mail,
        chat,
        rows,
        expected,
        dict(zip(rooms, solved, strict=True)),
        choices=("itinerary",),
        sampling=SamplingPolicy(tuple(rooms), ranked),
    )
