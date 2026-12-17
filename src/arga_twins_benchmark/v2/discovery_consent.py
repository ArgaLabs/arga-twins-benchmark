"""Small consent dockets with local restrictions and conditional delegation."""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, NamedTuple

from .discovery_evidence import World
from .selection import DOMAINS


class Service(NamedTuple):
    title: str
    purposes: tuple[str, str, str]
    teams: tuple[str, ...]
    other: str


_SERVICES = {
    "it_support": Service(
        "Support file access",
        ("device log", "mailbox recovery", "account history"),
        ("Endpoint", "Recovery", "Identity", "Workplace", "Helpdesk", "Systems"),
        "device log retention",
    ),
    "crm_outreach": Service(
        "Client contact permissions",
        ("renewal call", "partner introduction", "research invitation"),
        ("Renewals", "Partnerships", "Research", "Success", "Growth", "Engagement"),
        "renewal call survey",
    ),
    "marketing": Service(
        "Customer media releases",
        ("event photo", "customer quote", "case study"),
        ("Events", "Editorial", "Stories", "Brand", "Creative", "Publicity"),
        "event photo archive",
    ),
    "developer": Service(
        "Engineering data access",
        ("build log", "error trace", "production sample"),
        ("Builds", "Diagnostics", "Reliability", "Platform", "Testing", "Release"),
        "build log retention",
    ),
    "ecommerce": Service(
        "Delivery record access",
        ("collection slip", "delivery photo", "address history"),
        ("Collection", "Delivery", "Verification", "Logistics", "Dispatch", "Returns"),
        "collection slip archive",
    ),
}
_FIRMS = ("Palatine Foods", "Palatine Foodservice", "Rialto Trading", "Rialto Trading West")
_SITES: tuple[str, ...] = ("Civic Park", "Civic Place")
_DIRECTORS = ("maia.holt", "maria.holt", "elliot.wood", "ellis.wood")
_STEWARDS = ("Helen Lee", "Helena Lee", "Sam Crow", "Sue Crow", "Ari Bell", "Asha Bell", "Theo Reed", "Tia Reed")
_STAFF: tuple[str, ...] = ("Jon Lin", "Jamie Dean", "Nell Oak", "Neve Low", "Ana Diaz", "Cal Kim")
_CASES = ("Sparrow", "Riverside", "Bramble", "Orchard", "Mercury", "Westgate", "Lantern", "Fern")
_PRIVACY = "Privacy"
_CONTROL = "Assurance"
_LEVELS: tuple[str, ...] = ("withhold", "home only", "cover allowed")
_USE = {
    "it_support": "let the support desks inspect employee records for troubleshooting",
    "crm_outreach": "make client contact details available for a specific type of outreach",
    "marketing": "release customer material to the teams preparing a campaign",
    "developer": "allow engineers to examine customer data for a fault investigation",
    "ecommerce": "share customer documents with the teams investigating a delivery",
}

type Row = dict[str, Any]
type File = tuple[str, str, str]  # Customer, site, purpose.


class Proposal(NamedTuple):
    author: str
    level: str
    endorsed: bool
    rescinded: bool


class Agreement(NamedTuple):
    director: str
    stewards: dict[str, str]
    rights: dict[str, str]
    excluded: str
    onward: bool


@dataclass(frozen=True)
class Plan:
    principals: dict[str, Agreement]
    proposals: dict[File, Proposal]
    staff: dict[str, str]
    desks: dict[str, tuple[str, str, str]]
    checks: tuple[str, str]


@dataclass(frozen=True)
class Decision:
    status: str
    recipients: frozenset[str]


def _register(service: Service, rng: random.Random) -> list[Row]:
    rows: list[Row] = []

    def add(firm: str, branch: str, purpose: str, day: int, state: str = "pending") -> None:
        rows.append(
            {
                "organization": firm,
                "branch": branch,
                "owner": rng.choice(_STAFF),
                "category": purpose,
                "opened": f"2026-12-{day:02d}",
                "amount": rng.randint(1, 5),
                "state": state,
            }
        )

    for firm in _FIRMS:
        first, second, last = rng.sample(range(2, 13), 3)
        for branch in _SITES:
            for purpose, day in zip(service.purposes, rng.sample((first, second, last), 3), strict=True):
                add(firm, branch, purpose, day)
            add(firm, branch, rng.choice(service.purposes), first, "paused")
            add(firm, branch, rng.choice(service.purposes), rng.choice((1, 13)))
            add(firm, branch, service.other, second)
        add(firm, "Civic Park East", rng.choice(service.purposes), last)
    rng.shuffle(rows)
    for row, sid in zip(rows, rng.sample(range(1, 10001), len(rows)), strict=True):
        row["subject_id"] = sid
    return rows


