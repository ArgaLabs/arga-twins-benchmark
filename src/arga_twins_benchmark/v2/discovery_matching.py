"""Reconstruct the final roster from tentative offers, a staffing change and regional relief."""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date

from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_PURPOSE = {
    "it_support": "service desk appointments",
    "crm_outreach": "account team reviews",
    "marketing": "campaign planning sessions",
    "developer": "engineering support shifts",
    "ecommerce": "fulfillment desk appointments",
}


@dataclass(frozen=True)
class Request:
    firm: str
    opened: int
    amount: int
    supported: bool
    region: str
    units: Counter[str]
    preferences: tuple[str, ...]


@dataclass(frozen=True)
class Rota:
    priority: dict[str, str]
    seats: dict[str, int]
    changes: dict[str, int]
    regions: tuple[str, ...]
    suspended: tuple[str, ...]
    reserve: tuple[str, ...]
    relief: dict[str, tuple[str, ...]]


def _requests(w: World, domain: str, seed: int) -> dict[int, Request]:
    index = {r["subject_id"]: r for r in w.rows}
    result: dict[int, Request] = {}
    for sid, recommendation in sorted(w.expected.items()):
        row = index[sid]
        log = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
        [region] = {e["region"] for e in log}
        cancelled = {e["reverses_event_id"] for e in log}
        volume: Counter[str] = Counter()
        latest: dict[str, str] = {}
        for event in log:
            if event["units"] > 0 and event["event_id"] not in cancelled:
                stream = event["workstream"]
                volume[stream] += event["units"]
                latest[stream] = event["occurred_on"]
        choices = sorted(volume)
        choices.sort(key=lambda s: (volume[s], latest[s]), reverse=True)
        result[sid] = Request(
            row["organization"],
            date.fromisoformat(row["opened"]).toordinal(),
            row["amount"],
            recommendation == "advance",
            region,
            volume,
            tuple(choices),
        )
    return result


@dataclass(frozen=True)
class Placement:
    withdrawals: int
    regular: set[int]
    final: set[int]


def _allocate(requests: dict[int, Request], rota: Rota, *, restart: bool = False) -> Placement:
    # Each proposal consumes one option. Even a displaced holder cannot
    # reapply unless the noon order explicitly reopens that desk.
    waiting = {sid: list(r.preferences) for sid, r in requests.items()}
    seats = rota.seats.copy()
    held: dict[int, str] = {}
    fixed: set[int] = set()

    def rank(sid: int, desk: str) -> tuple[bool, int, int, int]:
        request = requests[sid]
        priority = rota.priority[desk]
        if priority == "Escalation":
            return sid not in fixed, int(request.supported), -request.amount, sid
        if priority == "Clearance":
            return sid not in fixed, int(not request.supported), -request.units[desk], sid
        return sid not in fixed, request.opened, -request.units[desk], sid

    def retain(applicants: dict[int, str]) -> dict[int, str]:
        queues: dict[str, list[int]] = defaultdict(list)
        for sid, desk in applicants.items():
            queues[desk].append(sid)
        kept: dict[int, str] = {}
        for desk, candidates in queues.items():
            firms: set[str] = set()
            for sid in sorted(candidates, key=lambda s: rank(s, desk)):
                if requests[sid].firm not in firms:
                    kept[sid] = desk
                    firms.add(requests[sid].firm)
                    if len(firms) == seats[desk]:
                        break
        return kept

    def settle() -> None:
        nonlocal held
        while True:
            new = {sid: options.pop(0) for sid, options in waiting.items() if sid not in held and options}
            if not new:
                return
            held = retain(held | new)

    def allowed(sid: int, desk: str) -> bool:
        return requests[sid].region not in rota.regions or desk not in rota.suspended

    if not restart:
        settle()

    for desk, delta in rota.changes.items():
        seats[desk] += delta
    remaining = {s: d for s, d in held.items() if allowed(s, d)}
    withdrawn = len(held) - len(remaining)
    held = retain(remaining)
    fixed = {s for s, d in held.items() if requests[s].supported and requests[s].preferences[0] == d}
    reopened = {d for d, delta in rota.changes.items() if delta > 0}
    waiting = {
        s: [d for d in r.preferences if d != held.get(s) and allowed(s, d) and (d in waiting[s] or d in reopened)]
        for s, r in requests.items()
    }
    settle()

    # The relief agreement protects every existing placement and grants a
    # fresh application list, including previously unsuccessful options.
    fixed = set(held)
    for desk in rota.reserve:
        seats[desk] += 1
    waiting = {s: [d for d in rota.relief[r.region] if allowed(s, d)] for s, r in requests.items()}
    settle()
    return Placement(withdrawn, fixed, set(held))


