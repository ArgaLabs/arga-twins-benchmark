"""Reconstruct migrated identities from the two provider-facing records."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime
from typing import Any

import pytest

from arga_twins_benchmark.v2.cases import Case, make_case, scenario
from arga_twins_benchmark.v2.selection import DOMAINS
from arga_twins_benchmark.v2.transfers import bulletins, messages, policy, predecessors

type Local = tuple[str, int]


def _case(domain: str, number: int) -> Case:
    # Policy generation must be independent of the optimizer and job ranking.
    template = make_case(domain, 7)
    return replace(template, number=number, seed=template.seed - 7 + number)


@pytest.mark.parametrize("domain", DOMAINS)
def test_existing_waves_are_unchanged(domain: str) -> None:
    for number in (1, 10, 11, 23, 24, 46):
        c = _case(domain, number)
        assert policy(c) == ""
        assert not messages(c) and not bulletins(c) and not predecessors(c)
        assert "historical ID supplies" not in c.memo


@pytest.mark.parametrize("domain", DOMAINS)
def test_predecessors_are_distinct_real_register_ids_independent_of_allocation(domain: str) -> None:
    for number in (47, 48, 97, 130, 999):
        c = _case(domain, number)
        mapping = predecessors(c)
        assert mapping.keys() == {j.subject_id for j in c.jobs}
        assert len(mapping) == len(set(mapping.values())) == 20
        assert set(mapping).isdisjoint(mapping.values())
        assert all(1 <= i <= 10000 for i in mapping.values())
        reordered = replace(c, jobs=c.jobs[::-1], capacity=c.capacity + 5, held=c.jobs[-1].subject_id)
        assert mapping == predecessors(reordered)
        assert messages(c) == messages(reordered) and bulletins(c) == bulletins(reordered)
        assert mapping != predecessors(replace(c, seed=c.seed + 1))
        mapping.clear()
        assert len(predecessors(c)) == 20


def _mail(c: Case, inbox: list[dict[str, Any]], issuer: str) -> dict[Local, int]:
    cutoff = datetime(2026, 12, 15, 9, 30)
    accepted: list[tuple[int, dict[Local, int]]] = []
    ignored: dict[str, dict[Local, int]] = {}
    for message in reversed(inbox):  # Gmail delivery order carries no authority.
        body = message["body"]
        header = re.match(r"Batch ([\w-]+)\. Source (\w+)\. Issue (\d+)\. Effective ([\d: -]+) UTC\.", body)
        if not header:
            continue
        batch, source, issue, when = header.groups()
        assert message["labels"] == ["INBOX"] and message["to"] == ["owner@gmail-twin.local"]
        assert f"UTC by {message['from']}." in body
        links = {
            (source, int(n)): int(i) for n, i in re.findall(r"^Local (\d+) maps to historical ID (\d+)\.$", body, re.M)
        }
        if batch != c.batch:
            assert batch == c.batch + "-R"
            ignored["regional"] = links
        elif message["from"] != issuer:
            ignored["unapproved"] = links
        elif datetime.fromisoformat(when) > cutoff:
            ignored["future"] = links
        else:
            if issue == "2":
                if "Retroactive replacement" in body:
                    assert len(links) == 5 and "Revoke issue 1 in full" in body
                else:
                    assert len(links) == 2 and "Amendment" in body and "remaining links stand" in body
            accepted.append((int(issue), links))

    assert len(accepted) == 6
    assert ignored.keys() == {"regional", "future", "unapproved"}
    initial = {k: v for issue, data in accepted if issue == 1 for k, v in data.items()}
    assert len(initial) == 20
    # The same five numbers appear in each provider's book. A join on just
    # the local number would silently collapse 20 histories to five.
    assert len({n for _, n in initial}) == 5 and len({source for source, _ in initial}) == 4
    amendments = {k: v for issue, data in accepted if issue == 2 for k, v in data.items()}
    assert len(amendments) == 7 and amendments.keys() < initial.keys()
    assert all(initial[k] != v for k, v in amendments.items())
    effective = initial | amendments
    for entries in ignored.values():
        assert entries and all(effective[k] != v for k, v in entries.items())
    return effective


def _dispatch(c: Case, posts: list[dict[str, str]]) -> dict[int, Local]:
    sheets: dict[str, dict[int, Local]] = {}
    for post in posts:
        text = post["text"]
        links = {
            int(i): (source, int(n))
            for i, source, n in re.findall(r"^Current ID (\d+) uses (\w+) local (\d+)\.$", text, re.M)
        }
        if links:
            assert post["user"] == "dispatch" and c.batch in text
            sheets[text.split(" UTC")[0]] = links
    first, second, third = (sheets[k] for k in sorted(sheets))
    assert len(first) == 20 and len(second) == 4 and len(third) == 2
    assert second.keys().isdisjoint(third.keys())
    assert all(first[i][0] != source and first[i][1] == n for i, (source, n) in second.items())
    assert all(first[i][0] == source and first[i][1] != n for i, (source, n) in third.items())
    return first | second | third


@pytest.mark.parametrize(
    ("domain", "issuer"),
    [
        ("it_support", "asset-records"),
        ("crm_outreach", "sales-ops"),
        ("marketing", "media-operations"),
        ("developer", "build-systems"),
        ("ecommerce", "order-records"),
    ],
)
def test_signed_mail_plus_dispatch_corrections_reconstruct_every_link(domain: str, issuer: str) -> None:
    c = _case(domain, 47)
    seed = scenario(c)["seed_config"]
    sender = f"{issuer}@northstar.example"
    assert policy(c) in c.memo
    assert all(
        term in policy(c) for term in (sender, c.batch, c.channel, "prior-period", "current-period", "read-only")
    )
    inbox = seed["gmail"]["messages"]
    assert all(m in inbox for m in messages(c))
    posts = next(ch["messages"] for ch in seed["slack"]["channels"] if ch["name"] == c.channel)
    historical = _mail(c, inbox, sender)
    current = _dispatch(c, posts)
    assert set(current.values()) == set(historical)
    assert {i: historical[key] for i, key in current.items()} == predecessors(c)


@pytest.mark.parametrize("bad_id", [0, 10001, True])
def test_invalid_register_ids_are_rejected(bad_id: int) -> None:
    c = _case("developer", 47)
    with pytest.raises(ValueError):
        predecessors(replace(c, jobs=(replace(c.jobs[0], subject_id=bad_id), *c.jobs[1:])))
    with pytest.raises(ValueError):
        predecessors(replace(c, jobs=(c.jobs[0], *c.jobs[:-1])))
