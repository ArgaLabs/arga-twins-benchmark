"""Peer riders must change real decisions and be independently derivable from annual observations."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

import pytest

from arga_twins_benchmark.v2 import close, cohorts
from arga_twins_benchmark.v2.cases import Case, make_case, scenario
from arga_twins_benchmark.v2.history import workstreams
from arga_twins_benchmark.v2.selection import DOMAINS

_REGIONS = ("North", "Central", "Coastal", "West", "Metro", "South", "East", "Highlands")


@pytest.mark.parametrize("domain", DOMAINS)
def test_peer_rider_changes_real_books_after_transfers(domain: str) -> None:
    titles: set[str] = set()
    for number in range(511, 521):
        case = make_case(domain, number, closing=True)
        titles.add(case.title)
        before = close.expected(case, apply_peer=False)
        after = close.expected(case)
        assert len(before) == len(after) == 20
        assert sum(before[i][1:] != after[i][1:] for i in before) >= 2
        assert any(before[i][0] != after[i][0] for i in before)
        assert {i for i in after if after[i][0] == "hold"} == {i for i in before if before[i][0] == "hold"}
        assert close.expected(replace(case, jobs=case.jobs[::-1])) == after
    assert len(titles) == 10


def test_seed_and_older_oracles_skip_annual_totals(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected(domain: str, seed: int) -> None:
        pytest.fail(f"Unexpected full projection for {domain} {seed}")

    monkeypatch.setattr(cohorts, "cohorts", unexpected)
    for domain in DOMAINS:
        old = make_case(domain, 510, closing=True)
        assert close.expected(old) == close.expected(old, apply_peer=False)
        assert "peer rider" not in old.prompt
        assert len(close.messages(old)) == 6 and len(close.bulletins(old)) == 3
        for number in range(511, 521):
            case = make_case(domain, number, closing=True)
            payload = scenario(case)
            assert len(payload["name"]) <= 80
            assert case.prompt == payload["description"]
            riders = [m for m in close.messages(case) if "Peer issue" in m["body"]]
            assert len(riders) == 3
            assert all(m["from"] in case.prompt and m["from"] != close.messages(case)[0]["from"] for m in riders)
            assert all(m in payload["seed_config"]["gmail"]["messages"] for m in riders)
            assert sum(note.startswith("Regional desk ") for note in close.bulletins(case)) == 2
            assert len(close.expected(case, apply_peer=False)) == 20


def _observations(c: Case) -> list[dict[str, Any]]:
    # The two years have different denominators. Pooled net per original
    # is 40 and the reversal rate is 2%, versus unweighted 43.75 and 5%.
    return [
        {
            "year": year,
            "region": region,
            "workstream": stream,
            "originals": originals,
            "reversals": reversals,
            "net": net,
        }
        for stream in workstreams(c.domain)
        for region in _REGIONS
        for year, originals, reversals, net in ((2024, 20, 2, 1000), (2025, 80, 0, 3000), (2026, 100, 2, 4000))
    ]


@pytest.mark.parametrize("corruption", ("duplicate", "missing", "empty"))
def test_broken_annual_totals_abort_scoring(monkeypatch: pytest.MonkeyPatch, corruption: str) -> None:
    case = make_case("marketing", 511, closing=True)
    observations = _observations(case)
    if corruption == "duplicate":
        observations[1] = observations[0]
    elif corruption == "missing":
        observations.pop()
    else:
        observations[0]["originals"] = 0

    def broken(domain: str, seed: int) -> list[dict[str, Any]]:
        return observations

    monkeypatch.setattr(cohorts, "cohorts", broken)
    with pytest.raises(ValueError, match="complete annual observation"):
        close.expected(case)


def test_weighted_benchmarks_cutover_and_waiver_boundaries(monkeypatch: pytest.MonkeyPatch) -> None:
    template = make_case("it_support", 511, closing=True)
    directive = close.messages(template)[0]["body"]
    sep, oct_, nov = [set(line.split(" | ")) for line in re.findall(r"^Scope \S+ = (.+)$", directive, re.M)]
    a, b = sorted((sep & oct_ & nov) - {"Printing"})
    first, corrected = close.bulletins(template)[-2:]
    assignment = re.search(r"Pool (\w) standard uses (\w+) from ([\d-]+)\.", corrected)
    assert assignment
    pool, new_region, handoff = assignment.groups()
    initial = re.search(rf"Pool {pool} standard uses (\w+) from ", first)
    assert initial
    old_region = initial[1]
    assert old_region != new_region and handoff.startswith("2026-10")
    observations = _observations(template)
    for row in observations:
        if row["year"] != 2026:
            continue
        if row["workstream"] == a:
            if row["region"] == old_region:
                row.update(reversals=3)  # Only reversal. Yield ties the local benchmark.
            if row["region"] == new_region:
                row.update(reversals=3, net=3900)  # Both flags, regardless of size.
        elif row["workstream"] == b:
            # The new region has lower yield than its own past but beats the company.
            # Reversal ties its own history despite being above the company.
            if row["region"] == new_region:
                row.update(reversals=2, net=3900)
            else:
                row.update(reversals=1, net=3500)
        elif row["workstream"] == "Printing" and row["region"] == old_region:
            row.update(reversals=3, net=3900)

    def totals(domain: str, seed: int) -> list[dict[str, Any]]:
        return observations[::-1]

    def journal(domain: str, seed: int, subject: int) -> list[dict[str, Any]]:
        entries = [
            ("2026-09-08", "Printing", 40, None),  # Before waiver, both flags.
            ("2026-09-09", "Printing", 40, None),  # Reversal waived. Exactly at the limit.
            ("2026-09-09", "Printing", 41, None),  # Yield flag still applies.
            ("2026-09-30", a, 40, None),  # One flag.
            ("2026-09-30", a, 41, None),  # Above historical limit.
            (handoff, a, 40, None),  # New region from handoff date inclusive.
            (handoff, b, 99, None),  # Neither flag.
            ("2026-11-11", a, 30, None),
            ("2026-12-10", a, -30, 8),
        ]
        return [
            {
                "subject_id": subject,
                "event_id": subject * 100 + i,
                "occurred_on": day,
                "units": units,
                "workstream": stream,
                "region": new_region,
                "operator_name": "Charlie",
                "reverses_event_id": subject * 100 + target if target else None,
            }
            for i, (day, stream, units, target) in enumerate(entries, 1)
        ]

    monkeypatch.setattr(cohorts, "cohorts", totals)
    monkeypatch.setattr(close, "journal", journal)
    jobs = tuple(replace(job, pool=pool, urgent=False) for job in template.jobs)
    case = replace(template, jobs=jobs, title="Weighted sample")
    # Isolate one untransferred book untouched by the two reversals restored
    # and two originals voided by the signed audit.
    mail = "\n".join(m["body"] for m in close.messages(case))
    evidence = mail + "\n".join(close.bulletins(case))
    changed = {int(i) for i in re.findall(r"(?:covers|goes to) subject (\d+)", evidence)}
    changed.update(int(i) // 100 for i in re.findall(r"(?:Reinstate|Void) event (\d+)", mail))
    subject = next(job.subject_id for job in jobs if job.subject_id not in changed)
    assert close.expected(case, apply_peer=False)[subject][1:] == (7, 341)
    assert close.expected(case)[subject][1:] == (3, 179)