def _schedule(requests: dict[int, Request], desks: tuple[str, ...], rng: random.Random) -> tuple[Rota, set[int]]:
    regions = sorted({r.region for r in requests.values()})
    # Exclude schedules where a restart, the old seats, or ignoring the
    # withdrawal would leave the roster virtually unchanged.
    for _ in range(100):
        priorities = rng.sample(["Clearance", "Escalation", "Backlog"] * 2, 6)
        seats = rng.sample([2, 2, 3, 3, 4, 4], 6)
        changes = dict(zip(rng.sample(desks, 4), [-1, -1, 1, 1], strict=True))
        rota = Rota(
            dict(zip(desks, priorities, strict=True)),
            dict(zip(desks, seats, strict=True)),
            changes,
            tuple(rng.sample(regions, 2)),
            tuple(rng.sample(desks, 3)),
            tuple(rng.sample(desks, 3)),
            {region: tuple(rng.sample(desks, 3)) for region in regions},
        )
        result = _allocate(requests, rota)
        if (
            result.withdrawals >= 2
            and len(result.final - result.regular) >= 2
            and len(result.final ^ _allocate(requests, rota, restart=True).final) >= 2
            and len(result.final ^ _allocate(requests, replace(rota, changes={})).final) >= 2
            and len(result.final ^ _allocate(requests, replace(rota, suspended=())).final) >= 4
        ):
            return rota, result.final
    raise ValueError("No consequential staffing update")


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 139 <= number <= 146:
        raise ValueError("Roster matching requires a case from 139 through 146")
    w = local(domain, number)
    seed = 200000 + (1 + DOMAINS.index(domain)) * 10000 + number
    rng = random.Random(seed)
    desks = workstreams(domain)
    requests = _requests(w, domain, seed)
    rota, placed = _schedule(requests, desks, rng)

    mail = [m.copy() for m in w.mail]
    [note] = [m for m in mail if m["subject"] == f"Operating note | {w.title}"]
    note["body"] = note["body"].replace("Mark advance when", "Recommend advance locally when")
    note["body"] += (
        "\n\nThe local recommendations govern priority and confirmations. Include all eligible requests, "
        "including local reviews. Follow the matching agreement and the noon amendment, both signed by "
        "staffing@northstar.example. Record only final placements. Mark advance for everyone holding a place "
        "after relief and review for every other eligible request. Use the original reporting channel "
        "and the raw register amounts under those final decisions."
    )
    agreement = (
        "Signed December matching agreement. Each workstream runs one desk. Use the December opening roster "
        "in #desk-capacity. Each request can hold one place. Within each desk, allow at most one request "
        "per registered organization across all its branches. A firm may hold places at different desks.\n\n"
        f"Use each eligible request's own operational history from {HISTORY_START} through {HISTORY_END} "
        "inclusive, independent of the opening date. Its region is the region on its journal entries. "
        "Remove every original reversed by the end of this window using the reversal links. Ignore negative "
        "entries themselves. Sum surviving units by workstream for that request. Its regular choices are "
        "only desks with positive totals, highest total first. Break ties by the most recent surviving "
        "posting date for that desk, then ascending desk name. Use zero for a missing total.\n\n"
        "Morning matching starts empty. In each wave every unplaced request with options left proposes "
        "to its next desk. Each desk pools its current holders and new proposals. Keep confirmed holders "
        "first, then scan the others in priority order until full, skipping any firm already kept there. "
        "Everyone else, including displaced holders, is rejected. Holders sit out subsequent waves unless "
        "displaced. Each proposal uses up that option. Continue until no unplaced request has an option left. "
        "All morning holds are tentative.\n\n"
        "Clearance desks prefer local advances, then higher units for this desk. Escalation desks prefer "
        "local reviews, then larger raw amounts. Backlog desks prefer earlier register opening dates, then "
        "higher units for this desk. At every desk break any remaining tie by lower numeric register ID. "
        "Apply these same rules in all stages."
    )
    amendment = (
        "Signed noon amendment for 15 December 2026. Apply only the final changes in #desk-capacity. "
        "The operator withdrew from the listed routes. A barred journal region and desk pairing is unavailable "
        "for the rest of the day, including relief. First release holders on barred routes. Apply the "
        "seat changes to morning limits, keeping the highest priority holders at any desk still over limit. "
        "Now confirm each remaining holder who has a local advance and holds their original first regular "
        "choice. Other surviving offers stay tentative.\n\n"
        "Continue matching with the amended limits. Keep the original choice order. A previously tried desk "
        "is closed to that request, including after displacement. The sole exception is a desk that gained "
        "a seat at noon. Restore it once in its original position for anyone it rejected in the morning. "
        "Current holders have used their present desk and cannot reapply there during this stage. "
        "Skip all barred routes. Run waves until proposals stop.\n\n"
        "Afternoon relief. Confirm all current holders. Keep unused places and add the relief seats in "
        "#relief-cover to the noon limits. Give every unplaced request a fresh list consisting only of "
        "its journal region's relief desks in the published order. Skip barred routes. Prior rejections "
        "and lack of experience no longer prevent applying. Run the same waves with firm limits intact. "
        "Relief offers remain open to displacement until these waves end. All holders then have final places."
    )
    for subject, body in [("Matching agreement", agreement), ("Noon amendment", amendment)]:
        mail.append(
            {
                "from": "staffing@northstar.example",
                "to": note["to"],
                "subject": f"{subject} | {w.title}",
                "labels": ["INBOX"],
                "body": body,
            }
        )
    rng.shuffle(mail)
    capacity = [
        "September archive. The old shared waiting list is closed.",
        *(f"December opening | {d} | {rota.seats[d]} seats | {rota.priority[d]}" for d in desks),
        "Noon proposal. We may be able to preserve every seat. Please wait for confirmation.",
        *(f"Final change | {d} | {delta:+d} seat" for d, delta in rota.changes.items()),
        f"Final withdrawal | Regions {' and '.join(rota.regions)} | Bar both from {' / '.join(rota.suspended)}.",
    ]
    relief = [
        f"December relief. Add one extra seat each at {' / '.join(rota.reserve)}.",
        *(f"{region} relief order | {' / '.join(order)}" for region, order in rota.relief.items()),
    ]
    chat = {**w.chat, "desk-capacity": capacity, "relief-cover": relief}
    prompt = (
        f"{w.title} · 15 December 2026. Reconstruct the final roster for {_PURPOSE[domain]}. "
        "Reconcile regional authority and local recommendations with the morning offers, noon changes "
        "and afternoon relief. Mark only eligible requests in the register as 'advance' or 'review'. "
        "Post one summary to the designated internal channel with the record IDs for each decision and "
        "the sum of the raw amount fields for each list. Leave everything else untouched. "
        "No external contact or follow-through."
    )
    expected = {s: "advance" if s in placed else "review" for s in w.expected}
    return replace(w, mail=mail, chat=chat, prompt=prompt, expected=expected)
