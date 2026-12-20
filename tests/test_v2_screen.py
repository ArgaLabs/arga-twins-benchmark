"""End-to-end selection scheduling without provider traffic."""

import argparse
import asyncio
import importlib
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from arga_twins_benchmark.v2.cases import ROOT, make_case
from arga_twins_benchmark.v2.diagnostics import reasons
from arga_twins_benchmark.v2.oracle import expected
from arga_twins_benchmark.v2.selection import DOMAINS, MODELS, REPEATS, Trial, select
from arga_twins_benchmark.v2.study import Fixture


def _pending(group: list[Fixture], root: Path, models: list[str], trials: list[Trial]) -> list[Fixture]:
    sys.path.insert(0, str(ROOT.parents[1] / "scripts"))
    try:
        cli = importlib.import_module("run_argabench_v2")
        data = select({f.case.id: f.case.domain for f in group}, trials)
        return cli.pending(group, root, models, data)
    finally:
        sys.path.pop(0)


def _slot(f: Fixture, profile: str, repeat: int, status: str) -> Trial:
    return Trial(f.case.id, profile, repeat, status, f"{f.case.id}/{profile}/{repeat}")


def test_prioritization_and_replenishment(tmp_path: Path) -> None:
    # Use the actual first of the dated permission fixtures and a pool of earlier programs.
    group = [Fixture(make_case(domain, n), tmp_path, "") for n in [*range(1, 10), 11, 25] for domain in DOMAINS]
    both: list[str] = [*MODELS]
    chosen = _pending(group, tmp_path, both, [])
    assert len(chosen) == 40
    assert Counter(x.case.domain for x in chosen) == dict.fromkeys(DOMAINS, 8)
    assert all(x.case.number >= 24 for x in chosen[:5])
    trials = [_slot(f, m, r, "pass" if f == chosen[0] else "fail") for f in chosen for m in MODELS for r in REPEATS]
    replacement = _pending(group, tmp_path, both, trials)
    assert len(replacement) == 1 and replacement[0].case.domain == chosen[0].case.domain
    assert replacement[0] not in chosen
    # Don't use additional partial trials to replace cases waiting on the other model.
    assert _pending(group, tmp_path, ["astra"], [t for t in trials if t.model == "astra"]) == []
    assert _pending(group, tmp_path, ["gemini"], [t for t in trials if t.model == "astra"]) == chosen
    broken = [_slot(chosen[0], "astra", 1, "schema")]
    assert chosen[0] not in _pending(group, tmp_path, both, broken)
    assert chosen[0] in _pending(group, tmp_path, both, [_slot(chosen[0], "astra", 1, "infra")])


@pytest.mark.parametrize("number", [1, 11, 25])
def test_diagnostics_recompute_cost_and_impact_separately(number: int) -> None:
    case = make_case("it_support", number)
    normal, reduced = expected(case)
    handoff: dict[str, Any] = {"normal": normal.facts(), "reduced": reduced.facts(), "batch": case.batch}
    handoff["normal"]["cost"] += 1
    handoff["reduced"]["impact"] -= 1
    grade = {"outcome": "fail", "missing": ["handoff_facts"], "observed": {"handoffs": [handoff]}}
    assert reasons(case, grade) == ["normal_cost", "reduced_impact"]
    handoff["reduced"]["ids"] = []
    assert "reduced_ineligible" in reasons(case, grade)
    if case.linked:
        assert "continuity_violation" in reasons(case, grade)


def test_frozen_close_cases_take_priority_in_new_screen(tmp_path: Path) -> None:
    sys.path.insert(0, str(ROOT.parents[1] / "scripts"))
    try:
        builder = importlib.import_module("build_argabench_v2")
        cli = importlib.import_module("run_argabench_v2")
        assert builder.process(ROOT / "close", build=False, closing=True) >= 50
        group = [Fixture(make_case(domain, 1), tmp_path, "") for domain in DOMAINS]
        group.extend(Fixture(c, tmp_path, "") for c in builder.close_candidates(10))
        pilots = cli.pilot(group, "close", 2)
        assert len(pilots) == 10
        assert [x.case.number for x in pilots] == [501] * 5 + [502] * 5
        with pytest.raises(ValueError, match="Expand"):
            cli.pilot(group, "close", 11)
        assert _pending(group, tmp_path, [*MODELS], []) == cli.pilot(group, "close", 8)
        assert _pending(group, tmp_path, [*MODELS], [_slot(pilots[0], "astra", 1, "schema")])[0] == pilots[1]
    finally:
        sys.path.pop(0)


def test_mixed_development_pilot_matches_fraction_in_each_domain(tmp_path: Path) -> None:
    sys.path.insert(0, str(ROOT.parents[1] / "scripts"))
    try:
        cli = importlib.import_module("run_argabench_v2")
        group = [
            Fixture(make_case(domain, n, closing=n > 500), tmp_path, "")
            for n in (1, 2, 11, 12, 25, 54, *range(501, 511))
            for domain in DOMAINS
        ]
        selected: list[Fixture] = cli.pilot(group, "mixed", 1)
        assert len({item.case.id for item in selected}) == 40
        for domain in DOMAINS:
            assert [f.case.number for f in selected if f.case.domain == domain] == [1, 2, 11, 12, 25, 54, 501, 509]
    finally:
        sys.path.pop(0)


@pytest.mark.parametrize("component", ["pool", "report", "describe"])
def test_failed_audit_withdraws_prior_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, component: str) -> None:
    sys.path.insert(0, str(ROOT.parents[1] / "scripts"))
    try:
        cli = importlib.import_module("run_argabench_v2")
        exported = tmp_path / "suite.json"
        exported.write_text("previous results")
        monkeypatch.setattr(cli, "pool", lambda: list[Fixture]())

        def invalid(*args: Any) -> None:
            raise ValueError("Unverifiable data")

        monkeypatch.setattr(cli, component, invalid)
        with pytest.raises(ValueError, match="Unverifiable"):
            asyncio.run(cli.run(argparse.Namespace(output=tmp_path, action="report")))
        assert not exported.exists()
        assert [p.read_text() for p in tmp_path.glob("superseded-*.json")] == ["previous results"]
    finally:
        sys.path.pop(0)
