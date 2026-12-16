"""Independent reading of the published custody agreements and SQL narratives."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from hashlib import md5
from math import ceil

import pytest

from arga_twins_benchmark.v2.discovery_evidence import World
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_exceptions import build, history_subjects
from arga_twins_benchmark.v2.history import history_sql, journal, workstreams
from arga_twins_benchmark.v2.selection import DOMAINS

# Transcribed from the two findings in each individual reviewer statement.
# H hold, L lift, E endorsement, R return to local, N unchanged.
_STATEMENTS = {
    "second local copy": ("copy H", "sheet L"),
    "missed the regional deadline": ("late R", "ledger N"),
    "totals alone": ("location E", "detail H"),
    "fixed it in time": ("earlier E", "signature L"),
    "keeping the detail back": ("detail N", "location H"),
    "can still be endorsed": ("late E", "earlier R"),
    "Transferring the original": ("ledger L", "copy L"),
    "second try": ("sheet E", "signature H"),
    "brought the old posting date": ("ledger H", "late N"),
    "replacement signature": ("signature E", "earlier L"),
    "detailed numbers stayed": ("detail R", "copy E"),
    "Verifying a disputed": ("location L", "sheet N"),
    "pushed into the next": ("late H", "earlier H"),
    "signed replacement": ("signature N", "ledger E"),
    "accept a summary": ("detail E", "location E"),
    "matching local copies": ("copy R", "sheet L"),
    "duplicate from the local": ("copy N", "sheet E"),
    "Where an earlier shift signed": ("earlier R", "ledger L"),
    "rescuing an unsigned": ("signature E", "location H"),
    "strength of totals": ("detail L", "late H"),
    "handoff at the weekly close": ("earlier E", "late E"),
    "confirmed location mismatch": ("location N", "signature R"),
    "supporting detail stayed": ("detail H", "ledger H"),
    "merits an endorsement": ("copy L", "sheet E"),
    "Only totals went": ("detail E", "ledger E"),
    "doesn't settle": ("sheet N", "signature L"),
    "against an existing reference": ("copy H", "location R"),
    "next summary picking": ("late L", "earlier H"),
    "same reference twice": ("copy E", "detail R"),
    "next regional report after": ("late N", "location E"),
    "Hold a ledger transfer": ("ledger H", "earlier L"),
    "Send the request back": ("sheet R", "signature H"),
}

_NARRATIVES = {
    "A second copy came": "copy",
    "sign-off from the earlier shift": "earlier",
    "after the regional cutoff": "late",
    "to the current ledger": "ledger",
    "in the location code": "location",
    "matched the figure": "sheet",
    "detailed breakdown": "detail",
    "first copy lacked": "signature",
}


def _calendar(start: str, end: str) -> set[str]:
    a, b = date.fromisoformat("2026-" + start), date.fromisoformat("2026-" + end)
    return {(a + timedelta(days=i)).isoformat() for i in range((b - a).days + 1)}


type Roster = dict[tuple[str, str, str, str], str]


def _cover(world: World, domain: str, corrected: bool) -> tuple[dict[str, str], Roster]:
    all_posts = "\n".join(x for messages in world.chat.values() for x in messages)
    sites = {
        (region, place): (old, new)
        for region, place, old, new in re.findall(r"^(.+?) / (.+?) — (.+?) hands over to (.+?) on ", all_posts, re.M)
    }
    signers = {email: region for region, email in re.findall(r"For (.+?), only (\S+) may sign", all_posts)}
    [sheet] = [m["body"] for m in world.mail if m["from"] == "custody@northstar.example"]
    standing: dict[str, str] = {}
    roster: Roster = {}
    all_days = _calendar("11-24", "12-14")
    for letter in world.mail:
        if not letter["subject"].startswith("Duty cover"):
            continue
        region = signers[letter["from"]]
        note = letter["body"]
        a, b = re.findall(r"\w+ / \w+", note)
        first, second = re.findall("|".join(workstreams(domain)), note)
        late = False
        if "throughout" in note:
            normal, relief = sites[region, a][0], sites[region, b][1]
            assert f"{relief}'s relief ran through December 13" in sheet
            usual = _calendar("11-28", "12-13" if corrected else "12-10")
            special = {
                first: _calendar("12-01", "12-03") if corrected else set[str](),
                second: _calendar("11-28", "12-04"),
            }
        elif "full period" in note:
            normal, relief = sites[region, a][1], sites[region, b][0]
            assert f"split cover for {relief}" in sheet
            usual = all_days - (_calendar("12-03", "12-07") if corrected else _calendar("12-05", "12-09"))
            special = {first: all_days, second: set[str]()}
        elif "both appointments" in note.lower():
            normal, relief = sites[region, a][1], sites[region, b][1]
            assert f"{relief} received {first} on November 27" in sheet
            usual = _calendar("12-01", "12-14")
            special = {
                first: _calendar("11-27" if corrected else "12-08", "12-14"),
                second: _calendar("12-08", "12-14"),
            }
        else:
            assert "outgoing leads" in note
            normal, relief = sites[region, a][0], sites[region, b][0]
            assert f"{relief} actually took all teams starting November 28" in sheet
            late = corrected
            start = "11-28" if corrected else "12-01"
            usual = _calendar(start, "12-14") - _calendar("12-05", "12-07")
            # The note mentions the November workstream first.
            special = {first: all_days - _calendar("12-05", "12-07"), second: _calendar(start, "12-14")}
        standing[region] = normal
        for team in workstreams(domain):
            for day in special.get(team, usual):
                for issue in _NARRATIVES.values():
                    if late and day.startswith("2026-12") and issue == "late":
                        continue
                    roster[region, team, day, issue] = relief
    assert len(standing) == 4
    return standing, roster


def _decision(
    local_result: str, actions: list[tuple[str, str]], standing: str, *, delegated_lifts: bool = False
) -> str:
    hold: set[str] = set()
    recommendation = local_result
    for actor, action in actions:
        if action == "H":
            hold = {actor}
        if action == "L":
            if actor == standing or delegated_lifts:
                hold.clear()
            else:
                hold.discard(actor)
        if action == "E" and not hold:
            recommendation = "advance"
        if action == "R":
            recommendation = local_result
    return "review" if hold else recommendation


def _verify(domain: str, number: int) -> Counter[str]:
    base = local(domain, number)
    world = build(domain, number)
    assert world == build(domain, number)
    assert world.rows == base.rows and world.channel == base.channel
    assert world.expected.keys() == base.expected.keys()
    assert history_subjects(domain, number) == sorted(base.expected)
    assert not re.search(r"@|#|batch|\d", world.prompt.replace("15 December 2026", ""), re.I)
    assert base.title in world.prompt and "file reviews" in world.prompt
    assert len(json.dumps(world.mail).encode()) < 20000
    prefixes = Counter(r["organization"].split()[0] for r in world.rows)
    reads = len(world.mail) + len(world.chat) + len(world.expected) + sum(ceil(n / 40) for n in prefixes.values())
    assert 50 <= reads + 4 <= 85

    def signed(w: World) -> Counter[tuple[str, str]]:
        return Counter((m["from"], part) for m in w.mail for part in re.findall(r"Signed for [^\n]+", m["body"]))

    assert signed(world) == signed(base)
    [policy] = [m["body"] for m in world.mail if m["subject"] == f"Operating note | {world.title}"]
    [room] = re.findall(r"finding from #([\w-]+)", policy)
    assert len(world.chat[room]) == len(set(world.chat[room])) == 32
    actions: dict[str, dict[str, str]] = defaultdict(dict)
    for post in world.chat[room]:
        name, text = post.split(" — ")
        [codes] = [codes for cue, codes in _STATEMENTS.items() if cue in text]
        for code in codes:
            situation, verdict = code.split()
            actions[name][situation] = verdict
    assert len(actions) == 8 and all(len(opinions) == 8 for opinions in actions.values())
    standing, current = _cover(world, domain, True)
    _, proposed = _cover(world, domain, False)
    books = {
        org: region
        for channel in world.chat.values()
        for message in channel
        for region, org in re.findall(r"On the (.+?) book, .+? trades as ([^.]+)", message)
    }
    applicants = {r["subject_id"]: books[r["organization"]] for r in world.rows}
    seed = 200000 + (1 + DOMAINS.index(domain)) * 10000 + number
    sql = history_sql(domain, seed)[0]
    assert "1+get_byte(h,13)%8] AS handoff" in sql
    sentences = re.findall(r"'([^']+)'", sql.split("AS reviewer,")[1].split("AS handoff")[0])
    assert len(sentences) == 8
    differences: Counter[str] = Counter()
    for sid, initial in base.expected.items():
        region = applicants[sid]
        principal = standing[region]
        posts = [e for e in journal(domain, seed, sid) if "2026-11-24" <= e["occurred_on"] <= "2026-12-14"]
        void = {e["reverses_event_id"] for e in posts}
        assert len(posts) <= 40
        active: list[tuple[str, str]] = []
        raw: list[tuple[str, str]] = []
        stale: list[tuple[str, str]] = []
        fixed: list[tuple[str, str]] = []
        for event in posts:
            if event["units"] < 0:
                continue
            idx = (event["event_id"] % 1000) // 2
            h = md5(f"{domain}:{seed}:{sid}:{idx}".encode(), usedforsecurity=False).digest()
            narrative = sentences[h[13] % len(sentences)]
            [issue] = [label for cue, label in _NARRATIVES.items() if cue in narrative]
            key = region, event["workstream"], event["occurred_on"], issue
            acting = current.get(key, principal)
            raw.append((acting, actions[acting][issue]))
            if event["event_id"] in void:
                continue
            active.append(raw[-1])
            former = proposed.get(key, principal)
            stale.append((former, actions[former][issue]))
            fixed.append((principal, actions[principal][issue]))
        final = _decision(initial, active, principal)
        assert world.expected[sid] == final
        alternatives = {
            "local only": initial,
            "ignore reversals": _decision(initial, raw, principal),
            "ignore relief": _decision(initial, fixed, principal),
            "ignore correction": _decision(initial, stale, principal),
            "latest only": _decision(initial, active[-1:], principal),
            "ignore hold owner": _decision(initial, active, principal, delegated_lifts=True),
            "never lift": _decision(initial, [a for a in active if a[1] != "L"], principal),
            "never revert": _decision(initial, [a for a in active if a[1] != "R"], principal),
        }
        differences.update(k for k, v in alternatives.items() if v != final)
    return differences


@pytest.mark.parametrize("domain", DOMAINS)
def test_file_reviews(domain: str) -> None:
    counts = Counter[str]()
    for number in [*range(67, 75), 999]:
        diff = _verify(domain, number)
        assert diff["local only"] >= 4
        assert diff["ignore relief"] >= 3 and diff["latest only"] >= 3
        counts.update(diff)
    for issue in ("ignore reversals", "ignore correction", "ignore hold owner", "never lift", "never revert"):
        assert counts[issue] > 0


@pytest.mark.parametrize("number", [66, 1000, True])
def test_invalid_number(number: int) -> None:
    with pytest.raises(ValueError):
        build(DOMAINS[0], number)
