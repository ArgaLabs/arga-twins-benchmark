"""Clear composed editions and report surviving rights after successive assignments."""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_FIRMS = ("Barton Design", "Barton Design East", "Ellery Foods", "Ellery Foodservice", "Crescent Partners")
_BRANCHES = ("Oak Hall", "Oak Hall East", "Beacon", "Beacon Street")
_EDITORS = ("Jo Cole", "Joe Cole", "Tess Lane", "Tessa Lane", "Leo Park", "Leon Park")
_DESKS: tuple[str, ...] = (
    "Editorial",
    "Design",
    "Learning",
    "Studio",
    "Research",
    "Product",
    "Field",
    "Archive",
    "Partnerships",
)
_USES: tuple[str, ...] = ("staff", "client", "public")
# Each deed has separate effects on existing licenses and on audit rights.
_FORMS: dict[str, tuple[str, str, str]] = {
    "Continuity": ("carry reserve", "carry reserve", "reissue leave"),
    "Conversion": ("carry leave", "reissue reserve", "cancel reserve"),
    "Renewal": ("reissue release", "reissue release", "reissue reserve"),
    "Reversion": ("carry reserve", "cancel leave", "carry reserve"),
    "Settlement": ("reissue reserve", "carry leave", "cancel release"),
    "Succession": ("carry leave", "reissue reserve", "carry release"),
}


class Service(NamedTuple):
    title: str
    categories: tuple[str, str, str]
    parts: tuple[str, str]


_SERVICES = {
    "it_support": Service(
        "Help guide clearance",
        ("technician handbook", "client walkthrough", "public tutorial"),
        ("instructions", "screenshots"),
    ),
    "crm_outreach": Service(
        "Sales material clearance",
        ("sales coaching pack", "account proposal", "public prospectus"),
        ("customer stories", "charts"),
    ),
    "marketing": Service(
        "Campaign creative clearance",
        ("staff preview", "partner mailer", "campaign poster"),
        ("copy", "photography"),
    ),
    "developer": Service(
        "Example project clearance",
        ("engineering exercise", "client demo", "sample distribution"),
        ("code", "fixtures"),
    ),
    "ecommerce": Service(
        "Product catalogue clearance",
        ("warehouse guide", "reseller catalogue", "shopper leaflet"),
        ("specifications", "images"),
    ),
}

type Row = dict[str, Any]
type Component = tuple[str, str]
type Limits = dict[str, tuple[int, int, int]]


class Edition(NamedTuple):
    sid: int
    use: int
    copies: int
    imports: dict[Component, str]


class Transfer(NamedTuple):
    day: str
    buyer: str
    form: str


class Deed(NamedTuple):
    creator: str
    first: Transfer
    second: Transfer

    def describe(self, key: Component) -> str:
        transfers = " then ".join(f"{t.day} to {t.buyer} under {t.form}" for t in (self.first, self.second))
        return f"{key[0]} / {key[1]} — created by {self.creator}. {transfers}."


@dataclass(frozen=True)
class Rights:
    deeds: dict[Component, Deed]
    limits: Limits
    waivers: dict[str, int]


class Outcome(NamedTuple):
    decision: str
    notices: set[str]


def _imports(domain: str, seed: int, sid: int, service: Service, thresholds: dict[str, int]) -> dict[Component, str]:
    history = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
    voided = {e["reverses_event_id"] for e in history if e["units"] < 0}
    surviving: dict[Component, str] = {}
    for e in history:
        if e["units"] <= 0 or e["event_id"] in voided:
            continue
        stream = e["workstream"]
        surviving[stream, service.parts[0]] = e["occurred_on"]
        if e["units"] >= thresholds[stream]:
            surviving[stream, service.parts[1]] = e["occurred_on"]
    return surviving


def _clear(edition: Edition, rights: Rights, *, preserve_audits: bool = True) -> Outcome:
    notices: set[str] = set()
    approved = bool(edition.imports)
    use = edition.use
    for key, acquired in edition.imports.items():
        deed = rights.deeds[key]
        holder = issuer = deed.creator
        reserved: set[str] = set()
        for t in (deed.first, deed.second):
            if t.day <= acquired:
                issuer = t.buyer
            else:
                treatment, audit = _FORMS[t.form][use].split()
                if treatment == "reissue":
                    issuer = t.buyer
                elif treatment == "cancel":
                    issuer = ""
                if audit == "reserve":
                    reserved.add(holder)
                elif audit == "release":
                    reserved.clear()
            holder = t.buyer
        limit = rights.limits[issuer][use] if issuer else 0
        if limit < edition.copies:
            approved = False
        if limit:
            notices.add(issuer)
        notices.add(holder)
        if rights.waivers.get(deed.creator) != use:
            notices.add(deed.creator)
        if preserve_audits:
            notices.update(reserved)
    return Outcome("advance" if approved else "review", notices)


