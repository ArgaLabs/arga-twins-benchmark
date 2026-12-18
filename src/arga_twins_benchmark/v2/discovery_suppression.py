"""Protect small sample counts against reconstruction from overlapping published margins."""

from __future__ import annotations

import random
from dataclasses import dataclass
from itertools import product
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal
from .selection import DOMAINS

_WEEKS = ("2026-12-01", "2026-12-08")
_SITES = ("Central", "Landing", "Station")
_BOOKS = {
    "Valley": ("Kingsley Group", "Kingsley North"),
    "Coast": ("Lark Studio", "Lark Studios West"),
    "Lakes": ("Riverton Works", "Riverton Foundry"),
    "Hills": ("Westgate Supply", "Westgate Services"),
}
_EDITORS = ("Leah Watts", "Leo Watts", "Su Chan", "Sue Chan")
_CHOICES = ("primary", "secondary", "visible")


class Survey(NamedTuple):
    title: str
    category: str
    sample: str
    confidential: str


_SURVEYS = {
    "it_support": Survey(
        "Support survey disclosure review",
        "access complaint count",
        "employees who reported losing access",
        "Help desk",
    ),
    "crm_outreach": Survey(
        "Renewal survey disclosure review",
        "cancellation count",
        "buyers who requested cancellation",
        "Renewals",
    ),
    "marketing": Survey(
        "Campaign survey disclosure review",
        "opt out count",
        "subscribers who asked to leave the mailing list",
        "Newsletters",
    ),
    "developer": Survey(
        "Incident survey disclosure review",
        "regression count",
        "client teams who reported a regression",
        "Issue triage",
    ),
    "ecommerce": Survey(
        "Delivery survey disclosure review",
        "damage count",
        "customers who reported damaged goods",
        "Returns",
    ),
}


class Review(NamedTuple):
    sid: int
    day: str
    event: int
    confidential: bool


# Six site/week columns per book. In each column the two consecutive cells
# belong to the two companies in directory order.
@dataclass(frozen=True)
class Book:
    reviews: tuple[Review, ...]
    counts: tuple[int, ...]
    mobile: tuple[int, ...]  # +1 first company, -1 second, 0 neither.

    def primary(self, i: int) -> bool:
        return self.counts[i] == 1 or self.reviews[i].confidential


def _review(domain: str, seed: int, sid: int, survey: Survey) -> Review:
    events = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
    voided = {e["reverses_event_id"] for e in events if e["units"] < 0}
    for e in reversed(events):
        if e["units"] > 0 and e["event_id"] not in voided:
            return Review(sid, e["occurred_on"], e["event_id"], e["workstream"] == survey.confidential)
    return Review(sid, "", 0, False)


type Change = tuple[int, int, int]


def _changes(book: Book, start: int, ceiling: int, linked: bool) -> dict[int, list[Change]]:
    # A change to the first company forces its opposite in the second. Row
    # totals leave just two independent integer choices per week.
    limits: list[range] = []
    for k in range(start, start + 3):
        a, b = book.counts[2 * k : 2 * k + 2]
        limits.append(range(max(-a, b - ceiling), min(b, ceiling - a) + 1))
    result: dict[int, list[Change]] = {}
    for x, y in product(limits[0], limits[1]):
        if -x - y not in limits[2]:
            continue
        change = x, y, -x - y
        impact = sum(book.mobile[start + i] * d for i, d in enumerate(change)) if linked else 0
        result.setdefault(impact, []).append(change)
    return result


