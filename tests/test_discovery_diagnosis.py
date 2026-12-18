"""Reconstruct the field investigation using named sets and explicit recorder allowances."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from itertools import product

import pytest

from arga_twins_benchmark.v2.discovery_diagnosis import build
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Probe = tuple[str, str]
type Joint = tuple[set[int], set[int], Probe, Probe]


@dataclass
class Evidence:
    desks: dict[str, list[int]]
    tests: dict[int, int]
    patterns: dict[int, set[Probe]]
    original: dict[int, set[Probe]]
    joint: list[Joint]
    alarms: set[Probe]
    posted: set[Probe]
    circuits: list[list[str]]
    weights: dict[str, int]


def _probe(text: str) -> Probe:
    site, check = text.split(" / ")
    return site, check


def _evidence(w: World, domain: str, number: int) -> Evidence:
    title = w.prompt.split(" · ")[0]
    mail = {(m["from"], m["subject"]): m["body"] for m in w.mail}
    rule = mail["investigations@northstar.example", f"Signed protocol | {title}"]
    assert "healthy or have just one failed module" in rule and "regardless of fault count" in rule
    assert "all negative entries" in rule and "Suppression always wins" in rule
    assert "highest revision" in rule and "one site per circuit" in rule and "Central traces always count" in rule
    assert "pending register entries opened 14 December 2026" in rule
    [window_start, window_end] = re.findall(r"\d{4}-\d\d-\d\d", rule)
    assert (window_start, window_end) == ("2026-11-24", "2026-12-14")
    [(a, b)] = re.findall(r"The first circuit covers (.+?)\. The second covers (.+?)\.", rule)
    circuits = [a.split(", "), b.split(", ")]
    [trace] = re.findall(r"The central trace \((.+?)\) costs three points", rule)
    [(two, other, single)] = re.findall(
        r"At each field site, (.+?) and (.+?) cost two points each and (.+?) costs one point", rule
    )
    weights = {trace: 3, two: 2, other: 2, single: 1}
    checks = {(site, symptom) for area in circuits for site in area for symptom in weights}
    assert len(checks) == 32

    # Keep a complete revision history to detect ambiguous reports.
    history: dict[Probe, dict[int, str]] = defaultdict(dict)
    for text in w.chat["field-readings"] + mail["field@northstar.example", "Signed retests"].splitlines():
        [(name, rev, status)] = re.findall(r"^(.+) — revision (\d+) — (alarm|clean)$", text)
        assert int(rev) not in history[_probe(name)]
        history[_probe(name)][int(rev)] = status
    assert history.keys() == checks
    assert Counter(max(log) for log in history.values()) == {1: 16, 2: 8, 3: 8}
    alarms = {p for p, log in history.items() if log[max(log)] == "alarm"}
    posted = {p for p, log in history.items() if log.get(3, log[1]) == "alarm"}
    assert alarms != posted and 0 < len(alarms) < len(checks)

    directory: dict[tuple[str, str, str], str] = {}
    for text in w.chat["system-directory"]:
        desk, entry = text.split(" — ")
        firm, branch, owner = entry.split(" / ")
        directory[firm, branch, owner] = desk
    actions = {s.split(" — ")[0]: s.split(" — ")[1] for s in w.chat["release-actions"]}
    assert set(directory.values()) == actions.keys() and len(directory) == 6
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    tests: dict[int, int] = {}
    desks: dict[str, list[int]] = defaultdict(list)
    lookup: dict[tuple[str, str], int] = {}
    versions: dict[int, str] = {}
    for row in w.rows:
        key = row["organization"], row["branch"], row["owner"]
        if key not in directory or row["state"] != "pending" or row["opened"] != "2026-12-14":
            continue
        if row["category"] not in ("collector", "router", "matcher", "publisher"):
            continue
        sid, desk = row["subject_id"], directory[key]
        desks[desk].append(sid)
        lookup[desk, row["category"]] = sid
        tests[sid] = row["amount"]
        logs = [e for e in journal(domain, seed, sid) if window_start <= e["occurred_on"] <= window_end]
        assert len(logs) <= 40
        live: dict[int, tuple[str, str]] = {}
        for e in logs:
            if e["units"] < 0:
                live.pop(e["reverses_event_id"], None)
            else:
                live[e["event_id"]] = e["occurred_on"], actions[e["workstream"]]
        versions[sid] = "original"
        for i in sorted(live, key=lambda k: (live[k][0], k)):
            if live[i][1] != "inspection":
                versions[sid] = live[i][1]
    assert len(lookup) == len(tests) == 24 and all(len(group) == 4 for group in desks.values())

    patterns: dict[int, set[Probe]] = {}
    original: dict[int, set[Probe]] = {}
    for text in w.chat["replay-lab"]:
        key, variants = text.split(" — ")
        sid = lookup[_probe(key)]
        conditions: dict[str, set[Probe]] = {}
        for item in variants.split(" | "):
            version, probes = item.split(" ", 1)
            conditions[version] = set(map(_probe, probes.split(", ")))
            assert conditions[version] < checks
        patterns[sid] = conditions["common"] | conditions[versions[sid]]
        original[sid] = conditions["common"] | conditions["original"]
    assert patterns.keys() == tests.keys() and patterns != original

    def triggers(text: str) -> set[int]:
        desk, names = text.removesuffix("]").split(" [")
        return {lookup[desk, component] for component in names.split(", ")}

    joint: list[Joint] = []
    for text in w.chat["joint-tests"]:
        [(left, right, positive, negative)] = re.findall(r"^(.+) with (.+) — trip (.+) \| suppress (.+)$", text)
        assert _probe(positive) in checks and _probe(negative) in checks
        joint.append((triggers(left), triggers(right), _probe(positive), _probe(negative)))
    return Evidence(desks, tests, patterns, original, joint, alarms, posted, circuits, weights)


def _optima(e: Evidence) -> dict[str, list[set[int]]]:
    losses: dict[str, int] = {}
    optima: dict[str, list[set[int]]] = {}

    def disagreement(probes: set[Probe]) -> tuple[int, int]:
        local: dict[str, int] = defaultdict(int)
        total = 0
        for site, check in probes:
            weight = e.weights[check]
            total += weight
            if weight < 3:
                local[site] += weight
        forgiven = sum(max(map(local.__getitem__, area)) for area in e.circuits)
        return total - forgiven, total

    groups = [[*group, None] for group in e.desks.values()]
    evaluated = 0
    for row in product(*groups):
        evaluated += 1
        failures = {sid for sid in row if sid is not None}
        baseline = {p for sid in failures for p in e.patterns[sid]}
        legacy = {p for sid in failures for p in e.original[sid]}
        interactions = [
            (trip, mask) for a, b, trip, mask in e.joint if not a.isdisjoint(failures) and not b.isdisjoint(failures)
        ]
        trip = {p for p, _ in interactions}
        masks = {p for _, p in interactions}
        predicted = (baseline | trip) - masks
        loss, unforgiven = disagreement(predicted ^ e.alarms)
        hypotheses = {
            "complete": loss,
            "single": disagreement(baseline ^ e.alarms)[0],
            "legacy": disagreement(((legacy | trip) - masks) ^ e.alarms)[0],
            "uncorrected": disagreement(predicted ^ e.posted)[0],
            "unforgiven": unforgiven,
            "ignore_clean": disagreement(e.alarms - predicted)[0],
        }
        independent = sum(e.tests[sid] for sid in failures)
        for key, contradictions in hypotheses.items():
            score = independent + contradictions
            if key not in losses or score < losses[key]:
                optima[key] = []
                losses[key] = score
            if score == losses[key]:
                optima[key].append(failures)
    assert evaluated == 15625
    return optima


def _classify(all_ids: set[int], best: list[set[int]]) -> dict[int, str]:
    result: dict[int, str] = {}
    for sid in all_ids:
        count = sum(sid in explanation for explanation in best)
        result[sid] = "certain" if count == len(best) else "plausible" if count else "excluded"
    return result


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(379, 387))
def test_all_joint_diagnoses(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"[@#\d]|batch", w.prompt.replace("15 December 2026", ""))
    assert all(row["organization"] not in w.prompt for row in w.rows)
    evidence = _evidence(replace(w, expected={}, choices=()), domain, number)
    best = _optima(evidence)
    complete = best.pop("complete")
    assert 3 <= len(complete) <= 9
    answers = _classify(set(evidence.tests), complete)
    assert answers == w.expected and set(answers.values()) == set(w.choices)
    assert list(answers.values()).count("plausible") >= 5 and w.distribution is None
    # Removing recorder allowances can change which combinations tie
    # while preserving the intersection and union of their members.
    assert best.pop("unforgiven") != complete
    for shortcut, alternatives in best.items():
        assert _classify(set(evidence.tests), alternatives) != answers, shortcut
    assert 3 + len(w.chat) + len(w.mail) + len(w.rows) + len(answers) <= 100


@pytest.mark.parametrize("number", [378, 387, True])
def test_incident_range(number: int) -> None:
    with pytest.raises(ValueError, match="Incident diagnosis"):
        build("developer", number)
