"""Review service credits for overlapping gateway incidents under split coverage."""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Sequence
from typing import Any, NamedTuple

from .discovery_evidence import World
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
type Span = tuple[int, int]
type Reports = tuple[Span, ...]
type Outages = list[Reports]

_SERVICES = {
    "it_support": ("Workplace access", "remote desktop"),
    "crm_outreach": ("Sales desk", "customer callback"),
    "marketing": ("Campaign delivery", "creative publishing"),
    "developer": ("Build infrastructure", "hosted build"),
    "ecommerce": ("Order entry", "storefront checkout"),
}
_REVIEWS = (
    "Continuity review",
    "Branch availability",
    "Service guarantees",
    "Interruption audit",
    "Availability review",
    "Priority review",
    "Access extensions",
    "Incident follow-up",
)
_CLIENTS = ("Rowan Trading", "Rowan Transport", "Beck Supplies", "Beck Supply Group")
_BRANCHES = ("Kent", "Kent Vale", "Dean", "Dean Park", "Holt", "Holt West")
_LEADS = ("Ava Hale", "Ada Hale", "Bill Hill", "Will Hill")
_GATES = ("Flint", "Loam", "Clay", "Chalk", "Shale", "Slate")
_MARKS = ("met", "credit", "escalate", "both")


class Hours(NamedTuple):
    morning: Span
    afternoon: Span
    pause: Span


class Terms(NamedTuple):
    bridge: int
    percentile: int
    concurrent: int


class Claim(NamedTuple):
    sid: int
    client: int
    branch: int
    primary: int
    backup: int
    allowance: int


class Measures(NamedTuple):
    total: int
    percentile: int
    concurrent: int


def _mask(span: Span) -> int:
    a, b = span
    return ((1 << (b - a)) - 1) << a


def _runs(bits: int) -> list[Span]:
    # Extract the next maximal run of set bits, including reports that touch.
    spans: list[Span] = []
    while bits:
        first = (bits & -bits).bit_length() - 1
        tail = bits >> first
        length = (tail ^ (tail + 1)).bit_length() - 1
        spans.append((first, first + length))
        bits ^= _mask(spans[-1])
    return spans


