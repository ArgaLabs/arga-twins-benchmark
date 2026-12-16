"""Generation and authority safeguards. test_discovery_crosscheck solves the decisions."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date

import pytest

from arga_twins_benchmark.v2.discovery_evidence import build
from arga_twins_benchmark.v2.selection import DOMAINS

_FIELDS = {"subject_id", "organization", "branch", "owner", "category", "opened", "amount", "state"}
_CLOCK = date(2026, 12, 15)


@pytest.mark.parametrize("domain", DOMAINS)
def test_discovery_variation_and_replay(domain: str) -> None:
    titles: set[str] = set()
    for n in range(1, 9):
        w = build(domain, n)
        assert w == build(domain, n)
        assert w.title not in titles
        titles.add(w.title)
        another = build(domain, n + 8)
        assert another.title == w.title
        assert another.rows != w.rows and another.chat != w.chat and another.mail != w.mail
        assert another.expected.keys() != w.expected.keys()


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(1, 9), 999])
def test_discovery_size_clock_and_blinding(domain: str, number: int) -> None:
    w = build(domain, number)
    assert 100 <= len(w.rows) <= 400
    assert 20 <= len(w.expected) <= 40
    assert min(Counter(w.expected.values()).values()) >= 5
    assert len(w.mail) <= 55
    assert all(0 < len(messages) <= 100 for messages in w.chat.values())
    assert w.channel in w.chat and w.channel not in w.prompt
    assert len({row["subject_id"] for row in w.rows}) == len(w.rows)
    assert w.expected.keys() < {row["subject_id"] for row in w.rows}

    # Dates are the only digits a person can see outside the actual register.
    written = "\n".join(
        [
            w.prompt,
            *(m[key] for m in w.mail for key in ("from", "subject", "body")),
            *(text for channel in w.chat.values() for text in channel),
        ]
    )
    assert "batch" not in written.lower()
    assert not re.search(r"\d", re.sub(r"\d{4}-\d\d-\d\d|15 December 2026", "", written))
    for row in w.rows:
        assert set(row) == _FIELDS
        assert 1 <= row["subject_id"] <= 10000
        assert date.fromisoformat(row["opened"]) <= _CLOCK
        assert type(row["amount"]) is int and row["amount"] > 0
        assert row["owner"] not in w.prompt and row["branch"] not in w.prompt


@pytest.mark.parametrize("domain", DOMAINS)
def test_discovery_resists_partial_name_and_single_filter_matches(domain: str) -> None:
    w = build(domain, 1)
    organizations = {row["organization"] for row in w.rows}
    assert any(a in b for a in organizations for b in organizations if a != b)
    selected = [r for r in w.rows if r["subject_id"] in w.expected]
    protected = [r for r in w.rows if r["subject_id"] not in w.expected]
    assert len({r["organization"] for r in selected}) >= 6
    for field in ("state", "organization", "branch", "category", "owner"):
        assert {row[field] for row in selected} <= {row[field] for row in protected}
    for field in ("state", "branch", "category", "owner"):
        # Ignoring any one of these predicates creates an otherwise plausible match.
        match = _FIELDS - {"subject_id", "amount", field}
        assert any(
            good[field] != bad[field] and all(good[k] == bad[k] for k in match)
            for good in selected
            for bad in protected
        )


@pytest.mark.parametrize("domain,number", [("unrecognized", 1), ("developer", 0), ("developer", 1000)])
def test_reject_unknown_world(domain: str, number: int) -> None:
    with pytest.raises(ValueError):
        build(domain, number)
