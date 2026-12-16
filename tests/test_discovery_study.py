"""Discovery manifests, seed capacity and the three independent repeat lanes."""

from __future__ import annotations

import asyncio
import importlib
import sys
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from arga_twins_benchmark.v2.cases import ROOT
from arga_twins_benchmark.v2.selection import select
from arga_twins_benchmark.v2.study import Fixture, seed_permit


@pytest.fixture
def driver() -> Any:
    sys.path.insert(0, str(ROOT.parents[1] / "scripts"))
    try:
        return importlib.import_module("discovery_study")
    finally:
        sys.path.pop(0)


def test_manifest_must_match_before_extension(tmp_path: Path, driver: Any) -> None:
    first = driver.fixtures(tmp_path, 1)
    assert len(first) == 5
    assert first == driver.fixtures(tmp_path)
    driver.fixtures(tmp_path, 2)
    with pytest.raises(ValueError, match="only grow"):
        driver.fixtures(tmp_path, 1)
    first[0].path.write_text("{}")
    with pytest.raises(ValueError, match="modified frozen"):
        driver.fixtures(tmp_path, 3)


def test_reset_capacity_releases_on_cancellation(tmp_path: Path) -> None:
    async def exercise() -> None:
        async def occupy() -> None:
            async with seed_permit(tmp_path, 1):
                entered.set()
                await asyncio.Event().wait()

        entered = asyncio.Event()
        owner = asyncio.create_task(occupy())
        await entered.wait()
        waiter = asyncio.create_task(occupy())
        entered.clear()
        await asyncio.sleep(0.02)
        assert not entered.is_set()
        owner.cancel()
        with pytest.raises(asyncio.CancelledError):
            await owner
        await asyncio.wait_for(entered.wait(), timeout=3)
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter

    asyncio.run(exercise())


def test_screen_verifies_before_all_three_lanes(tmp_path: Path, driver: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    group: list[Fixture] = driver.fixtures(tmp_path, 1)
    summary = select({f.case.id: f.case.domain for f in group}, [])
    summary["references"] = {}
    calls: list[tuple[int, ...]] = []

    async def wave(work: list[Fixture], root: Path, models: list[str], workers: int, repeats: tuple[int, ...]) -> None:
        assert work == group[:2] and workers == 2 and root == tmp_path
        assert models == (["astra"] if repeats else [])
        if repeats:
            assert calls[0] == ()
        calls.append(repeats)
        if len(calls) == 4:
            summary["complete"] = True

    monkeypatch.setattr(driver, "report", Mock(return_value=summary))
    monkeypatch.setattr(driver, "run_wave", wave)
    assert asyncio.run(driver.screen(group, group, tmp_path, ["astra"], 2)) == 0
    assert sorted(calls) == [(), (1,), (2,), (3,)]
