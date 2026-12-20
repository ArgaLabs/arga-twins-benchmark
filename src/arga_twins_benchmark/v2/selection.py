"""Select a balanced ArgaBench v2 calibration set from independently graded trials.

Only the final adjudicated attempt for each slot belongs here. The runner owns
retry provenance, fixture identity and the distinction between a business
failure and an unusable trial. Unknown outcomes are never counted as failures.
"""

from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from functools import cache
from math import sqrt
from typing import Any

from . import workflow_diversity

DOMAINS = ("it_support", "crm_outreach", "marketing", "developer", "ecommerce")
MODELS = ("astra", "gemini")
REPEATS = (1, 2, 3)
PER_DOMAIN = 8
ASTRA_LIMIT = 24
_OUTCOMES = {"pass", "fail", "unsafe"}


@dataclass(frozen=True)
class Trial:
    """Evidence identifies a unique attempt artifact, run ID or digest."""

    task_id: str
    model: str
    repeat: int
    outcome: str
    evidence: str
    screen_only: bool = False


type Slots = dict[tuple[str, int], Trial]
type Cost = tuple[int, ...]


def _index(candidates: Mapping[str, str], trials: Iterable[Trial]) -> dict[str, Slots]:
    slots: dict[str, Slots] = {}
    for task_id, domain in candidates.items():
        if not task_id.strip() or domain not in DOMAINS:
            raise ValueError(f"Invalid candidate {task_id!r} in domain {domain!r}")
        slots[task_id] = {}

    evidence: set[str] = set()
    for trial in trials:
        if trial.task_id not in slots or trial.model not in MODELS:
            raise ValueError(f"Unknown task or baseline {trial.task_id!r}/{trial.model!r}")
        if type(trial.repeat) is not int or trial.repeat not in REPEATS:
            raise ValueError(f"Invalid repeat {trial.repeat!r}")
        if type(trial.screen_only) is not bool or (
            trial.screen_only and (trial.model != "astra" or trial.outcome not in {"fail", "unsafe"})
        ):
            raise ValueError("Invalid screening-only flag")
        slot = (trial.model, trial.repeat)
        if slot in slots[trial.task_id]:
            raise ValueError(f"Duplicate trial for {trial.task_id}/{trial.model}/{trial.repeat}")
        ref = trial.evidence.strip()
        if ref and ref in evidence:
            raise ValueError(f"Reused evidence for {trial.task_id}/{trial.model}/{trial.repeat}")
        evidence.add(ref)
        slots[trial.task_id][slot] = trial
    return slots


def _measured(trial: Trial, slots: Slots) -> bool:
    if trial.screen_only:
        return False
    if trial.outcome in _OUTCOMES:
        return True
    # A Gemini interruption can never be the reason to select a case.
    # The runner issues this distinct label only after auditing both attempts.
    if (
        trial.model != "gemini"
        or trial.outcome != "exhausted"
        or "-FIND-" not in trial.task_id
        or not trial.evidence.strip()
    ):
        return False
    astra = [slots.get(("astra", r)) for r in REPEATS]
    return all(t and t.evidence.strip() and t.outcome in _OUTCOMES for t in astra) and any(
        t and t.outcome in {"fail", "unsafe"} for t in astra
    )


def _issues(slots: Slots) -> dict[str, str]:
    issues: dict[str, str] = {}
    for model in MODELS:
        for repeat in REPEATS:
            trial = slots.get((model, repeat))
            label = f"{model}/{repeat}"
            if trial is None:
                issues[label] = "missing_trial"
            elif trial.screen_only:
                issues[label] = "screen_only"
            elif not _measured(trial, slots):
                issues[label] = trial.outcome or "missing_outcome"
            elif not trial.evidence.strip():
                issues[label] = "missing_evidence"
    return issues


def _cost(slots: Slots) -> Cost:
    passes = tuple(int(slots["astra", repeat].outcome == "pass") for repeat in REPEATS)
    return (*passes, int(sum(passes) >= 2))


