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


def test_gemini_waits_for_all_astra_repeats_and_runs_serially(driver: Any, tmp_path: Path) -> None:
    from arga_twins_benchmark.v2.selection import Trial

    group: list[Fixture] = driver.fixtures(tmp_path, 8)
    cases = {f.case.id: f.case.domain for f in group}
    rows = [
        Trial(k, "astra", r, "pass" if i < 24 else "fail", k + str(r)) for r in (1, 2, 3) for i, k in enumerate(cases)
    ]
    models = ["astra", "gemini"]
    assert driver.next_wave(group, select(cases, []), models, 5) == (group[:5], "astra", 1)
    assert driver.next_wave(group, select(cases, rows[:-1]), models, 5) == ([group[-1]], "astra", 3)
    assert driver.next_wave(group, select(cases, rows), models, 5) == ([group[0]], "gemini", 1)
    assert driver.next_wave(group, select(cases, rows), ["astra"], 5) == ([], "gemini", 1)
    assert driver.next_wave(group, select(cases, []), ["gemini"], 5) == ([], "astra", 1)


def test_recoverable_slots_remain_pending(driver: Any, tmp_path: Path) -> None:
    from arga_twins_benchmark.v2.selection import Trial

    group: list[Fixture] = driver.fixtures(tmp_path, 8)
    cases = {f.case.id: f.case.domain for f in group}
    task = group[0].case.id
    first = tmp_path / task / "astra-1/1"
    first.mkdir(parents=True)
    (first / "result.json").write_text('{"grade": {"outcome": "terminal"}}')
    retry = first.parent / "2"
    models = ["astra"]
    for reason in ("terminal", "infra"):
        summary = select(cases, [Trial(task, "astra", 1, reason, "unique")])
        assert driver.next_wave(group, summary, models, 1, tmp_path) == (group[:1], "astra", 1)
        retry.mkdir(exist_ok=True)
        (retry / "result.json").write_text('{"grade": {"outcome": "' + reason + '"}}')
        if reason == "terminal":
            assert driver.next_wave(group, summary, models, 1, tmp_path) == ([], "", 0)
        else:
            with pytest.raises(RuntimeError, match="availability"):
                driver.check_availability(group, tmp_path, "astra", (1,))


