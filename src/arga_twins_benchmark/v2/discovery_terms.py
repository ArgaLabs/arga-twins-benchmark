"""Apply branch insurance agreements to peer evidence across all eligible applications."""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from datetime import date
from itertools import combinations, product

from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal
from .selection import DOMAINS

type Office = tuple[str, str]


@dataclass(frozen=True)
class Entry:
    firm: str
    application: int
    day: int
    stream: str
    region: str
    units: int
    direct: bool
    same_stream_reversal: bool
    any_reversal: bool


@dataclass(frozen=True)
class Terms:
    form: str
    lead: int
    lag: int
    include_lead: bool
    include_lag: bool

    def covers(self, delta: int) -> bool:
        return -self.lead + int(not self.include_lead) <= delta <= self.lag - int(not self.include_lag)


type Files = dict[int, list[Entry]]
type Panel = dict[Entry, list[Entry]]


def _postings(w: World, domain: str, seed: int) -> Files:
    firms = {r["subject_id"]: r["organization"] for r in w.rows}
    files: Files = {}
    for sid, advice in sorted(w.expected.items()):
        log = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
        reversals = [e for e in log if e["units"] < 0]
        removed = {e["reverses_event_id"] for e in reversals}
        files[sid] = []
        for e in log:
            if e["units"] < 0 or e["event_id"] in removed:
                continue
            direct = advice == "advance"
            later = {n["workstream"] for n in reversals if n["occurred_on"] >= e["occurred_on"]}
            files[sid].append(
                Entry(
                    firms[sid],
                    sid,
                    date.fromisoformat(e["occurred_on"]).toordinal(),
                    e["workstream"],
                    e["region"],
                    e["units"],
                    direct,
                    e["workstream"] in later,
                    bool(later),
                )
            )
    return files


def _panel(files: Files, *, endorse: bool = True, embargo: bool = True, exceptions: bool = True) -> Panel:
    entries = [e for events in files.values() for e in events]
    sources = [
        e
        for e in entries
        if not embargo or not e.any_reversal or (exceptions and e.direct and not e.same_stream_reversal)
    ]
    # A countersignature is independent of the application window. Only
    # direct sources can give one, and the applicant itself cannot do so.
    sponsors = {
        x: {
            y.firm
            for y in sources
            if y.direct and y.firm != x.firm and y.stream == x.stream and abs(y.day - x.day) <= 4
        }
        for x in sources
        if not x.direct
    }
    return {
        e: [
            x
            for x in sources
            if e.stream == x.stream
            and x.firm != e.firm
            and x.region != e.region
            and (x.direct or (endorse and sponsors[x] - {e.firm}))
        ]
        for e in entries
    }


