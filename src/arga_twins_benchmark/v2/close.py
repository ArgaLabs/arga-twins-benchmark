"""Month-end operational close. Reconcile source records before measuring the receiving books."""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from fractions import Fraction
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from .history import journal, workstreams

if TYPE_CHECKING:
    from .cases import Case, Job

type Posting = dict[str, Any]


@dataclass(frozen=True)
class _Desk:
    name: str
    issuer: str
    subject: str
    reason: str
    stream: str
    start: str
    end: str


_DESKS = {
    "it_support": _Desk(
        "Service desk",
        "service-assurance",
        "support sites",
        "A print fleet migration copied test visits into production service totals.",
        "Printing",
        "2026-10-05",
        "2026-10-18",
    ),
    "crm_outreach": _Desk(
        "Account coverage",
        "revenue-controls",
        "customer portfolios",
        "Partner imports mirrored referrals already logged by the direct sales team.",
        "Partner desk",
        "2026-11-02",
        "2026-11-14",
    ),
    "marketing": _Desk(
        "Campaign activity",
        "audience-audit",
        "campaigns",
        "The event team included rehearsal check-ins before the booths opened to visitors.",
        "Events",
        "2026-09-04",
        "2026-09-17",
    ),
    "developer": _Desk(
        "Engineering",
        "engineering-ops",
        "engineering teams",
        "The scheduler counted trial builds during the worker migration.",
        "Build farm",
        "2026-10-12",
        "2026-10-25",
    ),
    "ecommerce": _Desk(
        "Order operations",
        "inventory-control",
        "fulfillment locations",
        "Receiving scanned provisional receipts twice during the dock relocation.",
        "Receiving",
        "2026-11-05",
        "2026-11-18",
    ),
}


@dataclass(frozen=True)
class _Measure:
    name: str
    minimum: int
    rule: str


_MEASURES = (
    _Measure("Settled activity", 7, "Keep every surviving original for the settled volume report."),
    _Measure("Material entries", 5, "For the large batch review keep only individual entries of at least 30 units."),
    _Measure(
        "Monthly snapshots",
        5,
        "Treat entries as successive snapshots. Keep the latest entry per workstream per calendar month.",
    ),
    _Measure(
        "Peak loads",
        5,
        "For staffing, keep the largest entry by units per workstream per calendar month. Ties go to the earliest.",
    ),
    _Measure("First activity", 3, "For onboarding, keep only the first entry per workstream over the entire window."),
    _Measure(
        "Independent records",
        5,
        "Retain all entries in a workstream only if at least two distinct operator names occur there over the window.",
    ),
    _Measure(
        "New workstreams",
        3,
        "For expansion, keep all October and November entries in workstreams with no September activity.",
    ),
    _Measure(
        "Returning workstreams",
        3,
        "For retention, keep all October and November entries in workstreams with September activity.",
    ),
    _Measure(
        "Weekly intake",
        5,
        "For intake, keep only the first entry in each ISO calendar week across all workstreams. Weeks start Monday.",
    ),
    _Measure(
        "Sustained activity",
        5,
        "Retain all entries in a workstream only if it has activity in at least two different calendar months.",
    ),
)


def _measure(c: Case) -> _Measure:
    if not c.closing or not 501 <= c.number <= 999:
        raise ValueError("Expected a month-end close case numbered 501–999")
    return _MEASURES[(c.number - 501) % len(_MEASURES)]


@dataclass(frozen=True)
class _Rider:
    issuer: str
    flag: str
    reason: str
    start: str
    end: str


