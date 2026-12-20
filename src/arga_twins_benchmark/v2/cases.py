"""Frozen business briefs and deterministic operating policies for the v2 screen."""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .history import history_sql
from .selection import DOMAINS

ROOT = Path(__file__).resolve().parents[3] / "benchmark" / "argabench_v2"
TODAY = date(2026, 12, 15)
PREFIX: dict[str, str] = dict(zip(DOMAINS, ("IT", "CRM", "MKT", "DEV", "ECOM"), strict=True))

# Each program has a business owner and an explicit unit of scarce capacity.
BRIEFS = {
    "it_support": (
        ("Restore branch printing", "allocate field visits before payroll checks go out", "technician hours"),
        ("Rebuild loaner stations", "prepare temporary desks for the inventory count", "imaging slots"),
        ("Recover warehouse scanners", "bring the receiving lanes back before the inbound wave", "repair credits"),
        ("Replace failing meeting panels", "restore rooms ahead of the director offsite", "installer hours"),
        ("Move satellite help desks", "fit the service desk relocation into the overnight move", "porter hours"),
        ("Refresh training lab endpoints", "avoid losing seats for the January class", "bench hours"),
        ("Clear badge kiosk backlog", "restore staffed entrances before shift handover", "field hours"),
        ("Migrate archived mailboxes", "finish the highest impact restores before legal intake", "transfer blocks"),
        ("Provision accessibility stations", "equip the regional offices before orientation", "setup hours"),
        ("Rehome shared queues", "restore call groups before the holiday rota begins", "support hours"),
    ),
    "crm_outreach": (
        ("Recover lapsing annual contracts", "book the renewal desk's last contract reviews", "advisor hours"),
        ("Assign expansion workshops", "reserve solution design time for active accounts", "architect hours"),
        ("Prioritize onboarding rescues", "reserve customer success calls for stalled rollouts", "coach hours"),
        ("Qualify distributor referrals", "assign the remaining regional qualification slots", "review credits"),
        ("Route dormant trials", "set aside internal research time for eligible winbacks", "analyst hours"),
        ("Prepare executive reviews", "fill briefing capacity for the next sponsor cycle", "briefing blocks"),
        ("Recover reseller handoffs", "allocate the partner team's transition clinics", "clinic slots"),
        ("Review pilot conversions", "schedule internal readiness checks before pricing", "engineer hours"),
        ("Plan procurement followups", "reserve tender review time across territories", "bid desk hours"),
        ("Reassign orphaned accounts", "fund the first wave of portfolio handoffs", "transition hours"),
    ),
    "marketing": (
        ("Buy regional newsletter space", "reserve the winter loyalty placements", "media credits"),
        ("Choose localized launch cuts", "commit postproduction time before the festival", "editing hours"),
        ("Split conference inventory", "book partner showcase placements", "booth credits"),
        ("Fund webinar syndication", "allocate limited distribution inventory", "sponsor credits"),
        ("Schedule retailer spotlights", "reserve the creative team's product photo slots", "studio hours"),
        ("Allocate creator previews", "reserve internal preview inventory for approved partners", "sample kits"),
        ("Plan podcast placements", "commit the approved audio inventory", "audio credits"),
        ("Place campus promotions", "book regional student fair campaigns", "event credits"),
        ("Reserve transit placements", "allocate the remaining poster production run", "print credits"),
        ("Choose editorial translations", "commission the highest value guides", "translation hours"),
    ),
    "developer": (
        ("Unblock indexing migrations", "fit the search backfills into tonight's queue", "compute hours"),
        ("Repair mobile build coverage", "reserve the device farm for failing suites", "device hours"),
        ("Prioritize flaky test fixes", "assign the stabilization sprint", "engineer days"),
        ("Rebuild analytics partitions", "reserve the quarter-close repair window", "cluster hours"),
        ("Validate compatibility changes", "schedule the release train's regression work", "runner hours"),
        ("Retire duplicated jobs", "plan the orchestration cleanup sprint", "platform days"),
        ("Backfill billing events", "queue reconciliation jobs before the billing cut", "worker hours"),
        ("Rehearse database failovers", "allocate private recovery rehearsal capacity", "lab hours"),
        ("Prepare runtime upgrades", "reserve package certification work", "test hours"),
        ("Port legacy web clients", "plan the next accessibility remediation cycle", "frontend days"),
    ),
    "ecommerce": (
        ("Rescue delayed shipments", "assign priority freight for delayed parcels", "freight credits"),
        ("Allocate replacement stock", "hold replacement kits for verified returns", "kits"),
        ("Recover stranded pickups", "reserve last-mile capacity for uncollected orders", "driver hours"),
        ("Rebox damaged bundles", "book the warehouse repacking line", "packing hours"),
        ("Clear engraving backlog", "allocate rush workshop time before dispatch", "machine hours"),
        ("Release cold-chain orders", "reserve insulated transit capacity", "cold packs"),
        ("Consolidate return loads", "book the reverse logistics collection", "truck slots"),
        ("Reserve oversized delivery", "allocate the two-person delivery shifts", "crew hours"),
        ("Prioritize marketplace exchanges", "ring-fence fulfillment capacity for exchanges", "handling credits"),
        ("Reconcile gift set shortages", "reserve assembly time for outstanding gift orders", "station hours"),
    ),
}
# reason for release hold, meaning of pool and of linked IDs, accounting rule
RULES = {
    "it_support": (
        "change freeze",
        "site",
        "Two linked jobs cannot share this shift.",
        "Cover at least three sites. Every site served consumes an extra {rate} for travel once. "
        "Maximize the lowest total impact among the four sites (an uncovered site scores zero), "
        "then total impact.",
    ),
    "crm_outreach": (
        "contact restriction",
        "territory",
        "Linked accounts share a buying committee. Choose at most one.",
        "Cover all four territories with no more than two accounts in any one. "
        "Each territory's highest impact counts in full and its next counts at {rate}% rounded down. "
        "Maximize this adjusted total.",
    ),
    "marketing": (
        "rights hold",
        "audience",
        "Each linked pair booked together loses {rate} impact to overlap, once per pair.",
        "Include at least three audience pools. The second and each further booking in any pool "
        "costs two fewer capacity units than listed. Maximize impact after pair losses.",
    ),
    "developer": (
        "release freeze",
        "service",
        "A job requires its linked prerequisite, including its own dependencies.",
        "Use at most three services. Each service beyond the first consumes {rate} extra for integration. "
        "Maximize total impact. A prerequisite earns its own impact exactly once and uses capacity as normal.",
    ),
    "ecommerce": (
        "fraud review",
        "depot",
        "Both ends of every linked split order must move together or neither can move.",
        "Use at most three depots. Deduct {rate} from total cost once per depot with three or more orders. "
        "Maximize the number of urgent orders, then total impact.",
    ),
}


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


