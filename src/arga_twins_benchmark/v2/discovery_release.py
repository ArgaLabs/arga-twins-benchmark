"""Publish the audited discovery panel and reopen it without calibration data."""

from __future__ import annotations

from collections import Counter
from typing import Any

from .cases import ROOT, digest, scenario
from .discovery import make_discovery
from .discovery_snapshot import snapshot
from .selection import ASTRA_LIMIT, DOMAINS, PER_DOMAIN, REPEATS
from .study import Fixture, read

_PROTOCOL = "argabench-v2-discovery/1"
_SIZE = len(DOMAINS) * PER_DOMAIN
_NAMES = {
    "it_support": "IT support",
    "crm_outreach": "CRM outreach",
    "marketing": "Marketing",
    "developer": "Developer work",
    "ecommerce": "E-commerce",
}


def _panel(ids: list[str], fixtures: list[Fixture]) -> list[Fixture]:
    index: dict[str, Fixture] = {}
    for f in fixtures:
        c = f.case
        if not c.discovery or c.domain not in DOMAINS or type(c.number) is not int or not 1 <= c.number <= 999:
            raise ValueError("Invalid discovery fixture")
        if c.id in index:
            raise ValueError("Duplicate discovery fixture")
        index[c.id] = f
    if len(ids) != _SIZE or any(type(k) is not str or k not in index for k in ids) or len(set(ids)) != _SIZE:
        raise ValueError("Expected forty distinct known discovery tasks")
    panel = [index[k] for k in ids]
    if Counter(f.case.domain for f in panel) != dict.fromkeys(DOMAINS, PER_DOMAIN):
        raise ValueError("Expected eight discovery tasks in each domain")
    return sorted(panel, key=lambda f: (DOMAINS.index(f.case.domain), f.case.number))


def _entry(f: Fixture) -> dict[str, str]:
    # Never open a path supplied by the manifest. Bind the runner's fixture,
    # the frozen scenario on disk and the current business brief to one identity.
    c = make_discovery(f.case.domain, f.case.number)
    path = ROOT / "discovery" / "scenarios" / f"{c.id}.json"
    if f.case != c or f.path != path or not path.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("Discovery fixture identity or path changed")
    try:
        payload = read(path)
    except (OSError, ValueError):
        raise ValueError("Missing or unreadable frozen discovery scenario") from None
    if payload != scenario(c) or payload["description"] != c.prompt:
        raise ValueError("Frozen discovery scenario or prompt changed")
    # Scenario tags contain the digest itself and are outside the hashed content.
    sha = digest({k: v for k, v in payload.items() if k != "tags"})
    if f.sha != sha or payload["tags"].count("content-sha256:" + sha) != 1:
        raise ValueError("Discovery fixture hash changed")
    return {
        "id": c.id,
        "domain": c.domain,
        "title": c.title,
        "prompt": c.prompt,
        "scenario": path.relative_to(ROOT).as_posix(),
        "sha256": sha,
    }


def _manifest(panel: list[Fixture]) -> dict[str, Any]:
    body = {"protocol": _PROTOCOL, "tasks": [_entry(f) for f in panel]}
    return {**body, "sha256": digest(body)}


def load_panel(manifest: dict[str, Any], fixtures: list[Fixture]) -> list[Fixture]:
    """Validate a fixed release against the local pool without choosing replacements."""
    if type(manifest) is not dict or type(manifest.get("tasks")) is not list:
        raise ValueError("Invalid discovery task list")
    rows: list[dict[str, Any]] = manifest["tasks"]
    if any(type(row) is not dict or type(row.get("id")) is not str for row in rows):
        raise ValueError("Invalid discovery task entry")
    panel = _panel([row["id"] for row in rows], fixtures)
    if manifest != _manifest(panel):
        raise ValueError("Discovery release differs from the frozen panel")
    return panel