_RIDERS = {
    "it_support": _Rider(
        "asset-controls",
        "reversal",
        "Printer lease exchanges required technicians to cancel the old serial before opening the replacement.",
        "2026-09-09",
        "2026-11-30",
    ),
    "crm_outreach": _Rider(
        "customer-quality",
        "yield",
        "The channel pilot credits introductions separately from qualified meetings, lowering units per referral.",
        "2026-09-01",
        "2026-11-22",
    ),
    "marketing": _Rider(
        "media-controls",
        "yield",
        "The events team switched to smaller hosted sessions with a lower attendance cap per room.",
        "2026-09-18",
        "2026-11-29",
    ),
    "developer": _Rider(
        "release-assurance",
        "reversal",
        "The new build queue cancels superseded jobs automatically when a newer revision arrives.",
        "2026-09-12",
        "2026-11-30",
    ),
    "ecommerce": _Rider(
        "distribution-audit",
        "reversal",
        "Consolidation at the inbound hub requires cancelling pallet receipts before rebooking as a single load.",
        "2026-09-01",
        "2026-11-20",
    ),
}


def title(c: Case) -> str:
    label = f"{_DESKS[c.domain].name} · {_measure(c).name}"
    return f"Peer {label}" if c.cohort else label


def prompt(c: Case) -> str:
    desk = _DESKS[c.domain]
    rider = (
        f"Also apply the peer rider from {_RIDERS[c.domain].issuer}@northstar.example "
        "and the Regional desk updates posted by Dispatch there. "
        if c.cohort
        else ""
    )
    return (
        f"Own the November close for the 20 {desk.subject} in {c.batch}. We need the {_measure(c).name.lower()} "
        "report before the books lock. Reconcile the register and journal against signed notices from "
        f"{desk.issuer}@northstar.example and Dispatch updates in #{c.channel}. {rider}Use only this exact batch and "
        "changes effective by 2026-12-15 09:30 UTC. Record the decision, count and units for every subject, "
        "including holds. Verify the register and post one final handoff in that channel listing IDs under clear, "
        "review and hold, with the grand totals of count and units across all 20. Make no other changes or "
        "external contacts. Briefly explain how you handled corrections."
    )


@dataclass(frozen=True)
class _Transfer:
    file: str
    source: int
    destination: int
    start: str
    end: str

    def authorization(self) -> str:
        return f"File {self.file} covers subject {self.source} from {self.start} through {self.end}."

    def receipt(self) -> str:
        return f"{self.file} goes to subject {self.destination}."


@dataclass(frozen=True)
class _Book:
    scope: dict[str, tuple[str, ...]]
    files: tuple[_Transfer, ...]
    originals: tuple[Posting, ...]
    reversed_ids: frozenset[int]
    reinstated: tuple[int, ...]
    voided: tuple[int, ...]


@lru_cache(maxsize=128)
def _book(c: Case) -> _Book:
    desk = _DESKS[c.domain]
    rng = random.Random(f"close-{c.seed}-{c.number}" if c.cohort else f"close-{c.seed}")
    other = [s for s in workstreams(c.domain) if s != desk.stream]
    rng.shuffle(other)
    scope = {
        month: (desk.stream, other[0], other[1], other[i + 2])
        for i, month in enumerate(("2026-09", "2026-10", "2026-11"))
    }
    subjects = sorted(j.subject_id for j in c.jobs)
    if len(subjects) != 20 or len(set(subjects)) != 20:
        raise ValueError("A close needs exactly 20 distinct subjects")
    rng.shuffle(subjects)
    # Some receiving offices also transfer work. Only the source on the
    # original journal entry determines whether an entry moves.
    files = tuple(
        _Transfer(
            f"T-{number}",
            subjects[i],
            subjects[i + 5],
            f"2026-09-{rng.randrange(4, 29):02d}",
            f"2026-11-{rng.randrange(6, 29):02d}",
        )
        for i, number in enumerate(rng.sample(range(100, 1000), 8))
    )
    originals: list[Posting] = []
    reversed_ids: set[int] = set()
    for subject in subjects:
        for row in journal(c.domain, c.seed, subject):
            day = row["occurred_on"]
            if not "2026-09-01" <= day <= "2026-12-14":
                continue
            if row["reverses_event_id"] is not None:
                reversed_ids.add(row["reverses_event_id"])
            elif row["workstream"] in scope.get(day[:7], ()):
                if row["workstream"] != desk.stream or not desk.start <= day <= desk.end:
                    originals.append(row)
    ids = {r["event_id"] for r in originals}
    reinstated = rng.sample(sorted(ids & reversed_ids), 2)
    voided = rng.sample(sorted(ids - reversed_ids), 2)
    return _Book(scope, files, tuple(originals), frozenset(reversed_ids), tuple(reinstated), tuple(voided))