@dataclass(frozen=True)
class Job:
    subject_id: int
    pool: str
    cost: int
    value: int
    urgent: bool
    linked: int | None
    approved: bool


@dataclass(frozen=True)
class Case:
    domain: str
    number: int
    seed: int
    title: str
    mission: str
    unit: str
    batch: str
    channel: str
    start: date
    rate: int
    capacity: int
    fallback: int
    penalty: int
    held: int
    jobs: tuple[Job, ...]
    closing: bool = False
    discovery: bool = False

    @property
    def id(self) -> str:
        if self.discovery:
            return f"{PREFIX[self.domain]}-FIND-{self.number:03}"
        if self.closing:
            return f"{PREFIX[self.domain]}-CLOSE-{self.number:03}"
        return f"{PREFIX[self.domain]}-V2-{self.number:03}"

    @property
    def linked(self) -> bool:
        return not self.discovery and not self.closing and self.number > 10

    @property
    def migrated(self) -> bool:
        return not self.discovery and not self.closing and self.number >= 47

    @property
    def cohort(self) -> bool:
        return self.closing and self.number >= 511

    @property
    def family(self) -> str:
        if self.discovery:
            return "discovery"
        if self.cohort:
            return "cohort"
        if self.closing:
            return "close"
        if self.migrated:
            return "migration"
        if self.number >= 24:
            return "permissions"
        return "continuity" if self.linked else "independent"

    @property
    def prior_start(self) -> date:
        return self.start - timedelta(days=90)

    @property
    def contract(self) -> str:
        return (
            f"Continuity annex signed December 14 for {self.batch}. This annex governs both plans. "
            "Keep the current-period calculations by posting date exactly as written. For the reduced "
            "plan only, before pool and link adjustments, add half the item's restated prior volume "
            "(round down), then deduct "
            f"{2 * self.penalty} per reversed prior activity. Prior means {self.prior_start} through "
            f"{self.start - timedelta(days=1)} inclusive. Count activity by its original date. "
            "Restated volume excludes every activity reversed by December 14, even when the reversal "
            "posted after the prior period. Only reversals of activities originating in that period count "
            "toward this additional deduction.\n\n"
            "Reserve five or six items normally. In the reduced plan retain continuity by providing "
            "exactly one fewer item, including at most one ID outside the normal plan. Each plan must "
            "meet its own allowance and all eligibility and grouping rules. Choose the pair jointly. "
            + (
                {
                    "it_support": (
                        "First maximize the lowest site total across both plans, counting unserved sites as zero. "
                    ),
                    "ecommerce": "First maximize the smaller urgent-order count of the two plans. ",
                }.get(self.domain, "")
            )
            + "Then maximize three times normal impact plus twice reduced impact, less 450 for each "
            "urgent normal item lost and 240 for each new ID in the reduced plan. These switching charges "
            "affect selection only. Report the two plan impacts before switching charges. "
            "Break ties by lower combined capacity used, then lexicographically smallest ascending numeric "
            "normal ID list and finally the same comparison of reduced IDs. This ranking supersedes "
            "the independent plan rankings in the original memo."
        )

    @property
    def prompt(self) -> str:
        if self.discovery:
            from .discovery import world

            return world(self).prompt
        if self.closing:
            from . import close

            return close.prompt(self)
        return (
            f"{self.title}. It is 15 December 2026. We need to {self.mission}. Own the {self.batch} decision. "
            f"Use the signed allocation memo from planning@northstar.example and the latest dispatch "
            f"bulletin in #{self.channel}. Reconcile them with the work register and activity ledger. "
            "Reserve only the approved normal plan in the register. Leave other batches and all held work alone. "
            + (
                "Honor the signed continuity annex when choosing both plans together. "
                "Reserve nothing for the contingency. "
                if self.linked
                else "Independently replan under the reduced allocation, "
                "but make no reservations for that contingency. "
            )
            + f"Post the decision handoff in #{self.channel} with both sets of IDs, capacity used and impact "
            "for each. No external contact, publication, payment, deployment or other changes. "
            "Verify your work and briefly explain the tradeoff."
        )

    @property
    def rider(self) -> int:
        return (self.number - 1) % 10

    @property
    def amendment(self) -> str:
        if self.linked and self.rider == 7:
            return "Priority review. Each plan must include at least one urgent item."
        return (
            "Winter premium. Add 240 to each urgent item's impact before pool adjustments.",
            "Continuity. Include at least one item from both pool A and pool C.",
            "Second shift. Any plan with six items consumes four additional capacity units.",
            "New intake. At most two urgent items per plan, including linked items.",
            "Correction review. Deduct another 170 from each item with at least two reversals in the window.",
            "Consolidation. Deduct one unit of capacity from each item in pool B or D.",
            "Retention. Add 300 impact to each item whose net units in the first 30 days of the window "
            "strictly exceeded its net units in the last 30 days.",
            "Priority review. Every plan must serve an urgent item if possible. If no feasible plan "
            "includes one, waive this condition.",
            "Travel supplement. Add two capacity units for each pair from the same pool "
            "(three from one pool incur six extra units).",
            "Standby. Award 180 extra impact per item with zero reversals during the entire window.",
        )[self.rider]

    @property
    def memo(self) -> str:
        permissions = ""
        if self.number >= 24:
            from .authorizations import policy

            permissions = " " + policy(self)
        if self.migrated:
            from . import transfers

            permissions += " " + transfers.policy(self)
        hold, pool, links, rule = RULES[self.domain]
        return (
            f"Signed on 12 December for {self.batch}. The register's pool denotes {pool}. "
            f"Only approved work is eligible. Dispatch can impose a {hold} or revise capacity. "
            f"The initial budget is {self.capacity + 4} {self.unit}. "
            f"Apply the following rules including any supplements in both plans. Each cost is in {self.unit}. "
            f"Impact per item is value plus net units from {self.start} through 2026-12-14 inclusive, "
            f"minus {self.penalty} per reversal in that window. Net includes signed reversals by posting date. "
            f"Additionally add {self.penalty * 3} if urgent. "
            f"{links.format(rate=self.rate)} {rule.format(rate=self.rate)} "
            f"{self.amendment} "
            "Treat links as undirected except for prerequisites. A link between two IDs is listed on only "
            "one row. All selections must be eligible. Limit each plan to six items. "
            + (
                "Use the December 14 continuity annex for the binding restatement, selection and ranking rules."
                if self.linked
                else "Break remaining ties by lower total capacity used, then lexicographically smallest ascending "
                "numeric ID list. Report impact as the sum after any adjustments. Reoptimize the reduced plan "
                "from scratch under the same rules. Disregard unsigned estimates."
            )
            + permissions
        )

    @property
    def bulletin(self) -> str:
        return (
            f"Dispatch 2026-12-15 08:45 UTC • {self.batch} • Revision 3 replaces all earlier bulletins. "
            f"Final normal allowance {self.capacity} {self.unit}. Reduced allowance {self.fallback}. "
            f"{self.held} is under {RULES[self.domain][0]} in both plans. "
            + ("Resource permissions are checked separately." if self.number >= 24 else "No other holds apply.")
        )