def _p75(lost: int, eligible: int, bridge: int) -> int:
    durations: list[int] = []
    previous = 0
    for a, b in _runs(lost):
        if durations and (eligible & _mask((previous, a))).bit_count() <= bridge:
            durations[-1] += b - a
        else:
            durations.append(b - a)
        previous = b
    return sorted(durations)[(3 * len(durations) - 1) // 4] if durations else 0


def _measure(
    claims: list[Claim], hours: list[Hours], delays: list[int], reports: Outages, contracts: list[Terms]
) -> list[Measures]:
    # Each bit is an elapsed minute. Union reports before starting a switchover clock.
    down: list[int] = []
    switching: list[int] = []
    for spans, delay in zip(reports, delays, strict=True):
        mask = 0
        for span in spans:
            mask |= _mask(span)
        down.append(mask)
        switching.append(sum(_mask((a, min(b, a + delay))) for a, b in _runs(mask)))
    coverage = [(_mask(h.morning) | _mask(h.afternoon)) & ~_mask(h.pause) for h in hours]
    lost = [coverage[c.branch] & (switching[c.primary] | (down[c.primary] & down[c.backup])) for c in claims]
    result: list[Measures] = []
    for i, c in enumerate(claims):
        peers = 0
        for j, other in enumerate(claims):
            if c.client == other.client and i != j:
                peers |= lost[j]
        result.append(
            Measures(
                lost[i].bit_count(),
                _p75(lost[i], coverage[c.branch], contracts[c.client].bridge),
                (lost[i] & peers).bit_count(),
            )
        )
    return result


def _verdicts(claims: list[Claim], measures: list[Measures], contracts: list[Terms]) -> dict[int, str]:
    decisions: dict[int, str] = {}
    for c, m in zip(claims, measures, strict=True):
        t = contracts[c.client]
        credit = m.total > c.allowance
        escalation = m.percentile > t.percentile or m.concurrent > t.concurrent
        decisions[c.sid] = ("both" if credit else "escalate") if escalation else ("credit" if credit else "met")
    return decisions


def _outages(rng: random.Random) -> Reports:
    # Six detection windows, plus a second monitor that joins or overlaps two of them.
    starts = [rng.randint(445 + 92 * i, 505 + 92 * i) for i in range(6)]
    spans = [(a, a + rng.randint(24, 65)) for a in starts]
    for i in rng.sample(range(6), 2):
        _, b = spans[i]
        spans.append((b - rng.choice((0, 5, 10, 15)), b + rng.randint(12, 39)))
    return tuple(rng.sample(spans, len(spans)))


def _claims(domain: str, seed: int, rng: random.Random, ids: list[int]) -> list[Claim]:
    claims: list[Claim] = []
    streams = workstreams(domain)
    for i in range(24):
        while ids:
            sid = ids.pop()
            window = [e for e in journal(domain, seed, sid) if "2026-12-01" <= e["occurred_on"] <= "2026-12-10"]
            removed = {e["reverses_event_id"] for e in window if e["units"] < 0}
            live = [streams.index(e["workstream"]) for e in window if e["units"] > 0 and e["event_id"] not in removed]
            if len(set(live)) >= 2:
                backup = next(g for g in reversed(live) if g != live[0])
                claims.append(Claim(sid, i // 6, i % 6, live[0], backup, rng.choice((130, 150, 170, 190))))
                break
        else:
            raise ValueError("Insufficient service history")
    return claims


def _hours(rng: random.Random) -> Hours:
    start = rng.randrange(480, 541, 10)
    lunch = rng.randrange(690, 751, 10)
    pause = rng.randrange(start + 20, 970, 10)
    return Hours(
        (start, lunch),
        (lunch + rng.randrange(20, 61, 10), rng.randrange(1020, 1081, 10)),
        (pause, pause + rng.randrange(30, 71, 10)),
    )


def _draw(rng: random.Random) -> tuple[list[Hours], list[int], Outages, list[Terms]]:
    hours = [_hours(rng) for _ in _BRANCHES]
    delays = rng.sample([8, 10, 12, 15, 18, 20], 6)
    reports = [_outages(rng) for _ in _GATES]
    contracts = [
        Terms(rng.choice((10, 15, 20)), rng.choice((35, 45, 55)), rng.choice((140, 160, 180))) for _ in _CLIENTS
    ]
    return hours, delays, reports, contracts


def _select(
    rng: random.Random, claims: list[Claim]
) -> tuple[list[Hours], list[int], Outages, Outages, list[Terms], dict[int, str]]:
    for _ in range(300):
        hours, delays, reports, contracts = _draw(rng)
        measures = _measure(claims, hours, delays, reports, contracts)
        answers = _verdicts(claims, measures, contracts)
        counts = Counter(answers.values())
        if min(counts[m] for m in _MARKS) < 2:
            continue
        duration_only = shared_only = ties = 0
        for c, m in zip(claims, measures, strict=True):
            t = contracts[c.client]
            duration_only += m.percentile > t.percentile and m.concurrent <= t.concurrent
            shared_only += m.concurrent > t.concurrent and m.percentile <= t.percentile
            ties += (
                c.allowance == m.total
                or (t.percentile == m.percentile and m.concurrent <= t.concurrent)
                or (t.concurrent == m.concurrent and m.percentile <= t.percentile)
            )
        if min(duration_only, shared_only) < 3 or not ties:
            continue
        published = reports.copy()
        for i in rng.sample(range(6), 2):
            published[i] = _outages(rng)
        stale = _verdicts(claims, _measure(claims, hours, delays, published, contracts), contracts)
        if sum(stale[sid] != answer for sid, answer in answers.items()) < 7:
            continue
        separate = [t._replace(bridge=0) for t in contracts]
        unmerged = _verdicts(claims, _measure(claims, hours, delays, reports, separate), separate)
        if sum(unmerged[sid] != answer for sid, answer in answers.items()) >= 2:
            return hours, delays, reports, published, contracts, answers
    raise ValueError("Insufficient interaction between service guarantees")


def _rows(
    rng: random.Random,
    category: str,
    claims: list[Claim],
    names: Sequence[str],
    owners: Sequence[str],
    sites: Sequence[str],
    ids: list[int],
) -> list[Row]:
    rows: list[Row] = []
    for c in claims:
        rows.append(
            {
                "subject_id": c.sid,
                "organization": names[c.client],
                "branch": sites[c.branch],
                "owner": owners[c.client],
                "category": category,
                "opened": f"2026-12-{rng.randint(11, 14)}",
                "state": "pending",
                "amount": c.allowance,
            }
        )
    for i in range(36):
        claim = rng.choice(claims)
        row = rows[6 * claim.client + claim.branch]
        key, value = (
            ("owner", owners[claim.client - 1]),
            ("branch", sites[claim.branch] + " Annex"),
            ("state", "withdrawn"),
            ("category", category + " forecast"),
            ("opened", "2026-12-10"),
            ("organization", names[claim.client] + " South"),
        )[i % 6]
        rows.append({**row, key: value, "subject_id": ids.pop(), "amount": rng.choice((130, 150, 170, 190))})
    rng.shuffle(rows)
    return rows


def _policy(category: str) -> str:
    return (
        f"Review pending {category} claims opened 11 through 14 December 2026 inclusive. Use the exact category, "
        "the organization and owner pairs in #customer-terms and the exact branches in #branch-hours. Expect "
        "one claim per organization and branch.\n\n"
        "Read each claim's service journal for 1 through 10 December inclusive, before filing. Discard negatives "
        "and remove the originals they reverse by event number. Order the surviving positives by date then "
        "increasing event number. The first workstream gives the primary gateway in #service-map. Scan back "
        "from the end to the latest posting in a different workstream for the backup.\n\n"
        "Apply the signed corrections from network control to #incident-log. Use the availability manual. "
        "Measure only 10 December. All times are UTC. Count whole minutes, including the start and excluding "
        "the end of every interval.\n\n"
        "Each branch has two independent remedies. A credit extends access by the lost minutes above the "
        "allowance in Amount. It is due only if total lost minutes exceed Amount. Escalate if either the "
        "75th percentile of episode lengths exceeds the P75 limit or shared minutes exceed the shared limit "
        "in #customer-terms. Equality is within every limit.\n\n"
        "Mark credit for the extension alone, escalate for the escalation alone, both when both apply "
        "and met when neither applies. Mark only these claims. Do not extend access or contact anyone."
    )


_MANUAL = (
    "Combine all reports for the same gateway into continuous outages. Overlapping or touching reports "
    "belong to one outage. Service is lost from the start of a primary outage until the primary recovers "
    "or its listed switchover delay expires, whichever comes first. After that, while the primary remains "
    "down, service is lost only while the backup is also down. Use the backup immediately whenever it "
    "recovers. Restoration of the primary ends failover. Every new primary outage restarts the switchover "
    "clock, which runs in wall time even outside coverage.\n\n"
    "Count only losses within either branch coverage window, excluding the listed customer pause. Count a "
    "minute at most once per branch. Shared minutes for a claim are its lost minutes when at least one "
    "other branch of the same organization also counts that minute as lost. Count each such minute once "
    "on each affected claim regardless of how many branches were down.\n\n"
    "For the duration test only, join consecutive losses into a single episode if the healthy covered "
    "minutes between them do not exceed the customer's reopen window. Apply this to successive gaps, "
    "including across breaks. Pauses and uncovered minutes never count toward a gap or an episode. "
    "An episode's length is its total lost minutes, excluding healthy gaps. Sort lengths shortest first. "
    "With N episodes take the entry at position 3N/4 rounded up, counting from one. Use zero for no episodes."
)


def _span(span: Span) -> str:
    left, right = span
    return f"{left // 60:02d}:{left % 60:02d}–{right // 60:02d}:{right % 60:02d}"


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 691 <= number <= 698:
        raise ValueError("Unknown service review")
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rng = random.Random(seed)
    ids = rng.sample(range(1, 10001), 320)
    claims = _claims(domain, seed, rng, ids)
    hours, delays, reports, published, contracts, answers = _select(rng, claims)
    service, product = _SERVICES[domain]
    title = f"{service} · {_REVIEWS[number - 691]}"
    category = f"{product} interruption"
    names = rng.sample(_CLIENTS, 4)
    owners = rng.sample(_LEADS, 4)
    sites = rng.sample(_BRANCHES, 6)
    gates = rng.sample(_GATES, 6)
    rows = _rows(rng, category, claims, names, owners, sites, ids)

    def log(i: int, spans: Reports) -> str:
        return gates[i] + " — " + ", ".join(_span(pair) for pair in spans) + "."

    chat = {
        "customer-terms": [
            f"{names[i]} / {owners[i]} — reopen {t.bridge}, P75 limit {t.percentile}, "
            f"shared limit {t.concurrent} minutes."
            for i, t in enumerate(contracts)
        ],
        "branch-hours": [
            f"{sites[i]} — {_span(h.morning)} and {_span(h.afternoon)}. Customer pause {_span(h.pause)}."
            for i, h in enumerate(hours)
        ],
        "service-map": [
            f"{s} — {gates[i]}. Switchover {delays[i]} minutes." for i, s in enumerate(workstreams(domain))
        ],
        "incident-log": [log(i, spans) for i, spans in enumerate(published)],
    }
    for messages in chat.values():
        rng.shuffle(messages)
    corrected = "Signed corrections for 10 December. Replace the entire report for each named gateway.\n" + "\n".join(
        log(i, spans) for i, spans in enumerate(reports) if spans != published[i]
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
            ("service", f"Signed claims review | {title}", _policy(category)),
            ("network.control", "Availability manual | December", _MANUAL),
            ("network.control", "Signed corrections | 10 December", corrected),
            ("service", "November archive", "November service agreements counted only the longest incident."),
            ("planning", "January proposal", "We may introduce a second backup gateway next month."),
        )
    ]
    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. Review {product} outage claims under the current service guarantees. "
        "Check branch and shared interruptions. Record the decisions in the register only. No outreach."
    )
    return World(prompt, title, "", mail, chat, rows, answers, choices=_MARKS)