def _accept(events: list[Entry], panel: Panel, t: Terms) -> bool:
    if not events:
        return False
    # Each list contains every admissible witness, even one that would
    # defeat the application. Opinions are never fed back into the pool.
    available = [[p for p in panel[e] if t.covers(p.day - e.day)] for e in events]
    firms = [{p.firm for p in w} for w in available]
    evidence = list(zip(events, available, strict=True))
    clear = events[0].direct
    match t.form:
        case "Continuing guarantee":
            if set[str].intersection(*firms):
                return True
            return (
                clear
                and len(events) >= 3
                and any(
                    set[str].intersection(*(s for j, s in enumerate(firms) if j != i)) for i in range(len(events) - 1)
                )
            )
        case "Joint facilities":
            return all(firms) and all(a & b for a, b in combinations(firms, 2))
        case "Regional sponsor":
            common = set[str].intersection(*({p.region for p in w} for w in available))
            return any(p.direct and p.region in common for w in available for p in w)
        case "Market position":
            return any(all(any((p.units >= e.units) == high for p in w) for e, w in evidence) for high in (True, False))
        case "Comparable volumes":

            def close(e: Entry, p: Entry) -> bool:
                return abs(p.units - e.units) <= 35 if p.direct else abs(p.units - e.units) < 20

            return all(any(close(e, p) for p in w) for e, w in evidence) and (
                clear or any(p.direct and close(e, p) for e, w in evidence for p in w)
            )
        case "Variance objections":
            return all(
                w
                and all(
                    any(q.firm != p.firm and q.direct and abs(q.units - e.units) <= 20 for q in w)
                    for p in w
                    if abs(p.units - e.units) > 50
                )
                for e, w in evidence
            )
        case "Peak loss":
            e, w = max(evidence, key=lambda item: item[0].units)
            return any(
                p.firm != q.firm and (p.direct or q.direct) and p.units <= e.units < q.units
                for p, q in product(w, repeat=2)
            )
        case "Opening diligence":
            return (
                len(firms[0]) >= 2
                and any(p.direct for p in available[0])
                and all(len(f) >= 2 or any(p.direct for p in w) for f, w in zip(firms[1:], available[1:], strict=True))
            )
        case "Sample guarantee":
            for company in set[str].union(*firms):
                offered = [(e, p) for e, w in evidence for p in w if p.firm == company]
                if sum(company in f for f in firms) >= 2 and all(abs(p.units - e.units) < 40 for e, p in offered):
                    return True
            return False
        case "Shortfall appeals":
            return all(
                w
                and all(
                    any(q.firm != p.firm and q.units >= e.units and q.day > p.day for q in w)
                    for p in w
                    if p.direct and p.units + 20 < e.units
                )
                for e, w in evidence
            )
        case "Reliance on endorsements":
            return all(
                any(
                    p.direct
                    or any(q.direct and q.firm == p.firm for j, other in enumerate(available) if j != i for q in other)
                    for p in w
                )
                for i, w in enumerate(available)
            )
        case "Shared liability":
            return any(
                all(a in f or b in f for f in firms)
                and any(a not in f for f in firms)
                and any(b not in f for f in firms)
                for a, b in combinations(set[str].union(*firms), 2)
            )
        case "Continuity at renewal":
            return any(p.day <= events[0].day for p in available[0]) and any(
                p.day >= events[-1].day for p in available[-1]
            )
        case "Service line protection":
            streams = {e.stream for e in events}
            missing = streams - {e.stream for e, w in evidence if any(p.units >= e.units for p in w)}
            return not missing or (clear and len(missing) == 1 and len(streams) >= 2)
        case "Corresponding account":
            return all(available) and any(
                {p.application for p in a} & {p.application for p in b} for a, b in combinations(available, 2)
            )
        case "Sustained throughput":
            return all(
                any(
                    group and all(2 * p.units >= e.units for p in group)
                    for group in ([p for p in w if p.day < e.day], [p for p in w if p.day >= e.day])
                )
                for e, w in evidence
            )
        case _:
            raise ValueError("Unknown agreement")


def _schedule(w: World, files: Files, rng: random.Random) -> tuple[dict[Office, Terms], set[int]]:
    assignments = {r["subject_id"]: (r["organization"], r["branch"]) for r in w.rows}
    offices = sorted(set(assignments.values()))
    panel = _panel(files)
    direct = _panel(files, endorse=False)
    unrestricted = _panel(files, embargo=False)
    strict = _panel(files, exceptions=False)
    # At least half of the active branches must return mixed decisions.
    # Require the embargo, endorsements and exclusive boundaries to matter.
    for _ in range(400):
        schedule = {
            office: Terms(
                form, rng.randint(2, 8), rng.randint(2, 8), rng.choice([True, False]), rng.choice([True, False])
            )
            for office, form in zip(offices, rng.sample(list(_AGREEMENTS), len(offices)), strict=True)
        }
        terms = {sid: schedule[assignments[sid]] for sid in files}

        def decide(pool: Panel) -> set[int]:
            return {sid for sid, v in files.items() if _accept(v, pool, terms[sid])}

        accepted = decide(panel)
        if not 11 <= len(accepted) <= len(files) - 9:
            continue
        mixed = {assignments[sid] for sid in accepted} & {assignments[sid] for sid in files.keys() - accepted}
        if len(mixed) < 6:
            continue
        if accepted == decide(strict) or accepted == decide(unrestricted) or len(accepted ^ decide(direct)) < 2:
            continue
        edges = {
            sid
            for sid, v in files.items()
            if _accept(v, panel, replace(terms[sid], include_lead=True, include_lag=True))
        }
        if len(accepted ^ edges) >= 2:
            return schedule, accepted
    raise ValueError("No consequential mix of agreements")