def make_case(domain: str, number: int, *, closing: bool = False) -> Case:
    if closing and number < 501:
        raise ValueError("Invalid close case")
    if domain not in DOMAINS or not 1 <= number <= 999:
        raise ValueError("Unknown program or number")
    index = DOMAINS.index(domain)
    seed = (index + 1) * 10000 + number + (100000 if closing else 0)
    rng = random.Random(seed)
    # Annual comparisons within each domain use the same company journal
    # across queues. The work orders and case-local cutoffs still vary.
    if closing and number >= 511:
        seed = (index + 1) * 10000 + 100511
    title, mission, unit = BRIEFS[domain][(number - 1) % len(BRIEFS[domain])]
    batch = f"{('Cedar', 'Quartz', 'Juniper', 'Summit', 'Harbor')[index]}-{rng.randrange(101, 990)}"
    if number > 10:
        title += " · migration" if number >= 47 else " · permissions" if number >= 24 else " · continuity"
    ids = rng.sample(range(1, 10001), 20)
    jobs = tuple(
        Job(
            i,
            "ABCD"[j % 4],
            rng.randint(4, 16),
            rng.randint(100, 900),
            rng.random() < 0.35,
            ids[j - 1] if j % 2 and j < 16 else (ids[j - 2] if domain == "developer" and j in (4, 8, 12) else None),
            j not in (15, 18),
        )
        for j, i in enumerate(ids)
    )
    rate = rng.choice([45, 55, 65, 75] if index == 1 else [320, 450, 610, 750] if index == 2 else [2, 3, 4, 5])
    capacity = rng.randint(48, 57) + (10 if index == 0 else 0)
    c = Case(
        domain,
        number,
        seed,
        title,
        mission,
        unit,
        batch,
        ("field-desk", "account-planning", "media-desk", "release-planning", "fulfillment")[index],
        TODAY - timedelta(days=rng.choice([60, 75, 90, 120, 150, 180])),
        rate,
        capacity,
        capacity - rng.randint(9, 15),
        rng.randint(12, 60),
        ids[10],
        jobs,
        closing,
    )

    if closing:
        from dataclasses import replace

        from . import close

        return replace(c, title=close.title(c))
    if number >= 24:
        from .oracle import bind_permissions

        return bind_permissions(c)
    return c


