"""Evaluate contingent crew rights in a five-day staffing agreement."""

from __future__ import annotations

import random
from collections import Counter
from functools import cache
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
type Skills = tuple[str, str, str, str]
_LABELS = ("assured", "conditional", "blocked")
_AGENCIES = ("Beacon", "Dale", "Highland", "Rush")
_BADGES = ("Cedar", "Hazel", "Oak", "Willow")
# Each badge covers two distinct kinds of job. The operator can select
# either one after dispatch, provided the job is within its service window.
_SKILLS = ((0, 1), (1, 2), (2, 3), (3, 0))


class Service(NamedTuple):
    title: str
    category: str
    skills: Skills


_SERVICES = {
    "it_support": Service(
        "Office migration", "migration staffing", ("imaging", "networking", "desk setup", "induction")
    ),
    "crm_outreach": Service(
        "Customer launch", "onboarding staffing", ("data cleanup", "workflow setup", "training", "quality review")
    ),
    "marketing": Service("Campaign production", "campaign staffing", ("artwork", "copy", "localization", "proofing")),
    "developer": Service("Release support", "release staffing", ("build", "integration", "load test", "packaging")),
    "ecommerce": Service("Warehouse surge", "peak staffing", ("intake", "inspection", "packing", "returns")),
}


class Agency(NamedTuple):
    price: int
    closed: int
    crews: tuple[int, ...]

    def describe(self, name: str) -> str:
        roster = ", ".join(_BADGES[c] for c in self.crews)
        return f"{name} — fee {self.price}, closed day {self.closed}, crews {roster}."


class Job(NamedTuple):
    skill: int
    start: int
    end: int


class Rider(NamedTuple):
    first: int
    second: int


type Jobs = tuple[Job, ...]
type Brokers = tuple[Agency, ...]


def _feasible(panel: Brokers, jobs: Jobs, rider: Rider, budget: int, *, robust: bool) -> bool:
    # Crews are single-use. Three bits per agency also record whether
    # that agency has ever supplied a crew under this proposal.
    masks = [7 << (3 * i) for i in range(4)]
    options = {
        (day, badge): tuple(
            1 << k for k, job in enumerate(jobs) if job.start <= day <= job.end and job.skill in _SKILLS[badge]
        )
        for day in range(1, 6)
        for badge in range(4)
    }
    expired = [sum(1 << k for k, j in enumerate(jobs) if j.end < day) for day in range(7)]

    @cache
    def play(todo: int, used: int, previous: int, balance: int) -> bool:
        day = 6 - todo.bit_count()
        if expired[day] & todo or (day > 2 and not used & masks[rider.first]):
            return False
        if day > 4 and not used & masks[rider.second]:
            return False
        if not todo:
            return True
        if balance < todo.bit_count():
            return False
        for i, agency in enumerate(panel):
            left = balance - agency.price
            if i == previous or day == agency.closed or left < 0:
                continue
            viable: list[bool] = []
            for j, badge in enumerate(agency.crews):
                bit = 1 << (3 * i + j)
                if used & bit:
                    continue
                # For an assurance every legal dispatch needs a continuation.
                # For mere possibility, a cooperative open dispatch is always
                # at least as good as paying to nominate the same crew.
                available = options[day, badge]
                ok = any(todo & job and play(todo ^ job, used | bit, i, left) for job in available)
                if not robust and ok:
                    return True
                if (
                    robust
                    and ok
                    and left
                    and any(todo & job and play(todo ^ job, used | bit, i, left - 1) for job in available)
                ):
                    return True
                viable.append(ok)
            if robust and viable and all(viable):
                return True
        return False

    result = play(31, 0, -1, budget)
    play.cache_clear()
    return result


def _classify(panel: Brokers, jobs: Jobs, rider: Rider, budget: int) -> str:
    if not _feasible(panel, jobs, rider, budget, robust=False):
        return "blocked"
    return "assured" if _feasible(panel, jobs, rider, budget, robust=True) else "conditional"


def _draw(rng: random.Random) -> tuple[Brokers, list[Jobs], list[Rider]]:
    fees = rng.sample((1, 1, 2, 2), 4)
    panel = tuple(Agency(fee, rng.randint(1, 5), tuple(rng.choices(rng.sample(range(4), 2), k=3))) for fee in fees)
    packages: list[Jobs] = []
    for _ in range(6):
        a, b, c = rng.sample(range(4), 3)
        cards = rng.sample([a, b, *rng.choices((a, b, c), k=3)], 5)
        jobs = tuple(
            Job(skill, max(1, i - rng.choice((0, 0, 1, 2))), min(5, i + rng.choice((0, 0, 1, 2))))
            for i, skill in enumerate(cards, 1)
        )
        packages.append(tuple(rng.sample(jobs, len(jobs))))
    riders = rng.sample([Rider(i, j) for i in range(4) for j in range(4) if i != j], 6)
    return panel, packages, riders


