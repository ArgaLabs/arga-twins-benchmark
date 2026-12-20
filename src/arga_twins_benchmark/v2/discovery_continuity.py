"""Choose a six-sponsor continuity plan under correlated carrier and regional outages."""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, replace

from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Site = tuple[str, str]
type Drill = tuple[str, str, str]

_CARRIERS = ("Gannet", "Kestrel", "Merlin", "Petrel")
_REGIONS = ("North", "Central", "Coastal", "West", "Metro", "South", "East", "Highlands")
_PURPOSE = {
    "it_support": "keep critical help desk and equipment services running at the branches",
    "crm_outreach": "keep partner and customer accounts staffed during service interruptions",
    "marketing": "keep regional campaigns running during a distribution outage",
    "developer": "maintain engineering services when a hosting region goes offline",
    "ecommerce": "keep order handling and returns running during a carrier disruption",
}


@dataclass(frozen=True)
class Contract:
    carrier: str
    first: str
    second: str


@dataclass(frozen=True)
class Sponsor:
    sid: int
    firm: str
    carrier: str
    region: str
    qualified: frozenset[str]
    endorsed: bool
    amount: int


def _sponsors(
    w: World, domain: str, seed: int, contracts: dict[Site, Contract], floors: dict[str, int]
) -> list[Sponsor]:
    rows = {row["subject_id"]: row for row in w.rows}
    sponsors: list[Sponsor] = []
    for sid, decision in sorted(w.expected.items()):
        row = rows[sid]
        contract = contracts[row["organization"], row["branch"]]
        history = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
        [region] = {e["region"] for e in history}
        reversed_ids = {e["reverses_event_id"] for e in history}
        units: Counter[str] = Counter()
        for e in history:
            if e["units"] > 0 and e["event_id"] not in reversed_ids:
                units[e["workstream"]] += e["units"]
        endorsed = decision == "advance"
        qualified = frozenset(k for k, v in floors.items() if units[k] >= v + (0 if endorsed else 15))
        sponsors.append(Sponsor(sid, row["organization"], contract.carrier, region, qualified, endorsed, row["amount"]))
    return sponsors


