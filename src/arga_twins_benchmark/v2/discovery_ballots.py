"""Count partner selections with conflicts, proxy chains and ranked runoffs."""

from __future__ import annotations

import random
from collections import Counter
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_PANEL: tuple[str, ...] = ("Alma", "Blair", "Chen", "Dima", "Eli", "Faye", "Gray", "Hiro", "Inez", "Jon")
_CONTACTS = ("Anita", "Iris", "Jae", "Kay", "Lin", "Mira", "Pete", "Remy", "Sky", "Tess")
_FIRMS = (
    "Bolton Services",
    "Bolton Supply",
    "Marsh Stores",
    "Marsh Stores West",
    "Terrace Retail",
    "Terrace Retail Partners",
    "Fairview Goods",
    "Fairview Grocery",
)
_BRANCHES: tuple[str, ...] = ("Civic Park", "Civic Park East", "North End", "North Landing")
_CODES = "ABCDEFGH"
_LABELS = ("selected", "alternate", "declined", "ineligible", "deferred")


class Brief(NamedTuple):
    title: str
    mission: str
    programs: tuple[str, str]


_BRIEFS = {
    "it_support": Brief(
        "Service desk host elections",
        "The technology council voted on branches to host support pilots and technician workshops.",
        ("support pilot", "technician workshop"),
    ),
    "crm_outreach": Brief(
        "Client advisory elections",
        "The customer council voted on partner representatives for roundtables and account clinics.",
        ("client roundtable", "account clinic"),
    ),
    "marketing": Brief(
        "Campaign partner elections",
        "The editorial council voted on lead contributors for customer stories and joint campaigns.",
        ("customer story", "joint campaign"),
    ),
    "developer": Brief(
        "Design partner elections",
        "The engineering council voted on partner sites for tooling trials and compatibility testing.",
        ("tooling trial", "compatibility test"),
    ),
    "ecommerce": Brief(
        "Fulfillment partner elections",
        "The logistics council voted on branches to host depot trials and carrier demonstrations.",
        ("depot trial", "carrier demonstration"),
    ),
}


class Application(NamedTuple):
    sid: int
    merit: int
    opened: int
    advisor: str | None


class Hearing(NamedTuple):
    topic: str
    applications: dict[str, Application]
    denied: str
    proxies: dict[str, str]
    rankings: dict[str, str]


def _count(hearings: list[Hearing], *, rotate: bool = True) -> dict[int, str]:
    results: dict[int, str] = {}
    winners: list[str] = []
    for h in hearings:
        barred = {h.denied}
        if rotate:
            barred.update(winners[-2:])
        standing = {k: a for k, a in h.applications.items() if k not in barred}
        for k, a in h.applications.items():
            if k not in standing:
                results[a.sid] = "ineligible"

        recused = {a.advisor for a in standing.values()}
        votes: list[str] = []
        for seat in _PANEL:
            while seat not in recused and seat in h.proxies:
                seat = h.proxies[seat]
            if seat not in recused:
                votes.append(h.rankings[seat])
        if len(votes) < 5:
            winners.append("")
            results.update((a.sid, "deferred") for a in standing.values())
            continue

        approvals = Counter(k for ranking in votes for k in ranking[:3])
        # Each new tally takes precedence over the previous tie breakers.
        priority = {k: (approvals[k], a.merit, -a.opened, -a.sid) for k, a in standing.items()}
        finalists = sorted(standing, key=priority.__getitem__, reverse=True)[:4]
        while True:
            totals = Counter(next(k for k in vote if k in finalists) for vote in votes)
            finalists.sort(key=lambda k: totals[k], reverse=True)
            if len(finalists) == 2:
                break
            finalists.pop()
        winner, alternate = finalists
        winners.append(winner)
        for k, a in standing.items():
            results[a.sid] = "selected" if k == winner else "alternate" if k == alternate else "declined"
    return results


