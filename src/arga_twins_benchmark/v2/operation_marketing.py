"""Attribute signup cohorts to closing and assisting campaigns across partner firms."""

from __future__ import annotations

import random
from datetime import date
from typing import NamedTuple

from .discovery_operations import File, Plan, Streams

_EPOCH = date(2026, 11, 30)
_RULE = (
    "Each record is a cohort converting on its opened date. Its amount is the signup count. "
    "Read the campaign terms and reciprocal partnerships on the operations board, applying the amendment "
    "before attributing any conversions. Use the converting company's terms throughout. Each limit is a "
    "maximum age in calendar days, inclusive of zero and the stated limit.\n\n"
    "Process all companies together by earliest conversion date, then larger signup count, then smaller "
    "numeric record ID. A touch is an unused surviving event with at least as many units as this cohort's "
    "signups. Its company and branch come from the record carrying it. Ignore journal region.\n\n"
    "First find the latest touch in the converting company on or before conversion. Measure age from conversion. "
    "Apply the home limit at the converting branch and the sister limit at every other branch. Any workstream "
    "can close. If there is no qualifying close, mark direct and use no events.\n\n"
    "Otherwise look for one assist. Take the latest touch strictly before the close in a different workstream, "
    "within the assist limit measured back from the close. An earlier event on the same date counts. "
    "Consider all branches of the converting company in any workstream and all branches of its partner in the "
    "listed joint campaigns only. The home and sister limits do not apply to assists.\n\n"
    "Use up the close and the selected assist, if any, in full across all companies, even when only the close "
    "gets credit. Other events stay available. Under origin credit choose the assist whenever present. "
    "Under closing credit or without an assist choose the close. Mark the credited workstream name in lowercase."
)


class Terms(NamedTuple):
    home: int
    sister: int
    assist: int
    credit: str

    def describe(self, company: str) -> str:
        return (
            f"{company} — limits in days for home {self.home}, sister {self.sister}, "
            f"assist {self.assist}. Apply {self.credit} credit."
        )


class Touch(NamedTuple):
    day: int
    event: int
    company: str
    site: str
    stream: str
    units: int


def _attribute(
    files: list[File],
    touches: list[Touch],
    terms: dict[str, Terms],
    partners: dict[str, str],
    joint: set[str],
) -> dict[int, str]:
    used: set[int] = set()
    answers: dict[int, str] = {}
    for cohort in sorted(files, key=lambda f: (f.day, -f.amount, f.id)):
        company = cohort.company
        limits = terms[company]
        available = [e for e in touches if e.event not in used and e.units >= cohort.amount]
        close = next(
            (
                e
                for e in available
                if e.company == company
                and 0 <= cohort.day - e.day <= (limits.home if e.site == cohort.site else limits.sister)
            ),
            None,
        )
        if close is None:
            answers[cohort.id] = "direct"
            continue
        assist = next(
            (
                e
                for e in available
                if (e.day, e.event) < (close.day, close.event)
                and close.day - e.day <= limits.assist
                and e.stream != close.stream
                and (e.company == company or (e.company == partners[company] and e.stream in joint))
            ),
            None,
        )
        used.add(close.event)
        if assist:
            used.add(assist.event)
        credited = assist if assist and limits.credit == "origin" else close
        answers[cohort.id] = credited.stream.lower()
    return answers


def plan(files: list[File], streams: Streams, rng: random.Random) -> Plan:
    labels = tuple(s.lower() for s in streams) + ("direct",)
    firms = sorted({f.company for f in files})
    touches = sorted(
        (
            Touch(
                (date.fromisoformat(e["occurred_on"]) - _EPOCH).days,
                e["event_id"],
                f.company,
                f.site,
                e["workstream"],
                e["units"],
            )
            for f in files
            for e in f.events
        ),
        reverse=True,
    )
    for _ in range(200):
        rng.shuffle(firms)
        pairs = list(zip(firms[::2], firms[1::2], strict=True))
        partners = {**dict(pairs), **{b: a for a, b in pairs}}
        joint = set(rng.sample(streams, 3))
        origin = set(rng.sample(firms, 4))
        terms = {
            firm: Terms(
                rng.randint(5, 9), rng.randint(1, 4), rng.randint(2, 6), "origin" if firm in origin else "closing"
            )
            for firm in firms
        }
        revised = rng.sample(firms, 3)
        posted = terms.copy()
        for firm in revised:
            prior = "closing" if firm in origin else "origin"
            posted[firm] = Terms(rng.randint(5, 9), rng.randint(1, 4), rng.randint(2, 6), prior)

        answers = _attribute(files, touches, terms, partners, joint)
        if set(answers.values()) != set(labels):
            continue
        original = _attribute(files, touches, posted, partners, joint)
        independent = _attribute(files, touches, terms, partners, set())
        if (
            sum(answers[i] != original[i] for i in answers) < 5
            or sum(answers[i] != independent[i] for i in answers) < 4
        ):
            continue
        board = [
            f"Joint campaigns — {', '.join(sorted(joint))}.",
            *(f"Reciprocal partners — {a} / {b}." for a, b in pairs),
            *(posted[firm].describe(firm) for firm in sorted(firms)),
        ]
        amendment = "\n".join(
            [
                "Replace the board terms for the following companies for the whole intake. "
                "Keep all other terms, partnerships and joint campaigns unchanged.",
                *(terms[firm].describe(firm) for firm in revised),
            ]
        )
        return Plan(labels, _RULE, board, amendment, answers)
    raise ValueError("Attribution must depend on both partnerships and corrected terms")
