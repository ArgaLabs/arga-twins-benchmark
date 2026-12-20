"""Check that the text in mail and chat uniquely determines the permissions."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime

import pytest

from arga_twins_benchmark.v2.authorizations import blocked, bulletins, messages, policy
from arga_twins_benchmark.v2.cases import Case, make_case, scenario
from arga_twins_benchmark.v2.selection import DOMAINS


def _case(domain: str, number: int = 24) -> Case:
    # Isolate the policy from the optimizer that chooses real candidate order.
    template = make_case(domain, 4)
    return replace(template, number=number, seed=template.seed + number)


@pytest.mark.parametrize("domain", DOMAINS)
def test_earlier_waves_have_no_extra_permissions(domain: str) -> None:
    for number in (1, 10, 11, 22, 23):
        c = make_case(domain, number)
        assert policy(c) == ""
        assert messages(c) == bulletins(c) == []
        assert blocked(c, False) == blocked(c, True) == frozenset()


@pytest.mark.parametrize(
    ("domain", "issuer", "resource"),
    [
        ("it_support", "site-access", "crew"),
        ("crm_outreach", "territory-admin", "review team"),
        ("marketing", "rights-desk", "agency"),
        ("developer", "change-board", "release train"),
        ("ecommerce", "carrier-desk", "carrier"),
    ],
)
def test_effective_notice_and_corrected_assignments_determine_both_plans(
    domain: str, issuer: str, resource: str
) -> None:
    c = _case(domain)
    seeds = scenario(c)["seed_config"]
    mailbox = issuer + "@northstar.example"
    rule = policy(c)
    assert mailbox in rule and resource in rule and c.batch in rule and "#" + c.channel in rule
    assert rule in c.memo and "2026-12-15 09:30 UTC" in rule
    inbox = seeds["gmail"]["messages"]
    assert all(m in inbox and m["labels"] == ["INBOX"] for m in messages(c))
    notices: dict[datetime, str] = {}
    deadline = datetime(2026, 12, 15, 9, 30)
    ignored: list[datetime] = []
    for mail in inbox:
        match = re.search(rf"Effective (\d{{4}}-\d\d-\d\d \d\d:\d\d) UTC for {c.batch}\.", mail["body"])
        if not match:
            continue
        when = datetime.fromisoformat(match[1])
        if mail["from"] == mailbox and when <= deadline:
            assert when not in notices
            notices[when] = mail["body"]
        else:
            ignored.append(when)
    assert len(notices) == 2
    assert any(max(notices) < t <= deadline for t in ignored)  # A later request lacks authority.
    assert any(t > deadline for t in ignored)
    effective = notices[max(notices)]
    assert "replaces issue 1" in effective
    permits = {
        ref: set(names.split(" and ")) for ref, names in re.findall(r"^([A-Z]+-\d+) permits (.+)\.$", effective, re.M)
    }

    channel = next(ch for ch in seeds["slack"]["channels"] if ch["name"] == c.channel)
    sheet, correction = bulletins(c)
    for text in (sheet, correction):
        assert {"user": "dispatch", "text": text} in channel["messages"]
        assert c.batch in text
    assert "08:55 UTC" in sheet and "09:10 UTC" in correction
    resource_match = re.search(r"Normal uses (\w+)\. Reduced uses (\w+)\.", sheet)
    assert resource_match and resource_match[1] != resource_match[2]

    def assignments(text: str) -> dict[int, str]:
        return {int(i): ref for i, ref in re.findall(r"^ID (\d+) uses ([A-Z]+-\d+)\.$", text, re.M)}

    initial = assignments(sheet)
    updates = assignments(correction)
    assert updates.keys() < initial.keys() and all(initial[i] != ref for i, ref in updates.items())
    final = initial | updates
    assert len(final) == len(set(final.values())) == len(permits) == 6
    assert set(final.values()) == set(permits) == set(initial.values())
    eligible = [j.subject_id for j in c.jobs if j.approved and j.subject_id != c.held]
    assert final.keys() <= set(eligible)
    changed = 0
    for reduced, name in enumerate(resource_match.groups()):
        old = {i for i, ref in initial.items() if name not in permits[ref]}
        current = {i for i, ref in final.items() if name not in permits[ref]}
        changed += old != current
        assert current == {eligible[reduced]} == blocked(c, bool(reduced))
    assert changed == 1  # Ignoring the correction produces an objectively different decision.


@pytest.mark.parametrize("domain", DOMAINS)
def test_only_the_first_two_eligible_ids_depend_on_input_position(domain: str) -> None:
    c = _case(domain, 98)
    eligible = [j for j in c.jobs if j.approved and j.subject_id != c.held]
    excluded = [j for j in c.jobs if j not in eligible]
    reordered = replace(c, jobs=(*excluded, *eligible[:2], *reversed(eligible[2:])))
    assert messages(c) == messages(reordered) and bulletins(c) == bulletins(reordered)
    assert policy(c) == policy(reordered)
    assert blocked(c, False) == blocked(reordered, False) == {eligible[0].subject_id}
    assert blocked(c, True) == blocked(reordered, True) == {eligible[1].subject_id}
    swapped = replace(c, jobs=(*excluded, eligible[1], eligible[0], *eligible[2:]))
    assert blocked(swapped, False) == blocked(c, True)
    assert blocked(swapped, True) == blocked(c, False)
    assert bulletins(c) != bulletins(replace(c, seed=c.seed + 1))


def test_ambiguous_roster_is_not_silently_accepted() -> None:
    c = _case("ecommerce")
    for jobs in ((c.jobs[0],), (c.jobs[0], c.jobs[0])):
        with pytest.raises(ValueError, match="distinct eligible"):
            blocked(replace(c, jobs=jobs), False)