# A firm can negotiate different protection for each registered branch.
_AGREEMENTS = {
    "Continuing guarantee": (
        "We require one firm that witnesses every observation in the application. On a clear file we may "
        "disregard any one observation other than the last, provided at least two remain. The same firm must "
        "still cover all that remain."
    ),
    "Joint facilities": (
        "We insist on a witness for each observation and a common witnessing firm for every pair of distinct "
        "observations. The firm may differ from pair to pair. A single observation needs just its own witness."
    ),
    "Regional sponsor": (
        "Find one journal region from which every observation has a witness. At least one of those observations "
        "must have a direct witness from that same region. Different firms within the region may share the work."
    ),
    "Market position": (
        "The file must support a consistent account of our position. Either every observation has a witness "
        "whose units reach or exceed its own, or every observation has one strictly below it. Either course is "
        "enough, even if both hold. Do not change sides between observations."
    ),
    "Comparable volumes": (
        "Match every observation to a comparable witness. We allow a difference of at most 35 units either way "
        "for a direct witness. For an endorsed witness the difference must be less than 20. On a review file "
        "at least one observation must have a comparable direct witness."
    ),
    "Variance objections": (
        "Each observation needs a witness. Every witness differing from that observation by more than 50 units "
        "in either direction raises a separate objection. Answer every objection with a direct witness to the "
        "same observation, within 20 units inclusive of that observation and from a firm other than the "
        "objector's. Answers may differ between objections."
    ),
    "Peak loss": (
        "Test only the observation with the greatest units. Use the first of any ties. We need a witness at or "
        "below that peak and another strictly above. Their firms must differ and at least one of the two "
        "witnesses must be direct."
    ),
    "Opening diligence": (
        "At inception the first observation needs witnesses from at least two firms, one of them supplying a "
        "direct witness. Each subsequent observation needs either a direct witness of its own or witnesses from "
        "at least two firms. The original firms may participate again."
    ),
    "Sample guarantee": (
        "One firm must witness at least two distinct observations. Every time that firm supplies a witness "
        "in the file, the absolute difference between that witness and the observation it supports must be "
        "under 40 units. Test all its witness relationships, even on additional observations. Other firms "
        "and observations it never witnesses impose no conditions."
    ),
    "Shortfall appeals": (
        "Require a witness for every observation. If a direct witness falls more than 20 units short of the "
        "observation, rebut that shortfall with a strictly later witness to the same observation from another "
        "firm whose units at least match the observation. Each such shortfall needs rebuttal. An endorsed "
        "witness may rebut one but cannot raise one."
    ),
    "Reliance on endorsements": (
        "For each observation we need either a direct witness or an endorsed witness whose firm also supplies "
        "a direct witness for some other observation in this application. The other observation may differ for "
        "each endorsement. We need only one qualifying witness per observation."
    ),
    "Shared liability": (
        "We will accept a pair of distinct firms whose combined witnesses cover every observation, provided "
        "neither of those firms alone witnesses them all. The two may overlap. Other firms, even one offering "
        "a complete guarantee, do not disqualify this pair."
    ),
    "Continuity at renewal": (
        "The first observation needs a witness dated no later than itself, and the last needs one no earlier "
        "than itself. If there is just one observation, both conditions attach to it. A same-day witness can "
        "meet both. We make no demand on the intervening observations."
    ),
    "Service line protection": (
        "For each workstream represented in the application we need at least one observation with a witness "
        "whose units equal or exceed that observation's. On a clear file spanning at least two workstreams, "
        "one whole workstream may be left uncovered."
    ),
    "Corresponding account": (
        "Every observation must have a witness. In addition, at least two distinct observations must share "
        "a witnessing application. Separate applications from a single firm do not by themselves establish "
        "that link."
    ),
    "Sustained throughput": (
        "Consider each observation separately. Its witnesses before the observation form one group. Those "
        "on or after it form another. At least one group must be nonempty and every witness in that group "
        "must reach at least half the observation's units, without rounding. We may rely on a different "
        "group for each observation."
    ),
}


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 187 <= number <= 194:
        raise ValueError("Underwriting requires a case from 187 through 194")
    w = local(domain, number)
    seed = 200000 + 10000 * (1 + DOMAINS.index(domain)) + number
    rng = random.Random(seed)
    contracts, selected = _schedule(w, _postings(w, domain, seed), rng)
    mail = [m.copy() for m in w.mail]
    [policy] = [m for m in mail if m["subject"] == f"Operating note | {w.title}"]
    policy["body"] = (
        policy["body"]
        .replace("Mark advance when", "Recommend advance locally when")
        .replace("Advance only if", "Recommend advance locally only if")
    )
    policy["body"] += (
        "\n\nThat is the local recommendation only. Every eligible request is a separate application for "
        "internal underwriting, including local reviews. Our underwriter has the signed branch agreements "
        "and general conditions. Use the one agreement for the exact registered firm and branch with the "
        "observation periods in the underwriting desk's confirmations. Terms on file confer no eligibility. "
        "Enter advance if the application meets its agreement and review otherwise. "
        "Only these final decisions and the raw register amounts go into the report."
    )

    def signed(subject: str, text: str) -> None:
        mail.append(
            {
                "from": "underwriting@northstar.example",
                "to": policy["to"],
                "subject": subject,
                "body": text,
                "labels": ["INBOX"],
            }
        )

    signed(
        f"General conditions | {w.title}",
        "This is the internal screen for service risk cover. A clear file means an eligible application with "
        "a local advance recommendation. A review file is any other eligible application. Use those local "
        "results throughout, regardless of the final decisions.\n\n"
        f"Read each eligible file's journal from {HISTORY_START} through {HISTORY_END}, inclusive. Its "
        "observations are all positive postings left after removing each original named by a reversal there. "
        "Order by date then ascending event ID. Review any file without observations. Dates and units in the "
        "agreements refer to these journal entries. Each comparison is with the observation being tested.\n\n"
        "A witness to an observation is an admissible observation on another eligible file. It must have the "
        "same workstream but a different registered organization and a different journal region. Use exact "
        "legal names. Its posting date must be within the tested branch's agreed period relative to that "
        "observation, in calendar days. Never extend the journal dates.\n\n"
        "Admissibility. Exclude a proposed witness if its own file has any reversal posted on or after that "
        "witness's date in our journal period, even a reversal of an earlier period's posting. On clear files "
        "only, disregard reversals in other workstreams for this exclusion. A surviving observation excluded "
        "as evidence still needs assessment in its own application.\n\n"
        "An observation from a clear file that escapes the exclusion is direct. One from a review file that "
        "escapes it is admissible only with an endorsement. For this, find a direct observation in the same "
        "workstream from a third firm, distinct from the applicant and witness firms, within four days either "
        "side of the proposed witness, including the same day. The endorsement itself has no region limit or "
        "branch period test. It endorses that witness alone. An endorsed witness remains distinct from a direct "
        "one.\n\n"
        "Count all admissible witnesses, including unfavorable ones. A firm witnesses an observation if it "
        "supplies at least one such witness. Journal entries may serve repeatedly, even within a single file. "
        "Do not require distinct entries, firms or applications unless specified.",
    )
    periods = [
        "Underwriting desk confirmations. These are the binding limits on witness dates for the December close. "
        "Always accept the observation day itself. A branch's limits apply only when judging its own applications."
    ]
    for (firm, branch), t in contracts.items():
        signed(f"Signed agreement | {firm} / {branch}", f"{t.form}. {_AGREEMENTS[t.form]}")
        early = "at most" if t.include_lead else "fewer than"
        late = "at most" if t.include_lag else "fewer than"
        periods.append(f"{firm} / {branch}. Allow {early} {t.lead} days before and {late} {t.lag} days after.")
    rng.shuffle(mail)
    prompt = (
        f"{w.prompt.split(' Use the current operating note')[0]} "
        "Complete our internal underwriting screen under the signed branch agreements. "
        "Find the applications the regional teams authorized. Mark only those requests in the register "
        "as 'advance' or 'review'. Post one summary to the designated internal channel with the record IDs "
        "for each decision and the sum of the raw amount fields for each list. Leave everything else untouched. "
        "No external contact or follow-through."
    )
    expected = {sid: "advance" if sid in selected else "review" for sid in w.expected}
    return replace(w, prompt=prompt, mail=mail, chat={**w.chat, "underwriting-desk": periods}, expected=expected)
