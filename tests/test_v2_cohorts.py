"""Use ARGABENCH_POSTGRES_BIN to compare the independent projections with full-size tables."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from itertools import product
from pathlib import Path

import pytest

from arga_twins_benchmark.v2.cohorts import COHORT_SQL, cohorts
from arga_twins_benchmark.v2.history import AUDIT_SQL, history_sql, workstreams

CASES = [
    ("it_support", 110511, 82825013, 1584445, 214368),
    ("crm_outreach", 120511, 82759533, 1582615, 214384),
    ("marketing", 130511, 82943524, 1585652, 214514),
    ("developer", 140511, 82938944, 1584895, 214655),
    ("ecommerce", 150511, 82897722, 1584225, 214202),
]
REGIONS = ("Central", "Coastal", "East", "Highlands", "Metro", "North", "South", "West")


@pytest.mark.parametrize(("domain", "seed", "net", "originals", "reversals"), CASES)
def test_totals_and_order(domain: str, seed: int, net: int, originals: int, reversals: int) -> None:
    rows = cohorts(domain, seed)
    assert len(rows) == 144
    assert [(r["year"], r["region"], r["workstream"]) for r in rows] == list(
        product((2024, 2025, 2026), REGIONS, sorted(workstreams(domain)))
    )
    assert all(type(r[k]) is int for r in rows for k in ("year", "net", "originals", "reversals"))
    assert sum(r["net"] for r in rows) == net
    assert sum(r["originals"] for r in rows) == originals
    assert sum(r["reversals"] for r in rows) == reversals
    assert cohorts(domain, seed) is rows


def test_invalid_input() -> None:
    with pytest.raises(ValueError):
        cohorts("unknown", 0)
    for seed in (True, -1, 2**63):
        with pytest.raises(ValueError):
            cohorts("developer", seed)


@pytest.mark.skipif(not os.getenv("ARGABENCH_POSTGRES_BIN"), reason="requires disposable PostgreSQL and 2 GiB free")
def test_full_cohorts_against_postgresql() -> None:
    """Recreate each entire warehouse on a private offline server and compare every ordered row."""
    binaries = Path(os.environ["ARGABENCH_POSTGRES_BIN"]).resolve()

    def run(command: str, *args: str, sql: str = "") -> str:
        return subprocess.run(
            [str(binaries / command), *args],
            input=sql,
            text=True,
            stdout=subprocess.PIPE,
            check=True,
            env={k: v for k, v in os.environ.items() if not k.startswith("PG")},
        ).stdout

    with tempfile.TemporaryDirectory(prefix="cohorts-", dir="/tmp") as socket:
        data = str(Path(socket) / "data")
        run("initdb", "--no-sync", "--no-locale", "--encoding=UTF8", "-D", data)
        run("pg_ctl", "-D", data, "-o", f"-c listen_addresses='' -k {socket}", "-l", socket + "/log", "-w", "start")
        try:
            for domain, seed, _, _, _ in CASES:
                sql = "\n".join(
                    [
                        "BEGIN;",
                        *history_sql(domain, seed),
                        f"SELECT row_to_json(x) FROM ({AUDIT_SQL.removesuffix(';')}) x;",
                        f"SELECT row_to_json(x) FROM ({COHORT_SQL}) x;",
                        "ROLLBACK;",
                    ]
                )
                output = run("psql", "-X", "-Aqt", "-h", socket, "-d", "postgres", "-v", "ON_ERROR_STOP=1", sql=sql)
                audit, *rows = [json.loads(line) for line in output.splitlines()]
                assert audit["subjects"] == 10000 and audit["payload_bytes"] >= 2**30
                assert audit["records"] == sum(r["originals"] + r["reversals"] for r in rows)
                assert rows == cohorts(domain, seed)
                print(domain, audit, flush=True)
        finally:
            run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")
