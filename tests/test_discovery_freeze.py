"""Check release verdicts by enumerating the shared platform visible to the operator."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from functools import cache
from itertools import product
from math import ceil
from typing import NamedTuple

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_freeze import build
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


class Link(NamedTuple):
    sender: str
    receiver: str
    inherited: dict[str, str]
    additions: str


@dataclass
class Platform:
    patches: dict[int, Link]
    sponsors: dict[int, tuple[int, ...]]
    promises: dict[str, dict[str, str]]


def _table(text: str) -> dict[str, str]:
    rows = [part.split(" -> ") for part in text.split(" / ")]
    return {version: choices for version, choices in rows}


def _read(
    w: World, domain: str, number: int, *, signed: bool = True, undo: bool = True, overlays: bool = True
) -> Platform:
    title = w.prompt.split(" · ")[0]
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Change policy | {title}"]
    [category] = re.findall(r"Use active (.+?) records opened 1 September through 30 November 2026", policy)
    directory, interfaces, standards, book, terms = re.findall(r"#([\w-]+)", policy)
    start, end = re.findall(r"\d{4}-\d{2}-\d{2}", policy)
    [author] = re.findall(r"signed replacements from (.+?@northstar\.example)", policy)
    [replacements] = [
        m["body"] for m in w.mail if m["from"] == author and m["subject"] == "Signed replacements | December freeze"
    ]
    for term in (
        "same revision on every interface",
        "every sending revision",
        "One surviving endorsement",
        "Repeat to stability",
        "at least two",
        "separately",
        "module loses any such revision",
    ):
        assert term in policy
    patch_edits, contract_edits = replacements.split("Client terms")
    owners = dict(re.findall(r"^(.+?) — (.+?)\.$", "\n".join(w.chat[directory]), re.M))
    base = {
        site: (src, dst, _table(rows))
        for site, src, dst, rows in re.findall(
            r"^(.+?) — (\w+) to (\w+) \| (.+?)\.$", "\n".join(w.chat[interfaces]), re.M
        )
    }
    assert len(owners) == 4 and len(base) == 7
    assert all(set(table) == set("1234") for _, _, table in base.values())
    records = {
        f"{r['organization']} / {r['branch']}": r
        for r in w.rows
        if r["state"] == "active"
        and r["category"] == category
        and r["branch"] in base
        and owners.get(r["organization"]) == r["owner"]
        and "2026-09-01" <= r["opened"] <= "2026-11-30"
    }
    assert len(records) == 28
    partners: dict[str, tuple[str, str]] = {}
    for body in [*w.chat[book], patch_edits if signed else ""]:
        for name, companion, sponsors in re.findall(r"^(.+?) — companion (\d) \| (.+?)\.$", body, re.M):
            partners[name] = (companion, sponsors)
    assert partners.keys() == records.keys()
    [notice] = w.chat[standards]
    layers = {stream: _table(rows) for stream, rows in re.findall(r"^(.+?) — (.+?)\.$", notice, re.M)}
    assert len(layers) == 6
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    links: dict[int, Link] = {}
    approvals: dict[int, tuple[int, ...]] = {}
    for name, row in records.items():
        sid = row["subject_id"]
        activity = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert len(activity) <= 40
        live = {e["event_id"]: e for e in activity if e["units"] > 0}
        if undo:
            for e in activity:
                if e["units"] < 0:
                    live.pop(e["reverses_event_id"], None)
        src, dst, factory = base[row["branch"]]
        # For each input revision separately, choose the most recent
        # surviving posting that specifies a replacement for this input.
        inherited = factory.copy()
        if overlays:
            for rev in inherited:
                applicable = [
                    (e["occurred_on"], list(layers).index(e["workstream"]), layers[e["workstream"]][rev])
                    for e in live.values()
                    if rev in layers[e["workstream"]]
                ]
                if applicable:
                    inherited[rev] = max(applicable)[2]
        companion, sponsors = partners[name]
        assert str(row["amount"]) != companion
        links[sid] = Link(src, dst, inherited, str(row["amount"]) + companion)
        approvals[sid] = (
            () if sponsors == "independent" else tuple(records[k]["subject_id"] for k in sponsors.split(" or "))
        )
    clauses: dict[str, dict[str, str]] = {}
    for body in [*w.chat[terms], contract_edits if signed else ""]:
        for firm, text in re.findall(r"^(.+?) — (.+?)\.$", body, re.M):
            clauses[firm] = dict(re.findall(r"(\w+) ([\d,]+)", text))
    assert clauses.keys() == owners.keys() and all(len(v) == 3 for v in clauses.values())
    return Platform(links, approvals, clauses)


class Option(NamedTuple):
    modules: str
    honors: frozenset[str]
    depends: frozenset[int]


def _options(net: Platform, *, any_loss: bool = False, direct: bool = False) -> list[Option]:
    @cache
    def indispensable(key: int) -> set[int]:
        # The loss of this filing disables itself. Another withdrawal
        # disables it only when the same loss disables every endorser.
        sponsors = net.sponsors[key]
        if direct or not sponsors:
            return {key}
        branches = [indispensable(p) for p in sponsors]
        veto = branches[0].union(*branches[1:]) if any_loss else branches[0].intersection(*branches[1:])
        return {key} | veto

    components = sorted({e.sender for e in net.patches.values()} | {e.receiver for e in net.patches.values()})
    assert len(components) == 6
    rows: list[Option] = []
    for revisions in product("1234", repeat=len(components)):
        package = dict(zip(components, revisions, strict=True))
        needed: set[int] = set()
        for key, link in net.patches.items():
            chosen = package[link.receiver]
            if chosen in link.inherited[package[link.sender]]:
                continue
            if chosen not in link.additions:
                break
            needed.update(indispensable(key))
        else:
            meets = frozenset(
                firm
                for firm, clauses in net.promises.items()
                if sum(package[module] not in values for module, values in clauses.items()) <= 1
            )
            rows.append(Option("".join(revisions), meets, frozenset(needed)))
    return rows


def _solve(net: Platform, *, any_loss: bool = False, direct: bool = False) -> dict[int, str]:
    choices = _options(net, any_loss=any_loss, direct=direct)
    all_clients = frozenset(net.promises)
    full = [item.modules for item in choices if item.honors == all_clients]
    result: dict[int, str] = {}
    for sid in net.patches:
        available = [item for item in choices if sid not in item.depends]
        joint = [item.modules for item in available if item.honors == all_clients]
        if not available:
            verdict = "blocked"
        elif any(not any(firm in item.honors for item in available) for firm in all_clients):
            verdict = "breach"
        elif not joint:
            verdict = "conflict"
        elif any(not {b[i] for b in full}.issubset({b[i] for b in joint}) for i in range(6)):
            verdict = "reduced"
        else:
            verdict = "compatible"
        result[sid] = verdict
    return result


@pytest.mark.parametrize("number", range(707, 715))
@pytest.mark.parametrize("domain", DOMAINS)
def test_release_freeze(domain: str, number: int) -> None:
    world = build(domain, number)
    assert not re.search(r"[\d@#]|batch", world.prompt.replace("15 December 2026", ""))
    assert not world.channel and not world.distribution
    assert set(world.choices) == {"blocked", "breach", "conflict", "reduced", "compatible"}
    net = _read(world, domain, number)
    verified = _solve(net)
    assert len(verified) == 28 and verified == world.expected
    assert {"reduced", "conflict"} <= set(verified.values())
    prefixes = Counter(r["organization"].split()[0] for r in world.rows)
    assert 2 + len(world.mail) + len(world.chat) + sum(ceil(n / 40) for n in prefixes.values()) + len(verified) + 1 < 55


@pytest.mark.parametrize("domain,number", [("unknown", 707), ("it_support", 706), ("developer", 715)])
def test_freeze_unknown(domain: str, number: int) -> None:
    with pytest.raises(ValueError, match="Unknown release freeze"):
        build(domain, number)


@pytest.mark.parametrize(
    "domain,number",
    [("it_support", 713), ("crm_outreach", 707), ("marketing", 708), ("developer", 714), ("ecommerce", 707)],
)
def test_amendment_sources_and_alternative_endorsers(domain: str, number: int) -> None:
    world = build(domain, number)
    net = _read(world, domain, number)
    for mistake in (
        _solve(_read(world, domain, number, signed=False)),
        _solve(_read(world, domain, number, undo=False)),
        _solve(_read(world, domain, number, overlays=False)),
        _solve(net, any_loss=True),
        _solve(net, direct=True),
    ):
        assert mistake != world.expected


def test_losing_a_configuration_can_preserve_all_options() -> None:
    w = build("developer", 708)
    net = _read(w, "developer", 708)
    full = [entry for entry in _options(net) if len(entry.honors) == 4]
    # A single bundle can disappear even while every module version is
    # still available in at least one other full-service combination.
    losses: list[str] = []
    for sid, decision in w.expected.items():
        kept = [entry for entry in full if sid not in entry.depends]
        if not 0 < len(kept) < len(full):
            continue
        retained = all(
            any(entry.modules[idx] == rev for entry in kept) for item in full for idx, rev in enumerate(item.modules)
        )
        assert decision == ("compatible" if retained else "reduced")
        losses.append(decision)
    assert set(losses) == {"compatible", "reduced"}


def test_breach_and_conflict_differ_on_the_same_platform() -> None:
    w = build("developer", 712)
    choices = _options(_read(w, "developer", 712))
    assert {"blocked", "breach", "conflict"} <= set(w.expected.values())
    for sid, decision in w.expected.items():
        valid = [item.honors for item in choices if sid not in item.depends]
        if decision == "blocked":
            assert not valid
        elif decision in {"breach", "conflict"}:
            assert valid and all(len(honors) < 4 for honors in valid)
            covered = {customer for honored in valid for customer in honored}
            assert (len(covered) == 4) == (decision == "conflict")