def _terms(service: Service, rng: random.Random) -> Plan:
    directors = rng.sample(_DIRECTORS, 4)
    stewards = iter(rng.sample(_STEWARDS, 8))
    principals: dict[str, Agreement] = {}
    proposals: dict[File, Proposal] = {}
    for i, firm in enumerate(_FIRMS):
        contacts = {site: next(stewards) for site in _SITES}
        levels = rng.sample(("home only", "cover allowed", rng.choice(("cover allowed", "withhold"))), 3)
        rights: dict[str, str] = dict(zip(service.purposes, levels, strict=True))
        principals[firm] = Agreement(directors[i], contacts, rights, rng.choice(service.teams), i % 2 == 0)
        keys = [(firm, site, purpose) for site in _SITES for purpose in service.purposes]
        for j, key in enumerate(rng.sample(keys, 5)):
            _, site, purpose = key
            writer = contacts[site] if j != 0 else contacts[next(s for s in _SITES if s != site)]
            change = rng.choice([x for x in _LEVELS if x != rights[purpose]])
            proposals[key] = Proposal(writer, change, j in (0, 1, 2, 4), j == 4)
    staff = dict(zip(_STAFF, rng.sample(service.teams, 6), strict=True))
    first, second, third = rng.sample(service.teams[3:], 3)
    cover = (first, second, third)
    desks = {name: (service.teams[i], cover[i], cover[(i + 1) % 3]) for i, name in enumerate(service.purposes)}
    checks = (rng.choice(service.teams[:2]), third)
    return Plan(principals, proposals, staff, desks, checks)


def _permission(plan: Plan, key: File, skip: str) -> str:
    firm, site, purpose = key
    account = plan.principals[firm]
    level = account.rights[purpose]
    proposal = plan.proposals.get(key)
    if not proposal or skip == "local":
        return level
    if proposal.rescinded and skip != "withdrawal":
        return level
    if proposal.author != account.stewards[site] and skip != "site":
        return level
    if not proposal.endorsed and skip == "strict":
        return level
    if _LEVELS.index(proposal.level) < _LEVELS.index(level) or skip == "signature":
        return proposal.level
    return proposal.level if proposal.endorsed and skip != "expansion" else level


def _decide(service: Service, rows: list[Row], plan: Plan, skip: str = "") -> dict[int, Decision]:
    active = [
        r
        for r in rows
        if r["organization"] in plan.principals
        and r["branch"] in _SITES
        and r["category"] in service.purposes
        and r["state"] == "pending"
        and "2026-12-02" <= r["opened"] <= "2026-12-12"
    ]
    authors: dict[tuple[str, str], set[str]] = defaultdict(set)
    for row in active:
        authors[row["organization"], row["opened"]].add(plan.staff[row["owner"]])
    decisions: dict[int, Decision] = {}
    for row in active:
        firm, site, purpose = row["organization"], row["branch"], row["category"]
        account = plan.principals[firm]
        level = _permission(plan, (firm, site, purpose), skip)
        blocked = authors[firm, row["opened"]].copy()
        if skip == "peer":
            blocked = {plan.staff[row["owner"]]}
        if skip != "veto":
            blocked.add(account.excluded)
        home, relief, reserve = plan.desks[purpose]
        candidates = [] if level == "withhold" else [home]
        if level == "cover allowed":
            candidates.append(relief)
            if account.onward or skip == "onward":
                candidates.append(reserve)
        lead = next((p for p in candidates if p not in blocked), None)
        checker = None
        failed_check = False
        if lead and purpose == service.purposes[2]:
            checker = next((p for p in plan.checks if p not in blocked and p != lead), None)
            failed_check = checker is None
        if not lead or failed_check:
            recipients = {_PRIVACY}
            status = "review"
        else:
            recipients = {lead}
            if checker:
                recipients.add(checker)
            status = "advance"
        if failed_check or (lead and lead != home):
            recipients.add(_CONTROL)
        decisions[row["subject_id"]] = Decision(status, frozenset(recipients))
    return decisions


