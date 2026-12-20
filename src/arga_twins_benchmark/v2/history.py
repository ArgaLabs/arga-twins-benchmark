"""Deterministic operational history for ArgaBench v2.

Each Supabase project expands the compact Scenario in PostgreSQL. The independent
Python projection gives verifiers signed events for one subject without a copy of
the warehouse. Corrections affect the day they were posted, including when the
original event falls outside a reporting window.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from hashlib import md5
from typing import Any

_START = date(2024, 1, 1)
_DAYS = (date(2026, 12, 14) - _START).days + 1
_SUBJECTS = 10_000

# Workstream, operational source, unit and explanation for a subsequent reversal.
_STREAMS = {
    "it_support": [
        (
            "Device logistics",
            "the service desk's signed handover forms",
            "laptop deliveries",
            "A courier scan was matched to a staging cage. The receiving office had yet to take custody.",
        ),
        (
            "Workspace moves",
            "the facilities move checklist",
            "workstation moves",
            "Facilities put this floor on hold after the desk numbers changed. The old seating plan was withdrawn.",
        ),
        (
            "License inventory",
            "the licensing team's allocation sheet",
            "license allocations",
            "The vendor included spare seats from the pooled agreement in a department assignment.",
        ),
        (
            "Conference rooms",
            "the audiovisual team's acceptance log",
            "room equipment checks",
            "The room coordinator found that the technician had signed the pre-installation sheet twice.",
        ),
        (
            "Printing",
            "the print fleet's maintenance journal",
            "printer service visits",
            "Dispatch closed a group of provisional appointments when the maintenance window moved.",
        ),
        (
            "Help desk",
            "the help desk's staff training register",
            "orientation sessions",
            "A training coordinator imported calendar invitations in place of the attendance register.",
        ),
    ],
    "crm_outreach": [
        (
            "Inbound",
            "the regional qualification queue",
            "qualified enquiries",
            "The events team matched the enquiries to existing opportunities under a different trading name.",
        ),
        (
            "Demo desk",
            "the solutions team's attendance records",
            "demo attendances",
            "The shared webinar room reported reconnects as separate visitors in its attendance extract.",
        ),
        (
            "Partner desk",
            "the channel registration register",
            "partner referrals",
            "Partner operations found a matching referral under the former reseller code after consolidation.",
        ),
        (
            "Expansion",
            "the customer growth desk's contact journal",
            "expansion conversations",
            "A regional transfer carried over the former team's conversations as fresh activity.",
        ),
        (
            "Renewals",
            "the commercial renewal calendar",
            "renewal reviews",
            "The account team confirmed these were tentative calendar slots that never took place.",
        ),
        (
            "Trial follow-up",
            "the evaluation team's conversion journal",
            "trial responses",
            "The trial system treated automated acknowledgements as replies from the evaluation team.",
        ),
    ],
    "marketing": [
        (
            "Webinars",
            "the live events attendance sheets",
            "live attendees",
            "The events producer found that the attendance export included the technical rehearsal.",
        ),
        (
            "Newsletters",
            "the editorial subscription ledger",
            "newsletter registrations",
            "An import of historic subscribers used the transfer date in place of the original registration date.",
        ),
        (
            "Events",
            "the regional events desk's check-in file",
            "booth visits",
            "The stand team identified staff badge scans in the visitor totals after the event closed.",
        ),
        (
            "Content",
            "the library's resource download report",
            "guide downloads",
            "A content migration had triggered a second download entry for each file moved to the library.",
        ),
        (
            "Syndication",
            "the distribution partner's placement log",
            "syndicated placements",
            "The publisher supplied a revised placement list excluding test pages on the partner portal.",
        ),
        (
            "Social",
            "the editorial team's daily channel digest",
            "referral visits",
            "The publisher withdrew a block of traffic attributed to the wrong regional campaign.",
        ),
    ],
    "developer": [
        (
            "Build farm",
            "the build coordinator's execution journal",
            "completed builds",
            "The scheduler included the unassigned jobs from a cancelled queue in the completion totals.",
        ),
        (
            "Release desk",
            "the package registry's shipping log",
            "published packages",
            "The registry reported mirror transfers as new versions of the same package.",
        ),
        (
            "Quality",
            "the regression team's acceptance report",
            "acceptance checks",
            "The test coordinator withdrew the results after identifying an outdated data fixture.",
        ),
        (
            "Code review",
            "the maintainers' review ledger",
            "completed reviews",
            "The migration replayed imported review decisions with the migration date as the closing date.",
        ),
        (
            "Documentation",
            "the publishing queue's change journal",
            "documentation revisions",
            "The publishing team traced these revisions to an index rebuild with no changes to the articles.",
        ),
        (
            "Issue triage",
            "the engineering intake board",
            "triaged issues",
            "The intake board counted tasks moved between teams as newly triaged issues.",
        ),
    ],
    "ecommerce": [
        (
            "Dispatch",
            "the loading dock handoff register",
            "parcel handoffs",
            "The carrier voided the manifest after a vehicle change and retained the cartons for the next pickup.",
        ),
        (
            "Receiving",
            "the warehouse receiving log",
            "cartons received",
            "The warehouse assigned a shared pallet to the wrong consignee before the receiving check.",
        ),
        (
            "Returns",
            "the returns desk's inspection journal",
            "returns inspected",
            "The inspection team withdrew a batch recorded against the original parcel instead of the return.",
        ),
        (
            "Exchanges",
            "the replacement order queue",
            "exchange orders",
            "Customer care confirmed that the replacement orders were estimates awaiting customer acceptance.",
        ),
        (
            "Collections",
            "the store's signed pickup receipts",
            "store collections",
            "The branch reported transfers to the pickup shelf as customer collections.",
        ),
        (
            "Packing",
            "the packing department's shift register",
            "packed orders",
            "The floor lead identified a second posting from a label reprint after the printer changeover.",
        ),
    ],
}


def _prefix(domain: str, seed: int) -> str:
    if domain not in _STREAMS or type(seed) is not int or not 0 <= seed < 2**63:
        raise ValueError("Expected a v2 domain and a nonnegative 63-bit integer seed")
    return f"{domain}:{seed}:"


def workstreams(domain: str) -> tuple[str, ...]:
    """Return the six workstreams in the same order as the seed's lookup table."""
    if domain not in _STREAMS:
        raise ValueError("Unknown v2 domain")
    return tuple(row[0] for row in _STREAMS[domain])


