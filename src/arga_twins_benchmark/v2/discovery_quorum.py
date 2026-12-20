"""Reconstruct approvals under delegated mandates and a rotating, nonpartisan chair."""

from __future__ import annotations

import random
from collections import Counter
from datetime import date, timedelta
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

type Row = dict[str, Any]
_MEMBERS: tuple[str, ...] = ("Ada", "Ben", "Cleo", "Dev", "Eva", "Finn", "Gwen", "Hugo", "Imani", "Jules")
_FIRMS: tuple[str, ...] = ("Allerton Group", "Allerton Press", "Morton Supply", "Morton Supply East")
_BRANCHES = ("East End", "East Wharf", "Station Park", "Station Road")
_CONTACTS = ("Tara Mann", "Tim Booth", "Hana Jones", "Kait Park", "Javier Roy", "Morgan King")
_LABELS = ("approved", "rescued", "declined", "deferred")
_FIRST = date(2026, 11, 17)
_SESSIONS = ("Opening", "Midday", "Afternoon", "Closing")
_TITLES = (
    "Authority review",
    "Standing orders",
    "Hearing record",
    "Joint panel",
    "Final resolutions",
    "December docket",
    "Governance review",
    "Contested mandates",
)


class Agenda(NamedTuple):
    name: str
    category: str
    action: str
    unit: str


_AGENDAS = {
    "it_support": Agenda(
        "Workspace exceptions", "deployment exception", "waive the usual device rollout sequence", "workstations"
    ),
    "crm_outreach": Agenda(
        "Customer pilots", "pilot exception", "admit accounts to an early service trial", "accounts"
    ),
    "marketing": Agenda(
        "Campaign waivers", "creative waiver", "reuse a creative package in local campaigns", "placements"
    ),
    "developer": Agenda(
        "Compatibility waivers", "tooling waiver", "extend support for a legacy toolchain", "repositories"
    ),
    "ecommerce": Agenda(
        "Returns exceptions", "return exception", "extend the return window on a product line", "orders"
    ),
}


class Motion(NamedTuple):
    sid: int
    firm: str
    opening: str
    closing: str
    volume: int


class Session(NamedTuple):
    absent: list[str]
    proxy: dict[str, str]
    change: dict[str, str]


class Board(NamedTuple):
    ring: list[str]
    trustees: set[str]
    liaisons: dict[str, str]
    sponsors: dict[str, str]
    mandates: dict[str, dict[str, int]]
    sessions: list[Session]


def _motions(domain: str, seed: int, rng: random.Random) -> tuple[list[Motion], list[int]]:
    ids = rng.sample(range(1, 10001), 240)
    motions: list[Motion] = []
    for firm in rng.sample(_FIRMS * 7, 28):
        while True:
            sid = ids.pop()
            events = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
            reversed_ids = {e["reverses_event_id"] for e in events if e["units"] < 0}
            streams = [e["workstream"] for e in events if e["units"] > 0 and e["event_id"] not in reversed_ids]
            if streams and streams[0] != streams[-1]:
                break
        motions.append(Motion(sid, firm, streams[0], streams[-1], rng.randint(20, 100)))
    return motions, ids


def _draw(domain: str, rng: random.Random) -> Board:
    streams = workstreams(domain)
    ring = rng.sample(_MEMBERS, 10)
    trustees = set(rng.sample(ring, 5))
    roles = rng.sample(ring, 10)
    liaisons = dict(zip(_FIRMS, roles[:4], strict=True))
    sponsors = dict(zip(streams, roles[4:], strict=True))
    mandates: dict[str, dict[str, int]] = {}
    for skill in streams:
        yes = rng.choice((4, 5, 5, 6))
        choices = [1] * yes + [-1] * (9 - yes) + [0]
        mandates[skill] = dict(zip(ring, rng.sample(choices, 10), strict=True))
    sessions: list[Session] = []
    for index in range(4):
        a, b, c, d, primary, alternate = rng.sample(ring, 6)
        absent = rng.sample([a, b, c, d], 4)
        proxy = {a: b, b: primary, c: d, d: alternate}
        change = {b: c, c: primary, d: ""} if index % 2 else {b: c}
        sessions.append(Session(absent, proxy, change))
    return Board(ring, trustees, liaisons, sponsors, mandates, sessions)


class Protocol(NamedTuple):
    signed: bool = True
    persist: bool = True
    succession: bool = True
    binding: bool = True
    casting: bool = True


