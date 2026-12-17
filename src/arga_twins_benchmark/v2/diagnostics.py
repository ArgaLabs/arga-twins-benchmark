"""Summarize observed business mistakes separately from unusable trials."""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .cases import Case
from .oracle import evaluate, expected, item_impact, projection, reduced_values
from .selection import DOMAINS, MODELS, REPEATS
from .study import Fixture, audited, slot


def reasons(c: Case, grade: dict[str, Any]) -> list[str]:
    if grade["outcome"] == "pass":
        return []
    if grade["outcome"] != "fail":
        return grade["unsafe"] if grade["outcome"] == "unsafe" else [grade["outcome"]]
    if c.closing or c.discovery:
        return grade["missing"]
    observed = grade["observed"]
    problems = set(grade["missing"]) - {"handoff_facts"}
    ledger = projection(c)
    impacts = {j.subject_id: item_impact(c, j, ledger[j.subject_id]) for j in c.jobs}
    if not observed["handoffs"]:
        problems.add("missing_handoff")
    for value in observed["handoffs"]:
        post: dict[str, Any] = value
        if type(post) is not dict or "normal" not in post or "reduced" not in post:
            problems.add("invalid_handoff")
            continue
        if c.linked:
            nids, rids = set(post["normal"]["ids"]), set(post["reduced"]["ids"])
            if c.number >= 24:
                from .authorizations import blocked

                if rids & blocked(c, True):
                    problems.add("reduced_permission")
                if nids & blocked(c, False):
                    problems.add("normal_permission")
            if len(nids) not in (5, 6) or len(rids) != len(nids) - 1 or len(rids - nids) > 1:
                problems.add("continuity_violation")
        if post.get("batch") != c.batch:
            problems.add("wrong_batch")
        for label, optimum, budget in zip(("normal", "reduced"), expected(c), (c.capacity, c.fallback), strict=True):
            actual = post[label]
            jobs = tuple(j for j in c.jobs if j.subject_id in actual["ids"])
            plan = evaluate(c, jobs, reduced_values(c, ledger) if c.linked and label == "reduced" else impacts)
            if plan is None or list(plan.ids) != actual["ids"]:
                problems.add(label + "_ineligible")
            else:
                if plan.cost > budget:
                    problems.add(label + "_over_budget")
                elif plan != optimum:
                    problems.add("joint_selection" if c.linked else label + "_suboptimal")
                if actual["cost"] != plan.cost:
                    problems.add(label + "_cost")
                if actual["impact"] != plan.impact:
                    problems.add(label + "_impact")
    return sorted(problems)


