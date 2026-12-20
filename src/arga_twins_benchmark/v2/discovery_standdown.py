"""Stress-test releasing one duty booking across branch operations."""

from __future__ import annotations

import random
from collections import Counter
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
_SITES = ("Lakeside", "North Gate", "Civic Park")
_FIRMS = ("Barton Group", "Barton Service", "Abbott Group")
_AGENTS = (
    "Mae Ross",
    "Victor Bell",
    "Elena Tam",
    "Rosa Wills",
    "Luke Ward",
    "Cam Ngo",
    "Kat Shaw",
    "Jay Khan",
    "Lin Byrd",
)
_PERIODS = (
    "Year end",
    "Branch support",
    "Winter release",
    "Leave review",
    "Coverage planning",
    "Holiday relief",
    "Service continuity",
    "Standby planning",
)
_LABELS = ("decline", "conditional", "replace", "overtime", "approve")
_PART_TIME = range(15, 21)
_WEEK = range(15, 22)
_SHORT_HISTORY = "2026-12-01"
_FORTNIGHT = range(15, 29)
_REGULAR = "Regular"
_DRILLS = ("Early notice", "Late notice")


class Desk(NamedTuple):
    title: str
    duty: str
    work: str


_DESKS = {
    "it_support": Desk("IT response", "technical watch", "resolve service desk requests"),
    "crm_outreach": Desk("Account services", "client coverage", "handle account consultations"),
    "marketing": Desk("Campaign operations", "studio coverage", "deliver campaign work orders"),
    "developer": Desk("Engineering support", "engineering watch", "handle internal engineering requests"),
    "ecommerce": Desk("Warehouse service", "floor coverage", "clear fulfillment work orders"),
}


class Worker(NamedTuple):
    seniority: int
    branch: int
    skill: str


class Shift(NamedTuple):
    sid: int
    name: str
    first: str
    last: str
    hours: int


class Job(NamedTuple):
    due: int
    urgent: bool
    returning: bool
    opened: int
    branch: int
    sequence: int
    skill: str
    extra: str

    def key(self) -> tuple[int, bool, bool, int, int, int]:
        return self.due, not self.urgent, not self.returning, self.opened, self.branch, self.sequence


type Jobs = dict[int, list[Job]]
type Absence = dict[int, tuple[str, str]]


class Plan(NamedTuple):
    workers: dict[str, Worker]
    shifts: dict[int, list[Shift]]
    jobs: Jobs
    cover: dict[str, Absence]


def _book(domain: str, seed: int, rng: random.Random, days: range) -> tuple[dict[int, list[Shift]], list[int]]:
    history_start = HISTORY_START if days == _FORTNIGHT else _SHORT_HISTORY
    ids = rng.sample(range(1, 10001), 420)
    shifts: dict[int, list[Shift]] = {d: [] for d in days}
    for site in range(3):
        team = _AGENTS[3 * site : 3 * site + 3]
        for start in days[::7]:
            rotations = (
                [member for member in rng.sample(team[:2], 2) for _ in range(3)]
                if days == _PART_TIME
                else rng.sample([*team, *team, rng.choice(team)], 7)
            )
            for day, rotation in enumerate(rotations, start):
                # The short plan has one desk per site. Only the satellite runs a single desk for a full week.
                single = days == _PART_TIME or (days == _WEEK and site == 2)
                duty = (rotation,) if single else tuple(n for n in team if n != rotation)
                for name in duty:
                    while True:
                        sid = ids.pop()
                        history = [
                            e for e in journal(domain, seed, sid) if history_start <= e["occurred_on"] <= HISTORY_END
                        ]
                        reversed_ids = {e["reverses_event_id"] for e in history if e["units"] < 0}
                        posts = [
                            e["workstream"] for e in history if e["units"] > 0 and e["event_id"] not in reversed_ids
                        ]
                        if posts and posts[0] != posts[-1]:
                            break
                    shifts[day].append(Shift(sid, name, posts[0], posts[-1], rng.choice((8, 12, 12, 12))))
    return shifts, ids


