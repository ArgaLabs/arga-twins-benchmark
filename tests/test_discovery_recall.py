"""Reconstruct supplier rights using only the correspondence, register and journal."""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import replace
from datetime import date
from math import ceil

import pytest
from test_discovery_crosscheck import _intake, _solve  # pyright: ignore[reportPrivateUsage]

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_recall import build, history_subjects
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS

type Key = tuple[int, str, str, int, str]  # specialty, region, document, week, firm or wildcard
type Rule = dict[Key, bool]
type Reply = tuple[str, str, str, int]  # room, author, registered firm, week
_CLOSING = ("30 November", "7 December", "14 December")
_PERIODS = (
    r"24–30 November|ending 30 November|week of 24 November",
    r"1–7 December|ending 7 December|week of 1 December",
    r"8–14 December|ending 14 December|week of 8 December",
)


def _standing(mail: dict[str, str]) -> Rule:
    rules: Rule = {}
    for line in mail["December releases | Final register"].splitlines()[1:]:
        source, status = line.split(" — ")
        region, form, period = source.split(" / ")
        week = _CLOSING.index(period.removeprefix("week ending "))
        role = ("permission withdrawn", "second check required").index(status)
        rules[role, region, form, week, "*"] = True
    assert len(rules) == 12
    return rules


def _staff(mail: dict[str, str]) -> dict[str, tuple[int, str, str, str]]:
    offices: dict[str, tuple[int, str]] = {}
    for line in mail["Supplier offices | Standing appointments"].splitlines()[1:]:
        region, names = line.split(" — ")
        for specialty, name in enumerate(names.split(" and ")):
            assert name not in offices
            offices[name] = specialty, region
    assert len(offices) == 16
    duties = {name: [region] * 3 for name, (_, region) in offices.items()}
    for line in mail["Cover for the year-end returns"].splitlines()[1:]:
        period, pair = line.split(" — ")
        week = _CLOSING.index(period.removeprefix("Week ending "))
        x, y = pair.removesuffix(".").split(" swapped offices with ")
        assert offices[x][0] == offices[y][0]
        assert duties[x][week] == offices[x][1] and duties[y][week] == offices[y][1]
        duties[x][week], duties[y][week] = offices[y][1], offices[x][1]
    return {name: (offices[name][0], a, b, c) for name, (a, b, c) in duties.items()}


def _restriction(body: str, role: int) -> bool:
    withdrawn = r"no longer have permission|accepted their withdrawal|called it back|off limits"
    released = r"secured permission|signed release|Permission stands|confirmed our right"
    held = r"can't certify|manual verification|withdrew my sign-off|don't tie out"
    clear = r"cleared it|My sign-off stands|certified the figures|lifted the hold"
    [matched] = [i for i, test in enumerate((withdrawn, released, held, clear)) if re.search(test, body)]
    assert matched // 2 == role
    return matched % 2 == 0


