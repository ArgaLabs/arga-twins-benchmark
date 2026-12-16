"""Reconstruct the floor log from dispatch and records as a reader would."""

import re
from collections import Counter, deque
from math import ceil

import pytest

from arga_twins_benchmark.v2.discovery import make_discovery, world
from arga_twins_benchmark.v2.discovery_evidence import build as local
from arga_twins_benchmark.v2.discovery_inspection import history_subjects
from arga_twins_benchmark.v2.history import journal
from arga_twins_benchmark.v2.selection import DOMAINS


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("number", range(155, 163))
def test_carton_log(domain: str, number: int) -> None:
    case = make_discovery(domain, number)
    w = world(case)
    initial = local(domain, number)
    assert w.rows == initial.rows
    assert history_subjects(domain, number) == sorted(initial.expected)
    assert not re.search(r"@|#|batch|\d", case.prompt.replace("15 December 2026", ""), re.I)
    ids: dict[str, int] = {}
    for row in w.rows:
        i = row["subject_id"]
        if i not in initial.expected:
            continue
        entries = [e for e in journal(domain, case.seed, i) if "2026-11-24" <= e["occurred_on"] <= "2026-12-14"]
        live = {e["event_id"]: e for e in entries if e["units"] > 0}
        fallback = min(live.values(), key=lambda e: (e["occurred_on"], e["event_id"]))
        for e in entries:
            live.pop(e["reverses_event_id"], None)
        entry = min(live.values(), key=lambda e: (e["occurred_on"], e["event_id"]), default=fallback)
        slip = " / ".join(
            [
                row["organization"],
                entry["operator_name"],
                entry["region"],
                entry["occurred_on"],
                str(entry["units"]) + " units",
            ]
        )
        assert slip not in ids
        ids[slip] = i

    boxes: dict[str, deque[int]] = {}
    logs = [p for posts in w.chat.values() for p in posts]
    for mail in w.mail:
        if mail["subject"].startswith("Opening inventory | "):
            boxes[mail["subject"].split(" | ")[1]] = deque(ids[t] for t in mail["body"].splitlines())
        if mail["body"].startswith("Monday handover. "):
            logs.append(mail["body"].removeprefix("Monday handover. "))
    assert len(boxes) == 6
    packets = sorted(s for q in boxes.values() for s in q)
    assert packets == sorted(initial.expected)
    changes: dict[str, str] = {}
    original: dict[str, str] = {}
    for text in logs:
        m = re.fullmatch(r"(?:Records|Dispatch) (at|correction for) (\d\d:\d\d)\. (.+)", text)
        if m:
            book = changes if m[1] == "correction for" else original
            assert m[2] not in book
            book[m[2]] = m[3]
    assert len(changes) == 6 and changes.keys() < original.keys() and len(original) == 48
    decisions = initial.expected.copy()
    for _, line in sorted((original | changes).items()):
        names = re.findall(r"\b(?:" + "|".join(boxes) + r")\b", line)
        q = boxes[names[0]]
        p = boxes[names[-1]]
        if line.startswith(("Seal", "Photocopy check")):
            width = int(re.findall(r"\d", line)[0])
            for n in range(width):
                s = q[n] if "front" in line else q[-1 - n]
                if line.startswith("Seal"):
                    decisions.pop(s, None)
                elif s in decisions:
                    decisions[s] = "review"
        elif "swapped the labels" in line:
            boxes[names[0]] = p
            boxes[names[1]] = q
        elif line.startswith("The two packets"):
            q.rotate(-2)
        elif "as a pair" in line:
            first, second = q.pop(), q.pop()
            p.appendleft(second)
            p.appendleft(first)
        elif "one missing" in line:
            p.append(q.popleft())
        elif "traded places" in line:
            x = q.pop()
            q.append(p.popleft())
            p.appendleft(x)
        elif "feeder" in line:
            q.reverse()
        elif "exchanged" in line:
            x, y = q.popleft(), q.popleft()
            q.appendleft(p.pop())
            q.appendleft(p.pop())
            p.extend((x, y))
        elif "every other" in line:
            for n in range(len(q)):
                (q if n % 2 else p).append(q.popleft())
        else:
            assert "successive pair" in line
            for j in range(1, len(q), 2):
                q[j - 1], q[j] = q[j], q[j - 1]
        assert sorted(s for queue in boxes.values() for s in queue) == packets

    assert w.expected == decisions
    assert w.expected.keys() < initial.expected.keys()
    assert set(w.expected.values()) == {"advance", "review"}
    pages = sum(ceil(k / 40) for k in Counter(row["organization"].split()[0] for row in w.rows).values())
    assert 4 + len(w.chat) + len(w.mail) + pages + len(initial.expected) <= 140