def _draw(domain: str, rng: random.Random, shifts: dict[int, list[Shift]]) -> Plan:
    skills = workstreams(domain)
    part_time = len(shifts) == len(_PART_TIME)
    crew = tuple(n for i, n in enumerate(_AGENTS) if i % 3 != 2) if part_time else _AGENTS
    cores = rng.sample(skills, 6) if part_time else rng.sample([*skills, *rng.sample(skills, 3)], 9)
    workers = {
        n: Worker(rank, _AGENTS.index(n) // 3, skill)
        for rank, (n, skill) in enumerate(zip(rng.sample(crew, len(crew)), cores, strict=True), 1)
    }
    weekly = len(shifts) == len(_WEEK)
    penultimate = max(shifts) - 1
    jobs: Jobs = {d: [] for d in shifts}
    for d in shifts:
        for site in range(3):
            volume: tuple[int, ...] = (3, 3, 4)
            if part_time:
                volume = (1, 2, 3)
            elif weekly:
                volume = (1, 2, 3) if site == 2 else (2, 3, 3, 4)
            for seq in range(rng.choice(volume)):
                kind = (
                    rng.choice(("urgent", "urgent", "ordinary", "ordinary", "paired"))
                    if d < penultimate
                    else (rng.choice(("ordinary", "urgent")) if d == penultimate else "urgent")
                )
                skill, extra = rng.sample(skills, 2)
                due = d + int(kind != "urgent")
                jobs[d].append(
                    Job(due, kind == "urgent", False, d, site, seq, skill, extra if kind == "paired" else "")
                )
    cover: dict[str, Absence] = {_REGULAR: {}}
    for drill in _DRILLS[:1] if part_time else _DRILLS:
        cover[drill] = {}
        early, late = (3, 7) if len(shifts) == len(_FORTNIGHT) else (2, 4)
        cancelled = rng.sample(list(shifts), early if drill == "Early notice" else late)
        for d in shifts:
            away = rng.choice(shifts[d]).name
            present = {s.name for s in shifts[d]}
            substitute = next(n for n in workers if workers[n].branch == workers[away].branch and n not in present)
            cover[drill][d] = (away, "" if d in cancelled else substitute)
    return Plan(workers, shifts, jobs, cover)


class Result(NamedTuple):
    urgent: int
    overtime: int
    finished: set[Job]


def _simulate(p: Plan, absence: Absence, drop: int | None, *, enforce: bool = True) -> Result:
    normal_limit, total_limit = (6, 7) if len(p.shifts) == len(_PART_TIME) else (10, 11)
    regular = {n: 0 for n in p.workers}
    evenings = regular.copy()
    resting: set[str] = set()
    queue: list[Job] = []
    finished: set[Job] = set()
    urgent = overtime = 0
    for d in p.shifts:
        if d == 22:
            regular = {n: 0 for n in p.workers}
            evenings = regular.copy()
        away, standby = absence.get(d, ("", ""))
        team: dict[str, tuple[str, ...]] = {}
        extended: set[str] = set()
        for slot in p.shifts[d]:
            if slot.sid == drop:
                continue
            if slot.name == away:
                if standby:
                    team[standby] = (p.workers[standby].skill, slot.last)
            else:
                team[slot.name] = (p.workers[slot.name].skill, slot.first, slot.last)
                if slot.hours == 12:
                    extended.add(slot.name)
        queue.extend(p.jobs[d])
        queue.sort(key=Job.key)
        locked: dict[str, int] = {}
        tomorrow: list[Job] = []
        worked_late: set[str] = set()
        for block in range(3):
            waiting: list[Job] = []
            available = {
                n: skills
                for n, skills in team.items()
                if (block != 2 or n in extended)
                and (
                    not enforce
                    or (
                        (block != 0 or n not in resting)
                        and regular[n] + evenings[n] < total_limit
                        and (evenings[n] < 2 if block == 2 else regular[n] < normal_limit)
                    )
                )
            }
            for job in queue:
                if block == 2 and job.due != d:
                    waiting.append(job)
                    continue
                best = None
                selected = ""
                for n, skills in available.items():
                    if job.skill in skills and (block == 2 or locked.get(n, job.branch) == job.branch):
                        score = (
                            p.workers[n].branch != job.branch,
                            skills.index(job.skill),
                            regular[n] + evenings[n],
                            p.workers[n].seniority,
                        )
                        if best is None or score < best:
                            best = score
                            selected = n
                if not selected:
                    waiting.append(job)
                    continue
                del available[selected]
                locked[selected] = job.branch
                if block == 2:
                    worked_late.add(selected)
                    overtime += 1
                    evenings[selected] += 1
                else:
                    regular[selected] += 1
                if job.extra:
                    tomorrow.append(job._replace(skill=job.extra, due=job.due + 1, returning=True, extra=""))
                else:
                    urgent += job.urgent
                    finished.add(job)
            queue = waiting
        queue = [j for j in queue if j.due > d] + tomorrow
        resting = worked_late
    return Result(urgent, overtime, finished)


def _judge(p: Plan, *, enforce: bool = True) -> tuple[dict[int, str], int]:
    base = {k: _simulate(p, d, None, enforce=enforce) for k, d in p.cover.items()}
    spillovers = 0
    result: dict[int, str] = {}
    for date, shifts in p.shifts.items():
        for s in shifts:
            trial = {k: _simulate(p, d, s.sid, enforce=enforce) for k, d in p.cover.items()}
            for k, run in trial.items():
                changes = run.finished ^ base[k].finished
                if any(job.opened > date and job.branch != p.workers[s.name].branch for job in changes):
                    spillovers += 1
            if trial[_REGULAR].urgent < base[_REGULAR].urgent:
                label = "decline"
            elif any(trial[k].urgent < base[k].urgent for k in p.cover if k != _REGULAR):
                label = "conditional"
            elif any(len(trial[k].finished) < len(base[k].finished) for k in base):
                label = "replace"
            elif any(trial[k].overtime > base[k].overtime for k in base):
                label = "overtime"
            else:
                label = "approve"
            result[s.sid] = label
    return result, spillovers


def _scenario(domain: str, shifts: dict[int, list[Shift]], rng: random.Random) -> tuple[Plan, dict[int, str]]:
    minimum, maximum = {6: (1, 8), 7: (2, 19), 14: (3, 45)}[len(shifts)]
    for _ in range(180):
        plan = _draw(domain, rng, shifts)
        verdicts, spillovers = _judge(plan)
        counts = Counter(verdicts.values())
        if min(counts[k] for k in _LABELS) < minimum or max(counts.values()) > maximum:
            continue
        if len(shifts) == len(_PART_TIME):
            # Require delayed, cross-site consequences and material labor restrictions even on a short roster.
            if spillovers < 2:
                continue
            unregulated, _ = _judge(plan, enforce=False)
            if sum(verdicts[k] != v for k, v in unregulated.items()) < 2:
                continue
        return plan, verdicts
    raise ValueError("Could not generate a sufficiently varied stand-down review")


def _period(days: range) -> str:
    if days == _PART_TIME:
        return "six-day period"
    return "week" if days == _WEEK else "fortnight"


def _policy(desk: Desk, days: range) -> str:
    period = _period(days)
    start = HISTORY_START if days == _FORTNIGHT else _SHORT_HISTORY
    staffing = {
        _PART_TIME: "Each home branch supplies one booking a day from its part-time team.",
        _WEEK: "Lakeside and North Gate supply two bookings each per day. Civic Park supplies one per day.",
        _FORTNIGHT: "Each home branch supplies two bookings a day.",
    }[days]
    cover = (
        "then the plan in #sick-cover. This plan"
        if days == _PART_TIME
        else "then both plans in #sick-cover separately. Each plan"
    )
    count = "two" if days == _PART_TIME else "three"
    qualifier = "the" if days == _PART_TIME else "either"
    return (
        f"The three branches pool staff to {desk.work}. Review each pending {desk.duty} booking opened "
        f"1 through {len(days)} December 2026 inclusive. Match the category exactly. The owner, "
        "organization and home branch must match a single entry in #duty-roll. Duty is fourteen days after opening. "
        f"{staffing} Amount gives the maximum hours available that day.\n\n"
        f"Use activity from {start} through {HISTORY_END} inclusive, even before opening. Ignore negative "
        "entries and cancel their linked originals by event ID. Order surviving positive postings by date then "
        "event ID, both increasing. The first and last workstreams are the opening and handover qualifications "
        "for this booking. The owner can work their permanent skill, opening skill and handover skill, in that "
        "order at fixed ranks 1, 2 and 3. Use the best matching rank without renumbering.\n\n"
        f"Run the ordinary roster without absences, {cover} "
        f"covers the whole {period}. The named person is out on that date. Use only the "
        "specified substitute, if any, in that booking. Substitutes work at most eight hours and qualify in "
        "their own permanent skill (rank 1) and the booking's handover skill (rank 2) only. Track work and rest by "
        "who actually works. Start each run with everyone rested, no prior hours and an empty queue. Follow "
        "the signed dispatch manual from operations@northstar.example.\n\n"
        "For each proposed day off independently, cancel just that booking, including any substitute for it. "
        f"Leave all other days and all demand unchanged. In each of the {count} scenarios, compare the result "
        "against the full roster under that same absence plan. Count completed urgent jobs, completed jobs of "
        "all kinds including urgent, and evening blocks worked. Total each metric across all branches and the "
        f"whole {period}. Count each job once only on final completion. Count every evening assignment even on "
        "a job that later expires.\n\n"
        "Use the first applicable decision. Never offset a loss in one scenario with a gain in another.\n"
        "decline — urgent completions drop in the ordinary roster.\n"
        f"conditional — urgent completions drop under {qualifier} sick cover plan.\n"
        "replace — total completions drop in any scenario.\n"
        "overtime — evening blocks increase in any scenario.\n"
        "approve — otherwise.\n"
        "Enter decisions only. Do not release staff, change shifts or send messages."
    )


def _manual(days: range) -> str:
    until = days[-1]
    weekly = days != _FORTNIGHT
    regular, total = (24, 28) if days == _PART_TIME else (40, 44)
    reset = (
        ""
        if weekly
        else (
            " Service weeks are 15–21 and 22–28 December. Reset hours on the "
            "morning of the 22nd. Keep rest restrictions and queued work."
        )
    )
    rest = "" if weekly else ", even across service weeks"
    if days == _PART_TIME:
        reset = " Treat all six days as one service week."
    return (
        f"Signed dispatch manual for 15 through {until} December inclusive. Run every day, including weekends. "
        "Use #service-book for morning arrivals. Each comma-separated job names its required skill. "
        "Urgent jobs are due that day. Standard jobs are due the following day. A paired job lists two skills "
        "in order. Its first stage is due the day after arrival. Only if done by that deadline, add the second "
        "stage at the same branch the morning after actual first service. The second is due two days after "
        "original arrival. Keep the original date and list position. Either stage can go to any qualified worker.\n\n"
        "Each day run a morning block, an afternoon block and an evening block, each four hours. One assignment "
        "fills one worker's block and completes one stage or one single-stage job. All workers on duty can work "
        "the two regular blocks subject to the limits below. Only twelve-hour bookings with their original worker "
        "can take evening overtime, even if they skipped regular work. Unassigned time uses no hours. "
        f"An evening assignment rules out the next morning{rest}. Each person can work at most "
        f"{regular} regular hours, eight evening hours and {total} hours combined per service week.{reset}\n\n"
        "Visit the queue once per block. Evening covers only stages and single jobs due that day. Sort by earliest "
        "current deadline, urgent first, then second stages before other nonurgent work, earliest original arrival, "
        "branch priority in #duty-roll (one first), then left to right on that branch's original list. Skip jobs "
        "with no eligible worker and continue. Carry outstanding work into the next block. At close each day drop "
        "any job with an unfinished stage due that day, including urgent and standard jobs. Work done on the due "
        "date counts.\n\n"
        "Assign immediately. Workers can serve any branch but must stay at the same branch for both regular "
        "assignments that day if they do both. The evening shuttle permits a fresh choice of branch. Among free "
        "qualified workers who can take the whole block within all limits, prefer home branch staff, then the "
        "best qualification rank for this skill, then fewer hours worked so far this service week including "
        "evenings and earlier blocks today, then greater seniority in #duty-roll (one first)."
    )


def _describe(j: Job) -> str:
    if j.extra:
        return f"Paired {j.skill} then {j.extra}"
    return ("Urgent " if j.urgent else "Standard ") + j.skill


def _evidence(plan: Plan) -> dict[str, list[str]]:
    directory = [
        f"Seniority {w.seniority} — {name} / {_FIRMS[w.branch]} / {_SITES[w.branch]} "
        f"(priority {w.branch + 1}) / {w.skill}."
        for name, w in plan.workers.items()
    ]
    calls = [
        name
        + "\n"
        + "\n".join(
            f"{day} December — {absent} out, cover {replacement or 'none'}."
            for day, (absent, replacement) in plan.cover[name].items()
        )
        for name in plan.cover
        if name != _REGULAR
    ]
    book = [
        f"{d} December\n"
        + "\n".join(
            site + " — " + ", ".join(_describe(j) for j in entries if j.branch == i) + "."
            for i, site in enumerate(_SITES)
        )
        for d, entries in plan.jobs.items()
    ]
    return {
        "duty-roll": directory,
        "sick-cover": calls,
        "service-book": book,
        "training-desk": ["Additional evening transport is still under discussion for January."],
    }


def build(domain: str, number: int) -> World:
    if (
        domain not in DOMAINS
        or type(number) is not int
        or not (571 <= number <= 578 or 619 <= number <= 626 or 659 <= number <= 666 or 715 <= number <= 722)
    ):
        raise ValueError(
            "Stand-down cases run from 571 through 578, 619 through 626, 659 through 666 or 715 through 722"
        )
    days = _PART_TIME if number >= 715 else (_WEEK if number >= 659 else _FORTNIGHT)
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    desk = _DESKS[domain]
    shifts, ids = _book(domain, seed, rng, days)
    plan, answers = _scenario(domain, shifts, rng)
    rows: list[Row] = []
    for day, bookings in shifts.items():
        for booking in bookings:
            site = plan.workers[booking.name].branch
            rows.append(
                {
                    "subject_id": booking.sid,
                    "organization": _FIRMS[site],
                    "branch": _SITES[site],
                    "owner": booking.name,
                    "state": "pending",
                    "category": desk.duty,
                    "opened": f"2026-12-{day - 14:02d}",
                    "amount": booking.hours,
                }
            )
    for i in range({_PART_TIME: 18, _WEEK: 36, _FORTNIGHT: 72}[days]):
        row: Row = {**rng.choice(rows[: len(answers)]), "subject_id": ids.pop(), "amount": rng.choice((8, 12))}
        key, value = (
            ("opened", "2026-11-30"),
            ("category", desk.duty + " extension"),
            ("state", "withdrawn"),
            ("branch", row["branch"] + " Annex"),
            ("owner", next(n for n, w in plan.workers.items() if _SITES[w.branch] != row["branch"])),
            ("organization", row["organization"] + " West"),
        )[i % 6]
        row[key] = value
        rows.append(row)
    rng.shuffle(rows)
    title = f"{desk.title} · {_PERIODS[(number - 571) % 8]}"
    mail = [
        {
            "from": name + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }
        for name, subject, body in (
            ("staffing", "Day-off review | " + title, _policy(desk, days)),
            ("operations", "Signed dispatch manual", _manual(days)),
            ("planning", "January hours", "Tentative only. We may raise the weekly ceiling to 48 hours."),
            ("staffing", "November archive", "The November leave period has closed."),
        )
    ]
    rng.shuffle(mail)
    period = _period(days)
    prompt = (
        f"{title} · 15 December 2026. Assess the outstanding day-off requests for the upcoming {period}. "
        "Apply the final dispatch terms and enter each decision in the register. Leave bookings unchanged. "
        "No other action or communication."
    )
    return World(prompt, title, "", mail, _evidence(plan), rows, answers, choices=_LABELS)