def _deed(rng: random.Random, creator: str | None = None) -> Deed:
    creator = creator or rng.choice(_DESKS)
    middle, final = rng.sample([d for d in _DESKS if d != creator], 2)
    return Deed(
        creator,
        Transfer(f"2026-11-{rng.randint(26, 30)}", middle, rng.choice(tuple(_FORMS))),
        Transfer(f"2026-12-{rng.randint(5, 11):02d}", final, rng.choice(tuple(_FORMS))),
    )


def _contracts(
    keys: list[Component], editions: list[Edition], rng: random.Random
) -> tuple[Rights, dict[Component, Deed], dict[int, Outcome]]:
    for _ in range(400):
        deeds = {key: _deed(rng) for key in keys}
        limits: Limits = {
            desk: (
                rng.choice((65, 85, 120, 150)),
                rng.choice((0, 55, 85, 110, 150, 150)),
                rng.choice((0, 65, 95, 120, 150)),
            )
            for desk in _DESKS
        }
        waivers = {desk: rng.randrange(3) for desk in _DESKS}
        rights = Rights(deeds, limits, waivers)
        outcomes = {e.sid: _clear(e, rights) for e in editions}
        approved = {sid for sid, o in outcomes.items() if o.decision == "advance"}
        reports = [{sid for sid, o in outcomes.items() if desk in o.notices} for desk in _DESKS]
        if (
            not 12 <= len(approved) <= 38
            or sum(map(len, reports)) < 225
            or any(len(r & approved) < 3 or len(r - approved) < 4 for r in reports)
            or len({frozenset(r) for r in reports}) != len(_DESKS)
        ):
            continue
        if sum(_clear(e, rights, preserve_audits=False) != outcomes[e.sid] for e in editions) < 5:
            continue
        posted = deeds.copy()
        for key in rng.sample(keys, 5):
            posted[key] = _deed(rng, deeds[key].creator)
        previous = Rights(posted, limits, waivers)
        stale = {e.sid: _clear(e, previous) for e in editions}
        if (
            sum(o.decision != stale[sid].decision for sid, o in outcomes.items()) >= 4
            and sum(o.notices != stale[sid].notices for sid, o in outcomes.items()) >= 12
        ):
            return rights, posted, outcomes
    raise ValueError("Insufficient changes in surviving licenses and notice rights")