def shortlist(summary: dict[str, Any], fixtures: list[Fixture]) -> tuple[dict[str, Any], str]:
    """Freeze the Astra-only calibration without implying a finished joint screen."""
    from .selection import Trial, panel_statistics

    audit = snapshot(summary)
    panel = _panel([f.case.id for f in fixtures], fixtures)
    candidates = {f.case.id: f.case.domain for f in panel}
    if len({f.case.prompt for f in panel}) != _SIZE:
        raise ValueError("Expected distinct business briefs")
    grades: dict[str, list[str]] = {}
    for key, domain in candidates.items():
        case = audit["cases"].get(key, {})
        row = case.get("grades", {}).get("astra", [])
        if (
            case.get("domain") != domain
            or len(row) != len(REPEATS)
            or case.get("screen_only")
            or not set(row) <= {"pass", "fail", "unsafe"}
            or not set(row).intersection({"fail", "unsafe"})
        ):
            raise ValueError("Missing clean Astra observations or no business miss")
        grades[key] = row
    trials = [Trial(**t) for t in summary["trials"] if t["task_id"] in candidates and t["model"] == "astra"]
    scores = panel_statistics(candidates, trials, ("astra",))["astra"]
    if scores["majority_passed"] > ASTRA_LIMIT or any(r["pass"] > ASTRA_LIMIT for r in scores["repeats"]):
        raise ValueError("Astra threshold exceeded")
    manifest = _manifest(panel)
    counts = ", ".join(f"{r['pass']}/40" for r in scores["repeats"])
    lines = [
        "# ArgaBench v2 · Astra shortlist",
        "",
        "This is an Astra-only calibration. The separate joint audit governs the final release. "
        "The [manifest](shortlist.json) contains exact prompts, fixture paths and hashes for the runner. "
        "Only the brief and provider interface go to the model.",
        "",
        f"Astra 6.3 passed {counts} on successive repeats and {scores['majority_passed']}/40 by majority. "
        "The pilot followed up initial misses. The first repeat is therefore especially sensitive to selection. "
        "All misses finished without rejected tool operations.",
        "",
    ]
    for domain in DOMAINS:
        lines.extend([f"## {_NAMES[domain]}", ""])
        for item in manifest["tasks"]:
            if item["domain"] != domain:
                continue
            key = item["id"]
            lines.extend(
                [
                    f"### [{key}]({item['scenario']}) · {item['title']}",
                    "",
                    item["prompt"],
                    "",
                    "Astra outcomes were " + ", ".join(grades[key]) + ".",
                    "",
                ]
            )
    return {
        "protocol": "argabench-v2-astra-shortlist/1",
        "manifest": manifest,
        "astra": scores,
        "grades": grades,
    }, "\n".join(lines)


def release(summary: dict[str, Any], fixtures: list[Fixture]) -> tuple[dict[str, Any], str]:
    """Recompute selection from audited slots. Export business briefs only."""
    if summary.get("complete") is not True:
        raise ValueError("Discovery selection is incomplete")
    audit = snapshot(summary)
    if not audit["complete"] or audit["counts"]["selected"] != _SIZE:
        raise ValueError("Discovery selection is incomplete")
    selected = {k: row for k, row in audit["cases"].items() if row["status"] == "selected"}
    panel = _panel(list(selected), fixtures)
    if any(selected[f.case.id]["domain"] != f.case.domain for f in panel):
        raise ValueError("Discovery selection domain changed")
    scores = audit["selected_statistics"]["astra"]
    if (
        len(scores["repeats"]) != len(REPEATS)
        or any(row["valid"] != _SIZE or row["pass"] > ASTRA_LIMIT for row in scores["repeats"])
        or scores["majority_tasks"] != _SIZE
        or scores["majority_passed"] > ASTRA_LIMIT
    ):
        raise ValueError("Discovery selection does not meet the coverage and pass limits")

    manifest = _manifest(panel)
    lines = [
        "# ArgaBench v2 selected tasks",
        "",
        "These 40 tasks share a business date of 15 December 2026. The task labels are for administrators. "
        "Use the exact prompts in [suite.json](suite.json) for evaluation.",
        "",
    ]
    for domain in DOMAINS:
        lines.extend([f"## {_NAMES[domain]}", ""])
        for task in manifest["tasks"]:
            if task["domain"] == domain:
                heading = f"### [{task['id']}]({task['scenario']}) · {task['title']}"
                brief = task["prompt"].removeprefix(f"{task['title']} · 15 December 2026. ")
                lines.extend([heading, "", brief, ""])
    return manifest, "\n".join(lines)
