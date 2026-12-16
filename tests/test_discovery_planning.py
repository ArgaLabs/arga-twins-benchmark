"""The partial screen may stop spending, but it cannot approve an incomplete panel."""

from __future__ import annotations

from arga_twins_benchmark.v2.selection import DOMAINS, REPEATS, Trial, possible_panel, select


def test_incremental_bounds_never_publish_a_partial_suite() -> None:
    cases = {f"{n}-{domain}": domain for n in range(8) for domain in DOMAINS}
    rows = [Trial(k, "astra", 1, "pass", k) for k in list(cases)[:24]]
    assert len(possible_panel(cases, rows)) == 40
    assert not select(cases, rows)["selected"]
    extra = list(cases)[24]
    rows.append(Trial(extra, "astra", 1, "pass", extra))
    assert not possible_panel(cases, rows)
    cases["reserve"] = cases[extra]
    viable = possible_panel(cases, rows)
    assert len(viable) == 40 and "reserve" in viable
    rows.append(Trial("reserve", "astra", 1, "terminal", "interrupted"))
    assert not possible_panel(cases, rows)


def test_incomplete_majority_is_a_lower_bound() -> None:
    cases = {f"{n}-{domain}": domain for n in range(8) for domain in DOMAINS}
    rows = [
        Trial(k, "astra", r, "pass", f"{k}/{r}")
        for i, k in enumerate(list(cases)[:25])
        for r in REPEATS
        if r != 1 + i % 3
    ]
    assert not possible_panel(cases, rows)
    assert len(possible_panel(cases, rows[:-1])) == 40


def test_perfect_and_invalid_episodes_are_removed() -> None:
    cases = {f"{n}-{domain}": domain for n in range(8) for domain in DOMAINS}
    k = next(iter(cases))
    rows = [Trial(k, m, r, "pass", f"{m}/{r}") for m in ("astra", "gemini") for r in REPEATS]
    assert not possible_panel(cases, rows)
    assert not possible_panel(cases, [Trial(k, "astra", 1, "schema", "bad")])
    assert not possible_panel(cases, [Trial(k, "gemini", 1, "infra", "outage")])
    assert len(possible_panel(cases, rows[:-1])) == 40
