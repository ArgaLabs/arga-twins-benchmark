"""Set ARGABENCH_POSTGRES_BIN to a PostgreSQL bin directory for the full-size test."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from datetime import date
from pathlib import Path

import pytest

from arga_twins_benchmark.v2.history import AUDIT_SQL, history_events, history_sql

CASES = [
    ("it_support", 10001, 807, 0),
    ("crm_outreach", 20001, 862, 2),
    ("marketing", 30001, 992, 1),
    ("developer", 40001, 795, 0),
    ("ecommerce", 50001, 706, 5),
]


@pytest.mark.parametrize(("domain", "seed", "net", "reversals"), CASES)
def test_subject_projection(domain: str, seed: int, net: int, reversals: int) -> None:
    events = history_events(domain, seed, 17)
    assert events == sorted(events)
    assert events != history_events(domain, seed + 1, 17)
    assert events != history_events(domain, seed, 18)
    assert all(date(2024, 1, 1) <= day <= date(2026, 12, 14) and 0 < abs(qty) <= 120 for day, qty in events)
    window = [qty for day, qty in events if day >= date(2026, 9, 16)]
    assert sum(window) == net
    assert sum(qty < 0 for qty in window) == reversals
    for day, qty in events:
        if qty < 0:
            assert any(q == -qty and 1 <= (day - earlier).days <= 21 for earlier, q in events)

    statements = history_sql(domain, seed)
    assert statements == history_sql(domain, seed)
    assert statements != history_sql(domain, seed + 1)
    assert all(s.endswith(";") for s in statements)
    assert len(json.dumps(statements).encode()) < 16_384


def test_reversal_can_cross_a_reporting_boundary() -> None:
    # Nov 5 lies outside this window. Its reversal on Nov 22 still counts.
    events = history_events("ecommerce", 50001, 17)
    assert (date(2026, 11, 5), 108) in events
    window = [(day, qty) for day, qty in events if day > date(2026, 11, 5)]
    assert (date(2026, 11, 22), -108) in window
    assert sum(qty for _, qty in window) == 200


def test_invalid_seed_input() -> None:
    for invalid_seed in (-1, True, 2**63):
        with pytest.raises(ValueError):
            history_sql("ecommerce", invalid_seed)
    for invalid_id in (0, True, 10001):
        with pytest.raises(ValueError):
            history_events("developer", 10, invalid_id)
    with pytest.raises(ValueError):
        history_sql("unknown", 10)


@pytest.mark.skipif(not os.getenv("ARGABENCH_POSTGRES_BIN"), reason="requires disposable PostgreSQL and 2 GiB free")
def test_real_warehouse() -> None:
    """Use an isolated Unix socket in a private directory and never touch an existing server."""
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

    with tempfile.TemporaryDirectory(prefix="bench-pg-", dir="/tmp") as socket:
        data = str(Path(socket) / "data")
        run("initdb", "--no-sync", "--no-locale", "--encoding=UTF8", "-D", data)
        run("pg_ctl", "-D", data, "-o", f"-c listen_addresses='' -k {socket}", "-l", socket + "/log", "-w", "start")
        try:
            for domain, seed, _, _ in CASES:
                started = time.monotonic()
                sql = "\n".join(
                    [
                        "BEGIN;",
                        *history_sql(domain, seed),
                        f"SELECT row_to_json(a) FROM ({AUDIT_SQL.removesuffix(';')}) a;",
                        """
                    SELECT min(occurred_on), max(occurred_on), sum(octet_length(narrative)) FROM history;
                    SELECT subject_id, occurred_on, units, kind, event_id, reverses_event_id, reference
                    FROM history WHERE subject_id IN (1,17,5555,10000) ORDER BY subject_id, occurred_on, units;
                    """,
                        "ROLLBACK;",
                    ]
                )
                audit, bounds, *sample = run(
                    "psql", "-X", "-Aqt", "-h", socket, "-d", "postgres", "-v", "ON_ERROR_STOP=1", sql=sql
                ).splitlines()
                counts = json.loads(audit)
                print(f"{domain} {time.monotonic() - started:.1f}s {audit}")
                assert counts["subjects"] == 10_000
                assert counts["records"] >= 1_320_000
                assert counts["payload_bytes"] >= 2**30
                first, last, narrative_bytes = bounds.split("|")
                assert (first, last) == ("2024-01-01", "2026-12-14")
                assert int(narrative_bytes) >= 2**30
                seen: dict[str, tuple[int, str, date, int]] = {}
                actual: dict[int, list[tuple[date, int]]] = {1: [], 17: [], 5555: [], 10000: []}
                for row in sample:
                    raw_id, day, raw_units, kind, event, original, reference = row.split("|")
                    sid, when, units = int(raw_id), date.fromisoformat(day), int(raw_units)
                    actual[sid].append((when, units))
                    assert event not in seen
                    if kind == "reversal":
                        parent, ref, previous, amount = seen[original]
                        assert (parent, ref, amount) == (sid, reference, -units)
                        assert previous < when and units < 0
                    else:
                        assert kind == "activity" and not original and units > 0
                    seen[event] = (sid, reference, when, units)
                for sid, events in actual.items():
                    assert events == history_events(domain, seed, sid)
        finally:
            run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")