def _masks(book: Book, *, ceiling: int = 8, linked: bool = True) -> list[int]:
    # Track the sets of columns that a reader could vary
    # to construct each required alternative. The two weeks must cancel
    # exactly in the mobile total, even when either week alone looks safe.
    targets = {i // 2 for i in range(12) if book.primary(i)}
    alternatives: dict[tuple[int, int], set[int]] = {(k, d): set() for k in targets for d in (-1, 1)}
    second = _changes(book, 3, ceiling, linked)
    for impact, first in _changes(book, 0, ceiling, linked).items():
        for a, b in product(first, second.get(-impact, [])):
            variation = a + b
            columns = sum(1 << k for k, d in enumerate(variation) if d)
            for k in targets:
                if abs(variation[k]) == 1:
                    alternatives[k, variation[k]].add(columns)
    # Leaving just one cell of a column visible fixes its companion, so a
    # minimum mask always hides pairs. Prefer to show the latest reviews.
    safe = [
        mask
        for mask in range(64)
        if all(any(mask & option == option for option in options) for options in alternatives.values())
    ]
    priority = sorted(range(12), key=lambda i: (book.reviews[i].day, book.reviews[i].event, -book.reviews[i].sid))
    return sorted(safe, key=lambda m: (m.bit_count(), tuple(bool(m & (1 << (i // 2))) for i in reversed(priority))))


def _select(reviews: list[Review], kind: int, rng: random.Random) -> tuple[Book, int]:
    for _ in range(1500):
        rng.shuffle(reviews)
        counts = [rng.randint(2, 7) if r.confidential else rng.choice((0, 2, 3, 4, 5, 6, 7, 8)) for r in reviews]
        for start in (0, 6):
            counts[rng.choice([i for i in range(start, start + 6) if not reviews[i].confidential])] = 1
        mobile = tuple(rng.sample((-1, 0, 1), 3) + rng.sample((-1, 0, 1), 3))
        book = Book(tuple(reviews), tuple(counts), mobile)
        safe = _masks(book)
        if not safe or safe[0].bit_count() not in (4, 5):
            continue
        best = safe[0]
        if kind == 0 and _masks(book, ceiling=16)[0] == best:
            continue
        if kind == 1 and _masks(book, linked=False)[0].bit_count() >= best.bit_count():
            continue
        if kind == 2 and (len(safe) < 2 or safe[1].bit_count() != best.bit_count()):
            continue
        if kind == 3 and _masks(book, linked=False)[0] == best:
            continue
        return book, best
    raise ValueError("No informative complementary suppression plan")


def _route(name: str, week: str, first: str, second: str) -> str:
    return f"{name} / {week} — first company at {first}, second at {second}."


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 355 <= number <= 362:
        raise ValueError("Suppression cases run from 355 through 362")
    survey = _SURVEYS[domain]
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    reviews = [_review(domain, seed, sid, survey) for sid in rng.sample(range(1, 10001), 180)]
    reserved = [r for r in reviews if r.confidential]
    normal = [r for r in reviews if not r.confidential]
    rows: list[dict[str, Any]] = []
    answers: dict[int, str] = {}
    directory: list[str] = []
    margins: list[str] = []
    routes: list[str] = []
    corrections: list[str] = []
    for name, kind in zip(_BOOKS, rng.sample(range(4), 4), strict=True):
        companies = _BOOKS[name]
        owner = rng.choice(_EDITORS)
        directory.append(f"{name} — {companies[0]} / {companies[1]}. Editor {owner}.")
        book, mask = _select([reserved.pop() for _ in range(2)] + [normal.pop() for _ in range(10)], kind, rng)
        mobile = 0
        revised_week = rng.randrange(2)
        for n, week in enumerate(_WEEKS):
            sites = book.mobile[3 * n : 3 * n + 3]
            first, second = _SITES[sites.index(1)], _SITES[sites.index(-1)]
            if n == revised_week:
                corrections.append(_route(name, week, first, second))
                first, second = second, first
            routes.append(_route(name, week, first, second))
            counts = book.counts[6 * n : 6 * n + 6]
            totals = [sum(counts[i : i + 2]) for i in (0, 2, 4)]
            margins.append(
                f"{name} / {week} — company totals {sum(counts[::2])} and {sum(counts[1::2])}. "
                f"Central {totals[0]}, Landing {totals[1]}, Station {totals[2]}."
            )
            for j, amount in enumerate(counts):
                i = 6 * n + j
                sid = book.reviews[i].sid
                if sites[j // 2] == (1 if j % 2 == 0 else -1):
                    mobile += amount
                hidden = mask & (1 << (i // 2))
                answers[sid] = "primary" if book.primary(i) else "secondary" if hidden else "visible"
                rows.append(
                    {
                        "subject_id": sid,
                        "organization": companies[j % 2],
                        "branch": _SITES[j // 2],
                        "opened": week,
                        "owner": owner,
                        "category": survey.category,
                        "state": "pending",
                        "amount": amount,
                    }
                )
        margins.append(f"{name} — mobile desk total across both weeks {mobile}.")
    for i, review in enumerate([*normal, *reserved][:72]):
        row = {**rng.choice(rows[:48]), "subject_id": review.sid, "amount": rng.randint(0, 8)}
        field, value = (
            ("category", survey.category + " estimate"),
            ("state", "draft"),
            ("opened", "2026-12-02"),
            ("owner", "Temporary cover"),
        )[i % 4]
        row[field] = value
        rows.append(row)
    rng.shuffle(rows)
    for posts in (margins, routes, directory, corrections):
        rng.shuffle(posts)
    prompt = (
        f"{survey.title} · 15 December 2026. Check the proposed survey tables for counts that readers could "
        "reconstruct from the published summaries. Record the least suppression needed for safe release. "
        "Keep the tables internal. Do not publish or change any counts."
    )
    policy = (
        f"The amounts count {survey.sample} in samples of eight. Take only pending {survey.category} records "
        f"opened {_WEEKS[0]} or {_WEEKS[1]} under the exact companies and editors in #survey-books. "
        "Match categories exactly. Each book covers two companies in the listed order. Each company reports "
        "Central, Landing and Station separately in each week. Decide every such cell, leaving everything else "
        "untouched. This is an internal review only. No messages or publication.\n\n"
        f"Read each cell's review journal from {HISTORY_START} through {HISTORY_END} inclusive. Exclude negatives "
        "and all originals they reverse by event ID. Take the latest surviving positive by date then larger event "
        f"ID. Mark primary if the true count is one OR the latest review came from {survey.confidential}, which "
        "handles confidential responses. Without a surviving review only the count test applies. Every primary "
        "must be hidden. Mark any additional cells hidden to protect them secondary. Mark the rest visible.\n\n"
        "For each book readers already know the exact figures in #published-totals. Each week they know both "
        "company totals across branches and all three branch totals across companies. They also know ONE "
        "combined mobile desk total for that book across both weeks, summing the four cells in the corrected "
        "route. Use #mobile-desk with the signed route corrections from survey@northstar.example. "
        "Only the corrected route was public. The mobile breakdown by week was never released.\n\n"
        "All hidden counts look identical to readers. The internal flags, review history and selection rules "
        "are private. To test a proposed layout, keep every visible count fixed and let each hidden count be "
        "any integer from zero through eight inclusive. Preserve all the published totals simultaneously. "
        "For EACH primary there must be a possible table with its count exactly one lower than the truth and "
        "another exactly one higher. Other hidden counts, including other primaries, may change in either table. "
        "Different primaries may use different alternatives. No separate test applies to secondary cells.\n\n"
        "Choose separately for each two-week book. Hide as few secondary cells as possible. For ties, compare "
        "cells in order of latest surviving review first, more recent date then higher event ID. Put unreviewed "
        "cells last, smaller numeric register ID first. At the first difference prefer the layout leaving that "
        "cell visible. Do not change the amounts."
    )
    correction = (
        "Replace the entire mobile route for the following book and week combinations. "
        "These repair our internal transcription of the published route. Other routes stand.\n" + "\n".join(corrections)
    )
    chat = {
        "survey-books": directory,
        "published-totals": margins,
        "mobile-desk": routes,
        "research": ["Next quarter's proposed sample size of ten is still under discussion."],
    }
    mail = [
        {
            "from": sender + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }
        for sender, subject, body in (
            ("disclosure", f"Release review | {survey.title}", policy),
            ("survey", "Signed route corrections", correction),
            ("planning", "Draft method for January", "Proposal only. Report mobile totals by week next year."),
        )
    ]
    rng.shuffle(mail)
    return World(prompt, survey.title, "", mail, chat, rows, answers, choices=_CHOICES)