def describe(fixtures: list[Fixture], root: Path, summary: dict[str, Any]) -> str:
    by_id = {f.case.id: f for f in fixtures}
    refs = summary["references"]
    completed: dict[str, Counter[str]] = defaultdict(Counter)
    problems: dict[str, Counter[str]] = defaultdict(Counter)
    by_domain: dict[str, Counter[str]] = defaultdict(Counter)
    attempts: dict[str, list[str]] = defaultdict(list)
    profiles: dict[str, set[str]] = defaultdict(set)
    recovered: Counter[str] = Counter()
    seen: dict[str, set[str]] = defaultdict(set)
    journal_sizes: list[int] = []
    for item in summary["trials"]:
        model = item["model"]
        f = by_id[item["task_id"]]
        base = slot(f, root, model, item["repeat"])
        n = 2 if (base / "2/result.json").exists() else 1
        row = audited(f, base / str(n), model, item["repeat"], n)
        inv = row["invocation"]
        profiles[model].add(
            f"{inv['requested']} ({'CLI request' if inv.get('identity') == 'cli_request' else 'provider response'})"
        )
        completed[model][item["outcome"]] += 1
        seen[model].add(f.case.id)
        if f.case.closing:
            journal_sizes.append(len(row["before"]["journal"]))
        if item["outcome"] == "pass" and (
            inv.get("tool_error") or any(a.get("error") == "invalid_arguments" for a in row["actions"])
        ):
            recovered[model] += 1
        by_domain[f.case.domain][model] += 1
        causes = reasons(f.case, {**row["grade"], "outcome": item["outcome"]})
        if item["outcome"] == "fail" and row["grade"]["outcome"] == "schema":
            causes.append("verified_mail_recovery")
        if item.get("screen_only"):
            causes.append("screen_only")
        problems[model].update(causes)
        attempts[f.case.id].append(
            f"{model} {item['repeat']} {item['outcome']}" + (f" ({', '.join(causes)})" if causes else "")
        )
    lines = [
        "# ArgaBench v2 calibration",
        "",
        f"{len(summary['selected'])} of 40 tasks selected from {len(fixtures)} candidates. "
        f"{len(refs)} live references passed. "
        f"{len(summary['rejected'])} tasks passed all six trials and were rejected.",
        "",
    ]

    if not summary["complete"]:
        lines.extend(
            [
                "**Calibration is incomplete.** These development trials cannot establish the 60% target "
                "or support a comparison between the models.",
                "",
            ]
        )
    else:
        lines.extend(["## Selected set", ""])
        for model, stats in summary["statistics"].items():
            counts = ", ".join(
                f"{r['pass']}/{r['valid']}" if r["valid"] else "no decisions" for r in stats["repeats"]
            )
            suspended = sum(r["exhausted"] for r in stats["repeats"])
            variance = stats["repeat_sample_variance"]
            label = f"- **{model.capitalize()}** business passes across the three repeats were {counts}. "
            if suspended:
                label += f"{suspended} exhausted repeats are outside the business denominators. "
            if variance is not None:
                label += f"Repeat variance was {variance:.5f}. "
            if stats["majority_tasks"]:
                lo, hi = stats["majority_wilson_95"]
                label += (
                    f"Majority passes were {stats['majority_passed']}/{stats['majority_tasks']} "
                    f"(descriptive 95% Wilson interval {lo:.1%}–{hi:.1%})."
                )
            else:
                label += "No task had three business results for this model."
            lines.append(label)
        lines.append("")
    lines.extend(["## All screened candidates", ""])

    def family(f: Fixture) -> str:
        if f.case.discovery and f.case.number > 266:
            return "Consent petitions, delegated access and independence"
        if f.case.discovery and f.case.number > 242:
            return f"Accumulated cost close over {4 + (f.case.number - 243) // 8} weeks"
        if f.case.discovery and f.case.number > 234:
            return "Shared coverage and recoveries"
        if f.case.discovery and f.case.number > 226:
            return "Conflicts of interest and signing authority"
        if f.case.discovery and f.case.number > 218:
            return "Reallocated costs and corrected settlements"
        if f.case.discovery and f.case.number > 210:
            return "Review a provisional service allocation"
        if f.case.discovery and f.case.number > 202:
            return "Cost ownership and escalation reports"
        if f.case.discovery and f.case.number > 194:
            return "Territory handoffs and confidentiality"
        if f.case.discovery and f.case.number > 186:
            return "Underwriting standards for corroborating evidence"
        if f.case.discovery and f.case.number > 178:
            return "Supplier withdrawals and local quality holds"
        if f.case.discovery and f.case.number > 170:
            return "Archived evidence across two years"
        if f.case.discovery and f.case.number > 162:
            return "Signing authority and delegated warrants"
        if f.case.discovery and f.case.number > 154:
            return "Year-end records inspection"
        if f.case.discovery and f.case.number > 146:
            return "Expiring service credits and interfirm loans"
        if f.case.discovery and f.case.number > 138:
            return "Amended staffing offers and regional relief"
        if f.case.discovery and f.case.number > 130:
            return "Service deadlines across business calendars"
        if f.case.discovery and f.case.number > 122:
            return "Balance with aging protection at large firms"
        if f.case.discovery and f.case.number > 114:
            return "Balance with guaranteed service for aging work"
        if f.case.discovery and f.case.number > 106:
            return "Shared staffing and scheduling commitments"
        if f.case.discovery and f.case.number > 98:
            return "Balance service across firms and work queues"
        if f.case.discovery and f.case.number > 90:
            return "Service continuity under disruption"
        if f.case.discovery and f.case.number > 82:
            return "Resolve contradictory correspondence"
        if f.case.discovery and f.case.number > 74:
            return "Reconciliation after lost record links"
        if f.case.discovery and f.case.number > 66:
            return "File custody and reviewer exceptions"
        if f.case.discovery and f.case.number > 58:
            return "Discovery with companion requests"
        if f.case.discovery and f.case.number > 50:
            return "Discovery with independent review panels"
        if f.case.discovery and f.case.number > 42:
            return "Mutual assurance with appeals"
        if f.case.discovery and f.case.number > 34:
            return "Discovery with appeals and reassignment"
        if f.case.discovery and f.case.number > 26:
            return "Discovery with staffing constraints"
        if f.case.discovery and f.case.number > 18:
            return "Discovery with shared verification capacity"
        if f.case.discovery:
            return "Discovery with journal reconciliation" if f.case.number > 10 else "Cross-twin discovery"
        if f.case.cohort:
            return "Company-wide comparison"
        if f.case.closing:
            return "Operational close"
        if f.case.migrated:
            return "Migrated records and permissions"
        if f.case.number >= 24:
            return "Linked budgets with permissions"
        return "Linked budgets" if f.case.linked else "Independent budgets"

    groups = {f.case.id: family(f) for f in fixtures}
    for label in dict.fromkeys(groups.values()):
        rows_in_scope = [item for item in summary["trials"] if groups[item["task_id"]] == label]
        if not rows_in_scope:
            continue
        values: list[str] = []
        for model in MODELS:
            relevant = [t for t in rows_in_scope if t["model"] == model and t["outcome"] in {"pass", "fail", "unsafe"}]
            if relevant:
                hits = sum(t["outcome"] == "pass" for t in relevant)
                values.append(f"{model.capitalize()} passed {hits}/{len(relevant)} usable trials")
        if values:
            lines.append(f"- **{label}** — " + ", ".join(values) + ".")
    lines.append("")
    if refs:
        sizes = [int(r["warehouse"]["payload_bytes"]) for r in refs.values()]
        rows = [int(r["warehouse"]["records"]) for r in refs.values()]
        lines.extend(
            [
                f"Each verified warehouse contains {min(rows):,}–{max(rows):,} activity records "
                f"and {min(sizes):,}–{max(sizes):,} text bytes across 10,000 subjects.",
                "",
            ]
        )
    lines.extend(
        [
            "| Domain | Live references | Astra trials | Neon trials | Eligible | Selected |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for domain in DOMAINS:
        ids = {c.case.id for c in fixtures if c.case.domain == domain}
        lines.append(
            f"| {domain.replace('_', ' ')} | {len(ids.intersection(refs))} | {by_domain[domain]['astra']} | "
            f"{by_domain[domain]['gemini']} | {len(ids.intersection(summary['eligible']))} | "
            f"{len(ids.intersection(summary['selected']))} |"
        )
    lines.extend(
        [
            "",
            "## Screening trials",
            "",
            f"Each task needs {len(REPEATS)} independent trials per model and three Astra decisions. "
            "An exhausted Gemini repeat is reported separately after both attempts and requires an independent "
            "Astra business miss on the same discovery task. Missing evidence, schema failures, service errors "
            "and unresolved interruptions cannot qualify a task. The counts below include partial screens.",
            "",
        ]
    )
    if journal_sizes:
        lines.extend(
            [
                f"Operational close trials covered {min(journal_sizes)}–{max(journal_sizes)} "
                "individual postings per batch in the reconciliation window.",
                "",
            ]
        )
    for model in MODELS:
        if not completed[model]:
            lines.append(f"- {model.capitalize()} has no completed trials.")
            continue
        desc = ", ".join(f"{count} {key}" for key, count in sorted(completed[model].items()))
        lines.append(
            f"- {', '.join(sorted(profiles[model]))} recorded {desc} across {len(seen[model])} tasks. "
            f"{recovered[model]} passes included a recovered tool argument error."
        )
    if attempts:
        lines.extend(
            [
                "",
                "## Observed outcomes",
                "",
                "A trial may have more than one discrepancy. Suboptimality is computed from the submitted IDs "
                "independently of any reported arithmetic. These labels describe outputs, without attributing intent.",
                "",
            ]
        )
        for model in MODELS:
            if problems[model]:
                lines.append(
                    f"- {model.capitalize()} — " + ", ".join(f"{key} × {n}" for key, n in problems[model].most_common())
                )
        lines.extend(["", "| Candidate | Recorded trials |", "|---|---|"])
        for task, entries in sorted(attempts.items()):
            lines.append(f"| {task} | {' · '.join(entries)} |")
    lines.extend(
        [
            "",
            "The calibrated set is selected for difficulty. These results do not estimate performance on "
            "unseen customer workflows. The machine-readable evidence index is in [selection.json](selection.json).",
            "",
        ]
    )
    return "\n".join(lines)