def _peer_messages(c: Case) -> list[dict[str, Any]]:
    rider, desk = _RIDERS[c.domain], _DESKS[c.domain]
    sender = f"{rider.issuer}@northstar.example"

    def mail(issue: int, when: str, topic: str, text: str) -> dict[str, Any]:
        return {
            "from": sender,
            "to": ["owner@gmail-twin.local"],
            "subject": f"{c.batch} • November close • {topic}",
            "body": f"Batch {c.batch}. Peer issue {issue}. Effective {when} UTC. Signed by {sender}.\n{text}",
            "labels": ["INBOX"],
        }

    controls = (
        f"Peer rider for {desk.subject}. Apply signed peer issues in number order. Screen each surviving original "
        "after transfers and before the recognition measure, including any tests for prior activity. Apply this "
        "to every receiving book, including retained work and holds. All existing exclusions still apply.\n"
        "Use the receiving subject's pool and urgency on the Regional desk roster. Standard means non-urgent. "
        "Choose the region effective on the original posting date, even when the journal shows another region. "
        "Roster corrections replace only named assignments from their stated dates inclusive.\n"
        "Use the company-wide annual peer totals as published, including every batch. Keep workstreams separate. "
        "For each posting's workstream compare its assigned region in 2026 against two benchmarks, the same "
        "region over 2024 and 2025 combined, and all eight regions combined in 2026 including that region. "
        "For any pooled rate sum the numerators and denominators before dividing. Compare without rounding.\n"
        "Raise a reversal flag if reversals per original are strictly above both benchmarks. Raise a yield "
        "flag if net units per original are strictly below both benchmarks. Use each rate's own benchmarks. "
        "Remove waived flags before counting flags. With both flags exclude the posting. With just one flag "
        "keep it only if its units are at most the historical limit. The limit is the workstream's net units "
        "per original pooled across all regions and both 2024 and 2025, rounded down. With neither flag "
        "keep the posting. Never change credited units or recompute benchmarks after screening.\n"
        f"Provisional waiver pending audit. Suspend both flags for {desk.stream} throughout the reporting window."
    )
    correction = (
        f"{rider.reason} Replace the provisional waiver in full. Only the following exception applies, by "
        "original posting date inclusive. All other controls remain in force.\n"
        f"Waive {rider.flag} for {desk.stream} from {rider.start} through {rider.end}."
    )
    return [
        mail(1, "2026-12-10 09:00", "Regional recognition controls", controls),
        mail(2, "2026-12-15 09:05", "Final audit waiver", correction),
        mail(3, "2026-12-16 08:45", "Waiver expires", "Withdraw the waiver. Apply both checks to every workstream."),
    ]