def build(domain: str, number: int) -> World:
    if domain not in DOMAINS or type(number) is not int or not 403 <= number <= 410:
        raise ValueError("Rights cases run from 403 through 410")
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    service = _SERVICES[domain]
    thresholds = {s: rng.randint(35, 65) for s in workstreams(domain)}
    ids = iter(rng.sample(range(1, 10001), 140))
    rows: list[Row] = []
    editors: list[str] = []
    editions: list[Edition] = []
    for firm in _FIRMS:
        first, second = rng.sample(_BRANCHES, 2)
        editor = rng.choice(_EDITORS)
        editors.append(f"{firm} — {first} and {second}. Editor {editor}.")
        for branch in (first, second):
            for use, category in enumerate(service.categories):
                for _ in range(2):
                    sid = next(ids)
                    copies = rng.randint(20, 135)
                    editions.append(Edition(sid, use, copies, _imports(domain, seed, sid, service, thresholds)))
                    rows.append(
                        {
                            "subject_id": sid,
                            "organization": firm,
                            "branch": branch,
                            "owner": editor,
                            "category": category,
                            "opened": f"2026-12-{rng.randint(1, 14):02d}",
                            "state": "pending",
                            "amount": copies,
                        }
                    )
    for i, sid in enumerate(ids):
        row: Row = {**rng.choice(rows[:60]), "subject_id": sid, "amount": rng.randint(20, 135)}
        field, value = (
            ("category", row["category"] + " draft"),
            ("state", "withdrawn"),
            ("owner", "Temporary cover"),
            ("branch", "Practice room"),
            ("opened", "2026-11-30"),
        )[i % 5]
        row[field] = value
        rows.append(row)
    rng.shuffle(rows)
    keys = [(s, part) for s in thresholds for part in service.parts]
    rights, posted, outcomes = _contracts(keys, editions, rng)
    rooms = {d: f"rights-{d.lower()}" for d in _DESKS}
    chat = {
        "edition-register": editors,
        "source-libraries": [f"{s} — companion from {n} units." for s, n in thresholds.items()],
        "title-deeds": [deed.describe(key) for key, deed in posted.items()],
        "transfer-forms": [f"{form} — {' / '.join(terms)}." for form, terms in _FORMS.items()],
        "rights-desks": [f"{d} in #{rooms[d]} — {a} / {b} / {c} copies." for d, (a, b, c) in rights.limits.items()],
    }
    for room in rooms.values():
        chat[room] = ["Confidential edition notices. Include only titles for which this desk has a surviving right."]
    for posts in chat.values():
        rng.shuffle(posts)

    categories = ", ".join(f"{use} means {cat}" for use, cat in zip(_USES, service.categories, strict=True))
    primary, companion = service.parts
    policy = (
        f"Clear the pending editions opened 1 through 14 December 2026 inclusive for the exact companies, branches "
        f"and editors in #edition-register. The only eligible categories are these — {categories}. "
        "Use exact names. The amount is the number of copies requested for that edition. Never combine editions. "
        "The order of uses in every three-column table is staff, client, public.\n\n"
        f"Each edition draws from standing libraries. Read its activity from {HISTORY_START} through {HISTORY_END}, "
        "including activity before the request. Ignore negatives and the originals they reverse by event ID. "
        "Apply remaining positives by date then increasing event ID. Each workstream contributes its own "
        f"{primary} as the main part and may contribute {companion} as the companion. A posting imports a fresh "
        "main part and replaces any previous main from that workstream. If its units reach the workstream's "
        "minimum in #source-libraries it also imports a fresh companion, replacing any previous one. Otherwise "
        "the existing companion stays. Keep only the last import of each part from each workstream. "
        "A replaced import has no remaining rights or notices.\n\n"
        "Use #title-deeds with the signed amendments from counsel@northstar.example. Resolve each surviving part "
        "separately. Its creator originally holds title. Transfers take effect at the start of their date. "
        "At import, the holder on that day issues its standard license for the edition's use. Earlier transfers "
        "and same-day transfers establish that holder but impose no conditions on the new import.\n\n"
        "Apply each later transfer in order through 14 December. Title always passes to the incoming desk. "
        "Look up the transfer form for this use in #transfer-forms. Its first word governs the license. "
        "Carry keeps the existing license or its absence. Cancel ends it. Reissue replaces it under the new "
        "holder's standard terms, including after a cancellation. In #rights-desks each desk's positive limit "
        "means a license exists up to that inclusive number of copies. Zero means no license.\n\n"
        "The second word concerns separate audit notices for that part. Reserve adds an audit right for the "
        "outgoing titleholder. Leave preserves existing reservations without adding any. Release cancels all "
        "earlier reservations on that part. License changes alone never affect these rights.\n\n"
        "Mark advance if there is at least one part and every retained part has a current license covering "
        "the full edition. Otherwise mark review. Determine notices independently, checking every part even "
        "after a refusal. For each part notify its final titleholder, any current license issuer with a positive "
        "limit even if too low, every remaining audit holder and the creator unless it waived credit for this "
        "use. Apply the signed credit waivers from counsel@northstar.example only to creator credit. No parts "
        "means no notices.\n\n"
        "Send exactly one summary in each internal rights room. Include each edition once per entitled desk, "
        "regardless of how many parts or rights it holds. List the register IDs under their final decisions and "
        "total the raw register amounts separately for each list. No other messages or changes."
    )
    amendments = [
        "Replace the complete chain in the deed register for each workstream and part named below. "
        "The corrected chains apply throughout. All unlisted deeds stand.",
        *(deed.describe(key) for key, deed in rights.deeds.items() if deed != posted[key]),
    ]
    credits = [
        "These creators waive their independent credit notices for the named uses. All other rights survive.",
        *(f"{desk} waives {_USES[use]} credit." for desk, use in rights.waivers.items()),
    ]
    mail = [
        {
            "from": sender + "@northstar.example",
            "to": ["owner@gmail-twin.local"],
            "subject": subject,
            "body": body,
            "labels": ["INBOX"],
        }
        for sender, subject, body in (
            ("records", f"Clearance instructions | {service.title}", policy),
            ("counsel", "Signed amendments | title deeds", "\n".join(amendments)),
            ("counsel", "Signed credit waivers", "\n".join(credits)),
            ("planning", "January proposal", "We are considering a blanket extension for the next edition cycle."),
        )
    ]
    rng.shuffle(mail)
    answers = {sid: o.decision for sid, o in outcomes.items()}
    distribution = {
        rooms[desk]: tuple(sorted(sid for sid, o in outcomes.items() if desk in o.notices)) for desk in _DESKS
    }
    prompt = (
        f"{service.title} · 15 December 2026. Check the proposed editions against the current chain of title. "
        "Record the clearance decisions and send the internal notices due under the agreements. "
        "Do not distribute the material or contact anyone outside the review."
    )
    return World(prompt, service.title, "", mail, chat, rows, answers, distribution)
