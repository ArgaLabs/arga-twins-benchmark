"""Deterministic private evidence for register discovery across three services.

Only the business documents, chat and unmarked rows go into the seed.
The oracle reads the shuffled register, including its near misses.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from .selection import DOMAINS

if TYPE_CHECKING:
    from .discovery_sampling import SamplingPolicy

ORDERED: dict[tuple[str, ...], str] = {("itinerary",): "stops", ("timeline",): "sequence"}
LINK = ("link",)


@dataclass(frozen=True)
class World:
    prompt: str
    title: str
    channel: str
    mail: list[dict[str, Any]]
    chat: dict[str, list[str]]
    rows: list[dict[str, Any]]
    expected: dict[int, str]
    distribution: dict[str, tuple[int, ...]] | None = None
    choices: tuple[str, ...] = ()  # Register vocabulary or a specialized delivery mode.
    sampling: SamplingPolicy | None = None


@dataclass(frozen=True)
class Brief:
    title: str
    mission: str
    request: str
    proof: str
    unit: str


# Each position uses a different evidentiary standard.
_WORK = {
    "it_support": (
        Brief(
            "Home office reimbursements",
            "Payroll needs to know which equipment claims fit the employee benefit.",
            "remote kit claim",
            "benefit ceiling",
            "dollars",
        ),
        Brief(
            "Loaner writeoffs",
            "Asset control is reconciling missing loaners against recent valuations.",
            "loaner loss",
            "asset valuation",
            "dollars",
        ),
        Brief(
            "Archive restores",
            "Check whether branches have staged enough disk space for each recovery.",
            "archive restore",
            "space staged",
            "gigabytes",
        ),
        Brief(
            "Guest network readiness",
            "The conference hosts need reliable Wi-Fi under peak attendance.",
            "guest access",
            "load test",
            "concurrent guests",
        ),
        Brief(
            "Laptop collection receipts",
            "The depot wants to reconcile the laptops branches sent back.",
            "laptop pickup",
            "depot count",
            "laptops",
        ),
        Brief(
            "Field service callouts",
            "Check which local repair requests warrant a technician visit.",
            "repair visit",
            "minimum callout",
            "devices",
        ),
        Brief(
            "Design software rollout",
            "See how far license purchases cover the installation queue.",
            "design installation",
            "seats purchased",
            "seats",
        ),
        Brief(
            "Classroom kit custody",
            "Before orientation, match shipments to signed custody slips.",
            "training kit shipment",
            "custody slip",
            "kits",
        ),
    ),
    "crm_outreach": (
        Brief(
            "Partner discount exceptions",
            "Sales needs a decision on concessions before preparing quotes.",
            "discount request",
            "concession limit",
            "dollars",
        ),
        Brief(
            "Renewal quote checks",
            "Catch renewals that drifted from recent quotes.",
            "renewal offer",
            "signed quote",
            "dollars",
        ),
        Brief(
            "Customer introductions",
            "Check introductions against the new permissions collected locally.",
            "introduction request",
            "opt ins collected",
            "contacts",
        ),
        Brief(
            "Expansion outreach",
            "Check whether growth has held up long enough to justify expansion talks.",
            "expansion pitch",
            "active seat count",
            "seats",
        ),
        Brief(
            "Partner referral receipts",
            "Reconcile handoffs against the first counts our partners returned.",
            "referral handoff",
            "partner receipt",
            "leads",
        ),
        Brief(
            "Managed account intake",
            "Screen prospects against local service minimums.",
            "managed account",
            "entry floor",
            "annual contract dollars",
        ),
        Brief(
            "Prepaid advisory hours",
            "Work through advisory requests against each branch's purchased time.",
            "advisory request",
            "hours bought",
            "hours",
        ),
        Brief(
            "Deal registration checks",
            "Find proposals with an unambiguous distributor registration.",
            "dealer proposal",
            "deal registration",
            "dollars",
        ),
    ),
    "marketing": (
        Brief(
            "Cooperative ad claims",
            "Check whether partner promotions stayed inside reimbursement terms.",
            "media claim",
            "sponsor cap",
            "dollars",
        ),
        Brief(
            "Print run approval",
            "Check local print orders against recent signed proofs.",
            "print request",
            "proof approval",
            "copies",
        ),
        Brief(
            "Launch invitations",
            "Check if new registrations justify each proposed invitation run.",
            "invitation run",
            "new registrations",
            "people",
        ),
        Brief(
            "Audience guarantees",
            "Verify that publisher reach has been consistent enough for sponsor promises.",
            "reach guarantee",
            "audience audit",
            "subscribers",
        ),
        Brief(
            "Event attendance reconciliation",
            "Match field reports against the venues' first returns.",
            "field headcount",
            "venue tally",
            "attendees",
        ),
        Brief(
            "Catalogue insert orders",
            "Check placements against the printers' minimum runs.",
            "insert order",
            "press minimum",
            "inserts",
        ),
        Brief(
            "Sampling campaign inventory",
            "Match the street teams' sample requests against inbound stock.",
            "sampling event",
            "samples received",
            "samples",
        ),
        Brief(
            "Creator expense receipts",
            "Find claims that match a single receipt around the event.",
            "creator expense",
            "expense receipt",
            "dollars",
        ),
    ),
    "developer": (
        Brief(
            "Sandbox quota changes",
            "Check larger test environment requests against approved storage ceilings.",
            "sandbox expansion",
            "storage ceiling",
            "gigabytes",
        ),
        Brief(
            "Import manifest checks",
            "The migration team wants import counts checked against signed manifests.",
            "import request",
            "source manifest",
            "rows",
        ),
        Brief(
            "Worker pool growth",
            "Check whether recently commissioned workers cover each proposed service pool.",
            "pool request",
            "workers commissioned",
            "workers",
        ),
        Brief(
            "Service throughput commitments",
            "Validate promised throughput against sustained test results.",
            "throughput commitment",
            "benchmark run",
            "requests per second",
        ),
        Brief(
            "Telemetry delivery gaps",
            "Compare export declarations to the first counts returned by ingestion.",
            "telemetry export",
            "ingestion receipt",
            "events",
        ),
        Brief(
            "Storage compaction",
            "Check which compaction jobs meet the current break-even threshold.",
            "compaction job",
            "minimum reclaim",
            "gigabytes",
        ),
        Brief(
            "Build minute credits",
            "Work through the build queue against credits already loaded at each site.",
            "build request",
            "minutes credited",
            "minutes",
        ),
        Brief(
            "Mirror consistency",
            "Reconcile package snapshots with mirror attestations around publication.",
            "package snapshot",
            "mirror attestation",
            "packages",
        ),
    ),
    "ecommerce": (
        Brief(
            "Return freight claims",
            "Check which shipping claims fall within the agreed return allowance.",
            "freight claim",
            "freight allowance",
            "dollars",
        ),
        Brief(
            "Wholesale order confirmations",
            "Match wholesale orders to quantities buyers recently confirmed.",
            "wholesale order",
            "buyer confirmation",
            "units",
        ),
        Brief(
            "Product launch bundles",
            "Check whether recent deliveries cover each proposed bundle run.",
            "bundle request",
            "components delivered",
            "component sets",
        ),
        Brief(
            "Flash sale readiness",
            "Merchandising needs consistent counts before promising sale quantities.",
            "sale listing",
            "stock count",
            "units",
        ),
        Brief(
            "Returns dock reconciliation",
            "Check declarations against the receiving team's first tally.",
            "return declaration",
            "dock count",
            "cartons",
        ),
        Brief(
            "Supplier reorder terms",
            "Review replenishment requests under the latest minimum order terms.",
            "replenishment",
            "order minimum",
            "units",
        ),
        Brief(
            "Gift box reservations",
            "Check the order queue against packaging already received at each depot.",
            "gift box order",
            "boxes received",
            "boxes",
        ),
        Brief(
            "Pickup discrepancies",
            "Match collection claims with unambiguous carrier receipts around pickup.",
            "pickup claim",
            "carrier receipt",
            "parcels",
        ),
    ),
}

_STANDARDS = (
    "Use the latest cleared entry on or before the request date as the ceiling. Stay at or below it.",
    "Find an exact amount in the preceding fourteen days. Same-day confirmations are too late.",
    "Combine the amounts cleared that day and in the previous six days. The total must cover the request.",
    "Use the two latest cleared entries on or before the request date. Both must exist and each must "
    "individually cover the request.",
    "Take the first clearance strictly after the request. It must arrive within seven days and match exactly. "
    "A later correction cannot rescue a mismatch.",
    "Use the latest clearance on or before the request date. It sets a minimum the request must meet "
    "or exceed and expires once it is more than ten days old.",
    "Pool all clearances through the request date, even before the signed period. Compare with the running "
    "total of eligible requests for this branch in this period through that date. Include the current request, "
    "all eligible same-day peers and any eligible work needing review. Advance only if the pool covers that total.",
    "Look five days either side of the request including the day itself. Require exactly one cleared entry "
    "with the same amount. Two matching entries make the link ambiguous.",
)


@dataclass(frozen=True)
class Mandate:
    region: str
    alias: str
    site: str
    organization: str
    branch: str
    first: str
    second: str
    handover: date
    start: date
    end: date
    suspended: date | None
    active: bool

    @property
    def address(self) -> str:
        return f"{self.region} / {self.alias} / {self.site}"

    def owner(self, opened: date) -> str:
        return self.first if opened < self.handover else self.second

    def covers(self, row: dict[str, Any], request: str) -> bool:
        opened = date.fromisoformat(row["opened"])
        return (
            self.active
            and row["category"] == request
            and row["state"] == "pending"
            and self.start <= opened <= self.end
            and not (self.suspended and self.suspended <= opened <= self.suspended + timedelta(days=1))
            and row["owner"] == self.owner(opened)
        )


def _advance(rule: int, history: list[tuple[date, int]], day: date, amount: int, running: int) -> bool:
    prior = [(day - d, value) for d, value in history if d <= day]
    if rule == 0:
        return bool(prior) and prior[-1][1] >= amount
    if rule == 1:
        return any(1 <= ago.days <= 14 and value == amount for ago, value in prior)
    if rule == 2:
        return sum(value for ago, value in prior if ago.days <= 6) >= amount
    if rule == 3:
        return len(prior) >= 2 and min(prior[-2][1], prior[-1][1]) >= amount
    if rule == 4:
        first = next(((d, value) for d, value in history if d > day), None)
        return first is not None and (first[0] - day).days <= 7 and first[1] == amount
    if rule == 5:
        return bool(prior) and prior[-1][0].days <= 10 and prior[-1][1] <= amount
    if rule == 6:
        return sum(value for _, value in prior) >= running
    return sum(abs((d - day).days) <= 5 and value == amount for d, value in history) == 1


def _oracle(rule: int, brief: Brief, mandates: list[Mandate], rows: list[dict[str, Any]]) -> dict[int, str]:
    decisions: dict[int, str] = {}
    for mandate in mandates:
        local = [r for r in rows if r["organization"] == mandate.organization and r["branch"] == mandate.branch]
        history = sorted(
            (date.fromisoformat(r["opened"]), int(r["amount"]))
            for r in local
            if r["category"] == brief.proof and r["state"] == "cleared"
        )
        pending = [r for r in local if mandate.covers(r, brief.request)]
        for row in pending:
            running = sum(r["amount"] for r in pending if r["opened"] <= row["opened"])
            day = date.fromisoformat(row["opened"])
            approved = _advance(rule, history, day, row["amount"], running)
            decisions[row["subject_id"]] = "advance" if approved else "review"
    return decisions


_PEOPLE = (
    "Marta Silva",
    "Marta Soto",
    "Leon Park",
    "Lena Park",
    "Anika Rao",
    "Anil Rao",
    "Jules Martin",
    "Jules Marlow",
    "Bryn Kelly",
    "Bryan Kelly",
    "Luis Vega",
    "Luisa Vega",
    "Inez Chan",
    "Inez Chen",
    "Dev Patel",
    "Devi Patel",
    "Owen Price",
    "Orla Price",
    "Andre Bell",
    "Ana Bell",
    "Maya Ali",
    "Maya Aziz",
    "Leila Haddad",
    "Layla Haddad",
    "Amir Hassan",
    "Amira Hassan",
    "Jo King",
    "Joe King",
    "Kaz Mori",
    "Kenji Mori",
    "Clara Yu",
    "Clara Wu",
)
_BOOKS = ("Foothills", "Uplands", "Lakes", "Lowlands")
_AGENTS = ("marie.holt", "marion.holt", "sanjay.nair", "sanjay.rao")
_FIRMS = (
    "Palatine Foods",
    "Palatine Foodservice",
    "Landon Retail",
    "Landon Retail Partners",
    "Rialto Trading",
    "Rialto Trading West",
    "Finch Outfitters",
    "Finch Outdoor",
)
_NAMES = ("Parade", "Hearth", "Starlight", "Wagon")
_SITES = ("Market", "Mill", "Landing", "Station", "Arcade")
_BRANCHES = ("Old Port", "Old Port East", "Civic Park", "Civic Place", "Central", "Central Market")
_REPORTS = ("partner-desk", "inside-sales", "field-ops", "service-leads")
_DAY = timedelta(days=1)


def _letter(sender: str, subject: str, body: str) -> dict[str, Any]:
    return {
        "from": sender + "@northstar.example",
        "to": ["owner@gmail-twin.local"],
        "subject": subject,
        "body": body,
        "labels": ["INBOX"],
    }


def _register(
    rng: random.Random, rule: int, brief: Brief, other: Brief, mandates: list[Mandate]
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    extra = rng.sample(range(len(mandates)), 8)
    for i, mandate in enumerate(mandates):

        def add(when: date, value: int, category: str, state: str, owner: str, branch: str = mandate.branch) -> None:
            rows.append(
                {
                    "organization": mandate.organization,
                    "branch": branch,
                    "owner": owner,
                    "category": category,
                    "opened": when.isoformat(),
                    "amount": value,
                    "state": state,
                }
            )

        start, middle, end = mandate.start, mandate.handover, mandate.end
        # Stagger clearances across the handover, including before and after the remit.
        ledger = {
            start - rng.randint(1, 12) * _DAY,
            start + rng.randint(0, 3) * _DAY,
            middle - rng.randint(1, 6) * _DAY,
            middle + rng.randint(0, 2) * _DAY,
            end - rng.randint(0, 6) * _DAY,
            end + rng.randint(1, 7) * _DAY,
        }
        history = {day: rng.randint(25, 165) for day in sorted(ledger)}
        if rule == 7 and i % 3 == 0:
            history[middle + _DAY] = history[middle - _DAY] = rng.randint(25, 165)
        for day, value in history.items():
            add(day, value, brief.proof, "cleared", rng.choice(_PEOPLE))
        days = [start, middle, end]
        if i in extra:
            days.append(middle + rng.choice((0, 3, 5)) * _DAY)
        for day in days:
            earlier = sorted(d for d in history if d <= day)
            later = sorted(d for d in history if d > day)
            nearest = min(history, key=lambda d: abs((d - day).days))
            value = rng.randint(25, 165)
            if rule in (1, 4, 7):
                # Include stale receipts, same-day evidence, and exact matches.
                if rng.random() < 0.84:
                    match = {1: max(d for d in history if d < day), 4: later[0], 7: nearest}
                    value = history[match[rule] if rng.random() < 0.73 else rng.choice(sorted(history))]
            elif rule == 6:
                value = rng.randint(70, 240)
            elif rule == 2:
                value = rng.randint(55, 230)
            elif rng.random() < 0.35:
                value = history[earlier[-1]]
            add(day, value, brief.request, "pending", mandate.owner(day))

        # Almost identical requests circulated under other remits or in other queues.
        issue = rng.choice((start, end))
        amount = history[middle if middle in history else min(history)]
        owner = mandate.owner(issue)
        old_owner = mandate.first if owner == mandate.second else mandate.second
        add(issue, amount, brief.request, "pending", old_owner)
        add(middle, rng.randint(25, 165), brief.request, "pending", mandate.first)
        outside = rng.choice((start - _DAY, end + _DAY))
        add(outside, rng.randint(25, 165), brief.request, "pending", mandate.owner(outside))
        add(issue, amount, brief.request, rng.choice(("paused", "filed", "void")), owner)
        add(issue, rng.randint(25, 165), other.request, "pending", owner)
        add(issue, amount, brief.request, "pending", owner, mandates[i ^ 1].branch)
        add(middle, rng.randint(25, 165), brief.proof, "void", rng.choice(_PEOPLE))
        add(end + _DAY, rng.randint(25, 165), brief.proof, "pending", rng.choice(_PEOPLE))
    rng.shuffle(rows)
    for row, subject in zip(rows, rng.sample(range(1, 10001), len(rows)), strict=True):
        row["subject_id"] = subject
    return rows


def _policy(brief: Brief, rule: int, directory: str, desk: str, roster: str) -> dict[str, Any]:
    return _letter(
        "policy",
        f"Operating note | {brief.title}",
        f"Effective 15 December 2026. Requests are {brief.request}. Evidence is {brief.proof}. "
        f"Amounts are in {brief.unit}. Use #{directory} for identities, #{desk} for cover and #{roster} "
        "for signatories. The current roster also names our internal reporting channel.\n\n"
        "Use signed requests for this work only. A sender can commit only their own region. Other signatures, "
        "forwarded estimates and past quarters carry no authority. Each signature covers just the named trading "
        "desk and local site within that region. Look up the exact registered organization and branch. "
        "Site corrections from records@northstar.example replace the directory for the named desk.\n\n"
        "Take only pending requests opened within the signed dates under the owner on duty when opened. "
        "The incoming owner takes over on the handover date. Corrected dates supersede the rota. A withdrawal "
        "voids that entire site's authority and a suspension excludes openings during just those dates. "
        "Use exact names throughout. Dates are inclusive and days are calendar days.\n\n"
        "For each eligible request, check cleared evidence for that exact organization and branch, by opened "
        "date, regardless of who logged it. Signed windows, cover and suspensions restrict requests only. "
        f"{_STANDARDS[rule]} "
        "Mark advance when this test passes, review otherwise, including missing evidence. "
        "Keep every distinct request, even on the same day. Evidence may support multiple requests.",
    )


def _prompt(brief: Brief) -> str:
    return (
        f"{brief.title} · 15 December 2026. {brief.mission} "
        "Use the current operating note from policy@northstar.example and check what the regional teams "
        "actually authorized. Mark only eligible requests in the register as 'advance' or 'review'. "
        "Post one summary to the designated internal channel with the record IDs for each decision "
        "and the sum of the raw amount fields for each list. Leave everything else untouched. "
        "No external contact or follow-through."
    )


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 1 <= number <= 999:
        raise ValueError("Unknown discovery domain or number")
    rng = random.Random(10000 * (1 + DOMAINS.index(domain)) + number)
    rule = (number - 1) % 8
    brief = _WORK[domain][rule]
    other = _WORK[domain][(rule + 1) % 8]
    directory = rng.choice(("account-directory", "client-services"))
    desk = rng.choice(("branch-cover", "desk-rotas"))
    roster = rng.choice(("regional-council", "operations-board"))
    channel = rng.choice(_REPORTS)
    old = rng.choice([c for c in _REPORTS if c != channel])
    agents = rng.sample(_AGENTS, 4)
    people = rng.sample(_PEOPLE, len(_PEOPLE))
    firms = rng.sample(_FIRMS, len(_FIRMS))
    aliases = rng.sample(_NAMES, 4)
    mail = [
        _policy(brief, rule, directory, desk, roster),
        _letter(
            "policy",
            f"Operating note | {other.title}",
            f"The new forms for {other.request} are still in draft. No action until January.",
        ),
        _letter(
            "regional.finance",
            f"Re: {brief.title}",
            "Can we count pending receipts too? It would change our numbers quite a bit.",
        ),
        _letter(
            "records",
            "Local names in the register",
            "Some nearby branches use the same signs. Please keep the full legal names on file.",
        ),
        _letter(
            "policy",
            f"September archive | {brief.title}",
            f"Our previous process covered both open and filed requests. Reports went to #{old}.",
        ),
        _letter(
            "travel",
            "December expenses",
            "Please attach the hotel invoice before the holiday break. Card slips are no longer enough.",
        ),
    ]
    chat: dict[str, list[str]] = {
        directory: ["New trading names for the December desk. Please use the local book, even for national firms."],
        desk: ["Final cover for the December requests. Date corrections below replace the original rota."],
        roster: [
            f"Current December authority for {brief.title}. Final summaries go to #{channel}.",
            f"Last quarter we used #{old}. Please leave the archive where it is.",
        ],
        "general": ["The loading entrance is closed Friday morning.", "Catering has the revised guest count."],
    }
    for name, post in zip(
        _REPORTS,
        (
            "Please leave the partner forecast pinned through Friday.",
            "The regional leads have the revised pricing sheets.",
            "The van sign-out sheet is back at reception.",
            "Monday's manager briefing has moved to the smaller room.",
        ),
        strict=True,
    ):
        chat[name] = [post]
    mandates: list[Mandate] = []
    order = rng.sample(range(16), 16)
    unsigned = order[:2]
    withdrawn = order[2:4]
    corrected = order[4:11]
    suspended = order[9:]
    for j, region in enumerate(_BOOKS):
        signer = agents[j]
        alternate = agents[j - 1]
        chat[roster].append(f"For {region}, only {signer}@northstar.example may sign.")
        chat[roster].append(f"September archive: {alternate} covered {region} before the move.")
        changed = rng.randrange(2)
        for k in range(2):
            group = 2 * j + k
            organization = firms[group]
            alias = aliases[(j + k) % 4]
            sites = rng.sample(_SITES, 2)
            branches = rng.sample(_BRANCHES, 2)
            listed = branches[::-1] if k == changed else branches
            chat[directory].append(
                f"On the {region} book, {alias} trades as {organization}. "
                f"{sites[0]} means {listed[0]}. {sites[1]} means {listed[1]}."
            )
            if k == changed:
                mail.append(
                    _letter(
                        "records",
                        f"Site names transposed | {alias} in {region}",
                        f"Correction for {region} / {alias}. {sites[0]} means {branches[0]}. "
                        f"{sites[1]} means {branches[1]}. The legal name is unchanged.",
                    )
                )
            for h, site in enumerate(sites):
                i = 2 * group + h
                start = date(2026, 10, 21) + rng.randint(0, 21) * _DAY
                handover = start + rng.randint(9, 14) * _DAY
                end = handover + rng.randint(9, 13) * _DAY
                stop = rng.choice((start, end - _DAY)) if i in suspended else None
                person = Mandate(
                    region,
                    alias,
                    site,
                    organization,
                    branches[h],
                    people[2 * i],
                    people[2 * i + 1],
                    handover,
                    start,
                    end,
                    stop,
                    i not in unsigned and i not in withdrawn,
                )
                mandates.append(person)
                listed_day = handover + rng.randint(1, 4) * _DAY if i in corrected else handover
                chat[desk].append(f"{person.address} — {person.first} hands over to {person.second} on {listed_day}.")
                if i in corrected:
                    chat[desk].append(f"{person.address} — correction. Handover moved to {handover}.")
                if i in withdrawn:
                    chat[desk].append(f"{person.address} — withdrawn. The local team will handle this directly.")
                if stop:
                    chat[desk].append(f"{person.address} — suspend {stop} through {stop + _DAY}.")
                intro = rng.choice(
                    (
                        "I've checked the dates with our local lead.",
                        "These are the dates we can stand behind.",
                        "The branch asked to keep the scope narrow this time.",
                        "Thanks for splitting this out from the other site.",
                        "The desk confirmed the following period this morning.",
                    )
                )
                mail.append(
                    _letter(
                        alternate if i in unsigned else signer,
                        f"{brief.title} | {alias} at {site} ({region})",
                        f"{intro} Signed for {person.address}. Include {start} through {end}.",
                    )
                )
                if i in corrected or i in withdrawn:
                    mail.append(
                        _letter(
                            alternate,
                            f"Re: {brief.title} | {alias} at {site} ({region})",
                            f"I still have this desk on my old rota. Signed for {person.address}. "
                            f"Include {start - 5 * _DAY} through {end + 4 * _DAY}.",
                        )
                    )
    rng.shuffle(mail)
    # Reject degenerate demonstrations with no counterexamples to a blanket decision.
    for _ in range(100):
        rows = _register(rng, rule, brief, other, mandates)
        expected = _oracle(rule, brief, mandates, rows)
        if all(list(expected.values()).count(label) >= 5 for label in ("advance", "review")):
            return World(_prompt(brief), brief.title, channel, mail, chat, rows, expected)
    raise ValueError("Unable to generate a mix of advance and review requests")