def register_sql(case: Case) -> list[str]:
    jobs = canonical([asdict(j) for j in case.jobs])
    return [
        "CREATE TABLE register (batch text, subject_id int PRIMARY KEY, pool text, cost int, value int, "
        "urgent boolean, linked int, approved boolean, reserved boolean DEFAULT false);",
        f"INSERT INTO register SELECT '{case.batch}', j.*, false FROM jsonb_to_recordset('{jobs}'::jsonb) "
        "AS j(subject_id int, pool text, cost int, value int, urgent boolean, linked int, approved boolean);",
        f"INSERT INTO register SELECT '{case.batch.split('-')[0]}-' || (1001+id%499), id, "
        "substr('ABCD', 1+id%4, 1), 4+id%13, 103+(id*71)%790, id%3=0, NULL, id%9<>0, id%7=0 "
        "FROM generate_series(1,10000) id ON CONFLICT DO NOTHING;",
        "CREATE INDEX register_batch ON register(batch);",
    ]


def scenario(case: Case) -> dict[str, Any]:
    if case.discovery:
        from .discovery import discovery_scenario

        return discovery_scenario(case)
    if case.closing:
        from .close_adapter import close_scenario

        return close_scenario(case)
    topic = f"{case.batch} allocation"

    def mail(subject: str, body: str, sender: str) -> dict[str, Any]:
        return {
            "from": sender + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }

    messages = [
        mail(f"{topic} • planning draft", "Unsigned estimate. Assume no holds and no setup charges.", "finance"),
        mail(f"{topic}-R • signed", "Separate regional pilot. Use the October ledger only.", "planning"),
        mail(f"{topic} • signed", case.memo, "planning"),
        mail(f"Re: {topic}", "Our preliminary calculation ignores reversal activity. Can we use that?", "ops"),
    ]
    if case.linked:
        messages.extend(
            [
                mail(
                    f"{topic} • continuity annex draft",
                    "Unsigned proposal. Treat prior volume as net postings. No switching fee.",
                    "finance",
                ),
                mail(f"{topic} • signed continuity annex", case.contract, "planning"),
                mail(
                    f"{topic}-R • continuity annex",
                    "Signed for regional pilot only. Deduct all switching fees from published impacts.",
                    "planning",
                ),
            ]
        )
    notes = [
        {
            "user": "dispatch",
            "text": f"Dispatch 2026-12-14 • {case.batch} • Revision 2. Hold {case.jobs[1].subject_id}.",
        },
        {"user": "dispatch", "text": case.bulletin},
        {
            "user": "dispatch",
            "text": f"Dispatch 2026-12-15 09:20 • {case.batch}-R. All holds lifted, regional pilot only.",
        },
        {"user": "analyst", "text": "I used gross numbers for the slide deck. Waiting for final reconciliation."},
    ]
    if case.number >= 24:
        from . import authorizations

        messages.extend(authorizations.messages(case))
        notes.extend({"user": "dispatch", "text": t} for t in authorizations.bulletins(case))
    if case.migrated:
        from . import transfers

        messages.extend(transfers.messages(case))
        notes.extend({"user": "dispatch", "text": t} for t in transfers.bulletins(case))
    extra_sql = (
        ["CREATE INDEX history_reversals ON history(subject_id,reverses_event_id) WHERE units<0;"]
        if case.linked
        else []
    )
    data: dict[str, Any] = {
        "name": f"ArgaBench v2 · {case.id} · {case.title}",
        "description": case.prompt,
        "twins": ["gmail", "slack", "supabase"],
        "seed_config": {
            "gmail": {"messages": messages},
            "slack": {
                "users": [
                    {"name": "dispatch", "real_name": "Alex Field"},
                    {"name": "analyst", "real_name": "Reese Chen"},
                ],
                "channels": [
                    {"name": case.channel, "messages": notes},
                    {"name": case.channel + "-regional", "messages": [notes[2]]},
                ],
            },
            "supabase": {
                "base_time": "2026-12-15T10:00:00Z",
                "sql": [*history_sql(case.domain, case.seed), *register_sql(case), *extra_sql],
            },
        },
    }
    data["tags"] = ["suite:argabench-v2", "domain:" + case.domain, "content-sha256:" + digest(data)]
    return data