def _postings(domain: str, seed: int, subject_id: int) -> Iterator[tuple[int, bytes, int, int, int | None]]:
    """Generate original postings and the optional day of each linked reversal."""
    if type(subject_id) is not int or not 1 <= subject_id <= _SUBJECTS:
        raise ValueError("Subject id outside history")
    key = f"{_prefix(domain, seed)}{subject_id}".encode()
    count = 132 + md5(key, usedforsecurity=False).digest()[0] % 57
    for i in range(count):
        h = md5(key + f":{i}".encode(), usedforsecurity=False).digest()
        day = _DAYS * (256 * i + h[0]) // (256 * count)
        units = 1 + int.from_bytes(h[1:3], "big") % 120
        correction_day = day + 1 + h[4] % 21
        yield i, h, day, units, correction_day if h[3] < 35 and correction_day < _DAYS else None


def _journal(domain: str, seed: int, subject_id: int) -> tuple[list[tuple[date, int]], list[tuple[date, date, int]]]:
    """Return all posting dates and signed unit counts for a subject, oldest first."""
    events: list[tuple[date, int]] = []
    corrections: list[tuple[date, date, int]] = []
    for _, _, day, units, correction_day in _postings(domain, seed, subject_id):
        posted = _START + timedelta(days=day)
        events.append((posted, units))
        if correction_day is not None:
            corrected = _START + timedelta(days=correction_day)
            events.append((corrected, -units))
            corrections.append((posted, corrected, units))
    return sorted(events), sorted(corrections)


_REGIONS = ("North", "Central", "Coastal", "West", "Metro", "South", "East", "Highlands")
_GIVEN = (
    "Avery",
    "Kim",
    "Riley",
    "Parker",
    "Harper",
    "Robin",
    "Kai",
    "Shay",
    "Reese",
    "Sasha",
    "Devon",
    "Blair",
    "Casey",
    "Jules",
    "Lee",
    "Sage",
)
_FAMILY = (
    "Lopez",
    "Shah",
    "Taylor",
    "Bennett",
    "Okafor",
    "Ahmed",
    "Chan",
    "Park",
    "Patel",
    "Nguyen",
    "Baker",
    "Rossi",
    "Chen",
    "Ibrahim",
    "Sato",
    "Diaz",
)


