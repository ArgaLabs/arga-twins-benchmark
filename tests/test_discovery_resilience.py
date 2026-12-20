"""Independently trace the public network backwards from each service destination."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, replace
from itertools import combinations
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_resilience import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Port = tuple[str, str]
type Link = tuple[str, str, int]
type Network = dict[Port, Link]
type Drill = tuple[str, str, str]
type Status = list[set[int]]


class Contract(NamedTuple):
    start: str
    end: str
    floor: int
    limit: int
    dual: bool


@dataclass(frozen=True)
class Terms:
    posted: Network
    corrected: Network
    proposals: dict[int, tuple[Port, Link]]
    sensitive: set[str]
    drills: list[Drill]
    promises: list[Contract]


def _intake(w: World, domain: str, number: int) -> Terms:
    title = w.prompt.split(" · 15 December 2026")[0]
    [note] = [m["body"] for m in w.mail if m["subject"] == f"Signed resilience review | {title}"]
    [category] = re.findall(r"pending (.+?) records opened 2 through 13 December 2026 inclusive", note)
    [control] = re.findall(r"signed corrections from (\S+) for", note)
    authorised = {m["subject"]: m["body"] for m in w.mail if m["from"] == control}
    manual = authorised["Resilience manual | December"]
    changes = authorised["Signed corrections | live rates"]
    directory, links, ports, levels, drills = re.findall(r"#([\w-]+)", note)
    assert "each proposal separately" in note and "Replace the whole line" in note
    assert "largest surviving single posting in that exact workstream" in note
    assert "at least 35 units each from fewer than two distinct" in manual
    assert "Repeat closures" in manual and "by 25 units" in manual
    assert "no intermediate site and no link region" in manual
    [isolation] = re.findall(r"automatic isolation are (.+?)\.", manual)
    sensitive = set(isolation.split(", "))
    original: Network = {}
    for line in w.chat[links]:
        [(src, port, dest, zone, cap)] = re.findall(r"^(\w+) / (\w+) to (\w+) via (\w+) at (\d+)\.$", line)
        assert (src, port) not in original
        original[src, port] = (dest, zone, int(cap))
    updated = original.copy()
    for src, port, cap in re.findall(r"^(\w+) / (\w+) now carries (\d+)\.$", changes, re.M):
        dest, zone, _ = updated[src, port]
        updated[src, port] = (dest, zone, int(cap))
    assert len(updated) == 36 and sum(original[p] != updated[p] for p in updated) == 12
    offices = {s for s, _ in updated}
    assert len(offices) == 12 and len(sensitive) == 5 and sensitive <= offices
    emergencies: list[Drill] = [("", "", "")]
    for line in w.chat[drills]:
        [(site, loss, slow)] = re.findall(r"Close (\w+)\. Lost region (\w+)\. Restricted region (\w+)\.", line)
        assert loss != slow and site in offices
        emergencies.append((site, loss, slow))
    assert len(set(emergencies)) == 9
    service: list[Contract] = []
    for line in w.chat[levels]:
        pattern = r"^(\w+) to (\w+) — minimum (\d+), maximum (\d+) links, (one path|two paths)\.$"
        [(src, dest, minimum, limit, count)] = re.findall(pattern, line)
        assert src in offices and dest in offices and src != dest
        service.append(Contract(src, dest, int(minimum), int(limit), count == "two paths"))
    assert len(service) == 18 and sum(c.dual for c in service) == 12

    registration = {
        (company, owner): site
        for company, owner, site in re.findall(r"^(.+?) — (.+?) at (\w+)\.$", "\n".join(w.chat[directory]), re.M)
    }
    mapping = dict(re.findall(r"^(.+?) uses (\w+)\.$", "\n".join(w.chat[ports]), re.M))
    assert len(registration) == len(mapping) == 6
    first, last = re.findall(r"\d{4}-\d{2}-\d{2}", note)
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    trials: dict[int, tuple[Port, Link]] = {}
    for row in w.rows:
        source = registration.get((row["organization"], row["owner"]))
        if (
            source is None
            or row["category"] != category
            or row["state"] != "pending"
            or not "2026-12-02" <= row["opened"] <= "2026-12-13"
        ):
            continue
        sid = row["subject_id"]
        history = [e for e in journal(domain, seed, sid) if first <= e["occurred_on"] <= last]
        assert len(history) <= 40
        records: dict[int, tuple[str, int, str, str, int]] = {}
        for e in history:
            if e["units"] < 0:
                records.pop(e["reverses_event_id"], None)
            else:
                records[e["event_id"]] = (e["occurred_on"], e["event_id"], e["workstream"], e["region"], e["units"])
        _, _, stream, region, _ = max(records.values())
        rate = max(units for _, _, team, _, units in records.values() if team == stream)
        key = (source, mapping[stream])
        assert key in updated and row["branch"] in offices - {source}
        trials[sid] = (key, (row["branch"], region, min(rate, row["amount"])))
    assert len(trials) == 60
    return Terms(original, updated, trials, sensitive, emergencies, service)


def _pass(inbound: dict[str, list[Link]], promise: Contract, omit: str) -> bool:
    # Enumerate backwards by number of hops. Store full candidate routes until the pair check.
    paths: list[tuple[tuple[str, ...], tuple[str, ...]]] = [((promise.end,), ())]
    found: list[tuple[set[str], set[str]]] = []
    for _ in range(promise.limit):
        frontier: list[tuple[tuple[str, ...], tuple[str, ...]]] = []
        for sites, regions in paths:
            for prior, region, available in inbound.get(sites[-1], ()):
                if available < promise.floor or prior in sites:
                    continue
                if prior != promise.start:
                    frontier.append(((*sites, prior), (*regions, region)))
                elif not promise.dual:
                    return True
                else:
                    found.append((set(sites[1:]), {*regions, region}))
        paths = frontier
    return any(
        (omit == "sites" or a.isdisjoint(b)) and (omit == "regions" or x.isdisjoint(y))
        for (a, x), (b, y) in combinations(found, 2)
    )


def _evaluate(terms: Terms, lines: Network, omit: str = "") -> Status:
    observations: Status = []
    for closed, lost, restricted in terms.drills:
        incoming: dict[str, list[Link]] = {src: [] for src, _ in lines if src != closed}
        for (src, _), (dest, region, rate) in lines.items():
            if region != lost and closed not in (src, dest):
                incoming[dest].append((src, region, max(0, rate - 25) if region == restricted else rate))
        while True:
            remove = {
                site
                for site in terms.sensitive & incoming.keys()
                if len({s for s, _, rate in incoming[site] if rate >= 35}) < 2
            }
            if not remove:
                break
            incoming = {
                v: [arc for arc in edges if arc[0] not in remove] for v, edges in incoming.items() if v not in remove
            }
            if omit == "cascade":
                break
        observations.append({i for i, p in enumerate(terms.promises) if _pass(incoming, p, omit)})
    return observations


def _label(original: Status, proposed: Status) -> str:
    if original[0] - proposed[0]:
        return "regression"
    positive = any(not b <= a for a, b in zip(original, proposed, strict=True))
    negative = any(not a <= b for a, b in zip(original, proposed, strict=True))
    if positive and negative:
        return "mixed"
    if negative:
        return "exposure"
    if proposed[0] != original[0]:
        return "restore"
    return "harden" if positive else "unchanged"


def _decisions(terms: Terms, omit: str = "") -> Iterator[tuple[int, str]]:
    base = terms.posted if omit == "corrections" else terms.corrected
    initial = _evaluate(terms, base, omit)
    for sid, (key, new) in terms.proposals.items():
        revised = _evaluate(terms, base | {key: new}, omit)
        yield sid, _label(initial, revised)


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(363, 371))
def test_service_guarantees(domain: str, number: int) -> None:
    w = build(domain, number)
    assert w.distribution is None and not w.channel
    assert not re.search(r"#|@|\d|batch", w.prompt.replace("15 December 2026", ""))
    terms = _intake(w, domain, number)
    answers = dict(_decisions(terms))
    assert answers == w.expected
    counts = Counter(answers.values())
    assert counts.keys() == set(w.choices) and min(counts.values()) >= 2
    for omit in ("corrections", "regions"):
        assert any(answers[sid] != outcome for sid, outcome in _decisions(terms, omit)), omit
    amounts = {r["subject_id"]: r["amount"] for r in w.rows}
    uncapped = {sid: (port, (end, region, amounts[sid])) for sid, (port, (end, region, _)) in terms.proposals.items()}
    assert any(answers[sid] != outcome for sid, outcome in _decisions(replace(terms, proposals=uncapped)))
    pages = sum(ceil(k / 40) for k in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 3 + len(w.mail) + len(w.chat) + pages + len(answers) < 100


@pytest.mark.parametrize("domain", DOMAINS)
def test_disruption_trials_need_recursive_closures_and_disjoint_sites(domain: str) -> None:
    # The Disruption trials instance exercises both failure modes in all five networks.
    terms = _intake(build(domain, 369), domain, 369)
    complete = dict(_decisions(terms))
    for omit in ("cascade", "sites"):
        assert any(complete[sid] != outcome for sid, outcome in _decisions(terms, omit)), omit


@pytest.mark.parametrize("number", [362, 371])
def test_resilience_range(number: int) -> None:
    with pytest.raises(ValueError, match="Unknown resilience"):
        build(DOMAINS[0], number)


def test_one_contingency_lost_and_another_restored() -> None:
    w = build("ecommerce", 364)
    terms = _intake(w, "ecommerce", 364)
    before = _evaluate(terms, terms.corrected)
    changed = ("Delta", "green"), ("Beacon", "Highlands", 43)
    after = _evaluate(terms, terms.corrected | {changed[0]: changed[1]})
    assert before[0] == after[0]
    assert [(i, terms.promises[j][:2]) for i, b in enumerate(before) for j in b - after[i]] == [(3, ("Delta", "Elm"))]
    assert [(i, terms.promises[j][:2]) for i, a in enumerate(after) for j in a - before[i]] == [(6, ("Forge", "Grove"))]
    assert {w.expected[i] for i, proposal in terms.proposals.items() if proposal == changed} == {"mixed"}