def _balanced(pools: list[list[tuple[str, Cost]]]) -> tuple[str, ...] | None:
    """Find the first feasible set by ID, without optimizing either model's score.

    Within a domain, equal Astra pass patterns are interchangeable. Only the
    first eight of each pattern can matter. Memoize equivalent selections by
    remaining pass budgets, pruning when even the cheapest suffix would fail.
    """
    bounded: list[list[tuple[str, Cost]]] = []
    for pool in pools:
        counts: Counter[Cost] = Counter()
        options: list[tuple[str, Cost]] = []
        for task_id, cost in pool:
            if counts[cost] < PER_DOMAIN:
                options.append((task_id, cost))
                counts[cost] += 1
        bounded.append(options)

    @cache
    def minimum(domain: int, start: int, needed: int) -> Cost:
        # Component-wise lower bounds and a joint bound on the total cost.
        if domain == len(bounded):
            return (0,) * 5
        future = minimum(domain + 1, 0, PER_DOMAIN)
        costs = [(*cost, sum(cost)) for _, cost in bounded[domain][start:]]
        return tuple(rest + sum(sorted(row[i] for row in costs)[:needed]) for i, rest in enumerate(future))

    @cache
    def choose(domain: int, start: int, needed: int, budget: Cost) -> tuple[str, ...] | None:
        if domain == len(bounded):
            return ()
        if not needed:
            return choose(domain + 1, 0, PER_DOMAIN, budget)
        if any(a < b for a, b in zip((*budget, sum(budget)), minimum(domain, start, needed), strict=True)):
            return None
        seen: set[Cost] = set()
        pool = bounded[domain]
        for i in range(start, len(pool) - needed + 1):
            task_id, cost = pool[i]
            if cost in seen:
                continue
            seen.add(cost)
            left = tuple(a - b for a, b in zip(budget, cost, strict=True))
            if min(left) >= 0:
                rest = choose(domain, i + 1, needed - 1, left)
                if rest is not None:
                    return (task_id, *rest)
        return None

    return choose(0, 0, PER_DOMAIN, (ASTRA_LIMIT,) * 4)


def possible_panel(candidates: Mapping[str, str], trials: Iterable[Trial]) -> list[str]:
    """Bound known passes for scheduling only. Never credit a missing trial as a miss.

    The order is the runner's deterministic preference among compatible candidates.
    Each repeat and the majority count can only increase as evidence arrives. An
    impossible panel cannot be rescued by running any remaining slots in this pool.
    """
    slots = _index(candidates, trials)
    pools: dict[str, list[tuple[str, Cost]]] = {d: [] for d in DOMAINS}
    for task_id, domain in candidates.items():
        rows = slots[task_id]
        if any(not _measured(t, rows) for t in rows.values()):
            continue
        if len(rows) == len(MODELS) * len(REPEATS) and all(t.outcome == "pass" for t in rows.values()):
            continue
        passes = tuple(int(("astra", r) in rows and rows["astra", r].outcome == "pass") for r in REPEATS)
        pools[domain].append((task_id, (*passes, int(sum(passes) >= 2))))
    if any(len(pool) < PER_DOMAIN for pool in pools.values()):
        return []
    return list(_balanced(list(pools.values())) or ())


def _majority_interval(passed: int, count: int) -> list[float]:
    """Wilson interval using tasks as units, keeping each task's repeats together."""
    z = statistics.NormalDist().inv_cdf(0.975)
    center = passed + z**2 / 2
    half = z * sqrt(passed * (1 - passed / count) + z**2 / 4)
    return [max(0.0, (center - half) / (count + z**2)), min(1.0, (center + half) / (count + z**2))]


def panel_statistics(
    candidates: Mapping[str, str],
    trials: Iterable[Trial],
    models: tuple[str, ...] = MODELS,
    *,
    report_gaps: bool = False,
) -> dict[str, Any]:
    """Report a fixed panel. Only audited replays may include unscored slots."""
    allowed = _OUTCOMES | {"exhausted"}
    if report_gaps:
        allowed |= {"terminal", "schema"}
    if Counter(candidates.values()) != Counter(dict.fromkeys(DOMAINS, PER_DOMAIN)):
        raise ValueError("Expected a complete fixed panel")
    slots = _index(candidates, trials)
    if not models or not set(models) <= set(MODELS):
        raise ValueError("Expected a known baseline")
    for results in slots.values():
        for model in models:
            for repeat in REPEATS:
                t = results.get((model, repeat))
                if not t or not t.evidence.strip() or t.outcome not in allowed:
                    raise ValueError("Missing or unusable replay evidence")
                if t.outcome == "exhausted" and (model != "gemini" or "-FIND-" not in t.task_id):
                    raise ValueError("Invalid exhausted repeat")
    return _statistics(list(candidates), slots, models)


