"""Exercise every recognition rule with hand-priced, late-corrected journal data."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

import pytest

from arga_twins_benchmark.v2 import close
from arga_twins_benchmark.v2.cases import Case, make_case, scenario
from arga_twins_benchmark.v2.selection import DOMAINS


@pytest.mark.parametrize("domain", DOMAINS)
def test_ten_distinct_close_briefs_per_domain_without_legacy_instructions(domain: str) -> None:
    titles: set[str] = set()
    for number in range(501, 511):
        c = make_case(domain, number, closing=True)
        titles.add(c.title)
        payload = scenario(c)
        assert 0 < len(payload["name"]) <= 80 and c.title == close.title(c)
        assert payload["description"] == c.prompt == close.prompt(c)
        assert "prompt" not in payload
        seeds = payload["seed_config"]
        mail = close.messages(c)
        assert all(m in seeds["gmail"]["messages"] for m in mail)
        assert mail[0]["from"] in c.prompt and c.batch in c.prompt and c.channel in c.prompt
        messages = next(ch for ch in seeds["slack"]["channels"] if ch["name"] == c.channel)["messages"]
        assert all({"user": "dispatch", "text": t} in messages for t in close.bulletins(c))
        text = " ".join(m["body"] for m in mail) + c.prompt + " ".join(close.bulletins(c))
        for phrase in ("continuity annex", "historical id", "normal plan", "reserve only"):
            assert phrase not in text.lower()
        result = close.expected(c)
        assert result.keys() == {j.subject_id for j in c.jobs} and len(result) == 20
        held = {c.held} | {j.subject_id for j in c.jobs if not j.approved}
        assert {i for i, (decision, _, _) in result.items() if decision == "hold"} == held
        assert all(status in {"hold", "clear", "review"} and n >= 0 and u >= 0 for status, n, u in result.values())
        assert sum(result[i][1] for i in held) > 0
        assert result == close.expected(replace(c, jobs=c.jobs[::-1]))
    assert len(titles) == 10


def _sample(template: Case, monkeypatch: pytest.MonkeyPatch) -> tuple[Case, int]:
    directive = close.messages(template)[0]["body"]
    # Two stable streams, one new to November and a fourth temporarily excluded.
    sep, oct_, nov = [line.split(" | ") for line in re.findall(r"^Scope \S+ = (.+)$", directive, re.M)]
    match = re.search(r"Exclude (.+) from ([\d-]+) through ([\d-]+)\.", directive)
    assert match
    blackout, first, last = match.groups()
    a, b = sorted((set(sep) & set(oct_) & set(nov)) - {blackout})
    (new,) = set(nov) - set(oct_) - set(sep)

    def journal(domain: str, seed: int, subject: int) -> list[dict[str, Any]]:
        assert domain == template.domain and seed == template.seed
        # Event 2 tests tie-breaking on the exact same day as event 1.
        # December reversals eliminate October and November originals. The
        # August reversal and positive December posting never enter the close.
        entries = [
            ("09-07", a, 60, None),
            ("09-07", a, 20, None),
            ("09-14", a, 40, None),
            ("10-02", a, 25, None),
            ("10-03", a, 90, None),
            ("10-25", a, 110, None),
            ("11-08", a, 115, None),
            ("11-09", a, 50, None),
            ("11-09", a, 100, None),
            ("11-10", a, 45, None),
            ("10-15", b, 30, None),
            ("10-17", b, 92, None),
            ("11-02", b, 20, None),
            ("11-03", new, 18, None),
            ("10-15", new, 99, None),
            ("08-31", a, 75, None),
            ("09-05", a, -75, 16),
            ("12-01", a, 105, None),
            ("12-02", a, -110, 6),
            ("12-14", a, -45, 10),
            (first[5:], blackout, 118, None),
            (last[5:], blackout, 119, None),
        ]
        return sorted(
            [
                {
                    "subject_id": subject,
                    "event_id": subject * 1000 + i,
                    "occurred_on": "2026-" + day,
                    "workstream": stream,
                    "units": units,
                    "operator_name": "Drew" if i == 2 else "Ali",
                    "region": "North",
                    "reverses_event_id": subject * 1000 + reverses if reverses else None,
                }
                for i, (day, stream, units, reverses) in enumerate(entries, 1)
            ],
            key=lambda r: (r["occurred_on"], r["event_id"]),
        )

    monkeypatch.setattr(close, "journal", journal)
    sample = replace(template, title="Offline sample")
    # Select a book unaffected by special rulings or inter-office transfers.
    mail = "\n".join(m["body"] for m in close.messages(sample))
    dispatch = "\n".join(close.bulletins(sample))
    touched = {int(i) for i in re.findall(r"(?:covers|goes to) subject (\d+)", mail + dispatch)}
    touched.update(int(i) // 1000 for i in re.findall(r"(?:Reinstate|Void) event (\d+)", mail))
    subject = next(j.subject_id for j in sample.jobs if j.subject_id not in touched)
    return sample, subject


@pytest.mark.parametrize(
    ("number", "count", "units"),
    [
        (501, 12, 660),  # All settled entries.
        (502, 8, 577),  # 30-unit materiality threshold.
        (503, 6, 360),  # Last snapshot by month and stream.
        (504, 6, 395),  # Highest volume instead of final snapshot.
        (505, 3, 108),  # First appearance, including the November introduction.
        (506, 8, 500),  # Only stream A had two distinct operators.
        (507, 4, 160),  # B and the new stream had no September activity.
        (508, 5, 380),  # Only A had a September baseline.
        (509, 6, 225),  # Nov 8 is a Sunday. Nov 9 starts the next week.
        (510, 11, 642),  # A and B were both active across multiple months.
    ],
)
def test_measure_after_reversals_and_original_date_exclusions(
    monkeypatch: pytest.MonkeyPatch, number: int, count: int, units: int
) -> None:
    c, subject = _sample(make_case("it_support", number, closing=True), monkeypatch)
    assert close.expected(c)[subject][1:] == (count, units)


def test_holds_override_review_and_review_only_propagates_one_link() -> None:
    c = make_case("developer", 501, closing=True)
    values = close.expected(c)
    candidates = sorted(i for i, (_, n, _) in values.items() if n >= 7)[:4]
    assert len(candidates) == 4
    held, incoming, outgoing, next_hop = candidates
    links = {held: incoming, outgoing: held, next_hop: outgoing}
    jobs = tuple(replace(j, approved=True, urgent=False, linked=links.get(j.subject_id)) for j in c.jobs)
    adjusted = close.expected(replace(c, jobs=jobs, held=held))
    assert [adjusted[i][0] for i in candidates] == ["hold", "review", "review", "clear"]
    assert all(adjusted[i][1:] == values[i][1:] for i in values)


def test_close_is_not_enabled_by_the_number_of_an_allocation_case() -> None:
    with pytest.raises(ValueError):
        close.title(replace(make_case("it_support", 501, closing=True), closing=False))