def journal(domain: str, seed: int, subject_id: int) -> list[dict[str, Any]]:
    """Project JOURNAL_SQL for one subject, preserving same-day events and reversal IDs."""
    streams = workstreams(domain)
    result: list[dict[str, Any]] = []
    for i, h, day, units, correction_day in _postings(domain, seed, subject_id):
        original = subject_id * 1000 + 2 * i
        for c, posted in enumerate((day, correction_day)):
            if posted is None:
                continue
            result.append(
                {
                    "subject_id": subject_id,
                    "event_id": original + c,
                    "occurred_on": (_START + timedelta(days=posted)).isoformat(),
                    "units": -units if c else units,
                    "reverses_event_id": original if c else None,
                    "workstream": streams[h[5] % len(streams)],
                    "region": _REGIONS[subject_id % len(_REGIONS)],
                    "operator_name": f"{_GIVEN[h[6 + c] % 16]} {_FAMILY[h[8 + c] % 16]}",
                }
            )
    return sorted(result, key=lambda row: (row["occurred_on"], row["event_id"]))


JOURNAL_SQL = """
SELECT subject_id, event_id, occurred_on, units, reverses_event_id, workstream, region, operator_name
FROM public.history
WHERE subject_id = ANY(string_to_array($1, ',')::int[])
  AND occurred_on BETWEEN $2::date AND $3::date
ORDER BY subject_id, occurred_on, event_id
""".strip()


def handling_notes(domain: str, seed: int, subject_id: int) -> dict[int, str]:
    """Independently project the original filing note by journal event."""
    notes = (
        "A second copy came from the local office with the same reference and was kept with the source file.",
        "The supervisor attached the sign-off from the earlier shift when the weekly handover folder was closed.",
        "The export arrived after the regional cutoff, so the local desk added the item to the next summary.",
        "The reporting desk kept the original posting date when it moved the record to the current ledger.",
        "The desk confirmed the reference with the submitting team after a discrepancy in the location code.",
        "The coordinator matched the figure to the signed sheet before closing the open item in the shared queue.",
        "The source team kept the detailed breakdown in its monthly folder and sent the totals to the area lead.",
        "The first copy lacked a signature. The area lead supplied the signed copy before the reporting deadline.",
    )
    return {subject_id * 1000 + 2 * i: notes[h[13] % 8] for i, h, *_ in _postings(domain, seed, subject_id)}


def history_events(domain: str, seed: int, subject_id: int) -> list[tuple[date, int]]:
    return _journal(domain, seed, subject_id)[0]


def reversals(domain: str, seed: int, subject_id: int) -> list[tuple[date, date, int]]:
    """Original date, correction date and positive size of each reversed posting."""
    return _journal(domain, seed, subject_id)[1]