def _hearings(entries: dict[str, dict[str, Application]], rng: random.Random) -> tuple[list[Hearing], dict[str, str]]:
    for _ in range(200):
        meetings: list[Hearing] = []
        for topic, candidates in entries.items():
            first, second, holder, other, substitute = rng.sample(_PANEL, 5)
            proxies = {first: second, second: holder, other: substitute}
            rankings = {name: "".join(rng.sample(_CODES, len(_CODES))) for name in _PANEL}
            meetings.append(Hearing(topic, candidates, rng.choice(_CODES), proxies, rankings))

        posted = {h.topic: h.denied for h in meetings}
        for h in rng.sample(meetings, 6):
            posted[h.topic] = rng.choice(_CODES.replace(h.denied, ""))
        answers = _count(meetings)
        if not 8 <= Counter(answers.values())["selected"] <= 11:
            continue
        alternatives = (
            _count(meetings, rotate=False),
            _count([h._replace(proxies={}) for h in meetings]),
            _count([h._replace(denied=posted[h.topic]) for h in meetings]),
        )
        if all(sum(other[s] != v for s, v in answers.items()) >= 8 for other in alternatives):
            return meetings, posted
    raise ValueError("Inconclusive partner elections")


_RULES = (
    "Use the category order in #council-agenda, from first hearing to last. Each category elects one partner "
    "and one alternate. Take every pending application opened 2 through 13 December 2026 inclusive for an "
    "exact agenda category at a listed company and branch in #council-directory. Apply the signed branch "
    "corrections from records@northstar.example first. Each company has one such filing per hearing. "
    "The letter on the directory is its ballot code throughout. Ignore archive categories and keep all "
    "unlisted or out-of-scope records untouched.\n\n"
    "Eligibility. Start each hearing by marking ineligible the company denied certification in #roll-call "
    "for that hearing and every company selected in either of the preceding two hearings. Start with no "
    "previous selections. A deferred hearing counts as a hearing with no selection. Alternates can stand "
    "again immediately unless otherwise ineligible. Apply the signed certification changes from "
    "council@northstar.example before counting anything.\n\n"
    "Independence. The ten panel members are listed in #panel-register. A member who advised any standing "
    "application must recuse for that entire hearing. Ignore ineligible applications when finding conflicts. "
    "For each standing application use its linked journal from 2026-11-24 through 2026-12-14 inclusive, even "
    "before opening. Ignore negative entries and remove each original they reverse by event ID. The adviser "
    "is the member covering the workstream of the latest remaining positive entry by date, then higher "
    "event ID. No such entry means no adviser. Freeze the recusals before the shortlist.\n\n"
    "Representation. Each panel member has one seat. The absent members in #roll-call delegate their seats "
    "to the named proxies. Everyone else is present. Trace each seat through successive delegations until a "
    "present holder is reached. If the original member or anyone in that chain is recused, lose that seat. "
    "Every represented seat casts the final holder's own ranking from #panel-ballots, even when the holder "
    "also votes for other seats. Count each seat separately. With fewer than five represented seats "
    "mark all standing applications deferred and stop this hearing.\n\n"
    "Shortlist. Ballots rank all companies left to right, best first. Each represented seat approves the "
    "first three letters as printed. Disregard approvals for ineligible firms without filling the gaps. "
    "Take the four standing firms with the most approvals. Break ties by higher technical score (register "
    "amount), then earlier opening, then lower numeric register ID. This determines the full shortlist order.\n\n"
    "Runoff. Each represented seat now votes for its highest ranked remaining finalist anywhere on its "
    "ballot. Rank the finalists by votes, retaining the preceding round's order among ties. Use shortlist "
    "order for the first round. Eliminate just the last finalist, transfer votes and repeat, even with a "
    "majority, until one remains. Mark that winner selected and the last eliminated alternate. Mark every "
    "other standing application declined. Record decisions only. Do not send notices or take further action."
)


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 323 <= number <= 330:
        raise ValueError("Council ballots require 323 through 330")
    brief = _BRIEFS[domain]
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    streams = workstreams(domain)
    advisors = dict(zip(streams, rng.sample(_PANEL, len(streams)), strict=True))
    firms = dict(zip(_CODES, rng.sample(_FIRMS, len(_CODES)), strict=True))
    sites = {code: rng.sample(_BRANCHES, 2) for code in _CODES}
    corrected = set(rng.sample(_CODES, 4))
    agenda = [f"{stream} / {program}" for stream in streams for program in brief.programs]
    rng.shuffle(agenda)
    ids = iter(rng.sample(range(1, 10001), len(agenda) * len(firms) * 3))
    rows: list[dict[str, Any]] = []
    applicants: dict[str, dict[str, Application]] = {}
    for topic in agenda:
        applicants[topic] = {}
        for code, company in firms.items():
            for branch in sites[code]:
                row: dict[str, Any] = {
                    "subject_id": next(ids),
                    "organization": company,
                    "branch": branch,
                    "category": topic,
                    "opened": f"2026-12-{rng.randint(2, 13):02d}",
                    "amount": rng.randint(70, 92),
                    "owner": rng.choice(_CONTACTS),
                    "state": "pending",
                }
                rows.append(row)
                if branch != sites[code][int(code in corrected)]:
                    continue
                sid = row["subject_id"]
                events = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
                void = {e["reverses_event_id"] for e in events if e["units"] < 0}
                live = [e for e in events if e["units"] > 0 and e["event_id"] not in void]
                advisor = advisors[live[-1]["workstream"]] if live else None
                applicants[topic][code] = Application(sid, row["amount"], int(row["opened"][-2:]), advisor)
                extra = {**row, "subject_id": next(ids)}
                match rng.randrange(3):
                    case 0:
                        extra["opened"] = f"2026-12-{rng.choice((1, 14)):02d}"
                    case 1:
                        extra["state"] = "suspended"
                    case _:
                        extra["category"] = topic + " archive"
                rows.append(extra)
    rng.shuffle(rows)
    meetings, posted = _hearings(applicants, rng)
    prompt = (
        f"{brief.title} · 15 December 2026. {brief.mission} Recount the elections under the corrected "
        "rules and record each application's outcome in the register. Leave all other records untouched. "
        "Do not contact anyone."
    )

    def letter(sender: str, subject: str, body: str) -> dict[str, Any]:
        return {
            "from": f"{sender}@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }

    mail = [
        letter("council", f"Signed procedure | {brief.title}", _RULES),
        letter(
            "records",
            "Signed branch corrections",
            "These branch substitutions apply to every hearing. Keep the original ballot codes.\n"
            + "\n".join(f"{firms[k]} now stands at {sites[k][1]}." for k in sorted(corrected)),
        ),
        letter(
            "council",
            "Signed certification changes",
            "Replace the roll-call denial for each hearing below with this single denial. "
            "All other denials and proxy appointments stand.\n"
            + "\n".join(f"{h.topic} — deny {h.denied}." for h in meetings if h.denied != posted[h.topic]),
        ),
        letter("planning", "January draft", "For discussion only. Next quarter we may reduce the rotation period."),
    ]
    chat = {
        "council-directory": [f"{k} — {firm} / {sites[k][0]}" for k, firm in firms.items()],
        "council-agenda": [f"Hearing {index} — {topic}" for index, topic in enumerate(agenda, 1)],
        "panel-register": [
            f"{name} — {next((s for s, n in advisors.items() if n == name), 'independent')}" for name in _PANEL
        ],
        "roll-call": [
            f"{h.topic} — deny {posted[h.topic]}. "
            + " ".join(f"{seat} appoints {proxy}." for seat, proxy in h.proxies.items())
            for h in meetings
        ],
        "panel-ballots": [
            h.topic + "\n" + "\n".join(f"{name} — {rank}" for name, rank in h.rankings.items()) for h in meetings
        ],
    }
    return World(prompt, brief.title, "", mail, chat, rows, _count(meetings), choices=_LABELS)