def _select(service: Service, rows: list[Row], rng: random.Random) -> tuple[Plan, dict[int, Decision]]:
    for _ in range(5000):
        plan = _terms(service, rng)
        outcomes = _decide(service, rows, plan)
        visible = {
            team: {i for i, x in outcomes.items() if team in x.recipients}
            for team in (*service.teams, _PRIVACY, _CONTROL)
        }
        if (
            min(map(len, visible.values())) >= 1
            and len({frozenset(ids) for ids in visible.values()}) == len(visible)
            and 5 <= len(visible[_PRIVACY]) <= 13
            and visible[_PRIVACY] & visible[_CONTROL]
            and all(
                _decide(service, rows, plan, skip) != outcomes
                for skip in ("withdrawal", "site", "signature", "expansion", "strict", "peer", "veto", "onward")
            )
        ):
            return plan, outcomes
    raise ValueError("No consequential consent terms")


def _letter(signer: str, subject: str, body: str) -> Row:
    return {
        "from": signer + "@northstar.example",
        "to": ["owner@gmail-twin.local"],
        "subject": subject,
        "body": body,
        "labels": ["INBOX"],
    }


def _policy(domain: str, service: Service, title: str) -> Row:
    return _letter(
        "privacy",
        f"December instructions | {title}",
        f"Decide whether we may {_USE[domain]}. Each register amount counts individual permissions requested. "
        "Take every pending request opened from 2026-12-02 through 2026-12-12 inclusive for a customer in "
        "#company-secretaries, at one of its contracted sites, for an exact purpose in #service-cover. "
        "Use exact names throughout.\n\n"
        "Only the listed director for each customer can sign its agreement or countersign a change. "
        "The agreement sets the default for each purpose. A signed petition from the current steward for "
        "that exact site replaces the default there if it tightens consent. A relaxation also needs the "
        "director's countersignature for that site and purpose. The order from tightest to broadest is "
        "withhold, home only, cover allowed. Countersigning alone changes nothing. "
        "Apply the current appointments and withdrawals in #filing-changes to the whole close.\n\n"
        "Keep the work independent. For a given customer and opening day, bar every team that employs a "
        "register owner of any request in scope that day, across its sites and purposes, even withheld items. "
        "The customer's permanent exclusion also bars a team. Neither duty below can go to a barred team.\n\n"
        "Withhold means no lead. Otherwise use the home team if clear. Only 'cover allowed' permits a substitute. "
        "If home is barred, try the deputy. If that too is barred, try the reserve only with the customer's "
        "express onward authority. Never bypass an available team.\n\n"
        f"Requests for {service.purposes[2]} also require an independent checker. With a lead in place, take the first "
        "clear checker distinct from the lead in the stated order. Home only still permits this check. "
        "Never change lead to find a checker.\n\n"
        "Mark advance when every required duty is filled, otherwise review. Record every in-scope decision. "
        "For an advance disclose only to the lead and any required checker. For a review disclose to Privacy "
        "instead, with no operational handoff. In addition, Assurance receives each advance led by a "
        "substitute and each review caused by a missing checker after a lead was found. Nothing else.\n\n"
        "Use #staff-directory for employment and destinations. Send exactly one summary per listed team, "
        "including Privacy and Assurance. Split its authorized record IDs by final decision and total the raw "
        "request amounts for each list. Empty lists total zero. No combined report or other disclosures.",
    )