def history_sql(domain: str, seed: int) -> list[str]:
    """Return a compact, self-contained seed. Each list item includes its SQL terminator."""
    prefix = _prefix(domain, seed)
    streams = _STREAMS[domain]
    values = ",\n".join(
        "(" + str(i) + ", " + ", ".join("'" + v.replace("'", "''") + "'" for v in row) + ")"
        for i, row in enumerate(streams)
    )

    # The immutable history is recreated on every reset. UNLOGGED avoids a
    # second GiB of write-ahead log. A crash truncates this table, so check
    # AUDIT_SQL before and after each attempt and invalidate missing history.
    # OFFSET 0 keeps the planner from inlining the expensive digest once per
    # projected field. Hashing stable identifiers avoids dependence on row order,
    # process-local random generators, database locale or a server's current date.
    return [
        f"""
CREATE UNLOGGED TABLE public.history AS
WITH subjects AS (
    SELECT subject_id, '{prefix}' || subject_id AS key,
           132 + get_byte(decode(md5('{prefix}' || subject_id),'hex'),0) % 57 AS n,
           (ARRAY['North','Central','Coastal','West','Metro','South','East','Highlands'])[1+subject_id%8] AS region
    FROM generate_series(1,{_SUBJECTS}) AS s(subject_id)
    OFFSET 0
), batches AS (
    SELECT subject_id, region, n, i, decode(md5(key || ':' || i),'hex') AS h
    FROM subjects CROSS JOIN LATERAL generate_series(0,n-1) AS b(i)
    OFFSET 0
), activity AS (
    SELECT subject_id, region, h, (subject_id * 1000 + 2*i)::bigint AS id,
           ({_DAYS} * (256*i + get_byte(h,0))) / (256*n) AS day,
           1 + (256*get_byte(h,1) + get_byte(h,2)) % 120 AS qty,
           1 + get_byte(h,4)%21 AS lag_days
    FROM batches
    OFFSET 0
), streams (s, workstream, source, measure, reason) AS (
    VALUES {values}
), postings AS (
    SELECT subject_id, region, id, c, qty, lag_days, workstream, source, measure, reason,
           DATE '{_START}' + day + c*lag_days AS occurred_on,
           (ARRAY['Avery','Kim','Riley','Parker','Harper','Robin','Kai','Shay',
                  'Reese','Sasha','Devon','Blair','Casey','Jules','Lee','Sage'])[1+get_byte(h,6+c)%16] ||
           ' ' || (ARRAY['Lopez','Shah','Taylor','Bennett','Okafor','Ahmed','Chan','Park',
                         'Patel','Nguyen','Baker','Rossi','Chen','Ibrahim','Sato','Diaz'])[1+get_byte(h,8+c)%16]
              AS operator_name,
           upper(left(workstream,3)) || '-' || id || '-' || upper(encode(substring(h,11,4),'hex')) AS reference,
           (ARRAY['before opening','after the morning handover','at the midday close','before the evening changeover',
                  'as the afternoon shift ended','during the late shift','at closing time','on the overnight shift'])
                [1+get_byte(h,10+c)%8] AS shift,
           (ARRAY['the front office','the planning team','the area coordinator','the reporting desk',
                  'the field team','the local supervisor','the scheduling team','the operations desk'])
                [1+get_byte(h,12)%8] AS reviewer,
           (ARRAY[
             'A second copy came from the local office with the same reference and was kept with the source file.',
             'The supervisor attached the sign-off from the earlier shift when the weekly handover folder was closed.',
             'The export arrived after the regional cutoff, so the local desk added the item to the next summary.',
             'The reporting desk kept the original posting date when it moved the record to the current ledger.',
             'The desk confirmed the reference with the submitting team after a discrepancy in the location code.',
             'The coordinator matched the figure to the signed sheet before closing the open item in the shared queue.',
             'The source team kept the detailed breakdown in its monthly folder and sent the totals to the area lead.',
             'The first copy lacked a signature. The area lead supplied the signed copy before the reporting deadline.'
           ])[1+get_byte(h,13)%8] AS handoff
    FROM activity JOIN streams ON s=get_byte(h,5)%{len(streams)}
    CROSS JOIN LATERAL generate_series(0,
        CASE WHEN get_byte(h,3)<35 AND day+lag_days<{_DAYS} THEN 1 ELSE 0 END
    ) AS corrections(c)
    OFFSET 0
)
SELECT subject_id, occurred_on,
       CASE WHEN c=0 THEN 'activity' ELSE 'reversal' END AS kind,
       CASE WHEN c=0 THEN qty ELSE -qty END AS units,
       id+c AS event_id, CASE WHEN c=1 THEN id END AS reverses_event_id,
       workstream, region, operator_name, reference,
       region || ' / ' || workstream || ' shift notes, ' || to_char(occurred_on,'YYYY-MM-DD') || '. ' ||
       operator_name || ' reconciled ' || reference || ' ' || shift || ' against ' || source || '. ' ||
       CASE WHEN c=0 THEN
          'Entry for ' || subject_id || ' under ' || measure || ' with a batch total of ' || qty ||
          '. The total reflects the entries accepted by the receiving team for this location. ' ||
          'Items awaiting confirmation stayed on the local register until the next review. ' || handoff
       ELSE
          'The batch under ' || measure || ' with a total of ' || qty || ' recorded on ' ||
          to_char(occurred_on-lag_days,'YYYY-MM-DD') || ' was reversed for ' || subject_id || '. ' ||
          reason || ' The correction was booked in the current period. The original posting remains on file.'
       END || ' A copy of the reconciliation went to ' || reviewer ||
       ' with the daily close report. The area office filed the supporting records under ' ||
       reference || ' in the ' || region || ' operations archive.' AS narrative
FROM postings;
""".strip(),
        "CREATE INDEX history_subject_date ON public.history(subject_id, occurred_on) INCLUDE (units, kind);",
        "ANALYZE public.history;",
    ]


# Count actual text bytes. No indexes, page overhead, seed SQL, or numeric
# columns count toward the minimum. One reference may have a paired reversal.
AUDIT_SQL = """
SELECT count(*) AS records, count(DISTINCT subject_id) AS subjects,
       sum(octet_length(narrative) + octet_length(workstream) + octet_length(region) +
           octet_length(operator_name) + octet_length(reference) + octet_length(kind)) AS payload_bytes
FROM public.history;
""".strip()
