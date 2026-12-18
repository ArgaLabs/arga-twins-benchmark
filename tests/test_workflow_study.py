"""Exercise queue fairness and early retirement without live providers."""

import asyncio
import importlib
import sys
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from arga_twins_benchmark.v2.cases import ROOT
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


def test_old_suite_cannot_be_presented_as_diverse(driver: Any) -> None:
    old = driver.read(ROOT / "suite.json")
    group = driver.fixtures([entry["id"] for entry in old["tasks"]])
    with pytest.raises(ValueError, match="Repeated workflow"):
        driver.validate_panel(old, group)