class Offer(NamedTuple):
    sid: int
    package: int
    rider: int
    credits: int


def _offers(rng: random.Random, domain: str, seed: int) -> tuple[list[Offer], list[int]]:
    streams = workstreams(domain)
    ids = rng.sample(range(1, 10001), 160)
    choices: list[Offer] = []
    seen: set[tuple[int, int]] = set()
    while len(choices) < 12:
        sid = ids.pop()
        events = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
        voided = {e["reverses_event_id"] for e in events if e["units"] < 0}
        active = [e["workstream"] for e in events if e["units"] > 0 and e["event_id"] not in voided]
        if not active or active[0] == active[-1]:
            continue
        pair = streams.index(active[0]), streams.index(active[-1])
        if pair not in seen:
            seen.add(pair)
            choices.append(Offer(sid, *pair, rng.choice((7, 8, 8, 9))))
    return choices, ids


def _bids(offers: list[Offer], panel: Brokers, packages: list[Jobs], riders: list[Rider]) -> dict[int, str]:
    return {o.sid: _classify(panel, packages[o.package], riders[o.rider], o.credits) for o in offers}


_FIRMS = ("Whitmore Park", "Whitmore Partners", "Brackley Group", "Brackley Group West")
_BRANCHES = ("Junction", "Station", "Junction West", "Station East")
_MANAGERS = ("Isaac Ray", "Iris Ray", "Morgan Lau", "Morgan Liu", "Kim Park", "Kai Park")
_ROUNDS = (
    "Winter staffing",
    "Pending agreements",
    "Specialist cover",
    "Operations review",
    "Seasonal call-offs",
    "Launch readiness",
    "Supplier commitments",
    "Agency coverage",
)


def _terms(
    offers: list[Offer], rng: random.Random
) -> tuple[Brokers, list[Jobs], list[Rider], dict[int, str], tuple[int, int]]:
    # Require all three outcomes at the same credit level. At least one
    # blocked offer must become viable if the operator had a larger budget.
    for _ in range(600):
        panel, packages, riders = _draw(rng)
        if len({b for a in panel for b in a.crews}) < 4 or sum(len(set(a.crews)) > 1 for a in panel) < 3:
            continue
        answers = _bids(offers, panel, packages, riders)
        labels = Counter(answers.values())
        if len(labels) < 3 or min(labels.values()) < 2 or max(labels.values()) > 7:
            continue
        a, b = rng.sample(range(4), 2)
        posted = list(panel)
        posted[a], posted[b] = posted[b], posted[a]
        stale = _bids(offers, tuple(posted), packages, riders)
        if sum(stale[k] != v for k, v in answers.items()) < 2:
            continue
        if not any(len({answers[o.sid] for o in offers if o.credits == i}) == 3 for i in (7, 8, 9)):
            continue
        if any(
            _feasible(panel, packages[o.package], riders[o.rider], 15, robust=False)
            for o in offers
            if answers[o.sid] == "blocked"
        ):
            return panel, packages, riders, answers, (a, b)
    raise ValueError("No suitable spread of contingent rights")