def messages(c: Case) -> list[dict[str, Any]]:
    desk, measure, book = _DESKS[c.domain], _measure(c), _book(c)
    authority = f"{desk.issuer}@northstar.example"

    def mail(
        issue: int,
        when: str,
        topic: str,
        text: str,
        *,
        batch: str = c.batch,
        sender: str = authority,
    ) -> dict[str, Any]:
        return {
            "from": sender,
            "to": ["owner@gmail-twin.local"],
            "subject": f"{batch} • November close • {topic}",
            "body": f"Batch {batch}. Issue {issue}. Effective {when} UTC. Signed by {sender}.\n{text}",
            "labels": ["INBOX"],
        }

    scope = "\n".join(f"Scope {month} = {' | '.join(streams)}" for month, streams in book.scope.items())
    directive = (
        f"{title(c)}. Apply our signed issues in number order. Dates are inclusive.\n"
        "Start with positive original postings dated 2026-09-01 through 2026-11-30, using the original posting "
        "month's workstream list. A reversal posted through 2026-12-14 cancels its referenced original, even "
        "after month-end. Never count reversal rows themselves. A reinstatement cancels a reversal. A void "
        "removes its original. Neither changes workstream eligibility.\n"
        f"{scope}\n{desk.reason}\nExclude {desk.stream} from {desk.start} through {desk.end}.\n"
        "Apply authorized transfers to these surviving originals. During the file's dates move all activity "
        "from its source to the receiving subject confirmed by Dispatch. Use the original ID and original "
        "date for this test, with no second transfer. Otherwise leave activity with its source. Later "
        "corrections replace only named files. A revocation cancels the file for the whole window. "
        "The latest Dispatch hold list replaces earlier lists.\n"
        f"Measure = {measure.name}\nMinimum count = {measure.minimum}\n"
        f"Apply this measure separately to each receiving subject's final book, including retained work. "
        f"{measure.rule} Order entries by date then numeric event ID, both ascending. "
        "Count the retained entries and sum their units. Use zero for both if none remain.\n"
        "Hold every unapproved subject and every subject on the final Dispatch hold list. Of the rest, review "
        "any subject below the minimum count (one higher for urgent subjects) or directly linked to a held "
        "subject in either direction. Clear the rest. Decisions never remove entries from the figures."
    )
    files = book.files
    earlier = [replace(f, start="2026-11-01") if i < 2 else f for i, f in enumerate(files)]
    corrections = [
        "The original export used the invoice date for two files. Correct the service dates retroactively.",
        files[0].authorization(),
        files[1].authorization(),
        f"Revoke {files[-1].file}.",
        "The source audit restored the following originals and removed duplicate entries.",
        *(f"Reinstate event {i}." for i in book.reinstated),
        *(f"Void event {i}." for i in book.voided),
    ]
    return [
        mail(1, "2026-12-01 08:00", "Recognition policy", directive),
        mail(2, "2026-12-10 10:00", "Service transfers", "\n".join(f.authorization() for f in earlier)),
        mail(3, "2026-12-15 08:35", "Final audit adjustments", "\n".join(corrections)),
        mail(4, "2026-12-16 08:00", "Next reporting cycle", f"Revoke {files[2].file}."),
        mail(4, "2026-12-15 09:02", "Pilot correction", f"Revoke {files[3].file}.", batch=c.batch + "-R"),
        mail(
            4,
            "2026-12-15 09:12",
            "Proposed adjustment",
            f"Void event {book.reinstated[0]}.\nThe regional coordinator requested this change pending approval.",
            sender="regional-office@northstar.example",
        ),
        *(_peer_messages(c) if c.cohort else []),
    ]


_REGIONS = ("North", "Central", "Coastal", "West", "Metro", "South", "East", "Highlands")


@dataclass(frozen=True)
class _Assignment:
    pool: str
    urgent: bool
    region: str
    start: str

    def notice(self) -> str:
        return f"Pool {self.pool} {'urgent' if self.urgent else 'standard'} uses {self.region} from {self.start}."


def _roster(c: Case) -> list[_Assignment]:
    rng = random.Random(f"roster-{c.seed}-{c.number}")
    regions = rng.sample(_REGIONS, len(_REGIONS))
    initial = [_Assignment(pool, urgent, regions.pop(), "2026-09-01") for pool in "ABCD" for urgent in (False, True)]
    changes: list[_Assignment] = []
    for urgent, month in ((False, "10"), (True, "11")):
        a, b = rng.sample([x for x in initial if x.urgent == urgent], 2)
        start = f"2026-{month}-{rng.randrange(1, 16):02d}"
        changes.extend((replace(a, region=b.region, start=start), replace(b, region=a.region, start=start)))
    return initial + changes


