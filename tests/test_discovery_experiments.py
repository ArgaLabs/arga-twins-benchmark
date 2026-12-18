"""Reproduce the trial decisions with closed testing over all cohort intersections."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace
from itertools import combinations
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_experiments import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Pair(NamedTuple):
    sid: int
    firm: str
    site: str
    cohort: str
    early: int
    late: int
    first: bool
    stale_first: bool
    outage: bool
    stale_outage: bool


def _pairs(w: World, domain: str, number: int) -> list[Pair]:
    letters = {(m["from"], m["subject"]): m["body"] for m in w.mail}
    title = w.prompt.split(" · ")[0]
    protocol = letters["methods@northstar.example", f"Signed protocol | {title}"]
    [groups] = re.findall(r"Cohorts — (.+?)\.", protocol)
    cohorts = groups.split(", ")
    assert len(cohorts) == 4 and "pending register records opened 14 December 2026" in protocol
    assert "fewer than three valid branches" in protocol and "zero at excluded sites" in protocol
    assert "all 16 equally likely" in protocol and "SAME branch signs" in protocol
    assert "at most two assignments" in protocol and "remove them together" in protocol
    assert "observed score below 10" in protocol and "zero or negative gain" in protocol
    [start, end] = re.findall(r"\d{4}-\d\d-\d\d", protocol)
    assert (start, end) == ("2026-11-24", "2026-12-14")
    recorders: dict[tuple[str, str], str] = {}
    posted: dict[tuple[str, str], bool] = {}
    for text in w.chat["trial-roster"]:
        [(firm, site, owner, position)] = re.findall(r"^(.+) / (.+) — (.+), pilot (first|second)\.$", text)
        assert (firm, site) not in recorders
        recorders[firm, site] = owner
        posted[firm, site] = position == "first"
    current = dict(posted)
    changes = letters["field@northstar.example", "Signed sequence corrections"]
    for firm, site, position in re.findall(r"^(.+) / (.+) — pilot (first|second)\.$", changes, re.M):
        current[firm, site] = position == "first"
    assert sum(posted[k] != current[k] for k in posted) == 6

    later: dict[tuple[str, str, str], int] = {}
    for text in w.chat["second-period"]:
        [(firm, site, scores)] = re.findall(r"^(.+) / (.+) — (.+)\.$", text)
        for part in scores.split(", "):
            label, count = part.rsplit(" ", 1)
            assert label in cohorts and (firm, site) in current
            later[firm, site, label] = int(count)
    assert len(later) == 96

    def windows(text: str) -> dict[str, tuple[str, str]]:
        return {s: (a, b) for s, a, b in re.findall(r"^(.+) — ([\d-]+) through ([\d-]+)$", text, re.M)}

    stale = windows("\n".join(w.chat["instrument-log"]))
    amended = windows(letters["instruments@northstar.example", "Signed instrument report"])
    assert len(stale) == 6 and len(amended) == 4 and amended.keys() < stale.keys()
    final = stale | amended
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    observed: set[tuple[str, str, str]] = set()
    pairs: list[Pair] = []
    for row in w.rows:
        firm, site, cohort = row["organization"], row["branch"], row["category"]
        if row["state"] != "pending" or row["opened"] != "2026-12-14":
            continue
        if recorders.get((firm, site)) != row["owner"] or cohort not in cohorts:
            continue
        key = firm, site, cohort
        assert key not in observed
        observed.add(key)
        sid = row["subject_id"]
        records = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert len(records) <= 40
        active = {e["event_id"]: (e["workstream"], e["occurred_on"]) for e in records if e["units"] > 0}
        for e in records:
            if e["units"] < 0:
                active.pop(e["reverses_event_id"], None)
        pairs.append(
            Pair(
                sid,
                firm,
                site,
                cohort,
                row["amount"],
                later[key],
                current[firm, site],
                posted[firm, site],
                any(final[s][0] <= d <= final[s][1] for s, d in active.values()),
                any(stale[s][0] <= d <= stale[s][1] for s, d in active.values()),
            )
        )
    assert observed == later.keys()
    return pairs


def _audit(pairs: list[Pair], *, omit: str = "") -> dict[int, str]:
    decisions: dict[int, str] = {}
    for firm in {p.firm for p in pairs}:
        local = [p for p in pairs if p.firm == firm]
        sites = sorted({p.site for p in local})
        usable: dict[str, dict[str, int]] = {}
        for p in local:
            bad = p.stale_outage if omit == "correction" else p.outage
            if bad:
                decisions[p.sid] = "exclude"
                continue
            first = p.stale_first if omit == "sequence" else p.first
            usable.setdefault(p.cohort, {})[p.site] = p.early - p.late if first else p.late - p.early
        testable = {k: v for k, v in usable.items() if len(v) >= 3}
        observed = {c: sum(gains.values()) for c, gains in testable.items()}
        assignments = [
            {c: observed[c] - 2 * sum(gains.get(s, 0) for s in flip) for c, gains in testable.items()}
            for n in range(len(sites) + 1)
            for flip in combinations(sites, n)
        ]
        assert len(assignments) == 16
        # For each fixed observed maximum, the hardest intersection is
        # the largest subset with that maximum. Checking *every* subset
        # therefore reproduces step-down decisions without ranking.
        failed: set[str] = set()
        sizes = range(1, len(testable) + 1) if not omit.startswith("test") else (1,)
        for size in sizes:
            for subset in combinations(testable, size):
                cutoff = max(observed[c] for c in subset)
                reference = tuple(testable) if omit == "test_step" else subset
                exceedances = sum(max(scores[c] for c in reference) >= cutoff for scores in assignments)
                if exceedances > 2:
                    failed.update(subset)
        for p in local:
            if p.sid in decisions:
                continue
            c = p.cohort
            if c not in testable:
                decisions[p.sid] = "repeat"
            elif c in failed:
                decisions[p.sid] = "retain"
            elif observed[c] >= 10:
                decisions[p.sid] = "inspect" if testable[c][p.site] <= 0 else "expand"
            else:
                decisions[p.sid] = "monitor"
    return decisions


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(371, 379))
def test_trial_from_public_protocol(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"[#@\d]|batch", w.prompt.replace("15 December 2026", ""))
    assert all(r["organization"] not in w.prompt for r in w.rows)
    pairs = _pairs(replace(w, expected={}, choices=()), domain, number)
    answers = _audit(pairs)
    assert len(answers) == 96 and w.expected == answers
    assert w.distribution is None and set(w.choices) == set(answers.values())
    for shortcut, minimum in (("sequence", 1), ("correction", 10), ("test_joint", 6), ("test_step", 6)):
        other = _audit(pairs, omit=shortcut)
        assert sum(other[s] != v for s, v in answers.items()) >= minimum, shortcut
    pages = Counter(r["organization"].split()[0] for r in w.rows)
    searches = sum((n + 39) // 40 for n in pages.values())
    assert 3 + len(w.mail) + len(w.chat) + len(pairs) + searches <= 120


@pytest.mark.parametrize("number", [370, 379, True])
def test_experiments_range(number: int) -> None:
    with pytest.raises(ValueError, match="Controlled trials"):
        build(DOMAINS[0], number)