def _hearing(
    board: Board, motion: Motion, away: set[str], routes: dict[str, str], recused: set[str], start: int, rules: Protocol
) -> tuple[str, int]:
    ring = board.ring
    excluded = away | recused
    chair = next(i % 10 for i in range(start, start + 10) if ring[i % 10] not in excluded)
    votes = board.mandates[motion.closing]
    represented: set[str] = set()
    ayes: set[str] = set()
    margin = 0
    for seat in ring:
        if seat in recused:
            continue
        holder = seat
        # Published chains are acyclic and each absent principal has a route or a revocation.
        while holder in away and holder not in recused:
            holder = routes[holder]
        if not holder or holder in recused:
            continue
        if seat != holder:
            if holder == ring[chair] or (rules.binding and votes[seat] != 0 and votes[seat] != votes[holder]):
                continue
        represented.add(seat)
        if seat != ring[chair]:
            margin += votes[holder]
            if votes[holder] == 1:
                ayes.add(seat)
    if len(represented) < 6 or len(represented & board.trustees) < 2 or len(represented - board.trustees) < 2:
        return "deferred", chair
    if margin == 0 and rules.casting:
        margin = votes[ring[chair]]
        if margin == 1:
            ayes.add(ring[chair])
    if margin > 0 and ayes & board.trustees and ayes - board.trustees:
        return "approved", chair
    return "declined", chair


def _review(motions: list[Motion], board: Board, rules: Protocol = Protocol()) -> dict[int, str]:
    result: dict[int, str] = {}
    start = 0
    for block, session in enumerate(board.sessions):
        absent = set(session.absent)
        routes = session.proxy | session.change if rules.signed else session.proxy
        for motion in motions[7 * block : 7 * block + 7]:
            barred = {board.liaisons[motion.firm], board.sponsors[motion.opening]}
            state, chair = _hearing(board, motion, absent, routes, barred, start, rules)
            if state != "approved" and motion.volume >= 50:
                recalled = next((n for n in session.absent if n in absent - barred), "")
                hearing = absent - {recalled}
                if rules.persist:
                    absent = hearing
                state, chair = _hearing(board, motion, hearing, routes, barred, chair + 1, rules)
                if state == "approved":
                    state = "rescued"
            result[motion.sid] = state
            if rules.succession:
                start = chair + int(state not in ("approved", "rescued"))
    return result


def _select(motions: list[Motion], domain: str, rng: random.Random) -> tuple[Board, dict[int, str]]:
    # Require real effects from each part of the charter, including the casting vote.
    alternatives = (
        (Protocol(signed=False), 4),
        (Protocol(persist=False), 5),
        (Protocol(succession=False), 5),
        (Protocol(binding=False), 4),
        (Protocol(casting=False), 2),
    )
    for _ in range(800):
        board = _draw(domain, rng)
        answers = _review(motions, board)
        counts = Counter(answers.values())
        if min(counts[k] for k in _LABELS) < 3 or max(counts.values()) > 15:
            continue
        for variant, minimum in alternatives:
            other = _review(motions, board, variant)
            if sum(answers[k] != v for k, v in other.items()) < minimum:
                break
        else:
            return board, answers
    raise ValueError("No suitable council agenda")


def _policy(agenda: Agenda) -> str:
    return (
        f"These motions would {agenda.action}. Include each pending {agenda.category} opened 17 November "
        "through 14 December 2026 inclusive. Match category, organization, branch and owner exactly using "
        f"#filing-office. Amount is the number of affected {agenda.unit}. One motion was filed per day. Hear "
        "them in order, oldest first. The dates in #proxy-book assign filings to today's four sessions.\n\n"
        f"Read activity from {HISTORY_START} through {HISTORY_END} inclusive, even outside the filing day. "
        "Delete negative postings and the originals they reverse by event ID. Order surviving positives "
        "by date then increasing event ID. Use #standing-mandates. The FIRST workstream names the sponsor. "
        "The LAST gives the voting instructions for every seat on this motion.\n\n"
        "Recuse both the sponsor and the filing firm's liaison throughout this motion, including any appeal. "
        "They cannot chair, represent seats, pass on proxies or count toward quorum. Recusal ends with this "
        "motion. At each session start, only the listed absentees are away. Apply the signed amendments from "
        "authority@northstar.example to the posted appointments for that session. Revocation removes a proxy "
        "without bringing anyone back. All attendance changes and appointments expire at session end.\n\n"
        "Use the succession circle in #council-roll. Start at one on the first motion. Search from the starting "
        "position inclusive in increasing order, wrapping around. The first member physically present and "
        "not recused chairs that hearing. Count the chair's own seat toward quorum. The chair cannot carry "
        "proxies and votes personally only to break a tie.\n\n"
        "Count every other present, unrecused member's own seat. Yes and No vote as written. Free abstains. "
        "For each absent, unrecused seat follow appointments until reaching a present member. If a link is "
        "missing, anyone on the path is recused, or the holder is the chair, discard that seat. Compare only "
        "the original principal and the final holder. A binding Yes or No requires the holder's own instruction "
        "to match exactly or the seat is discarded. A Free principal accepts any instruction. Intermediate "
        "instructions affect only their own seats. A holder may carry multiple seats. Each valid proxy counts "
        "toward quorum and follows "
        "the holder's own vote, including abstention, and retains the principal's caucus.\n\n"
        "Quorum requires six or more counted seats and at least two of each caucus. Count abstentions. "
        "Without quorum there is no vote. With quorum, if Yes and No counts tie, include the chair's own vote "
        "once, using the same instructions. Passage requires more Yes than No and at least one Yes from each "
        "caucus. This includes the chair's caucus if the chair actually voted Yes.\n\n"
        "If the first hearing fails for any reason and amount is at least 50, hold one immediate appeal. "
        "Recall the first still absent, unrecused member in the session's recall order, if any. They return "
        "in person through the rest of this session. Their outgoing proxy ends. Incoming appointments still "
        "stand. Even without a recall, hear the appeal afresh starting the chair search one place after "
        "the first chair. Recheck all seats and quorum with the new chair.\n\n"
        "The final hearing is the appeal if held, otherwise the first hearing. "
        "Record approved for passage on first hearing, rescued for passage on appeal, deferred for no quorum "
        "at the final hearing, declined for a final vote that fails. If passed, start the next motion's chair "
        "search at the final chair. Otherwise start one place after the final chair. This carries across "
        "sessions. No changes beyond the register decisions."
    )