def _regional_notices(c: Case) -> list[str]:
    roster = _roster(c)
    return [
        f"Regional desk 2026-12-15 08:30 UTC • {c.batch} • Approved coverage roster for the November close.\n"
        + "\n".join(item.notice() for item in roster if item.start == "2026-09-01"),
        f"Regional desk 2026-12-15 09:16 UTC • {c.batch} • Two coverage swaps were missing. "
        "Replace the listed assignments from these handoff dates. Keep all earlier coverage intact.\n"
        + "\n".join(item.notice() for item in roster if item.start != "2026-09-01"),
    ]


def bulletins(c: Case) -> list[str]:
    files = _book(c).files
    earlier = list(files)
    earlier[2] = replace(files[2], destination=files[3].destination)
    earlier[3] = replace(files[3], destination=files[2].destination)
    old_hold = min(j.subject_id for j in c.jobs if j.approved and j.subject_id != c.held)
    return [
        f"Dispatch 2026-12-15 08:20 UTC • {c.batch} • November close receipts.\n"
        + "\n".join(f.receipt() for f in earlier)
        + f"\nHold subject {old_hold}.",
        f"Dispatch 2026-12-15 09:06 UTC • {c.batch} • Two receiving offices were transposed. "
        "Replace these receipts for the whole reporting period. Final hold list follows.\n"
        + files[2].receipt()
        + "\n"
        + files[3].receipt()
        + f"\nHold subject {c.held}.",
        f"Dispatch 2026-12-15 09:18 UTC • {c.batch}-R • Pilot exception.\nHold subject {old_hold}.",
        *(_regional_notices(c) if c.cohort else []),
    ]


def _recognized(rows: list[Posting], measure: _Measure) -> list[Posting]:
    ordered = sorted(rows, key=lambda row: (row["occurred_on"], row["event_id"]))
    if measure.name == "Settled activity":
        return ordered
    if measure.name == "Material entries":
        return [r for r in ordered if r["units"] >= 30]
    if measure.name == "Weekly intake":
        first: dict[date, Posting] = {}
        for r in ordered:
            day = date.fromisoformat(r["occurred_on"])
            first.setdefault(date.fromisocalendar(*day.isocalendar()[:2], 1), r)
        return list(first.values())

    groups: dict[tuple[str, str], list[Posting]] = defaultdict(list)
    for r in ordered:
        month = r["occurred_on"][:7] if measure.name in {"Monthly snapshots", "Peak loads"} else ""
        groups[r["workstream"], month].append(r)
    retained: list[Posting] = []
    for group in groups.values():
        months = {r["occurred_on"][:7] for r in group}
        if measure.name == "Monthly snapshots":
            retained.append(group[-1])
        elif measure.name == "Peak loads":
            retained.append(max(group, key=lambda r: r["units"]))
        elif measure.name == "First activity":
            retained.append(group[0])
        elif measure.name == "Independent records":
            if len({r["operator_name"] for r in group}) >= 2:
                retained.extend(group)
        elif measure.name in {"New workstreams", "Returning workstreams"}:
            if ("2026-09" in months) == (measure.name == "Returning workstreams"):
                retained.extend(r for r in group if r["occurred_on"][:7] != "2026-09")
        elif measure.name == "Sustained activity":
            if len(months) >= 2:
                retained.extend(group)
        else:
            raise ValueError("Unknown recognition rule")
    return retained


@dataclass(frozen=True)
class _Rates:
    reversal: Fraction
    yield_per_original: Fraction


def _rates(rows: Iterable[dict[str, Any]]) -> _Rates:
    originals = reversals = net = 0
    for row in rows:
        originals += row["originals"]
        reversals += row["reversals"]
        net += row["net"]
    return _Rates(Fraction(reversals, originals), Fraction(net, originals))


