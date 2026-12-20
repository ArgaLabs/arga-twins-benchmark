"""Test withdrawal of individual compatibility amendments on a shared customer platform."""

from __future__ import annotations

import random
from collections.abc import Iterator
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
type Key = tuple[str, str]
type Editions = frozenset[int]
type Rules = dict[int, Editions]
type Bundle = tuple[int, ...]
type Promise = dict[int, Editions]

_FIRMS: tuple[str, ...] = ("Neville Foods", "Neville Fresh", "Canton Electric", "Canton Field")
_SITES: tuple[str, ...] = ("Barton", "Barton Hill", "Ferry", "Harbour", "Harbour East", "Marsh", "North End")
_STAFF: tuple[str, ...] = ("Dee Reid", "Den Reid", "Jules Miles", "Julie Miles")
_EDGES = ((0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (5, 0), (1, 4))
_MODULES = 6
_VERSIONS: tuple[int, ...] = (1, 2, 3, 4)
_CHOICES = ("blocked", "breach", "conflict", "reduced", "compatible")


class Service(NamedTuple):
    title: str
    category: str
    modules: tuple[str, ...]


_WORK = {
    "it_support": Service(
        "Service desk release freeze",
        "support amendment",
        ("Intake", "Triage", "Routing", "Repair", "Assets", "Closure"),
    ),
    "crm_outreach": Service(
        "Account platform release freeze",
        "outreach amendment",
        ("Intake", "Profiles", "Scoring", "Outreach", "Replies", "Review"),
    ),
    "marketing": Service(
        "Campaign release freeze",
        "campaign amendment",
        ("Audience", "Briefs", "Creative", "Publishing", "Reach", "Attribution"),
    ),
    "developer": Service(
        "Build platform release freeze",
        "pipeline amendment",
        ("Source", "Build", "Testing", "Registry", "Deployment", "Monitoring"),
    ),
    "ecommerce": Service(
        "Store platform release freeze",
        "store amendment",
        ("Catalog", "Basket", "Checkout", "Payment", "Shipping", "Returns"),
    ),
}


class Filing(NamedTuple):
    sid: int
    primary: int
    activity: tuple[str, ...]


class Amendment(NamedTuple):
    companion: int
    endorsers: tuple[Key, ...]


class Platform(NamedTuple):
    filings: dict[Key, Filing]
    factory: dict[str, Rules]
    overlays: dict[str, Rules]
    amendments: dict[Key, Amendment]
    promises: dict[str, Promise]


def _activity(domain: str, seed: int, sid: int, streams: list[str]) -> tuple[str, ...]:
    events = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
    void = {e["reverses_event_id"] for e in events if e["units"] < 0}
    latest: dict[str, str] = {}
    for e in events:
        if e["units"] > 0 and e["event_id"] not in void:
            latest[e["workstream"]] = e["occurred_on"]
    return tuple(sorted(latest, key=lambda s: (latest[s], streams.index(s))))


def _withdrawn(plan: Platform, target: Key) -> set[Key]:
    # An amendment with no endorsers is independently certified.
    closed = {target}
    while True:
        affected = {key for key, a in plan.amendments.items() if a.endorsers and all(e in closed for e in a.endorsers)}
        if affected <= closed:
            return closed
        closed.update(affected)


def _bundles(plan: Platform, lost: set[Key]) -> Iterator[Bundle]:
    # Intersect all customer rules per interface before traversing the
    # feedback loop. The extra interface couples modules two and five.
    links: list[Rules] = []
    for site in _SITES:
        joint = dict.fromkeys(_VERSIONS, frozenset(_VERSIONS))
        for firm in _FIRMS:
            key = firm, site
            filing = plan.filings[key]
            local = plan.factory[site].copy()
            for stream in filing.activity:
                local.update(plan.overlays[stream])
            if key not in lost:
                bridges = {filing.primary, plan.amendments[key].companion}
                local = {v: accepts | bridges for v, accepts in local.items()}
            for rev, allowed in local.items():
                joint[rev] &= allowed
        links.append(joint)

    def walk(path: Bundle) -> Iterator[Bundle]:
        slot = len(path)
        if slot == _MODULES:
            yield path
            return
        choices = set(_VERSIONS)
        for (source, target), rules in zip(_EDGES, links, strict=True):
            if target == slot and source < slot:
                choices.intersection_update(rules[path[source]])
            if source == slot and target < slot:
                choices.intersection_update(v for v in _VERSIONS if path[target] in rules[v])
        for version in choices:
            yield from walk((*path, version))

    yield from walk(())


class Review(NamedTuple):
    compatible: bool
    covered: set[str]
    options: set[tuple[int, int]]


def _review(plan: Platform, lost: set[Key]) -> Review:
    compatible = False
    covered: set[str] = set()
    options: set[tuple[int, int]] = set()
    for bundle in _bundles(plan, lost):
        compatible = True
        honored = {
            firm
            for firm, clauses in plan.promises.items()
            if sum(bundle[m] in valid for m, valid in clauses.items()) >= 2
        }
        covered.update(honored)
        if len(honored) == len(_FIRMS):
            options.update(enumerate(bundle))
    return Review(compatible, covered, options)


def _decide(original: Review, new: Review) -> str:
    if not new.compatible:
        return "blocked"
    if new.covered != original.covered:
        return "breach"
    if not new.options:
        return "conflict"
    if original.options - new.options:
        return "reduced"
    return "compatible"


def _sample(domain: str, seed: int, rng: random.Random) -> tuple[Platform, dict[int, str]]:
    streams = rng.sample(workstreams(domain), 6)
    keys = [(f, s) for f in _FIRMS for s in _SITES]
    rng.shuffle(keys)
    ids = rng.sample(range(1, 10001), len(keys))
    filings = {
        key: Filing(sid, rng.choice(_VERSIONS), _activity(domain, seed, sid, streams))
        for key, sid in zip(keys, ids, strict=True)
    }
    for _ in range(200):
        plan = _proposal(rng, filings, streams)
        base = _review(plan, set())
        if len(base.options) < 7:
            continue
        closures = {key: _withdrawn(plan, key) for key in keys}
        if max(map(len, closures.values())) < 8:
            continue
        decisions = {filings[k].sid: _decide(base, _review(plan, closed)) for k, closed in closures.items()}
        distinct = set(decisions.values())
        if (
            {"reduced", "conflict"} <= distinct
            and len(distinct) >= 4
            and list(decisions.values()).count("compatible") <= 18
        ):
            return plan, decisions
    raise ValueError("No interdependent platform")


def _proposal(rng: random.Random, filings: dict[Key, Filing], streams: list[str]) -> Platform:
    keys = list(filings)

    def allow(count: int) -> Editions:
        return frozenset(rng.sample(_VERSIONS, count))

    factory = {site: {v: allow(rng.choice((2, 2, 3))) for v in _VERSIONS} for site in _SITES}
    overlays = {s: {v: allow(rng.choice((2, 2, 3))) for v in rng.sample(_VERSIONS, 2)} for s in streams}
    amendments: dict[Key, Amendment] = {}
    for i, key in enumerate(keys):
        first = filings[key].primary
        companion = rng.choice([v for v in _VERSIONS if v != first])
        parents = rng.sample(keys[:i], rng.choice((1, 1, 1, 2))) if i >= 2 else []
        amendments[key] = Amendment(companion, tuple(parents))
    promises = {f: {m: allow(2) for m in rng.sample(range(_MODULES), 3)} for f in _FIRMS}
    return Platform(filings, factory, overlays, amendments, promises)


def _policy(service: Service) -> str:
    return (
        "Before the release freeze, assess the effect of withdrawing each installed amendment separately. "
        "All customers share one platform. Choose one revision (1, 2, 3 or 4) per module for the entire "
        "platform. A module uses that same revision on every interface and for every customer.\n\n"
        f"Use active {service.category} records opened 1 September through 30 November 2026 inclusive. "
        "Match the category exactly. Require an exact customer and owner pair from #client-desk and "
        "a branch on #interface-map. Each customer has one amendment per branch. Use the signed replacements "
        "from control@northstar.example in place of the corresponding posted lines before any checks.\n\n"
        "Each branch manages one directed interface. For each customer at that branch, start from the "
        "branch's factory rules on the map. In each rule the number before the arrow is the sending "
        "module's revision. The list after it gives all permitted revisions of the receiving module.\n\n"
        f"Read that filing's activity from {HISTORY_START} through {HISTORY_END} inclusive. Remove every "
        "negative posting and the original it reverses by event ID. Use every workstream with surviving "
        "positive activity once. Order the streams by each one's most recent surviving date, earliest first. "
        "Apply their rows from #field-standards in that order. "
        "For equal dates apply streams in published order from top to bottom. Each row replaces the entire "
        "receiving list for its specified sending revision only. Other sending revisions keep their prior "
        "lists. With no surviving activity retain the factory rules.\n\n"
        "An installed amendment then adds two receiving revisions for every sending revision at that one "
        "customer and branch. Add the register amount and the companion in #amendment-book as two separate "
        "allowed revisions. On withdrawal remove just this added permission. Either revision still applies "
        "where already allowed by the underlying rules. Every customer's interface rules stay in force.\n\n"
        "Initially all amendments are installed. For each proposal start fresh and withdraw only the named "
        "amendment first. Then withdraw any other amendment that has lost ALL its listed endorsements. "
        "Each endorser is another customer and branch filing, and its endorsement lasts only while that "
        "filing's amendment remains installed. One surviving endorsement is sufficient. Independent entries "
        "need none. Repeat to stability. Do not restore the target or any withdrawn amendment.\n\n"
        "A compatible configuration satisfies every interface rule for every customer after those changes. "
        "For a customer to receive the promised service, at least two of its three #client-terms clauses "
        "must hold. A clause holds if the chosen revision of that module is in its listed set. Full service "
        "requires a single compatible configuration meeting every customer's promise together.\n\n"
        "Use the first applicable verdict. Mark blocked if there is no compatible configuration. Mark breach "
        "if some customer cannot get its promise in any compatible configuration, even disregarding other "
        "customers' promises. Mark conflict if each promise is attainable separately but full service is "
        "impossible. Otherwise compare the full service options before and after withdrawal. For each module "
        "keep every revision appearing in at least one full service configuration. Mark reduced if any "
        "module loses any such revision, or compatible if none does. Losing a combination alone is harmless "
        "when each module retains its options. Record only the individual verdicts."
    )


def _boards(
    service: Service, plan: Platform, owners: dict[str, str], rng: random.Random
) -> tuple[dict[str, list[str]], str]:
    def versions(values: Editions) -> str:
        return ",".join(str(v) for v in sorted(values))

    def rules(table: Rules) -> str:
        return " / ".join(f"{rev} -> {versions(table[rev])}" for rev in sorted(table))

    def line(key: Key, item: Amendment) -> str:
        endorsers = " or ".join(" / ".join(pair) for pair in item.endorsers) or "independent"
        return f"{key[0]} / {key[1]} — companion {item.companion} | {endorsers}."

    def clauses(firm: str, items: Promise) -> str:
        return f"{firm} — " + " / ".join(f"{service.modules[m]} {versions(v)}" for m, v in items.items()) + "."

    amendments = plan.amendments.copy()
    promises = plan.promises.copy()
    corrections = ["Replace these entire entries in the December freeze review.", "Amendment book"]
    for key in rng.sample(list(amendments), 6):
        signed = amendments[key]
        older = rng.choice([v for v in _VERSIONS if v not in (plan.filings[key].primary, signed.companion)])
        amendments[key] = Amendment(older, ())
        corrections.append(line(key, signed))
    corrections.append("Client terms")
    for firm in rng.sample(_FIRMS, 2):
        current = plan.promises[firm]
        m = rng.choice(list(current))
        promises[firm] = {**current, m: frozenset(_VERSIONS) - current[m]}
        corrections.append(clauses(firm, current))
    mapping = [
        f"{site} — {service.modules[a]} to {service.modules[b]} | {rules(plan.factory[site])}."
        for site, (a, b) in zip(_SITES, _EDGES, strict=True)
    ]
    chat = {
        "client-desk": [f"{firm} — {owner}." for firm, owner in owners.items()],
        "interface-map": mapping,
        "field-standards": [
            "Apply from top to bottom for ties\n"
            + "\n".join(f"{stream} — {rules(table)}." for stream, table in plan.overlays.items())
        ],
        "amendment-book": ["\n".join(line((firm, s), amendments[firm, s]) for s in _SITES) for firm in _FIRMS],
        "client-terms": [clauses(firm, items) for firm, items in promises.items()],
        "next-release": ["For next quarter we plan to allow separate revisions for individual customers."],
    }
    for posts in chat.values():
        rng.shuffle(posts)
    return chat, "\n".join(corrections)


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 707 <= number <= 714:
        raise ValueError("Unknown release freeze")
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    service = _WORK[domain]
    rng = random.Random(seed)
    plan, answers = _sample(domain, seed, rng)
    owners = dict(zip(_FIRMS, rng.sample(_STAFF, len(_STAFF)), strict=True))
    rows: list[Row] = [
        {
            "subject_id": f.sid,
            "organization": firm,
            "branch": site,
            "owner": owners[firm],
            "state": "active",
            "opened": rng.choice(("2026-09-01", "2026-10-19", "2026-11-30")),
            "category": service.category,
            "amount": f.primary,
        }
        for (firm, site), f in plan.filings.items()
    ]
    extras = rng.sample([sid for sid in range(1, 10001) if sid not in answers], 45)
    for index, sid in enumerate(extras):
        item = {**rng.choice(rows[: len(answers)]), "subject_id": sid}
        field, change = (
            ("state", "retired"),
            ("category", service.category + " draft"),
            ("opened", rng.choice(("2026-08-31", "2026-12-01"))),
            ("owner", owners[_FIRMS[(_FIRMS.index(item["organization"]) + 1) % len(_FIRMS)]]),
            ("branch", "North End East"),
        )[index % 5]
        item[field] = change
        rows.append(item)
    rng.shuffle(rows)
    chat, edits = _boards(service, plan, owners, rng)
    title = service.title
    prompt = (
        f"{title} · 15 December 2026. Review the individual rollback proposals for the shared platform. "
        "Record the verdict for each installed amendment under the current change policy. Do not change "
        "any configurations, contact customers or take any other actions."
    )
    mail = [
        {
            "from": sender + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }
        for sender, subject, body in (
            ("release", f"Change policy | {title}", _policy(service)),
            ("control", "Signed replacements | December freeze", edits),
            ("product", "January discussion", "Could next quarter's agreements protect whole combinations?"),
            ("release", "Retired policy | November", "The former policy required every listed endorser to remain."),
        )
    ]
    rng.shuffle(mail)
    return World(prompt, title, "", mail, chat, rows, answers, choices=_CHOICES)
