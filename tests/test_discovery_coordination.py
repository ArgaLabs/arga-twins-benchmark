"""Decode approved preferences from visible mail, Slack and journal fields only."""

import re
from collections import Counter

import pytest

from arga_twins_benchmark.v2.discovery import make_discovery, world
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_pairs import solve
from arga_twins_benchmark.v2.discovery_search import SYSTEM, TOOL
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS
from arga_twins_benchmark.v2.study import _interface  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(107, 115))
def test_rulings_recovered_from_the_entire_workspace(domain: str, number: int) -> None:
    c = make_discovery(domain, number)
    w = world(c)
    original = local(domain, number)
    assert _interface(c) == (SYSTEM, TOOL)
    assert not re.search(r"@|#|batch|\d", c.prompt.replace("15 December 2026", ""), re.I)
    assert w.rows == original.rows and w.expected.keys() == original.expected.keys()
    assert len(w.mail) < 100 and max(map(len, w.chat.values())) < 200
    assert sum(map(len, w.chat.values())) > 1000
    eligible = {r["subject_id"]: r for r in w.rows if r["subject_id"] in original.expected}
    first: dict[str, int] = {}
    last: dict[str, int] = {}
    for i, row in eligible.items():
        records = sorted(
            (
                e
                for e in journal(domain, c.seed, i)
                if e["units"] > 0 and "2026-11-24" <= e["occurred_on"] < "2026-12-15"
            ),
            key=lambda e: (e["occurred_on"], e["event_id"]),
        )
        for target, event in [(first, records[0]), (last, records[-1])]:
            key = " / ".join(
                [row["organization"], event["operator_name"], event["occurred_on"], str(event["units"]) + " units"]
            )
            assert key not in target
            target[key] = i

    origins: Counter[tuple[int, str]] = Counter()
    links: list[tuple[int, int, bool, int]] = []
    channels: set[str] = set()
    for name, posts in w.chat.items():
        for text in posts:
            if not text.startswith("Field amendment. "):
                continue
            channels.add(name)
            title, team, pair = text.removeprefix("Field amendment. ").split(" • ")
            assert title == w.title
            source, other = pair.split(" with ", 1)
            partner, rule = other.split(" units. ", 1)
            a, b = first[source], last[partner + " units"]
            origins[a, team] += 1
            instruction, weight = rule.rsplit(" Value ", 1)
            together = instruction.startswith(
                ("Let the same", "We would lose", "We can share", "Put both", "A single", "No need")
            )
            if not together:
                assert instruction.startswith(
                    ("One of these", "They need", "We can spare", "Our window", "Give each", "Only a split")
                )
            links.append((a, b, together, int(weight.rstrip("."))))
    assert len(channels) >= 15
    assert origins == Counter((i, t) for i in eligible for t in ("staffing", "scheduling"))
    selected = solve(
        {i: r["organization"] for i, r in eligible.items()},
        {i for i, d in original.expected.items() if d == "advance"},
        {i: r["amount"] for i, r in eligible.items()},
        links,
    )
    assert {i for i, d in w.expected.items() if d == "advance"} == selected