def _individual(w: World, mail: dict[str, str], documents: set[str]) -> tuple[Rule, Rule, Rule, Rule]:
    people = _staff(mail)
    identities: dict[str, str] = {}
    for texts in w.chat.values():
        for text in texts:
            if hit := re.match(r"On the (\w+) book, (\w+) trades as (.+?)\.", text):
                identities[hit[3]] = hit[3]
                identities[f"{hit[2]} on the {hit[1]} book"] = hit[3]
    originals: dict[Reply, str] = {}
    corrections: dict[Reply, bool] = {}
    first: Rule = {}
    rival: Rule = {}
    ordinary: dict[Key, str] = {}
    # Resolve replies after collecting all posts. Slack ordering carries no authority.
    for room, texts in sorted(w.chat.items(), reverse=True):
        for text in sorted(texts):
            author, _, body = text.partition(" — ")
            if author not in people:
                continue
            periods = [i for i, pattern in enumerate(_PERIODS) if re.search(pattern, body)]
            if not periods:
                continue
            [week] = periods
            role, *regions = people[author]
            firm = identities[max((term for term in identities if term in body), key=len)]
            restriction = _restriction(body, role)
            forms = [name for name in documents if name in body]
            if not forms:
                [origin] = re.findall(r"#([\w-]+)", body)
                assert re.search(r"replace my earlier|overturned my decision|supersedes my previous", body)
                ref = origin, author, firm, week
                assert origin != room and ref not in corrections
                corrections[ref] = restriction
                continue
            [doc] = forms
            key = role, regions[week], doc, week, firm
            if re.search(r"training version|exhibition copy|trade show", body):
                assert key not in rival
                rival[key] = restriction
                continue
            ref = room, author, firm, week
            assert key not in first and ref not in originals
            first[key] = restriction
            ordinary[key] = regions[0]
            originals[ref] = doc
    assert len(corrections) == 16 and len(rival) == 20 and len(first) >= 50
    amended = first.copy()
    for ref, value in corrections.items():
        _, author, firm, week = ref
        role, *regions = people[author]
        key = role, regions[week], originals[ref], week, firm
        assert first[key] != value
        amended[key] = value
    assert all(amended[key] != value for key, value in rival.items())
    home: Rule = {}
    for key, value in amended.items():
        role, _, doc, week, firm = key
        home[role, ordinary[key], doc, week, firm] = value
    return amended, first, amended | rival, home


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(179, 187))
def test_recall_from_published_evidence(domain: str, number: int) -> None:
    w = build(domain, number)
    base = local(domain, number)
    assert w.rows == base.rows and w.channel == base.channel
    assert not re.search(r"[#@\d]|batch", w.prompt.replace("15 December 2026", ""))
    title = w.prompt.split(" · ")[0]
    [issuer] = [m["from"] for m in w.mail if m["subject"] == f"Operating note | {title}"]
    with closing(sqlite3.connect(":memory:")) as db:
        policy = _intake(db, replace(w, prompt=f"{w.prompt} Use the operating note from {issuer} now."))
        preliminary = _solve(db, policy)
    assert "everyday conversations with departments" in policy
    assert sorted(preliminary) == history_subjects(domain, number)
    mail = {m["subject"]: m["body"] for m in w.mail}
    terms = mail[f"Supplier agreement | {title}"]
    forms = dict(re.findall(r"^(.+?) — (.+?)$", terms, re.M))
    assert len(set(forms.values())) == len(forms) == 6
    start, end = re.findall(r"\d{4}-\d{2}-\d{2}", terms)
    assert (start, end) == ("2026-11-24", "2026-12-14")
    standing = _standing(mail)
    amended, earlier, samples, home = _individual(w, mail, set(forms.values()))
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    events = {i: [e for e in journal(domain, seed, i) if start <= e["occurred_on"] <= end] for i in preliminary}
    firms = {r["subject_id"]: r["organization"] for r in w.rows}

    def replay(individual: Rule, *, keep_reversed: bool = False) -> dict[int, str]:
        result = preliminary.copy()
        for sid, entries in events.items():
            reversed_ids = {r["reverses_event_id"] for r in entries if r["units"] < 0}
            for row in entries:
                if row["units"] <= 0 or (row["event_id"] in reversed_ids and not keep_reversed):
                    continue
                week = (date.fromisoformat(row["occurred_on"]) - date.fromisoformat(start)).days // 7
                region, form = row["region"], forms[row["workstream"]]
                withdraw, hold = (
                    individual.get((i, region, form, week, firms[sid]), (i, region, form, week, "*") in standing)
                    for i in (0, 1)
                )
                if withdraw:
                    del result[sid]
                    break
                if hold:
                    result[sid] = "review"
        return result

    actual = replay(amended)
    assert actual == w.expected and actual.keys() < preliminary.keys()
    central = replay({})
    assert len(actual.keys() - central.keys()) >= 2
    assert len(central.keys() - actual.keys()) >= 4
    assert sum(actual[i] != central[i] for i in actual.keys() & central.keys()) >= 2
    for shortcut in (earlier, samples, home):
        assert replay(shortcut) != actual
    if any(row["event_id"] in {e["reverses_event_id"] for e in rows} for rows in events.values() for row in rows):
        assert replay(amended, keep_reversed=True) != actual
    assert len(w.mail) <= 40 and 350 <= sum(map(len, w.chat.values())) <= 450
    pages = sum(ceil(n / 40) for n in Counter(firm.split()[0] for firm in firms.values()).values())
    assert max(map(len, events.values())) <= 40
    assert 4 + len(w.mail) + len(w.chat) + pages + len(events) <= 140


@pytest.mark.parametrize("number", (178, 187))
def test_recall_range(number: int) -> None:
    with pytest.raises(ValueError, match="Recall cases"):
        build(DOMAINS[0], number)
