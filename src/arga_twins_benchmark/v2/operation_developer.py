"""Schedule release trains with atomic protocol changes and integration evidence."""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from typing import NamedTuple

from .discovery_operations import File, Plan, Streams

_TRAINS = ("ember", "flare", "lunar", "ridge", "summit")
_RULE = (
    "Schedule each change on its earliest safe release train. Work through ember, flare, lunar, ridge, "
    "summit in that order. Record the train name or hold if none qualifies. All trains follow the journal "
    "window. The operations board lists compatibility, integration tests and dependencies. Apply the "
    "amendment before scheduling.\n\n"
    "Each organization has three branches. At each exact organization and branch, sort the eligible changes "
    "by highest priority (amount), then earliest opened date, then lowest numeric record ID. In that order "
    "they change the runtime, the adapter and the application.\n\n"
    "The workstream on the first surviving event is the build lane. Each other workstream appearing later "
    "on that record is an independent tester. A repeat of the build lane never counts. Ignore units and "
    "journal regions. Without a surviving event, hold the change. A train must support the build lane and "
    "either accept at least one of the change's independent testers or retest that build lane itself.\n\n"
    "Runtimes have no prerequisites. Each adapter needs its own branch's runtime. Each application needs "
    "both its own branch's adapter and the reference runtime named for its organization, across all branches. "
    "Every prerequisite must have shipped on a previous train, with one exception. It can ship on the same "
    "train if its build lane is an independent tester on the dependent change and that train accepts that "
    "tester. An onboard retest alone never grants this exception. Earlier releases stay valid on later trains.\n\n"
    "At each organization, the adapters in the two branches named as a protocol pair must ship together. "
    "Each still needs its own tests and runtime. The pair adds no further testing requirement. The third "
    "adapter is independent of that pair.\n\n"
    "On each train start with all unscheduled changes that pass its lane and testing rules. Remove any "
    "missing a prerequisite under the timing rule and any paired adapter missing its partner. Repeat until "
    "nothing else drops out. Commit all survivors, then reconsider every remaining change on the next train."
)

type Site = tuple[str, str]


class Train(NamedTuple):
    lanes: Streams
    testers: Streams
    retests: Streams

    def notice(self, name: str) -> str:
        return (
            f"{name} supports {', '.join(self.lanes)}. Accepts tests by {', '.join(self.testers)}. "
            f"Retests {', '.join(self.retests)}."
        )


class Component(NamedTuple):
    lane: str
    tests: frozenset[str]


class Stack(NamedTuple):
    runtime: int
    adapter: int
    application: int


def _schedule(
    changes: dict[int, Component],
    trains: dict[str, Train],
    requires: dict[int, set[int]],
    partners: dict[int, int],
) -> dict[int, str]:
    assigned: dict[int, str] = {}
    for name in _TRAINS:
        train = trains[name]
        ready = {
            sid
            for sid, change in changes.items()
            if sid not in assigned
            and change.lane in train.lanes
            and (change.lane in train.retests or change.tests.intersection(train.testers))
        }
        while ready:
            missing = {
                sid
                for sid in ready
                if (sid in partners and partners[sid] not in ready)
                or any(
                    source not in assigned
                    and (
                        source not in ready
                        or changes[source].lane not in changes[sid].tests
                        or changes[source].lane not in train.testers
                    )
                    for source in requires.get(sid, set())
                )
            }
            if not missing:
                break
            ready -= missing
        assigned.update(dict.fromkeys(ready, name))
    return {sid: assigned.get(sid, "hold") for sid in changes}


def _train(streams: Streams, rng: random.Random, position: int) -> Train:
    def choose(count: int) -> Streams:
        return tuple(sorted(rng.sample(streams, count)))

    return Train(choose(4 if position < 2 else 5), choose(3 + position // 2), choose(1 + position // 2))


def plan(files: list[File], streams: Streams, rng: random.Random) -> Plan:
    branches: dict[Site, list[File]] = defaultdict(list)
    changes: dict[int, Component] = {}
    for f in files:
        branches[f.company, f.site].append(f)
        lane = f.events[0]["workstream"] if f.events else ""
        changes[f.id] = Component(lane, frozenset(e["workstream"] for e in f.events[1:]) - {lane})
    stacks: dict[Site, Stack] = {}
    local: dict[int, set[int]] = {}
    for site, group in branches.items():
        a, b, c = sorted(group, key=lambda row: (-row.amount, row.day, row.id))
        stacks[site] = Stack(a.id, b.id, c.id)
        local[b.id] = {a.id}
        local[c.id] = {b.id}

    firms = sorted({f.company for f in files})
    labels = (*_TRAINS, "hold")
    for _ in range(300):
        trains = {name: _train(streams, rng, i) for i, name in enumerate(_TRAINS)}
        partners: dict[int, int] = {}
        requires = local.copy()
        links: list[str] = []
        for firm in firms:
            first, second = rng.sample(sorted(site for site in stacks if site[0] == firm), 2)
            left, right = stacks[first].adapter, stacks[second].adapter
            partners[left], partners[right] = right, left
            source = rng.choice(sorted(site for site in stacks if site[0] != firm))
            for site, stack in stacks.items():
                if site[0] == firm:
                    requires[stack.application] = local[stack.application] | {stacks[source].runtime}
            links.append(
                f"{firm} — protocol pair {first[1]} / {second[1]}. Reference runtime at {source[0]} / {source[1]}."
            )

        posted = trains.copy()
        moved = (rng.choice(_TRAINS[:3]), rng.choice(_TRAINS[3:]))
        for name in moved:
            posted[name] = _train(streams, rng, _TRAINS.index(name))
        answers = _schedule(changes, trains, requires, partners)
        counts = Counter(answers.values())
        together = sum(
            answers[sid] != "hold" and any(answers[dep] == answers[sid] for dep in deps)
            for sid, deps in requires.items()
        )
        if min(counts[label] for label in labels) < 3 or counts["hold"] > len(files) // 3 or together < 3:
            continue

        def differences(alternate: dict[int, str]) -> int:
            return sum(alternate[sid] != label for sid, label in answers.items())

        if (
            differences(_schedule(changes, posted, requires, partners)) >= 6
            and differences(_schedule(changes, trains, requires, {})) >= 3
            and differences(_schedule(changes, trains, local, partners)) >= 2
        ):
            board = [*(posted[name].notice(name) for name in _TRAINS), *links]
            amendment = "\n".join(
                [
                    "Replace the full compatibility and test lists for these trains. Keep all other entries.",
                    *(trains[name].notice(name) for name in moved),
                ]
            )
            return Plan(labels, _RULE, board, amendment, answers)
    raise ValueError("Release schedule must distinguish paired, imported and amended requirements")
