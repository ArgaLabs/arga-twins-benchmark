"""Derive earliest release dates by layer, intersecting adapter calendars for protocol pairs."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_operations import build
from arga_twins_benchmark.v2.history import journal

type Site = tuple[str, str]
type Matrix = dict[str, tuple[set[str], set[str], set[str]]]


@dataclass(frozen=True)
class Manifest:
    order: list[str]
    published: Matrix
    corrected: Matrix
    components: dict[Site, tuple[int, int, int]]
    history: dict[int, list[str]]
    pairs: list[tuple[int, int]]
    imports: dict[str, int]


def _matrix(text: str) -> Matrix:
    expression = r"^(\w+) supports (.+?)\. Accepts tests by (.+?)\. Retests (.+?)\.$"
    return {
        name: (set(lanes.split(", ")), set(accepted.split(", ")), set(rerun.split(", ")))
        for name, lanes, accepted, rerun in re.findall(expression, text, re.M)
    }


def _read(w: World, number: int) -> Manifest:
    title = w.prompt.split(" · 15 December 2026")[0]
    [rules] = [m["body"] for m in w.mail if m["subject"] == f"Signed instructions | {title}"]
    sites, operations = re.findall(r"#([\w-]+)", rules)
    [records] = re.findall(r"site corrections from (\S+) throughout", rules)
    [issuer] = re.findall(r"signed amendment from (\S+@\w+\.\w+)\.", rules)
    mail = {(m["from"], m["subject"]): m["body"] for m in w.mail}
    updates = mail[records, "Signed site corrections"]
    allowed: set[Site] = set()
    for line in w.chat[sites]:
        firm, names = line.split(" — ")
        allowed.update((firm, site) for site in names.split(", "))
    for firm, old, new in re.findall(r"^(.+?) — replace (.+?) with (.+?)\.$", updates, re.M):
        allowed.remove((firm, old))
        allowed.add((firm, new))

    assert "pending component change opened 2 through 13 December 2026 inclusive" in rules
    assert "24 November through 14 December 2026 inclusive" in rules
    assert "highest priority (amount), then earliest opened date, then lowest numeric record ID" in rules
    assert "runtime, the adapter and the application" in rules
    assert "first surviving event is the build lane" in rules
    assert "retest alone never grants this exception" in rules
    ranked: dict[Site, list[tuple[int, str, int]]] = defaultdict(list)
    history: dict[int, list[str]] = {}
    for r in w.rows:
        address = (r["organization"], r["branch"])
        if (
            address in allowed
            and r["state"] == "pending"
            and r["category"] == "component change"
            and "2026-12-02" <= r["opened"] <= "2026-12-13"
        ):
            sid = r["subject_id"]
            ranked[address].append((-r["amount"], r["opened"], sid))
            activity = [
                e
                for e in journal("developer", 240000 + number, sid)
                if "2026-11-24" <= e["occurred_on"] <= "2026-12-14"
            ]
            assert len(activity) <= 40
            live: dict[int, str] = {}
            for event in activity:
                if event["units"] > 0:
                    live[event["event_id"]] = event["workstream"]
                else:
                    live.pop(event["reverses_event_id"], None)
            history[sid] = list(live.values())
    assert ranked.keys() == allowed and len(allowed) == 18
    components: dict[Site, tuple[int, int, int]] = {}
    for address, positions in ranked.items():
        runtime, adapter, app = [sid for _, _, sid in sorted(positions)]
        components[address] = (runtime, adapter, app)

    [sequence] = re.findall(r"Work through (.+?) in that order", rules)
    order = sequence.split(", ")
    board = "\n".join(w.chat[operations])
    original = _matrix(board)
    revisions = _matrix(mail[issuer, f"Signed amendment | {title}"])
    assert len(revisions) == 2 and revisions.keys() < original.keys() == set(order)
    pairs: list[tuple[int, int]] = []
    imports: dict[str, int] = {}
    pattern = r"^(.+?) — protocol pair (.+?) / (.+?)\. Reference runtime at (.+?) / (.+?)\.$"
    for firm, a, b, supplier, branch in re.findall(pattern, board, re.M):
        assert firm != supplier and a != b
        pairs.append((components[firm, a][1], components[firm, b][1]))
        imports[firm] = components[supplier, branch][0]
    assert len(pairs) == len(imports) == 6
    return Manifest(order, original, original | revisions, components, history, pairs, imports)


def _earliest(m: Manifest, omit: str = "") -> dict[int, str]:
    calendar = m.published if omit == "amendment" else m.corrected
    hold = len(m.order)
    released: dict[int, int] = {}

    def dates(sid: int, *requires: int) -> set[int]:
        if not m.history[sid]:
            return set()
        lane, *later = m.history[sid]
        possible: set[int] = set()
        for index, train in enumerate(m.order):
            supported, accepted, replay = calendar[train]
            verified = (set(later) - {lane}) & accepted
            if lane not in supported or (not verified and lane not in replay and omit != "tests"):
                continue
            if all(
                released[r] < index or (omit != "joint" and released[r] == index and m.history[r][0] in verified)
                for r in requires
            ):
                possible.add(index)
        return possible

    adapters: dict[int, set[int]] = {}
    for runtime, adapter, _ in m.components.values():
        released[runtime] = min(dates(runtime), default=hold)
        adapters[adapter] = dates(adapter, runtime)
    if omit != "pair":
        for left, right in m.pairs:
            adapters[left] = adapters[right] = adapters[left] & adapters[right]
    released.update({sid: min(options, default=hold) for sid, options in adapters.items()})
    for (firm, _), (_, adapter, app) in m.components.items():
        choices = dates(app, adapter) if omit == "reference" else dates(app, adapter, m.imports[firm])
        released[app] = min(choices, default=hold)
    labels = [*m.order, "hold"]
    return {sid: labels[index] for sid, index in released.items()}


@pytest.mark.parametrize("number", range(299, 307))
def test_release_trains(number: int) -> None:
    w = build("developer", number)
    assert w == build("developer", number)
    assert w.distribution is None and not w.channel
    evidence = _read(w, number)
    scheduled = _earliest(evidence)
    assert len(scheduled) == 54 and set(scheduled.values()) == set(w.choices)
    assert scheduled == w.expected
    for omission, minimum in (("amendment", 6), ("pair", 3), ("reference", 2), ("joint", 3), ("tests", 3)):
        shortcut = _earliest(evidence, omission)
        assert sum(scheduled[i] != shortcut[i] for i in scheduled) >= minimum, omission