def _documents(plan: Plan, mail: list[Row], chat: dict[str, list[str]], moved: set[str], rng: random.Random) -> None:
    locations = dict(zip(_SITES, ("park-desk", "place-desk"), strict=True))
    chat["company-secretaries"] = ["Current signing authorities for the December close. Older mandates have expired."]
    chat["filing-changes"] = [
        "Final company resolutions. A withdrawal cancels the petition even if countersigned. "
        "Fall back to the signed agreement. These appointments supersede the corresponding agreement entries."
    ]
    for site, room in locations.items():
        chat[room] = [f"Signed petitions from {site}. The opening name is the signatory."]
    for firm, agreement in plan.principals.items():
        signer = agreement.director
        chat["company-secretaries"].append(f"{firm} — {signer}@northstar.example")
        terms = [
            "December agreement signed on behalf of " + firm + ".",
            f"Exclude {agreement.excluded} from every duty. Onward authority is "
            + ("granted." if agreement.onward else "refused."),
        ]
        for i, site in enumerate(_SITES):
            person = agreement.stewards[_SITES[1 - i] if firm in moved else site]
            terms.append(f"{site} — {person} signs in #{locations[site]}.")
        if firm in moved:
            chat["filing-changes"].append(f"{firm} exchanged its two stewards. Each now signs for the other's site.")
        terms.extend(f"{purpose} — {level}" for purpose, level in agreement.rights.items())
        mail.append(_letter(signer, f"Signed agreement | {firm}", "\n".join(terms)))
        signed = [f"I countersign only the following changes for {firm}. Verify the site signatures separately."]
        unapproved: list[str] = []
        for (company, site, purpose), petition in plan.proposals.items():
            if company != firm:
                continue
            chat[locations[site]].append(f"{petition.author} — For {firm}, change {purpose} to {petition.level}.")
            (signed if petition.endorsed else unapproved).append(f"{site} / {purpose}")
            if petition.rescinded:
                chat["filing-changes"].append(f"{firm} / {site} / {purpose} — petition withdrawn.")
        subject = f"December amendments | {firm}"
        mail.append(_letter(signer, subject, "\n".join(signed)))
        if firm in moved:
            other = _DIRECTORS[_DIRECTORS.index(signer) ^ 1]
            mail.append(_letter(other, subject, f"I countersign this change for {firm}.\n" + "\n".join(unapproved)))
    for room in locations.values():
        opening, *posts = chat[room]
        rng.shuffle(posts)
        chat[room] = [opening, *posts]


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 267 <= number <= 274:
        raise ValueError("Consent cases run from 267 through 274 in a supported domain")
    rng = random.Random(210000 + 10000 * DOMAINS.index(domain) + number)
    service = _SERVICES[domain]
    title = f"{service.title} for {_CASES[number - 267]}"
    rows = _register(service, rng)
    plan, decisions = _select(service, rows, rng)
    prompt = (
        f"{service.title} · 15 December 2026. Finish the consent review under the current customer agreements. "
        "Record the decisions and complete the confidential handoffs. Leave unrelated records untouched. "
        "No external contact or follow-through."
    )
    mail = [_policy(domain, service, title)]
    chat: dict[str, list[str]] = {}
    # Ensure an expired signature and a change of steward each affect a real decision or handoff.
    firms = {r["subject_id"]: r["organization"] for r in rows}
    moved: set[str] = set()
    for omission in ("site", "signature"):
        alternate = _decide(service, rows, plan, omission)
        moved.add(rng.choice(sorted({firms[sid] for sid in decisions if alternate[sid] != decisions[sid]})))
    if len(moved) == 1:
        moved.add(rng.choice(sorted(set(_FIRMS) - moved)))
    _documents(plan, mail, chat, moved, rng)
    rng.shuffle(mail)
    chat["service-cover"] = [
        "For each purpose read home, deputy, reserve in that order.",
        *(purpose + " — " + ", ".join(desks) for purpose, desks in plan.desks.items()),
        "Independent checkers in order — " + ", ".join(plan.checks),
    ]
    rooms = {team: f"{team.lower()}-files" for team in (*service.teams, _PRIVACY, _CONTROL)}
    chat["staff-directory"] = [
        *(f"{employee} works in {team}. Deliver to #{rooms[team]}." for employee, team in plan.staff.items()),
        *(f"{team} receives files in #{rooms[team]}." for team in (_PRIVACY, _CONTROL)),
    ]
    for team, room in rooms.items():
        chat[room] = [f"{team} handoffs. Keep customer files inside the authorized team."]
    chat["account-desk"] = ["The old combined return has been discontinued."]
    expected = {sid: d.status for sid, d in decisions.items()}
    distribution = {
        room: tuple(sorted(i for i, d in decisions.items() if team in d.recipients)) for team, room in rooms.items()
    }
    return World(prompt, title, "account-desk", mail, chat, rows, expected, distribution)
