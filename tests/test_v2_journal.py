"""Check candidate-facing postings and their correction links against the actual SQL seed."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from datetime import date
from pathlib import Path

import pytest

from arga_twins_benchmark.v2 import history

DOMAINS = ("it_support", "crm_outreach", "marketing", "developer", "ecommerce")


@pytest.mark.parametrize("domain", DOMAINS)
def test_journal_reconstructs_legacy_history(domain: str) -> None:
    seed = (1 + DOMAINS.index(domain)) * 10_000 + 501
    streams = history.workstreams(domain)
    assert len(set(streams)) == len(streams) == 6
    for subject in (1, 17, 5555, 10000):
        rows = history.journal(domain, seed, subject)
        assert rows == sorted(rows, key=lambda r: (r["occurred_on"], r["event_id"]))
        by_id = {row["event_id"]: row for row in rows}
        assert len(by_id) == len(rows)
        assert {row["workstream"] for row in rows} == set(streams)
        assert {row["subject_id"] for row in rows} == {subject}
        assert len({row["region"] for row in rows}) == 1
        signed: list[tuple[date, int]] = []
        corrections: list[tuple[date, date, int]] = []
        for row in rows:
            day = date.fromisoformat(row["occurred_on"])
            signed.append((day, row["units"]))
            assert len(row["operator_name"].split()) == 2
            if row["units"] > 0:
                assert row["reverses_event_id"] is None
            else:
                original = by_id[row["reverses_event_id"]]
                assert original["event_id"] + 1 == row["event_id"]
                assert original["workstream"] == row["workstream"]
                assert original["units"] == -row["units"]
                corrections.append((date.fromisoformat(original["occurred_on"]), day, original["units"]))
        assert sorted(signed) == history.history_events(domain, seed, subject)
        assert sorted(corrections) == history.reversals(domain, seed, subject)


def test_journal_uses_distinct_operators_and_stable_original_id() -> None:
    rows = history.journal("ecommerce", 50001, 17)
    source, refund = [r for r in rows if r["event_id"] in (17344, 17345)]
    assert source == {
        "subject_id": 17,
        "event_id": 17344,
        "occurred_on": "2026-11-05",
        "units": 108,
        "reverses_event_id": None,
        "workstream": "Returns",
        "region": "Central",
        "operator_name": "Jules Chen",
    }
    assert refund == {
        **source,
        "event_id": 17345,
        "occurred_on": "2026-11-22",
        "units": -108,
        "reverses_event_id": 17344,
        "operator_name": "Reese Taylor",
    }
    assert len([r for r in rows if r["occurred_on"] == "2026-11-20"]) == 2


def test_reject_invalid_inputs() -> None:
    with pytest.raises(ValueError):
        history.workstreams("unknown")
    for seed in (-1, True, 2**63):
        with pytest.raises(ValueError):
            history.journal("ecommerce", seed, 1)
    for subject_id in (0, True, 10001):
        with pytest.raises(ValueError):
            history.journal("ecommerce", 50001, subject_id)


@pytest.mark.skipif(not os.getenv("ARGABENCH_POSTGRES_BIN"), reason="requires a disposable PostgreSQL server")
def test_sql_journal_matches_all_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    binaries = Path(os.environ["ARGABENCH_POSTGRES_BIN"]).resolve()
    # Reduce only the number of seeded subjects. Reuse the actual DDL, event
    # generation, indexes, field expressions and parameterized candidate query.
    monkeypatch.setattr(history, "_SUBJECTS", 17)

    def run(command: str, *args: str, sql: str = "") -> str:
        return subprocess.run(
            [str(binaries / command), *args],
            input=sql,
            text=True,
            stdout=subprocess.PIPE,
            check=True,
            env={k: v for k, v in os.environ.items() if not k.startswith("PG")},
        ).stdout

    with tempfile.TemporaryDirectory(prefix="journal-", dir="/tmp") as socket:
        data = str(Path(socket) / "data")
        run("initdb", "--no-sync", "--no-locale", "--encoding=UTF8", "-D", data)
        run("pg_ctl", "-D", data, "-o", f"-c listen_addresses='' -k {socket}", "-l", socket + "/log", "-w", "start")
        try:
            for i, domain in enumerate(DOMAINS, 1):
                seed = 10_000 * i + 501
                rows = [r for sid in (1, 8, 17) for r in history.journal(domain, seed, sid)]
                start, end = rows[33]["occurred_on"], rows[79]["occurred_on"]
                sql = "\n".join(
                    [
                        "BEGIN;",
                        *history.history_sql(domain, seed),
                        f"PREPARE journal(text,date,date) AS SELECT row_to_json(x) FROM ({history.JOURNAL_SQL}) x;",
                        "EXECUTE journal('17,1,8,1', '2024-01-01', '2026-12-14');",
                        f"EXECUTE journal('17,1,8', '{start}', '{end}');",
                        "ROLLBACK;",
                    ]
                )
                output = run("psql", "-X", "-Aqt", "-h", socket, "-d", "postgres", "-v", "ON_ERROR_STOP=1", sql=sql)
                actual = [json.loads(line) for line in output.splitlines()]
                assert actual == rows + [r for r in rows if start <= r["occurred_on"] <= end]
        finally:
            run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")
