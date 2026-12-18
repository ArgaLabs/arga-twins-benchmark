"""Exercise queue fairness and early retirement without live providers."""

import asyncio
import importlib
import sys
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from arga_twins_benchmark.v2.cases import PREFIX, ROOT
from arga_twins_benchmark.v2.study import Fixture


@pytest.fixture
def driver() -> Any:
    sys.path.insert(0, str(ROOT.parents[1] / "scripts"))
    try:
        return importlib.import_module("workflow_study")
    finally:
        sys.path.pop(0)


def test_pilot_across_families_before_variants(tmp_path: Path, driver: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    group = driver.fixtures([f"IT-FIND-{n}" for n in (299, 300, 301, 307, 308, 309, 315, 316)])
    schedule: list[tuple[int, int]] = []

    async def run(f: Fixture, root: Path, model: str, repeat: int) -> str:
        assert root == tmp_path
        n = f.case.number
        schedule.append((n, repeat))
        if model == "reference" or n == 299:
            return "pass"
        return "fail"

    monkeypatch.setattr(driver, "run_slot", run)
    monkeypatch.setattr(driver, "read", Mock(return_value={}))

    def mixed(row: dict[str, Any], status: str) -> bool:
        return schedule[-1] == (307, 2)

    monkeypatch.setattr(driver, "screen_only", mixed)
    asyncio.run(driver.explore(group, tmp_path, 1))
    assert [n for n, r in schedule if r == 0] == [299, 307, 315, 300, 308]
    assert [r for n, r in schedule if n == 307] == [0, 1, 2]
    assert [r for n, r in schedule if n == 299] == [0, 1]
    assert [r for n, r in schedule if n == 308] == [0, 1, 2, 3]


def test_comparison_panel_uses_only_clean_astra_misses(driver: Any, tmp_path: Path) -> None:
    cases: dict[str, Any] = {
        f"{prefix}-FIND-{n:03}": {"domain": domain, "grades": {"astra": ["fail", "pass", "fail"]}}
        for domain, prefix in PREFIX.items()
        for n in [203, 219, 275, 283, 291, 299, 315, 323, 331]
    }
    audit = {"cases": cases}
    # All 40 would pass repeat two, even though each would fail by majority.
    assert not driver.comparison_panel(audit, tmp_path)
    for case in cases.values():
        case["grades"]["astra"][1] = "fail"
    assert len(driver.comparison_panel(audit, tmp_path)) == 40
    key = "DEV-FIND-315"
    cases[key]["grades"]["gemini"] = ["terminal", None, None]
    assert len(driver.comparison_panel(audit, tmp_path)) == 40
    retry = tmp_path / key / "gemini-1" / "2" / "result.json"
    retry.parent.mkdir(parents=True)
    retry.write_text("{}")
    assert not driver.comparison_panel(audit, tmp_path)
    cases[key]["grades"]["gemini"] = ["exhausted", None, None]
    assert len(driver.comparison_panel(audit, tmp_path)) == 40
    cases[key]["screen_only"] = {"astra": [3]}
    assert not driver.comparison_panel(audit, tmp_path)
    del cases[key]["screen_only"]
    cases[key]["grades"]["astra"] = ["fail", "pass", None]
    assert not driver.comparison_panel(audit, tmp_path)


def test_old_suite_cannot_be_presented_as_diverse(driver: Any) -> None:
    old = driver.read(ROOT / "suite.json")
    group = driver.fixtures([entry["id"] for entry in old["tasks"]])
    with pytest.raises(ValueError, match="Repeated workflow"):
        driver.validate_panel(old, group)