def _mandate(stream: str, board: Board) -> str:
    lines = [f"{stream} — sponsor {board.sponsors[stream]}."]
    for term, value in (("Yes", 1), ("No", -1), ("Free", 0)):
        names = ", ".join(n for n, v in board.mandates[stream].items() if v == value)
        lines.append(f"{term} — {names}.")
    return "\n".join(lines)


def _appointments(board: Board) -> tuple[list[str], str]:
    register: list[str] = []
    memo = ["Signed proxy amendments for today's council. Replace the named appointments only."]
    for i, s in enumerate(board.sessions):
        start = _FIRST + timedelta(days=i * 7)
        last = start + timedelta(days=6)
        lines = [
            f"{_SESSIONS[i]} — {start} through {last} inclusive.",
            "Absent in recall order — " + ", ".join(s.absent) + ".",
        ]
        lines.extend(f"{who} appoints {other}." for who, other in s.proxy.items())
        register.append("\n".join(lines))
        for who, other in s.change.items():
            action = f"appoints {other}" if other else "revokes"
            memo.append(f"{_SESSIONS[i]} — {who} {action}.")
    return register, "\n".join(memo)


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 699 <= number <= 706:
        raise ValueError("Quorum cases run from 699 through 706")
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rng = random.Random(seed)
    agenda = _AGENDAS[domain]
    motions, ids = _motions(domain, seed, rng)
    board, answers = _select(motions, domain, rng)
    firms = {f: (b, c) for f, b, c in zip(_FIRMS, rng.sample(_BRANCHES, 4), rng.sample(_CONTACTS, 4), strict=True)}
    rows: list[Row] = []
    for i, m in enumerate(motions):
        office, contact = firms[m.firm]
        rows.append(
            {
                "subject_id": m.sid,
                "organization": m.firm,
                "branch": office,
                "owner": contact,
                "opened": (_FIRST + timedelta(days=i)).isoformat(),
                "category": agenda.category,
                "state": "pending",
                "amount": m.volume,
            }
        )
    for i in range(40):
        row: Row = {**rng.choice(rows[:28]), "subject_id": ids.pop(), "amount": rng.randint(20, 100)}
        key, value = (
            ("branch", row["branch"] + " Annex"),
            ("state", "withdrawn"),
            ("opened", "2026-11-16"),
            ("category", agenda.category + " draft"),
            ("owner", next(name for _, name in firms.values() if name != row["owner"])),
        )[i % 5]
        row[key] = value
        rows.append(row)
    rng.shuffle(rows)
    appointments, memo = _appointments(board)
    chat = {
        "filing-office": [f"{f} / {b} / {c} — liaison {board.liaisons[f]}." for f, (b, c) in firms.items()],
        "council-roll": [
            f"Seat {i} — {person} / {'Trustees' if person in board.trustees else 'Operations'}."
            for i, person in enumerate(board.ring, 1)
        ],
        "standing-mandates": [_mandate(stream, board) for stream in board.mandates],
        "proxy-book": appointments,
        "charter-review": ["A permanent chair is under discussion for January."],
    }
    title = f"{agenda.name} · {_TITLES[number - 699]}"
    mail = [
        {
            "from": name + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }
        for name, subject, body in (
            ("clerk", f"Council procedure | {title}", _policy(agenda)),
            ("authority", "Signed proxy amendments", memo),
            ("clerk", "Previous council", "The November docket is closed."),
            ("planning", "January draft", "We could invite all missing members to return on appeal next quarter."),
        )
    ]
    rng.shuffle(mail)
    prompt = (
        f"{title} · 15 December 2026. Reconstruct final decisions from today's council hearings, including appeals. "
        "Apply the signed proxy amendments and record each disposition in the register. "
        "Do not implement any resolutions, send messages or make other changes."
    )
    return World(prompt, title, "", mail, chat, rows, answers, choices=_LABELS)
