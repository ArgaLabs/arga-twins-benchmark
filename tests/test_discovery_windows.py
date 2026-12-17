"""Exercise historical readback and catch undetected omissions before scoring."""

from typing import Any

import pytest

from arga_twins_benchmark.v2.discovery import make_discovery, validate_discovery, world
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.history import handling_notes, journal
from arga_twins_benchmark.v2.surface import InvalidEnvironment


@pytest.mark.parametrize("number", [155, 163, 171, 178, 243, 256, 266])
def test_all_historical_windows_are_mandatory(number: int) -> None:
    c = make_discovery("developer", number)
    w = world(c)
    ids = sorted(local(c.domain, number).expected)
    if number >= 243:
        start_day = {243: "17", 256: "10", 266: "03"}[number]
        periods = [(f"2026-11-{start_day}", "2026-12-14")]
    elif number >= 171:
        periods = [("2024-02-05", "2024-02-25"), ("2025-08-11", "2025-08-31")]
    else:
        periods = [("2026-11-24", "2026-12-14")]
    rows: list[dict[str, Any]] = []
    for start, end in periods:
        for sid in ids:
            notes = handling_notes(c.domain, c.seed, sid)
            for event in journal(c.domain, c.seed, sid):
                if start <= event["occurred_on"] <= end:
                    rows.append({**event, "narrative": notes.get(event["event_id"], "adjustment")})
    state: dict[str, Any] = {
        "journal": rows,
        "items": [{**r, "decision": None} for r in sorted(w.rows, key=lambda r: r["subject_id"])],
        "outside": {"fingerprint": "other records"},
        "inbox": w.mail,
        "chat": {ch: {str(i): v for i, v in enumerate(posts)} for ch, posts in w.chat.items()},
    }
    validate_discovery(c, state)
    for start, end in periods:
        missing = [r for r in rows if not start <= r["occurred_on"] <= end]
        with pytest.raises(InvalidEnvironment, match="Journal"):
            validate_discovery(c, {**state, "journal": missing})
    if number > 250:
        truncated = [r for r in rows if r["occurred_on"] >= "2026-11-17"]
        with pytest.raises(InvalidEnvironment, match="Journal"):
            validate_discovery(c, {**state, "journal": truncated})
    if number == 155:
        # Sealed requests still contribute evidence needed to establish the inspection scope.
        partial = [r for r in rows if r["subject_id"] in w.expected]
        with pytest.raises(InvalidEnvironment, match="Journal"):
            validate_discovery(c, {**state, "journal": partial})