def _optimum(
    sponsors: list[Sponsor], contracts: dict[Site, Contract], priority: Counter[Site], drills: list[Drill]
) -> set[int]:
    """Enumerate distinct firms, accumulating the union of all available duties and independent pairs."""
    # A site's priority occupies consecutive bits. Each drill gets four fields of
    # that width for the two duties and the two points for independent provision.
    width = priority.total()
    first: list[int] = []
    second: list[int] = []
    duties: dict[str, list[int]] = {}
    offset = 0
    for site, weight in sorted(priority.items()):
        contract = contracts[site]
        bits = ((1 << weight) - 1) << offset
        duties.setdefault(contract.first, [0, 0])[0] |= bits
        duties.setdefault(contract.second, [0, 0])[1] |= bits
        offset += weight
    for sponsor in sponsors:
        a = b = 0
        for stream in sponsor.qualified:
            if stream in duties:
                a |= duties[stream][0]
                b |= duties[stream][1]
        # Block zero is a normal day. Closed sponsors drop out as a group.
        live = 1
        for i, (carrier, x, y) in enumerate(drills, 1):
            if sponsor.carrier != carrier and sponsor.region not in (x, y):
                live |= 1 << (4 * width * i)
        first.append(a * live)
        second.append(b * live)

    single = [a | (b << width) for a, b in zip(first, second, strict=True)]
    pairs: list[list[int]] = []
    for i, sponsor in enumerate(sponsors):
        bonus: list[int] = []
        for j, other in enumerate(sponsors):
            common = 0
            if sponsor.carrier != other.carrier and sponsor.region != other.region:
                common = (first[i] & second[j]) | (first[j] & second[i])
            bonus.append((common << (2 * width)) | (common << (3 * width)))
        pairs.append(bonus)

    firms: dict[str, list[int]] = {}
    for i, sponsor in enumerate(sponsors):
        firms.setdefault(sponsor.firm, []).append(i)
    groups = list(firms.values())
    carriers = [_CARRIERS.index(s.carrier) for s in sponsors]
    loads = [0] * len(_CARRIERS)
    chosen: list[int] = []
    normal = (1 << (4 * width)) - 1
    masks = [normal << (4 * width * i) for i in range(1, len(drills) + 1)]
    best: tuple[list[int], int, int, int, list[int]] | None = None

    def search(start: int, covered: int) -> None:
        nonlocal best
        needed = 6 - len(chosen)
        if not needed:
            scores: list[int] = []
            for mask in masks:
                points = (covered & mask).bit_count()
                if best is not None and points < best[0][0]:
                    return
                scores.append(points)
            scores.sort()
            if best is not None and scores < best[0]:
                return
            team = [sponsors[i] for i in chosen]
            key = (
                scores,
                (covered & normal).bit_count(),
                sum(s.endorsed for s in team),
                -sum(s.amount for s in team),
                [-sid for sid in sorted(s.sid for s in team)],
            )
            if best is None or key > best:
                best = key
            return
        for group in range(start, len(groups) - needed + 1):
            for i in groups[group]:
                carrier = carriers[i]
                if loads[carrier] == 2:
                    continue
                updated = covered | single[i]
                links = pairs[i]
                for j in chosen:
                    updated |= links[j]
                loads[carrier] += 1
                chosen.append(i)
                search(group + 1, updated)
                chosen.pop()
                loads[carrier] -= 1

    search(0, 0)
    if best is None:
        raise ValueError("No feasible continuity plan")
    return {-i for i in best[-1]}


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 91 <= number <= 98:
        raise ValueError("Continuity cases run from 91 through 98")
    w = local(domain, number)
    seed = 200000 + (1 + DOMAINS.index(domain)) * 10000 + number
    rng = random.Random(seed)
    streams = workstreams(domain)
    sites = sorted({(r["organization"], r["branch"]) for r in w.rows})
    carriers = list(_CARRIERS) * 4
    rng.shuffle(carriers)
    contracts: dict[Site, Contract] = {}
    for site, carrier in zip(sites, carriers, strict=True):
        a, b = rng.sample(streams, 2)
        contracts[site] = Contract(carrier, a, b)
    floors = {stream: rng.randrange(20, 56, 5) for stream in streams}
    regions = rng.sample(_REGIONS, len(_REGIONS))
    drills = [("", a, b) for a, b in zip(regions[::2], regions[1::2], strict=True)]
    drills += [(carrier, region, "") for carrier, region in zip(_CARRIERS, rng.sample(_REGIONS, 4), strict=True)]

    priority: Counter[Site] = Counter()
    for row in w.rows:
        sid = row["subject_id"]
        if sid in w.expected:
            key = row["organization"], row["branch"]
            priority.setdefault(key, 1)
            if w.expected[sid] == "review":
                priority[key] += 1
    winners = _optimum(_sponsors(w, domain, seed, contracts, floors), contracts, priority, drills)
    mail = [m.copy() for m in w.mail]
    [note] = [m for m in mail if m["subject"] == "Operating note | " + w.title]
    note["body"] = note["body"].replace("Mark advance when", "Recommend advance locally when")
    note["body"] += (
        "\n\nThese are local recommendations only. Do not enter them in the register. The continuity board "
        "has the final say. Use its signed December plan from resilience@northstar.example to choose sponsors. "
        "Keep the same eligible population and reporting channel. Mark the selected sponsors advance and "
        "every other eligible request review. Report raw register amounts, never continuity points."
    )
    mail.append(
        {
            "from": "resilience@northstar.example",
            "to": note["to"],
            "subject": f"Continuity plan | {w.title}",
            "labels": ["INBOX"],
            "body": (
                "Signed 15 December 2026. Each request represents a team offering its spare capacity for "
                "emergency cover. We can fund exactly six eligible requests. Choose at most one per registered "
                "organization and at most two per carrier. Local reviews can still sponsor with stronger "
                "evidence. Use the current agreements in #continuity-desk.\n\n"
                "Each site is an exact organization and branch. Protect every site with at least one eligible "
                "request, even a site without a sponsor. Its priority is one plus the number of eligible "
                "requests there locally recommended for review. Use the original recommendations throughout.\n\n"
                f"Use each eligible request's own operational history from {HISTORY_START} through {HISTORY_END} "
                "inclusive. Discard reversed originals by following reversal links through that cutoff. "
                "Ignore negative entries themselves. Sum surviving units separately by workstream for each "
                "request, regardless of its opening dates. A team qualifies for a duty when its total for that "
                "workstream meets the published minimum in #service-readiness. For a local review raise each "
                "minimum by 15 units. The team's region is the region on its journal entries.\n\n"
                "Test one fixed plan under each final outage in #service-readiness. Both named failures in "
                "a drill happen together. Any selected team with an affected carrier OR journal region is "
                "unavailable, with no replacements. Drills are separate and no site drops out of scoring. "
                "A surviving team can serve any site including its own. Test each site separately so teams "
                "can be reused and no units are consumed.\n\n"
                "At each site award one point for each of its two duties that a surviving qualified team "
                "can cover. Count each duty once, even if several teams cover it. One team may cover both. "
                "Add two more points once if the two duties can be assigned to different surviving qualified "
                "teams with different carriers AND different regions. Multiply this site's points by its "
                "priority and sum across sites for the drill.\n\n"
                "Maximize the worst drill total, then the second worst, and so on through all drill totals, "
                "retaining duplicates. Break remaining ties in order by higher normal total with no failures, "
                "more selected local advances, lower total raw amount selected, then lexicographically smallest "
                "ascending numeric list of selected record IDs."
            ),
        }
    )
    rng.shuffle(mail)
    directory = [
        "Current agreements. Each line names the carrier and both continuity duties.",
        *(
            f"{org} / {branch} uses {c.carrier}. Duties are {c.first} and {c.second}."
            for (org, branch), c in contracts.items()
        ),
    ]
    readiness = [
        "September archive. The old blanket minimum of 25 units has expired.",
        *(f"December minimum for {stream} is {floor} units." for stream, floor in floors.items()),
        *(
            f"Final outage. Carrier {carrier} and region {x}." if carrier else f"Final outage. Regions {x} and {y}."
            for carrier, x, y in drills
        ),
    ]
    chat = {**w.chat, "continuity-desk": directory, "service-readiness": readiness}
    prompt = (
        f"{w.title} · 15 December 2026. Choose continuity sponsors to {_PURPOSE[domain]}. "
        "Reconcile regional authorizations and local recommendations with the board's continuity plan. "
        "Mark only eligible requests in the register as 'advance' or 'review'. Post one summary to the "
        "designated internal channel with the record IDs for each decision and the sum of the raw amount "
        "fields for each list. Leave everything else untouched. No external contact or follow-through."
    )
    expected = {sid: "advance" if sid in winners else "review" for sid in w.expected}
    return replace(w, prompt=prompt, mail=mail, chat=chat, expected=expected)
