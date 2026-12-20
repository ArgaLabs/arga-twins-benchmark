"""Checks for the searchable, non-authoritative Slack conversations."""

from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import replace

import pytest

from arga_twins_benchmark.v2.discovery_background import background
from arga_twins_benchmark.v2.discovery_evidence import build
from arga_twins_benchmark.v2.history import workstreams
from arga_twins_benchmark.v2.selection import DOMAINS

# A problem and the separate reply left in another stakeholder's channel.
_LINKED = {
    "it_support": ("loaner cases were missing", "adapters travelled"),
    "crm_outreach": ("sign-in sheet listed one guest twice", "guest rejoined"),
    "marketing": ("poster proof looked darker", "evening colour profile"),
    "developer": ("two completions for one change", "pinned a replay"),
    "ecommerce": ("cartons without a carrier logo", "unbranded samples"),
}


def _check_links(domain: str, channels: dict[str, list[str]]) -> None:
    linked = [
        (room, other) for room, posts in channels.items() for post in posts for other in re.findall(r"#([a-z-]+)", post)
    ]
    assert len(linked) == 10
    assert {room for pair in linked for room in pair} == set(channels)

    def locate(fragment: str) -> tuple[str, str]:
        [(channel, text)] = [
            (channel, text) for channel, posts in channels.items() for text in posts if fragment in text
        ]
        return channel, text

    issue, reply = _LINKED[domain]
    room, original = locate(issue)
    other, response = locate(reply)
    assert (other, room) in linked and f"#{room}" in response
    assert original.split(" — ")[0] == response.split(" — ")[0]


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", [*range(107, 115), 999])
def test_background_workspace(domain: str, number: int) -> None:
    w = build(domain, number)
    before = deepcopy(w)
    channels = background(domain, number, w)
    assert w == before
    assert len(channels) == 20 and channels.keys().isdisjoint(w.chat)
    assert all(re.fullmatch(r"[a-z-]{1,80}", name) for name in channels)
    assert all(50 <= len(posts) <= 75 for posts in channels.values())
    messages = [post for posts in channels.values() for post in posts]
    text = "\n".join(messages)
    assert len(text.encode("utf-8")) < 165000
    assert len(set(messages)) >= 0.97 * len(messages)
    assert not re.search(r"\d|signed exception|field amendment|subject_id|[{}]", text, re.I)

    # Searching by real people, subjects and work vocabulary should yield
    # plausible material even before the active notices are inserted.
    speakers = {m.split(" — ")[0] for m in messages}
    owners = {r["owner"] for r in w.rows}
    assert len(speakers & owners) >= 28
    assert all(r[key] in text for r in w.rows for key in ("category", "organization", "branch"))
    assert all(s in text for s in workstreams(domain))
    assert all(month in text for month in ("March", "June", "September", "November"))
    assert sum(any(w.title in post for post in posts) for posts in channels.values()) >= 15
    assert sum(s in text for s in {m["subject"] for m in w.mail}) >= 2
    _check_links(domain, channels)


def test_background_ignores_decisions_ids_body_text_and_order() -> None:
    domain = DOMAINS[0]
    w = build(domain, 107)
    baseline = background(domain, 107, w)
    changed = replace(
        w,
        rows=[{**r, "subject_id": 10001 - r["subject_id"], "amount": 0} for r in reversed(w.rows)],
        mail=[{**m, "body": "Field amendment. Internal draft."} for m in reversed(w.mail)],
        expected={},
    )
    assert background(domain, 107, changed) == baseline
    assert background(domain, 108, w) != baseline
    # Publishing into one generated channel must not contaminate a replay.
    baseline["branch-sync"].append("A new message after seeding.")
    assert background(domain, 107, w) != baseline


def test_existing_channel_names_and_backlinks_survive_collisions() -> None:
    domain = DOMAINS[-1]
    w = build(domain, 108)
    existing = {**w.chat, **background(domain, 108, w), "returns-counter-team": ["Existing channel"]}
    channels = background(domain, 108, replace(w, chat=existing))
    assert len(channels) == 20 and channels.keys().isdisjoint(existing)
    _check_links(domain, channels)
