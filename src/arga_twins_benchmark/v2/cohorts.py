"""Annual peer totals for all original postings and reversals in the warehouse."""

from __future__ import annotations

from datetime import timedelta
from functools import lru_cache
from typing import Any

# Share the in-package digest iterator with the journal to keep both
# projections aligned without materializing the complete set of rows.
from .history import _DAYS, _REGIONS, _START, _SUBJECTS, _postings, workstreams  # pyright: ignore[reportPrivateUsage]

COHORT_SQL = """
SELECT extract(year FROM occurred_on)::int AS year,
       region COLLATE "C" AS region, workstream COLLATE "C" AS workstream,
       sum(units) AS net,
       count(*) FILTER (WHERE units < 0) AS reversals,
       count(*) FILTER (WHERE units > 0) AS originals
FROM public.history
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3
""".strip()

_POSTING_YEAR = tuple((_START + timedelta(days=i)).year for i in range(_DAYS))
_YEARS = sorted(set(_POSTING_YEAR))


@lru_cache(maxsize=32, typed=True)
def cohorts(domain: str, seed: int) -> list[dict[str, Any]]:
    """Project COHORT_SQL from digest bytes. Treat the shared result as read-only."""
    streams = workstreams(domain)
    size = len(streams)
    # Each counter holds [net, reversals, originals]. Materialize only the
    # counters, never the journal's millions of rows or narrative fields.
    groups = {region: {y: [[0, 0, 0] for _ in streams] for y in _YEARS} for region in _REGIONS}
    for subject in range(1, _SUBJECTS + 1):
        region_totals = groups[_REGIONS[subject % len(_REGIONS)]]
        for _, digest, day, units, correction_day in _postings(domain, seed, subject):
            stream = digest[5] % size
            original = region_totals[_POSTING_YEAR[day]][stream]
            original[0] += units
            original[2] += 1
            if correction_day is not None:
                # A reversal of December activity can post in January.
                reversal = region_totals[_POSTING_YEAR[correction_day]][stream]
                reversal[0] -= units
                reversal[1] += 1

    result: list[dict[str, Any]] = []
    for year in _YEARS:
        for region in sorted(groups):
            for stream, (net, reversals, originals) in sorted(zip(streams, groups[region][year], strict=True)):
                if originals or reversals:
                    result.append(
                        {
                            "year": year,
                            "region": region,
                            "workstream": stream,
                            "net": net,
                            "reversals": reversals,
                            "originals": originals,
                        }
                    )
    return result