def _policy(service: Service) -> str:
    return (
        "Before we promise coverage, check what the agency agreements actually let us guarantee for each "
        f"pending {service.category} proposal opened 1 through 12 December 2026 inclusive. Match the exact "
        f"category '{service.category}' and the exact organization, branch and owner triples on #option-holders. "
        "Test each proposal by itself. Start with a fresh roster and the register amount in credits for the "
        "whole five-day engagement. The opening date does not set the engagement dates.\n\n"
        f"Review each proposal's activity from {HISTORY_START} through {HISTORY_END} inclusive. Drop the negative "
        "entries and the originals they reverse by event ID. Sort positive survivors by date, then increasing "
        "event ID. Use the first workstream for the package on #work-orders and the last for the two mandatory "
        "agency bookings on #supplier-riders. The two bookings can occur in either order, each on or before "
        "its own stated deadline. Booking an agency more than once is allowed.\n\n"
        "Apply the signed roster changes from sourcing@northstar.example to #agency-panel before starting. "
        "Each occurrence of a badge is a separate crew, even if the same badge appears twice or more. "
        "Each crew can serve once in the entire engagement. An agency cannot serve on its listed closure day "
        "or on the day immediately after it served, regardless of crew. Every other agency with crews left can "
        "serve if we can pay.\n\n"
        "On each of days one through five, choose exactly one agency and pay its fee from the remaining credits. "
        "Choose the booking terms before seeing the dispatch. On an open booking the agency must send one of "
        "its remaining crews and can choose any of them, even a poor fit. Instead we may pay one extra credit "
        "at booking to name a badge still available there. The agency then must supply that badge. We can pay "
        "this extra charge on any number of days. Never overdraw the budget.\n\n"
        "Once we see the badge, immediately assign the crew to one unfinished job listed in our package. "
        "Its badge must cover the job under #crew-skills and today must be inside that job's inclusive day "
        "range. Repeated jobs are separate obligations. There is no other precedence or ordering. One crew "
        "finishes one job that day, leaves the roster and cannot be replaced or held. No refusals, skipped days "
        "or reassignment. Success requires all five jobs completed and both agency obligations met. If we cannot "
        "book or assign under these rules, the proposal fails on that path.\n\n"
        "Mark assured if we can ensure success against every legal dispatch. We may adapt later decisions to "
        "everything revealed so far but cannot see future dispatches. Mark conditional if some legal sequence "
        "can succeed with cooperation but we cannot guarantee it. Mark blocked if even full cooperation cannot "
        "succeed. These checks authorize only the verdicts in the register. Do not book crews or send anything."
    )


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 483 <= number <= 490:
        raise ValueError("Option cases run from 483 through 490")
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    service = _SERVICES[domain]
    offers, ids = _offers(rng, domain, seed)
    panel, packages, riders, answers, (a, b) = _terms(offers, rng)
    streams = workstreams(domain)
    roster = [agent.describe(name) for name, agent in zip(_AGENCIES, panel, strict=True)]
    correction = (
        "Signed changes for this round. Replace these two entire rows. All other terms stand.\n"
        + roster[a]
        + "\n"
        + roster[b]
    )
    roster[a] = panel[b].describe(_AGENCIES[a])
    roster[b] = panel[a].describe(_AGENCIES[b])
    directory = list(zip(_FIRMS, rng.sample(_BRANCHES, 4), rng.sample(_MANAGERS, 4), strict=True))
    rows: list[Row] = []
    for day, (item, (firm, site, lead)) in enumerate(zip(offers, rng.sample(directory * 3, 12), strict=True), 1):
        rows.append(
            {
                "subject_id": item.sid,
                "organization": firm,
                "branch": site,
                "owner": lead,
                "category": service.category,
                "state": "pending",
                "amount": item.credits,
                "opened": f"2026-12-{day:02d}",
            }
        )
    for i in range(48):
        alternate: Row = {**rng.choice(rows[:12]), "amount": rng.randint(7, 9), "subject_id": ids.pop()}
        field, value = (
            ("branch", alternate["branch"] + " Annex"),
            ("owner", "Regional admin"),
            ("state", "unsigned"),
            ("category", service.category + " renewal"),
            ("opened", "2026-12-13"),
            ("owner", next(lead for _, _, lead in directory if lead != alternate["owner"])),
        )[i % 6]
        alternate[field] = value
        rows.append(alternate)
    rng.shuffle(rows)
    chat = {
        "option-holders": [f"{firm} / {site} — owner {lead}." for firm, site, lead in directory],
        "work-orders": [
            f"{stream} — " + ", ".join(f"{service.skills[j.skill]} days {j.start}–{j.end}" for j in package) + "."
            for stream, package in zip(streams, packages, strict=True)
        ],
        "supplier-riders": [
            f"{stream} — {_AGENCIES[r.first]} by day 2 and {_AGENCIES[r.second]} by day 4."
            for stream, r in zip(streams, riders, strict=True)
        ],
        "agency-panel": roster,
        "crew-skills": [
            f"{badge} covers {service.skills[x]} and {service.skills[y]}."
            for badge, (x, y) in zip(_BADGES, _SKILLS, strict=True)
        ],
        "negotiations": ["The request to waive the day off between bookings is for next quarter."],
    }
    title = f"{service.title} · {_ROUNDS[number - 483]}"
    prompt = (
        f"{title} · 15 December 2026. Which staffing proposals can we guarantee under the final agency terms? "
        "Record the outlook for each eligible proposal in the register. Leave the agreements untouched. "
        "No bookings or outreach."
    )
    mail = [
        {
            "from": who + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }
        for who, subject, body in (
            ("operations", f"Staffing assessment | {title}", _policy(service)),
            ("sourcing", "Signed changes | agency roster", correction),
            ("planning", "Renewal draft", "We are looking at free badge selection next quarter."),
            ("sourcing", "November archive", "Last month we could reserve two agencies on the same day."),
        )
    ]
    rng.shuffle(mail)
    return World(prompt, title, "", mail, chat, rows, answers, choices=_LABELS)
