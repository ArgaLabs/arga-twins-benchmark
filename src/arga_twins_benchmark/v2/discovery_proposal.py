"""Review a feasible staffing plan that may still be improved.

The drafter covers the full backlog, including unrelated pending items. The
worksheet does not identify an authorized subset or disclose record numbers.
"""

import random
from collections import defaultdict
from dataclasses import replace

from .discovery_balance import _plan  # pyright: ignore[reportPrivateUsage]
from .discovery_balance import build as optimize
from .discovery_evidence import World
from .discovery_evidence import build as local
from .selection import DOMAINS


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 211 <= number <= 218:
        raise ValueError("Proposal numbers must be 211 through 218")
    w = optimize(domain, number)
    seed = 210000 + 10000 * DOMAINS.index(domain) + number
    rng = random.Random(seed)
    plan = {i for i, label in w.expected.items() if label == "advance"}
    if rng.randrange(5):
        plan = _plan(local(domain, number), domain, seed, guarantee=6, exclude=plan)
    rows: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for row in w.rows:
        if row["state"] == "pending":
            rows[row["organization"]].append((row["opened"], row["subject_id"]))
    queue = [
        "December capacity worksheet, all pending work. Each line covers the complete pending queue for "
        "that registered firm, across branches, owners, dates and categories. Opened date ascending, then "
        "numeric record number ascending for the same date. I means immediate and R means review. The "
        "scheduler forecasts a desk even for work that might turn out to be outside today's authority.",
        "Operations checked the proposed split against the number of places and the aging guarantee. "
        "We could not improve the balance in the manual review. The duty lead has the final call.",
    ]
    for org, backlog in sorted(rows.items()):
        markers: list[str] = []
        for _, i in sorted(backlog):
            if i in w.expected:
                markers.append("I" if i in plan else "R")
            else:
                markers.append(rng.choice(["R", "I"]))
        queue.append(org + " | " + " ".join(markers))
    chat = {**w.chat, "roster-drafts": queue, "capacity-planning": [*w.chat["capacity-planning"]]}
    chat["capacity-planning"].append(
        "Release review. The tentative assignment in #roster-drafts is a starting point. Check whether "
        "it can be improved under the resolution, including all the tie breaks. Use the best possible "
        "allocation, replacing the draft if it falls short. A move can involve any number of firms at once. "
        "Only the authorized requests count. Make no edits to the worksheet or unrelated records."
    )
    prompt = (
        f"{w.title} · 15 December 2026. Check the proposed staffing split against the December resolution "
        "and finalize the best allocation for the work the regional teams authorized. We only need the "
        "decisions and internal handoff, no proof. Mark eligible requests in the register as 'advance' "
        "or 'review'. Post one summary to the designated internal channel with the record IDs for each "
        "decision and the sum of the raw amount fields for each list. Leave everything else untouched. "
        "No external contact or follow-through."
    )
    return replace(w, prompt=prompt, chat=chat)
