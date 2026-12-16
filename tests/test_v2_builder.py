from __future__ import annotations

import hashlib
import importlib.util
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import ModuleType

import pytest

from arga_twins_benchmark.v2.cases import ROOT, Case, digest, make_case
from arga_twins_benchmark.v2.oracle import expected
from arga_twins_benchmark.v2.selection import DOMAINS


@pytest.fixture(scope="module")
def builder() -> ModuleType:
    path = Path(__file__).resolve().parents[1] / "scripts" / "build_argabench_v2.py"
    spec = importlib.util.spec_from_file_location("build_argabench_v2", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_frozen_pool(builder: ModuleType) -> None:
    manifest = json.loads((ROOT / "pool.json").read_bytes())
    rows = manifest["candidates"]
    assert manifest["purpose"] == "pending_calibration"
    assert builder.process(ROOT, build=False) == len(rows)
    assert manifest["per_domain"] >= 10
    assert Counter(r["domain"] for r in rows) == dict.fromkeys(DOMAINS, manifest["per_domain"])
    assert len({r["sha256"] for r in rows}) == len(rows)
    equal_plans: set[str] = set()
    for row in rows[:50]:
        case = make_case(row["domain"], row["number"])
        assert case.id == row["id"]
        file = ROOT / "scenarios" / f"{case.id}.json"
        scenario = json.loads(file.read_bytes())
        assert set(scenario) == {"name", "description", "twins", "seed_config", "tags"}
        assert scenario["description"] == case.prompt
        assert len(scenario["name"]) <= 80
        assert set(scenario["seed_config"]) == set(scenario["twins"]) == {"supabase", "gmail", "slack"}
        tags = scenario.pop("tags")
        assert digest(scenario) == row["sha256"]
        assert "content-sha256:" + row["sha256"] in tags
        normal, reduced = expected(case)
        if normal == reduced:
            equal_plans.add(case.id)
    assert equal_plans == {"CRM-V2-008", "MKT-V2-003", "ECOM-V2-007"}
    first = (ROOT / "scenarios" / "IT-V2-001.json").read_bytes()
    assert hashlib.sha256(first).hexdigest() == "c9696f813e089ff42d59adb6c451890a783149b3a04fdf110ffabf2d08767056"


def test_expansion_appends_and_fails_closed_on_changes(builder: ModuleType, tmp_path: Path) -> None:
    builder.main(["build", "--output", str(tmp_path), "--per-domain", "1"])
    pool = tmp_path / "pool.json"
    before = json.loads(pool.read_bytes())["candidates"]
    fixtures = {path: path.read_bytes() for path in (tmp_path / "scenarios").glob("*.json")}
    assert len(before) == len(fixtures) == 5
    builder.main(["build", "--output", str(tmp_path), "--per-domain", "2"])
    builder.main(["validate", "--output", str(tmp_path)])
    assert json.loads(pool.read_bytes())["candidates"][:5] == before
    assert all(path.read_bytes() == data for path, data in fixtures.items())
    with pytest.raises(ValueError, match="shrink"):
        builder.process(tmp_path, build=True, per_domain=1)
    file = next(iter(fixtures))
    file.write_text("{}")
    for build in [False, True]:
        with pytest.raises(ValueError, match="modified frozen artifact"):
            builder.process(tmp_path, build=build)
    assert file.read_text() == "{}"
    file.write_bytes(fixtures[file])
    pool.write_bytes(pool.read_bytes().replace(b"pending_calibration", b"selected"))
    with pytest.raises(ValueError, match="pool.json"):
        builder.process(tmp_path, build=True, per_domain=3)
    assert len(list((tmp_path / "scenarios").glob("*.json"))) == 10


def test_only_infeasible_cases_are_skipped(builder: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    def with_infeasible_case(domain: str, number: int) -> Case:
        case = make_case(domain, number)
        return replace(case, fallback=0) if case.id == "IT-V2-001" else case

    monkeypatch.setattr(builder, "make_case", with_infeasible_case)
    cases: list[Case] = builder.candidates(1)
    assert [c.id for c in cases] == ["IT-V2-002", "CRM-V2-001", "MKT-V2-001", "DEV-V2-001", "ECOM-V2-001"]

    def error(_: Case) -> None:
        raise ValueError("unexpected computation error")

    monkeypatch.setattr(builder, "expected", error)
    with pytest.raises(ValueError, match="unexpected computation"):
        builder.candidates(1)