def _statistics(ids: list[str], slots: dict[str, Slots], models: tuple[str, ...] = MODELS) -> dict[str, Any]:
    if not ids:
        return {}
    result: dict[str, Any] = {}
    for model in models:
        rows = [[slots[task_id][model, r].outcome for r in REPEATS] for task_id in ids]
        repeat_counts = [Counter(column) for column in zip(*rows, strict=True)]
        repeats: list[dict[str, Any]] = []
        rates: list[float] = []
        for i, counts in zip(REPEATS, repeat_counts, strict=True):
            valid = sum(counts[k] for k in _OUTCOMES)
            rate = counts["pass"] / valid if valid else None
            if rate is not None:
                rates.append(rate)
            repeats.append(
                {
                    "repeat": i,
                    **{k: counts[k] for k in sorted(_OUTCOMES)},
                    "exhausted": counts["exhausted"],
                    **{k: counts[k] for k in ("terminal", "schema") if counts[k]},
                    "valid": valid,
                    "pass_rate": rate,
                }
            )
        passes = [row.count("pass") for row in rows if all(v in _OUTCOMES for v in row)]
        majority = sum(n >= 2 for n in passes)
        result[model] = {
            "tasks": len(ids),
            "repeats": repeats,
            "mean_pass_rate": statistics.mean(rates) if rates else None,
            "repeat_sample_variance": statistics.variance(rates) if len(rates) > 1 else None,
            "ever_passed": sum("pass" in row for row in rows),
            "majority_tasks": len(passes),
            "majority_passed": majority,
            "majority_pass_rate": majority / len(passes) if passes else None,
            "majority_wilson_95": _majority_interval(majority, len(passes)) if passes else None,
            "all_repeats_passed": passes.count(len(REPEATS)),
        }
    return result


def select(candidates: Mapping[str, str], trials: Iterable[Trial], *, diverse: bool = False) -> dict[str, Any]:
    """Return an auditable report. Never return a partial set as a finished suite."""
    slots = _index(candidates, trials)
    unscored: dict[str, dict[str, str]] = {}
    rejected: dict[str, str] = {}
    eligible: list[str] = []
    pools: dict[str, list[tuple[str, Cost]]] = {name: [] for name in DOMAINS}
    for task_id in sorted(candidates):
        task = slots[task_id]
        if issues := _issues(task):
            unscored[task_id] = issues
        elif all(t.outcome == "pass" for t in task.values()):
            rejected[task_id] = "both_models_passed_all_repeats"
        elif diverse and all(task["astra", r].outcome == "pass" for r in REPEATS):
            rejected[task_id] = "astra_passed_all_repeats"
        else:
            eligible.append(task_id)
            pools[candidates[task_id]].append((task_id, _cost(task)))

    counts = {
        domain: len({workflow_diversity.family(key) for key, _ in pool}) if diverse else len(pool)
        for domain, pool in pools.items()
    }
    needed = {domain: max(0, PER_DOMAIN - count) for domain, count in counts.items()}
    quotas_met = not any(needed.values())
    selected: list[str] = []
    if quotas_met:
        options = list(pools.values())
        selected = list(
            (workflow_diversity.choose(options, PER_DOMAIN, ASTRA_LIMIT) if diverse else _balanced(options)) or ()
        )
    return {
        "protocol": "argabench-v2-workflows/1" if diverse else "argabench-v2-selection/3",
        "complete": bool(selected),
        "selected": selected,
        "needed": needed,
        "blocked_by_cap": quotas_met and not selected,
        "eligible": eligible,
        "rejected": rejected,
        "unscored": unscored,
        "criteria": {
            "per_domain": PER_DOMAIN,
            "astra_max_per_repeat_and_majority": ASTRA_LIMIT,
            "discovery_gemini_exhaustion_requires_astra_miss": True,
            "discovery_astra_misses_require_clean_completion": True,
            **({"per_family_per_domain": 1, "require_astra_miss": True} if diverse else {}),
        },
        "statistics": _statistics(selected, slots),
        "screening_statistics": _statistics(sorted(set(candidates) - set(unscored)), slots),
        "interpretation": "Calibration only. Rates and intervals are descriptive, conditional on task selection.",
        "candidates": dict(sorted(candidates.items())),
        "trials": [asdict(task[slot]) for _, task in sorted(slots.items()) for slot in sorted(task)],
    }