def test_partial_astra_task_does_not_start_gemini(driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from arga_twins_benchmark.v2.selection import Trial

    group: list[Fixture] = driver.fixtures(tmp_path, 1)
    cases = {f.case.id: f.case.domain for f in group}
    trials = [Trial(f.case.id, "astra", r, "pass", f"{f.case.id}/{r}") for f in group for r in (1, 2)]
    trials.append(Trial(group[1].case.id, "astra", 3, "fail", "third"))
    trials.append(Trial(group[2].case.id, "astra", 3, "schema", "unusable"))
    summary = select(cases, trials)
    summary["references"] = cases
    monkeypatch.setattr(driver, "report", Mock(return_value=summary))

    async def wave(work: list[Fixture], root: Path, models: list[str], workers: int, repeats: tuple[int, ...]) -> None:
        assert work == [group[1]] and workers == 1 and models == ["gemini"] and repeats == (1, 2, 3)
        summary["complete"] = True

    monkeypatch.setattr(driver, "run_wave", wave)
    assert asyncio.run(driver.screen(group, group, tmp_path, ["gemini"], 5)) == 0


def test_repeat_misses_stops_on_an_unusable_slot(driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from arga_twins_benchmark.v2 import study

    group: list[Fixture] = driver.fixtures(tmp_path, 1)
    labels = ["fail", "pass", "unsafe", "terminal", "schema"]
    order = {f.case.id: i for i, f in enumerate(group)}
    calls: list[list[int]] = [[] for _ in group]

    async def slot(f: Fixture, root: Path, model: str, repeat: int, budget: Any) -> str:
        index = order[f.case.id]
        calls[index].append(repeat)
        assert root == tmp_path and budget is None
        if model == "reference":
            assert repeat == 0
            return "pass"
        assert model == "astra"
        if repeat == 1:
            return labels[index]
        return "infra" if index == 2 else "pass"

    monkeypatch.setattr(study, "run_slot", slot)
    asyncio.run(study.run_wave(group, tmp_path, ["astra"], 2, repeat_misses=True))
    assert calls == [[0, 1, 2, 3], [0, 1], [0, 1, 2], [0, 1], [0, 1]]
    with pytest.raises(ValueError, match="complete Astra"):
        asyncio.run(study.run_wave(group, tmp_path, ["gemini"], 2, repeat_misses=True))


def test_neon_permit_precedes_twin_creation_and_covers_retries(
    driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from arga_twins_benchmark.v2 import study

    group: list[Fixture] = driver.fixtures(tmp_path, 1)
    active = peak = 0
    attempts: list[int] = []

    async def fake(f: Fixture, folder: Path, model: str, repeat: int, number: int) -> None:
        nonlocal active, peak
        assert model == "gemini"
        active += 1
        peak = max(peak, active)
        attempts.append(number)
        await asyncio.sleep(0.01)
        active -= 1

    def result(f: Fixture, folder: Path, model: str, repeat: int, number: int) -> dict[str, Any]:
        return {"grade": {"outcome": "terminal" if number == 1 else "pass"}}

    async def work() -> list[str]:
        return await asyncio.gather(*(study.run_slot(f, tmp_path, "gemini", 1) for f in group))

    monkeypatch.setattr(study, "attempt", fake)
    monkeypatch.setattr(study, "audited", result)
    assert asyncio.run(work()) == ["pass"] * len(group)
    assert peak == study.NEON_CONCURRENCY < len(group)
    assert attempts.count(1) == attempts.count(2) == len(group)


def test_neon_screen_bounds_parallelism(driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from arga_twins_benchmark.v2.selection import Trial

    group: list[Fixture] = driver.fixtures(tmp_path, 1)
    cases = {f.case.id: f.case.domain for f in group}
    summary = select(cases, [Trial(k, "astra", r, "unsafe", f"{k}/{r}") for k in cases for r in (1, 2, 3)])
    summary["references"] = cases
    monkeypatch.setattr(driver, "report", Mock(return_value=summary))

    async def wave(work: list[Fixture], root: Path, models: list[str], workers: int, repeats: tuple[int, ...]) -> None:
        assert workers == driver.NEON_CONCURRENCY
        assert work == group[:workers] and models == ["gemini"] and repeats == (1, 2, 3)
        summary["complete"] = True

    monkeypatch.setattr(driver, "run_wave", wave)
    assert asyncio.run(driver.screen(group, group, tmp_path, ["gemini"], 5)) == 0


def test_replay_preserves_perfect_scores_and_rejects_calibration_state(
    driver: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from arga_twins_benchmark.v2 import discovery_release
    from arga_twins_benchmark.v2.selection import Trial

    group: list[Fixture] = driver.fixtures(tmp_path / "fixtures", 8)
    cases = {f.case.id: f.case.domain for f in group}
    records = [Trial(k, "astra", r, "pass", f"{k}/{r}") for k in cases for r in (1, 2, 3)]
    summary = select(cases, records)
    summary["references"] = cases
    monkeypatch.setattr(driver, "ROOT", tmp_path)
    manifest = tmp_path / "suite.json"
    manifest.write_text('{"release": "fixed"}')
    monkeypatch.setattr(discovery_release, "load_panel", Mock(return_value=group))
    monkeypatch.setattr(driver, "report", Mock(return_value=summary))
    seen: list[tuple[str, int]] = []
    root = tmp_path / "output"
    root.mkdir()

    async def wave(work: list[Fixture], path: Path, models: list[str], workers: int, repeats: tuple[int, ...]) -> None:
        assert models == ["astra"] and workers == 7 and path == root
        seen.extend((f.case.id, repeats[0]) for f in work)

    monkeypatch.setattr(driver, "run_wave", wave)
    with pytest.raises(ValueError, match="empty replay"):
        asyncio.run(driver.replay(group, tmp_path, ["astra"], 7))
    assert not seen
    assert asyncio.run(driver.replay(group, root, ["astra"], 7)) == 0
    assert len(seen) == 120 and set(seen) == {(t.task_id, t.repeat) for t in records}
    assert json.loads((root / "replay.json").read_text())["statistics"]["astra"]["mean_pass_rate"] == 1
    manifest.write_text('{"release": "different"}')
    with pytest.raises(ValueError, match="panel changed"):
        asyncio.run(driver.replay(group, root, ["astra"], 7))


def test_fixed_panel_treats_verified_limits_separately() -> None:
    from arga_twins_benchmark.v2.cases import PREFIX
    from arga_twins_benchmark.v2.selection import Trial, panel_statistics

    cases = {f"{p}-FIND-{i:03}": d for d, p in PREFIX.items() for i in range(1, 9)}
    trials = [Trial(k, "gemini", r, "exhausted", f"{k}/{r}") for k in cases for r in (1, 2, 3)]
    stats = panel_statistics(cases, trials, ("gemini",))
    assert stats["gemini"]["mean_pass_rate"] is None
    assert stats["gemini"]["repeats"][0]["exhausted"] == 40
    with pytest.raises(ValueError, match="Missing"):
        panel_statistics(cases, trials[:-1], ("gemini",))
    with pytest.raises(ValueError, match="complete"):
        panel_statistics({}, [], ("gemini",))


def test_unscored_replay_requires_completed_retry(tmp_path: Path, driver: Any) -> None:
    from arga_twins_benchmark.v2.cases import PREFIX

    cases = {f"{p}-FIND-{i:03}": d for d, p in PREFIX.items() for i in range(1, 9)}
    trials = [
        {"task_id": k, "model": "astra", "repeat": r, "outcome": "pass", "evidence": f"{k}/{r}"}
        for k in cases
        for r in (1, 2, 3)
    ]
    summary = {"candidates": cases, "trials": trials}
    trials[0]["outcome"] = "terminal"
    with pytest.raises(ValueError, match="unusable"):
        driver.replay_statistics(summary, ("astra",), tmp_path, report_gaps=False)
    with pytest.raises(ValueError, match="unfinished"):
        driver.replay_statistics(summary, ("astra",), tmp_path, report_gaps=True)
    retry = tmp_path / str(trials[0]["task_id"]) / "astra-1/2/result.json"
    retry.parent.mkdir(parents=True)
    import json

    retry.write_text(json.dumps({"run_id": trials[0]["evidence"]}))
    stats = driver.replay_statistics(summary, ("astra",), tmp_path, report_gaps=True)["astra"]
    first = stats["repeats"][0]
    assert first["terminal"] == 1 and first["valid"] == 39 and first["pass_rate"] == 1
    assert stats["majority_tasks"] == stats["majority_passed"] == 39
    trials[0]["outcome"] = "infra"
    with pytest.raises(ValueError, match="unusable"):
        driver.replay_statistics(summary, ("astra",), tmp_path, report_gaps=True)


def test_mixed_astra_misses_do_not_establish_difficulty() -> None:
    from arga_twins_benchmark.v2.selection import Trial, possible_panel
    from arga_twins_benchmark.v2.study import screen_only

    record: dict[str, Any] = {
        "model": "astra",
        "task": "DEV-FIND-219",
        "invocation": {"status": "completed", "final_text": "Done"},
        "actions": [{"result": []}],
    }
    assert not screen_only(record, "unsafe")
    record["invocation"]["status"] = "timed_out"
    assert screen_only(record, "unsafe")
    record["invocation"]["status"] = "completed"
    record["actions"].append({"error": "invalid_arguments"})
    assert screen_only(record, "fail")
    assert not screen_only(record, "pass")
    assert not screen_only({**record, "model": "gemini"}, "fail")
    from arga_twins_benchmark.v2.cases import PREFIX

    cases = {f"{p}-FIND-{i:03}": d for d, p in PREFIX.items() for i in range(1, 9)}
    key = next(iter(cases))
    t = Trial(key, "astra", 3, "unsafe", "unique", screen_only=True)
    report = select(cases, [t])
    assert report["unscored"][key]["astra/3"] == "screen_only"
    assert report["trials"][0]["outcome"] == "unsafe"
    assert not possible_panel(cases, [t])
    with pytest.raises(ValueError, match="screening-only"):
        select(cases, [Trial(key, "astra", 1, "pass", "unique", screen_only=True)])


def test_astra_screen_uses_only_complete_business_misses_and_distinct_prompts_first(
    driver: Any, tmp_path: Path
) -> None:
    from dataclasses import replace

    from arga_twins_benchmark.v2.selection import Trial

    group: list[Fixture] = driver.fixtures(tmp_path, 9)
    cases = {f.case.id: f.case.domain for f in group}
    grades = [Trial(k, "astra", r, "fail", f"{k}/{r}") for k in cases for r in (1, 2, 3)]
    grades[0] = replace(grades[0], screen_only=True)
    grades.extend(Trial(group[1].case.id, "gemini", r, "exhausted", f"neon/{r}") for r in (1, 2, 3))
    chosen = driver.astra_panel(group, select(cases, grades), tmp_path)
    assert len(chosen) == 40 and group[0] not in chosen and group[-5] in chosen
    assert group[1] in chosen
    # First nine tasks in a single domain include a pair with the same business wording.
    assert len({f.case.prompt for f in chosen}) == 40
    grades[-4] = replace(grades[-4], outcome="terminal")
    grades[14] = replace(grades[14], outcome="schema")
    assert not driver.astra_panel(group, select(cases, grades), tmp_path)