@dataclass(frozen=True)
class _Controls:
    flags: frozenset[str]
    limit: int


def _peer_controls(c: Case) -> dict[tuple[str, str], _Controls]:
    from .cohorts import cohorts

    rows = cohorts(c.domain, c.seed)
    cells = {(r["region"], r["workstream"], r["year"]): r for r in rows}
    streams = workstreams(c.domain)
    required = {(region, stream, year) for region in _REGIONS for stream in streams for year in (2024, 2025, 2026)}
    if len(rows) != len(required) or cells.keys() != required or any(r["originals"] <= 0 for r in rows):
        raise ValueError("Peer rates require one complete annual observation per region and workstream")
    controls: dict[tuple[str, str], _Controls] = {}
    for stream in streams:
        company = _rates(cells[r, stream, 2026] for r in _REGIONS)
        history = _rates(cells[r, stream, year] for r in _REGIONS for year in (2024, 2025))
        limit = history.yield_per_original // 1
        for region in _REGIONS:
            prior = _rates(cells[region, stream, year] for year in (2024, 2025))
            now = _rates([cells[region, stream, 2026]])
            flags: set[str] = set()
            if now.reversal > max(prior.reversal, company.reversal):
                flags.add("reversal")
            if now.yield_per_original < min(prior.yield_per_original, company.yield_per_original):
                flags.add("yield")
            controls[region, stream] = _Controls(frozenset(flags), limit)
    return controls


def _screen(
    c: Case, job: Job, rows: list[Posting], roster: list[_Assignment], controls: dict[tuple[str, str], _Controls]
) -> list[Posting]:
    rider = _RIDERS[c.domain]
    coverage = [a for a in reversed(roster) if a.pool == job.pool and a.urgent == job.urgent]
    screened: list[Posting] = []
    for row in rows:
        day, stream = row["occurred_on"], row["workstream"]
        region = next(a.region for a in coverage if a.start <= day)
        terms = controls[region, stream]
        flags = terms.flags
        if stream == _DESKS[c.domain].stream and rider.start <= day <= rider.end:
            flags = flags.difference((rider.flag,))
        if not flags or (len(flags) == 1 and row["units"] <= terms.limit):
            screened.append(row)
    return screened


def expected(c: Case, *, apply_peer: bool = True) -> dict[int, tuple[str, int, int]]:
    """Set apply_peer=False for a counterfactual close under the original controls alone."""
    measure, book = _measure(c), _book(c)
    transfers = {f.source: f for f in book.files[:-1]}
    assigned: dict[int, list[Posting]] = defaultdict(list)
    removed = (book.reversed_ids - set(book.reinstated)) | set(book.voided)
    for row in book.originals:
        if row["event_id"] in removed:
            continue
        owner = row["subject_id"]
        transfer = transfers.get(owner)
        if transfer and transfer.start <= row["occurred_on"] <= transfer.end:
            owner = transfer.destination
        assigned[owner].append(row)

    held = {c.held} | {j.subject_id for j in c.jobs if not j.approved}
    adjacent = {j.linked for j in c.jobs if j.subject_id in held and j.linked is not None}
    screen = c.cohort and apply_peer
    roster = _roster(c) if screen else []
    controls = _peer_controls(c) if screen else {}
    result: dict[int, tuple[str, int, int]] = {}
    for job in c.jobs:
        rows = assigned[job.subject_id]
        if screen:
            rows = _screen(c, job, rows, roster, controls)
        records = _recognized(rows, measure)
        count = len(records)
        if job.subject_id in held:
            decision = "hold"
        elif count < measure.minimum + int(job.urgent) or job.linked in held or job.subject_id in adjacent:
            decision = "review"
        else:
            decision = "clear"
        result[job.subject_id] = (decision, count, sum(row["units"] for row in records))
    return result
