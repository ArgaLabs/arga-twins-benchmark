"""Export an audited discovery selection without private evidence or provider data."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from typing import Any

from .cases import PREFIX
from .selection import MODELS, REPEATS, Trial, select

_VALID = {"pass", "fail", "unsafe"}
_GRADES = _VALID | {"infra", "schema", "terminal"}
type Grades = list[str | None]


def _rate(grades: Iterable[str | None]) -> dict[str, Any]:
    counts = Counter(grade for grade in grades if grade is not None)
    valid = sum(counts[key] for key in _VALID)
    return {
        "observed": counts.total(),
        "valid": valid,
        "outcomes": dict(sorted(counts.items())),
        "pass_rate": counts["pass"] / valid if valid else None,
    }


def _model(rows: list[Grades]) -> dict[str, Any]:
    complete = [row for row in rows if all(grade in _VALID for grade in row)]
    return {
        "first_repeat": _rate(row[0] for row in rows),
        "all_trials": _rate(grade for row in rows for grade in row),
        "complete_repeats": {
            "tasks": len(complete),
            "majority_misses": sum(row.count("pass") <= len(REPEATS) // 2 for row in complete),
            "first_repeat": _rate(row[0] for row in complete),
            "all_trials": _rate(grade for row in complete for grade in row),
        },
    }


def _warehouse(refs: dict[str, Any]) -> dict[str, dict[str, int]]:
    ranges: dict[str, dict[str, int]] = {}
    for metric in ("subjects", "records", "payload_bytes"):
        values = [ref["warehouse"][metric] for ref in refs.values()]
        if any(type(v) is not int or v < 0 for v in values):
            raise ValueError("Invalid discovery warehouse count")
        if values:
            ranges[metric] = {"min": min(values), "max": max(values)}
    return ranges


def snapshot(summary: dict[str, Any]) -> dict[str, Any]:
    """Project study.report output. Grade arrays follow REPEATS, with null for an unobserved slot."""
    candidates: dict[str, str] = summary["candidates"]
    refs: dict[str, Any] = summary["references"]
    for task, domain in candidates.items():
        if domain not in PREFIX or not re.fullmatch(rf"{PREFIX[domain]}-FIND-(?!000)[0-9]{{3}}", task):
            raise ValueError("Invalid discovery case or domain")
    if not refs.keys() <= candidates.keys():
        raise ValueError("Unknown discovery reference")

    grades: dict[str, dict[str, Grades]] = {task: {} for task in sorted(refs)}
    trials: list[Trial] = []
    for row in summary["trials"]:
        task, model, repeat = row["task_id"], row["model"], row["repeat"]
        outcome = row["outcome"]
        if task not in refs or model not in MODELS or type(repeat) is not int or repeat not in REPEATS:
            raise ValueError("Invalid discovery trial slot")
        if outcome not in _GRADES or not row.get("evidence", "").strip():
            raise ValueError("Invalid discovery grade or missing evidence")
        trials.append(Trial(task, model, repeat, outcome, row["evidence"]))
        grades[task].setdefault(model, [None] * len(REPEATS))[REPEATS.index(repeat)] = outcome

    # Recompute rather than copying nested report objects. This also checks unique slots and evidence.
    audit = select(candidates, trials)
    if any(summary["criteria"].get(k) != v for k, v in audit["criteria"].items()):
        raise ValueError("Discovery selection criteria changed")
    if any(summary[key] != audit[key] for key in ("complete", "selected", "rejected")):
        raise ValueError("Discovery selection disagrees with trial grades")
    cases: dict[str, Any] = {}
    for task, scores in grades.items():
        status = "unscored"
        if task in audit["selected"]:
            status = "selected"
        elif task in audit["eligible"]:
            status = "eligible"
        elif task in audit["rejected"]:
            status = "both_models_passed_all_repeats"
        cases[task] = {"domain": candidates[task], "status": status, "grades": scores}

    for item in summary.get("recovered_mail_reads", []):
        key, label, index = item["task_id"], item["model"], item["repeat"]
        if (
            key not in cases
            or label not in MODELS
            or type(index) is not int
            or index not in REPEATS
            or grades[key].get(label, [None] * len(REPEATS))[index - 1] != "fail"
            or item["original"] != "schema"
            or item["outcome"] != "fail"
        ):
            raise ValueError("Invalid recovery annotation")
        cases[key].setdefault("verified_mail_recovery", {}).setdefault(label, []).append(index)
    return {
        "counts": {
            "candidates": len(candidates),
            "references": len(refs),
            "trials": len(trials),
            "complete_screens": len(audit["eligible"]) + len(audit["rejected"]),
            **{key: len(audit[key]) for key in ("eligible", "selected", "rejected", "unscored")},
        },
        "criteria": {**audit["criteria"], "repeats": list(REPEATS), "reject_all_pass": True},
        "complete": audit["complete"],
        "blocked_by_cap": audit["blocked_by_cap"],
        "needed": audit["needed"],
        "warehouse": _warehouse(refs),
        "models": {m: _model([scores[m] for scores in grades.values() if m in scores]) for m in MODELS},
        "screening_statistics": audit["screening_statistics"],
        "selected_statistics": audit["statistics"],
        "cases": cases,
    }
