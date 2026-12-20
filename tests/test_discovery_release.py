"""Exercise release and fixed-panel validation on synthetic fixtures and trial receipts."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from arga_twins_benchmark.v2 import discovery_release
from arga_twins_benchmark.v2.cases import digest, scenario
from arga_twins_benchmark.v2.discovery import make_discovery
from arga_twins_benchmark.v2.discovery_release import load_panel, release
from arga_twins_benchmark.v2.selection import DOMAINS, REPEATS, Trial, select
from arga_twins_benchmark.v2.study import Fixture

_PRIVATE = "/private/study/secret"


def _fixture(folder: Path, domain: str, n: int) -> Fixture:
    case = make_discovery(domain, n)
    data = scenario(case)
    path = folder / f"{case.id}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return Fixture(case, path, digest({k: v for k, v in data.items() if k != "tags"}))


@pytest.fixture(scope="module")
def pool(tmp_path_factory: pytest.TempPathFactory) -> list[Fixture]:
    root = tmp_path_factory.mktemp("release")
    folder = root / "discovery" / "scenarios"
    folder.mkdir(parents=True)
    return [_fixture(folder, domain, n) for domain in DOMAINS for n in range(1, 9)]


@pytest.fixture(autouse=True)
def isolated_root(pool: list[Fixture], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(discovery_release, "ROOT", pool[0].path.parents[2])


def _summary(pool: list[Fixture], mode: str = "valid") -> dict[str, Any]:
    trials: list[Trial] = []
    for i, f in enumerate(pool):
        task = f.case.id
        for r in REPEATS:
            passed = i < 24
            if mode == "repeat" and i == 24 and r == 1:
                passed = True
            if mode == "majority":
                passed = i < 25 and r != 1 + i % 3
            trials.append(Trial(task, "astra", r, "pass" if passed else "fail", f"{_PRIVATE}/a/{task}/{r}"))
            other = "exhausted" if i == 39 else "unsafe"
            trials.append(Trial(task, "gemini", r, other, f"{_PRIVATE}/g/{task}/{r}"))
    if mode == "partial":
        trials.pop()
    report = select({f.case.id: f.case.domain for f in pool}, trials)
    report["references"] = {
        f.case.id: {
            "warehouse": {"subjects": 10000, "records": 1700000, "payload_bytes": 2**30},
            "run": f"{_PRIVATE}/ref/{f.case.id}",
        }
        for f in pool
    }
    return report


def test_release_is_deterministic_and_contains_only_public_briefs(
    pool: list[Fixture], monkeypatch: pytest.MonkeyPatch
) -> None:
    summary = _summary(pool)
    summary["criteria"]["credential"] = _PRIVATE
    summary["trials"][0]["invocation"] = {"transcript": _PRIVATE}
    summary["statistics"] = {"private": _PRIVATE}
    manifest, index = release(summary, pool)
    summary["trials"].reverse()
    assert (manifest, index) == release(summary, pool[::-1])
    assert set(manifest) == {"protocol", "tasks", "sha256"}
    assert manifest["sha256"] == digest({"protocol": manifest["protocol"], "tasks": manifest["tasks"]})
    assert Counter(row["domain"] for row in manifest["tasks"]) == dict.fromkeys(DOMAINS, 8)
    assert [line for line in index.splitlines() if line.startswith("## ")] == [
        "## IT support",
        "## CRM outreach",
        "## Marketing",
        "## Developer work",
        "## E-commerce",
    ]
    for row, f in zip(manifest["tasks"], pool, strict=True):
        c = f.case
        assert row == {
            "id": c.id,
            "title": c.title,
            "domain": c.domain,
            "prompt": c.prompt,
            "sha256": f.sha,
            "scenario": f"discovery/scenarios/{c.id}.json",
        }
        assert c.id in index and c.title in index and c.prompt.split("15 December 2026. ")[1] in index
    encoded = json.dumps(manifest, allow_nan=False)
    for marker in (_PRIVATE, "astra", "gemini", "neon", "seed_config", "subject_id", "selected_statistics"):
        assert marker not in (encoded + index).lower()

    def forbidden(_: dict[str, Any]) -> dict[str, Any]:
        raise AssertionError("A fixed release must load without reselection")

    monkeypatch.setattr(discovery_release, "snapshot", forbidden)
    assert load_panel(json.loads(encoded), pool[::-1]) == pool


def test_extra_eligible_candidates_never_replace_the_selected_list(pool: list[Fixture]) -> None:
    extra = _fixture(pool[0].path.parent, "it_support", 9)
    catalog = [*pool, extra]
    report = _summary(catalog)
    assert extra.case.id in report["eligible"] and extra.case.id not in report["selected"]
    manifest, index = release(report, catalog)
    assert load_panel(manifest, [extra, *pool]) == pool
    assert extra.case.id not in index
    report["selected"][0] = extra.case.id
    with pytest.raises(ValueError):
        release(report, catalog)


@pytest.mark.parametrize("mode", ["partial", "repeat", "majority"])
def test_incomplete_panels_and_forged_selection_are_refused(pool: list[Fixture], mode: str) -> None:
    summary = _summary(pool, mode)
    assert not summary["complete"]
    with pytest.raises(ValueError):
        release(summary, pool)
    summary["complete"] = True
    summary["selected"] = [f.case.id for f in pool]
    summary["statistics"] = _summary(pool)["statistics"]
    with pytest.raises(ValueError):
        release(summary, pool)


@pytest.mark.parametrize(
    "issue",
    [
        "sha256",
        "prompt",
        "domain",
        "scenario",
        "title",
        "extra",
        "protocol",
        "order",
        "digest",
        "duplicate",
        "unknown",
        "missing",
        "quota",
    ],
)
def test_load_rejects_substitution_even_after_rehash(pool: list[Fixture], issue: str) -> None:
    manifest, _ = release(_summary(pool), pool)
    tasks = manifest["tasks"]
    catalog = pool
    if issue == "order":
        tasks.reverse()
    elif issue == "duplicate":
        tasks[0] = tasks[1]
    elif issue == "unknown":
        tasks[0]["id"] = "IT-FIND-999"
    elif issue == "missing":
        tasks.pop()
    elif issue == "quota":
        # The candidate exists and is internally consistent, but displaces a different domain.
        extra = _fixture(pool[0].path.parent, "crm_outreach", 9)
        alternate = extra.case
        catalog = [*pool, extra]
        tasks.pop(0)
        tasks.insert(
            15,
            dict(
                id=alternate.id,
                domain=alternate.domain,
                title=alternate.title,
                prompt=alternate.prompt,
                scenario=f"discovery/scenarios/{alternate.id}.json",
                sha256=extra.sha,
            ),
        )
    elif issue == "protocol":
        manifest["protocol"] = _PRIVATE
    elif issue != "digest":
        tasks[0][issue] = _PRIVATE
    manifest["sha256"] = _PRIVATE if issue == "digest" else digest({"protocol": manifest["protocol"], "tasks": tasks})
    with pytest.raises(ValueError) as exc:
        load_panel(manifest, catalog)
    assert _PRIVATE not in str(exc.value)


def test_release_and_loading_require_the_exact_frozen_fixture(pool: list[Fixture]) -> None:
    summary = _summary(pool)
    manifest, _ = release(summary, pool)
    first = pool[0]
    for changed in (
        pool[1:],
        [first, *pool],
        [replace(first, sha="0" * 64), *pool[1:]],
        [replace(first, case=replace(first.case, title=_PRIVATE)), *pool[1:]],
        [replace(first, path=pool[1].path), *pool[1:]],
    ):
        with pytest.raises(ValueError):
            release(summary, changed)
        with pytest.raises(ValueError):
            load_panel(manifest, changed)
    original = first.path.read_bytes()
    altered = json.loads(original)
    altered["description"] = _PRIVATE
    sha = digest({k: v for k, v in altered.items() if k != "tags"})
    altered["tags"] = [s.replace(first.sha, sha) for s in altered["tags"]]
    try:
        first.path.write_text(json.dumps(altered), encoding="utf-8")
        forged = [replace(first, sha=sha), *pool[1:]]
        with pytest.raises(ValueError):
            release(summary, forged)
        with pytest.raises(ValueError):
            load_panel(manifest, forged)
    finally:
        first.path.write_bytes(original)


def test_shortlist_requires_verified_astra_but_never_claims_joint_release(pool: list[Fixture]) -> None:
    partial = _summary(pool)
    trials = [
        Trial(f.case.id, "astra", r, "unsafe" if r == 1 else "fail", f"{_PRIVATE}/a/{f.case.id}/{r}")
        for f in pool
        for r in REPEATS
    ]
    summary = select({f.case.id: f.case.domain for f in pool}, trials)
    summary["references"] = partial["references"]
    result, text = discovery_release.shortlist(summary, pool)
    assert result["protocol"] == "argabench-v2-astra-shortlist/1"
    assert discovery_release.load_panel(result["manifest"], pool) == pool
    assert result["astra"]["majority_passed"] == 0
    assert _PRIVATE not in json.dumps(result) and _PRIVATE not in text
    assert "Astra-only" in text and text.count("### [") == 40
    with pytest.raises(ValueError, match="incomplete"):
        discovery_release.release(summary, pool)
    with pytest.raises(ValueError, match="clean Astra"):
        discovery_release.shortlist(partial, pool)
    trials[0] = replace(trials[0], screen_only=True)
    mixed = select(summary["candidates"], trials)
    mixed["references"] = summary["references"]
    with pytest.raises(ValueError, match="clean Astra"):
        discovery_release.shortlist(mixed, pool)
