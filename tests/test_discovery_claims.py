"""Resolve every freeze by walking alternating claim and appointment cycles."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from math import ceil

import pytest

from arga_twins_benchmark.v2.discovery_claims import build
from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


@dataclass
class Market:
    order: list[int]
    seniority: list[int]
    ranks: dict[int, dict[int, int]]
    delegates: dict[int, list[int]]


def _read(w: World, domain: str, number: int, *, amended: bool = True, reverse: bool = True) -> Market:
    title = w.prompt.split(" · ")[0]
    [policy] = [m["body"] for m in w.mail if m["subject"] == f"Exchange compact | {title}"]
    [category] = re.findall(r"Use pending (.+?) records opened 1 September through 15 November", policy)
    [signer] = re.findall(r"signed changes from (.+?@northstar\.example)\.", policy)
    [letter] = [
        m["body"] for m in w.mail if m["from"] == signer and m["subject"] == "Signed changes | December exchange"
    ]
    directory, service, slots, rights = re.findall(r"#([\w-]+)", policy)
    start, end = re.findall(r"\d{4}-\d{2}-\d{2}", policy)
    for clause in (
        "higher stream total",
        "later stream date",
        "always accepts its own",
        "ALL open slots",
        "Stop before revisiting",
        "one-slot limit",
        "closed cycle",
        "simultaneously",
        "regardless of gains",
    ):
        assert clause in policy

    owner: dict[str, str] = {}
    blocked: dict[str, str] = {}
    for line in w.chat[directory]:
        [(firm, lead, bar)] = re.findall(r"^(.+?) / (.+?) — barred from (.+?)\.$", line)
        owner[firm] = lead
        blocked[firm] = bar
    [services] = w.chat[service]
    streams = dict(re.findall(r"^(.+?) — (.+?)\.$", services, re.M))
    small = 723 <= number <= 730
    assert (len(owner), len(streams)) == ((5, 4) if small else (10, 6))
    filings = {
        f"{r['organization']} / {r['branch']}": r
        for r in w.rows
        if owner.get(r["organization"]) == r["owner"]
        and r["branch"] in streams
        and r["category"] == category
        and r["state"] == "pending"
        and "2026-09-01" <= r["opened"] <= "2026-11-15"
    }
    ids = {name: r["subject_id"] for name, r in filings.items()}
    dates = {r["subject_id"]: r["opened"] for r in filings.values()}
    assert len(filings) == len(dates) == len(set(dates.values())) == len(owner) * len(streams)

    slot_corrections, right_corrections = letter.split("Rights book")
    appointments: dict[int, tuple[int, int]] = {}
    capacity: dict[int, int] = {}
    for body in ("\n".join(w.chat[slots]), slot_corrections if amended else ""):
        for key, day, hour, limit in re.findall(r"^(.+?) — (\d+) December (\d+):00, capacity (\d+)\.$", body, re.M):
            appointments[ids[key]] = (int(day), int(hour))
            capacity[ids[key]] = int(limit)
    assert len(set(appointments.values())) == len(filings)
    nominations: dict[int, int | None] = {}
    for body in ("\n".join(w.chat[rights]), right_corrections if amended else ""):
        for name, proxy in re.findall(r"^(.+?) — (.+?)\.$", body, re.M):
            nominations[ids[name]] = None if proxy == "-" else ids[proxy]
    assert nominations.keys() == appointments.keys() == dates.keys()
    # Resolve the static lines of succession once. Keep even canceled
    # participants as intermediaries, but never see the same filing twice.
    succession: dict[int, list[int]] = {}
    for sid in nominations:
        chain = [sid]
        while (nxt := nominations[chain[-1]]) is not None and nxt not in chain:
            chain.append(nxt)
        succession[sid] = chain[1:]

    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    ranks: dict[int, dict[int, int]] = {}
    for request in filings.values():
        sid = request["subject_id"]
        history = [e for e in journal(domain, seed, sid) if start <= e["occurred_on"] <= end]
        assert len(history) <= 40
        live = {e["event_id"]: e for e in history if e["units"] > 0}
        if reverse:
            for e in history:
                if e["units"] < 0:
                    live.pop(e["reverses_event_id"], None)
        # Score every slot directly. Distinct appointment times remove the
        # need for any stable sorting assumption or record-ID tie-break.
        scores: dict[int, tuple[int, int, int, int, int]] = {}
        for destination in filings.values():
            firm = destination["organization"]
            branch = destination["branch"]
            seat = destination["subject_id"]
            if (
                firm in (request["organization"], blocked[request["organization"]])
                or capacity[seat] < request["amount"]
            ):
                continue
            matches = [e for e in live.values() if e["workstream"] == streams[branch]]
            if not matches:
                continue
            total = sum(e["units"] for e in matches)
            latest = max(int(e["occurred_on"].replace("-", "")) for e in matches)
            scores[seat] = (-total, -latest, list(streams).index(branch), *appointments[seat])
        assert len(set(scores.values())) == len(scores)
        choices = sorted(scores, key=scores.__getitem__) + [sid]
        ranks[sid] = {seat: i for i, seat in enumerate(choices)}
    return Market(
        sorted(appointments, key=appointments.__getitem__), sorted(dates, key=dates.__getitem__), ranks, succession
    )


def _clear(m: Market, freeze: int = 0, *, single_hop: bool = False, cap: bool = True) -> dict[int, int]:
    # Use positive numbers for claims, negative for slots, zero for waiting.
    free = [sid for sid in m.order if sid != freeze]
    available = set(free)
    resolved: dict[int, int] = {}
    while available:
        edges: dict[int, int] = {}
        eligible: dict[int, list[int]] = {s: [] for s in free}
        for claimant in m.seniority:
            if claimant not in available:
                continue
            slots = [s for s in free if s in m.ranks[claimant]]
            if not slots:
                resolved[claimant] = 0
                available.remove(claimant)
                continue
            edges[claimant] = -min(slots, key=m.ranks[claimant].__getitem__)
            for s in slots:
                eligible[s].append(claimant)
        appointed: set[int] = set()
        for s in free:
            if not eligible[s]:
                continue
            rights = m.delegates[s][:1] if single_hop else m.delegates[s]
            nominees = [i for i in rights if i in eligible[s] and i not in appointed]
            if nominees:
                edges[-s] = nominees[0]
                if cap:
                    appointed.add(nominees[0])
            else:
                edges[-s] = s if s in eligible[s] else eligible[s][0]
        # Follow each path until it reaches a previously examined path or closes.
        # Only loops award the appointments, never their incoming tails.
        visited: set[int] = set()
        award: dict[int, int] = {}
        for first in available:
            path: list[int] = []
            here = first
            while here not in visited:
                path.append(here)
                visited.add(here)
                here = edges[here]
            if here in path:
                award.update({i: -edges[i] for i in path[path.index(here) :] if i > 0})
        assert award or not available
        assert len(set(award.values())) == len(award)
        resolved.update(award)
        available -= award.keys()
        free = [sid for sid in free if sid not in award.values()]
    assert len(resolved) == len(m.order) - int(freeze != 0)
    return resolved


def _solve(m: Market, *, single_hop: bool = False, cap: bool = True) -> dict[int, str]:
    base = _clear(m, single_hop=single_hop, cap=cap)
    result: dict[int, str] = {}
    for sid in m.order:
        scenario = _clear(m, sid, single_hop=single_hop, cap=cap)
        differences = {
            i: m.ranks[i].get(current, len(m.order)) - m.ranks[i].get(base[i], len(m.order))
            for i, current in scenario.items()
        }
        if any(base[i] and not current for i, current in scenario.items()):
            verdict = "displaced"
        elif max(differences.values()) > 0:
            verdict = "mixed" if min(differences.values()) < 0 else "loss"
        else:
            verdict = "gain" if min(differences.values()) < 0 else "unchanged"
        result[sid] = verdict
    return result


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(531, 539), *range(595, 603), *range(723, 731)])
def test_reservation_exchange(domain: str, number: int) -> None:
    w = build(domain, number)
    assert not re.search(r"\d|batch|#|@", w.prompt.replace("15 December 2026", ""))
    assert not w.distribution and set(w.choices) == {"displaced", "mixed", "loss", "gain", "unchanged"}
    market = _read(w, domain, number)
    results = _solve(market)
    small = 723 <= number <= 730
    assert len(results) == (20 if small else 60) and results == w.expected
    if small:
        for variant in (
            _solve(market, single_hop=True),
            _solve(market, cap=False),
            _solve(_read(w, domain, number, amended=False)),
        ):
            assert sum(v != results[k] for k, v in variant.items()) >= 4
    assert max(map(len, market.delegates.values())) >= 3
    # Allow multiple search pages when near matches
    # share a prefix. Count every page, every journal and the final write.
    pages = sum(ceil(n / 40) for n in Counter(r["organization"].split()[0] for r in w.rows).values())
    assert 2 + len(w.mail) + len(w.chat) + pages + len(results) + 1 < (40 if small else 100)


@pytest.mark.parametrize(
    "domain,number", [("it_support", 530), ("marketing", 539), ("other", 531), ("developer", 722), ("ecommerce", 731)]
)
def test_invalid_exchange(domain: str, number: int) -> None:
    with pytest.raises(ValueError, match="Unknown appointment exchange"):
        build(domain, number)


@pytest.mark.parametrize("domain", DOMAINS)
def test_losing_evidence_or_priority_changes_the_exchange(domain: str) -> None:
    number = 531
    w = build(domain, number)
    market = _read(w, domain, number)
    for variant in (
        _solve(market, single_hop=True),
        _solve(market, cap=False),
        _solve(_read(w, domain, number, amended=False)),
        _solve(_read(w, domain, number, reverse=False)),
    ):
        assert sum(v != w.expected[k] for k, v in variant.items()) >= 10
