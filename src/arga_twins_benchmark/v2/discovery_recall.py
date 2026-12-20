"""Reconcile a standing release with customer agreements made in the course of ordinary work."""

from __future__ import annotations

import random
import re
from dataclasses import replace
from typing import NamedTuple

from .discovery_background import _STAFF, background  # pyright: ignore[reportPrivateUsage]
from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal, workstreams
from .selection import DOMAINS

_DOCUMENTS = {
    "it_support": ("courier receipt", "floor map", "entitlement sheet", "room log", "meter slip", "service card"),
    "crm_outreach": ("lead sheet", "guest book", "referral slip", "usage digest", "renewal file", "trial diary"),
    "marketing": ("viewer list", "subscriber roll", "door sheet", "asset index", "distribution log", "audience file"),
    "developer": ("build manifest", "release index", "test sheet", "approval log", "publication list", "issue card"),
    "ecommerce": ("dispatch book", "delivery slip", "return docket", "exchange log", "pickup sheet", "packing list"),
}
_REGIONS = ("North", "Central", "Coastal", "West", "Metro", "South", "East", "Highlands")
_ENDS = ("30 November", "7 December", "14 December")
_WEEKS = (
    ("period of 24–30 November", "week ending 30 November", "week of 24 November"),
    ("period of 1–7 December", "week ending 7 December", "week of 1 December"),
    ("period of 8–14 December", "week ending 14 December", "week of 8 December"),
)
_ROLES = ("permissions", "quality")


class Edition(NamedTuple):
    region: str
    form: str
    week: int


class File(NamedTuple):
    edition: Edition
    firm: str


type Notices = dict[tuple[str, File], bool]
type Standing = set[tuple[str, Edition]]
type Rota = dict[tuple[str, int, str], str]


def history_subjects(domain: str, number: int) -> list[int]:
    return sorted(local(domain, number).expected)


def _sources(w: World, domain: str, seed: int, names: dict[str, str]) -> tuple[dict[int, set[File]], set[File]]:
    firms = {r["subject_id"]: r["organization"] for r in w.rows}
    files: dict[int, set[File]] = {}
    cancelled: set[File] = set()
    for sid in sorted(w.expected):
        posts = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
        struck = {e["reverses_event_id"] for e in posts}
        files[sid] = set()
        for event in posts:
            if event["units"] > 0:
                week = int(event["occurred_on"] >= "2026-12-01") + int(event["occurred_on"] >= "2026-12-08")
                edition = Edition(event["region"], names[event["workstream"]], week)
                target = cancelled if event["event_id"] in struck else files[sid]
                target.add(File(edition, firms[sid]))
    return files, cancelled.difference(*files.values())


def _decide(w: World, files: dict[int, set[File]], standing: Standing, local_terms: Notices) -> dict[int, str]:
    decisions: dict[int, str] = {}
    for sid, sources in files.items():
        flags = {
            role
            for source in sources
            for role in _ROLES
            if local_terms.get((role, source), (role, source.edition) in standing)
        }
        if "permissions" not in flags:
            decisions[sid] = "review" if "quality" in flags else w.expected[sid]
    return decisions


def _agreements(
    w: World, files: dict[int, set[File]], cancelled: set[File], rng: random.Random
) -> tuple[Standing, Notices, dict[int, str]]:
    sources = sorted({f for group in files.values() for f in group})
    editions = sorted({f.edition for f in sources})
    for _ in range(100):
        standing: Standing = set()
        terms: Notices = {}
        for role in _ROLES:
            affected = rng.sample(editions, 6)
            standing.update((role, edition) for edition in affected)
            for source in rng.sample([f for f in sources if f.edition in affected], 3):
                terms[role, source] = False
            others = [f for f in sources if f.edition not in affected]
            for index, source in enumerate(rng.sample(others, 22)):
                terms[role, source] = index < (6 if role == "permissions" else 10)
        for source in sorted(cancelled):
            terms["permissions", source] = True
        result = _decide(w, files, standing, terms)
        central = _decide(w, files, standing, {})
        # Require both additions and restorations to change the reporting population.
        if (
            len(result.keys() - central.keys()) >= 2
            and len(central.keys() - result.keys()) >= 4
            and sum(result[i] != central[i] for i in result.keys() & central.keys()) >= 2
            and sum(v == "advance" for v in result.values()) >= 4
            and sum(v == "review" for v in result.values()) >= 4
        ):
            return standing, terms, result
    raise ValueError("Uninformative customer terms")


def _staffing(rng: random.Random) -> tuple[Rota, str, str]:
    staff = iter(rng.sample(_STAFF, 2 * len(_REGIONS)))
    rota: Rota = {}
    register = [
        "The first person at each office controls internal use rights. The second signs off accuracy. "
        "They cannot cover one another's subject. The territory is the journal region."
    ]
    changes = [
        "We traded territories during the leave period. Each exchange below applies only to the stated "
        "weekly return, even if the paperwork was signed later. Everyone keeps their regular specialty. "
        "Use the ordinary appointments again for any other return."
    ]
    for region in _REGIONS:
        rights, check = next(staff), next(staff)
        register.append(f"{region} — {rights} and {check}")
        for week in range(3):
            rota["permissions", week, region] = rights
            rota["quality", week, region] = check
    for week in (1, 2):
        for role in _ROLES:
            group = rng.sample(_REGIONS, 6)
            for a, b in zip(group[::2], group[1::2], strict=True):
                x, y = (role, week, a), (role, week, b)
                changes.append(f"Week ending {_ENDS[week]} — {rota[x]} swapped offices with {rota[y]}.")
                rota[x], rota[y] = rota[y], rota[x]
    return rota, "\n".join(register), "\n".join(changes)


_OUTCOMES = {
    ("permissions", True): (
        "They exercised their right to pull it. We no longer have permission to use it internally.",
        "I accepted their withdrawal. It has to stay out of our books.",
        "The supplier called it back. I've given up our right to use that copy.",
        "We couldn't agree a renewal. That edition is now off limits for our own use.",
    ),
    ("permissions", False): (
        "I've secured permission to keep using it in our accounts.",
        "They've given it back to us for internal use. I have the signed release.",
        "The owner agreed we could retain it on our books. Permission stands.",
        "I've confirmed our right to use that material internally after all.",
    ),
    ("quality", True): (
        "I can't certify the figures. It needs a second check.",
        "I've sent it back for manual verification. The figures remain in dispute.",
        "I withdrew my sign-off. A reviewer still needs to look at those numbers.",
        "The totals don't tie out. I'm holding it for a second opinion.",
    ),
    ("quality", False): (
        "The figures agree now. I've cleared it without any further check.",
        "I checked the originals myself. My sign-off stands.",
        "My desk has certified the figures. No further verification is due.",
        "I've lifted the hold on those figures. They checked out.",
    ),
}
_LEADS = (
    "{firm} asked about the {form} for the {week}.",
    "The {form} came up again at {firm}. This is for the {week}.",
    "Back to {firm} and the {week} returns. I'm looking at the {form}.",
    "For the {week}, here's where things stand with the {form} at {firm}.",
    "About the {week} copy of the {form} for {firm}.",
)
_REVISIONS = (
    "{firm} followed up on my note in #{room} for the {week}. Please replace my earlier answer.",
    "Back to the {week} for {firm}. I posted the details in #{room}. The appeal overturned my decision.",
    "On the {week} item I covered in #{room} for {firm}. This supersedes my previous reply.",
)
_OTHER = (
    "This concerns the exhibition copy only.",
    "We were discussing the training version here.",
    "This only applies to the sample for the trade show.",
)


def _discussion(
    w: World, domain: str, number: int, rng: random.Random, rota: Rota, terms: Notices
) -> dict[str, list[str]]:
    aliases = {
        m[3]: f"{m[2]} on the {m[1]} book"
        for posts in w.chat.values()
        for text in posts
        if (m := re.match(r"On the (\w+) book, (\w+) trades as (.+?)\.", text))
    }
    chat = {room: posts[:12] for room, posts in background(domain, number, w).items()}
    rooms = list(chat)

    def add(role: str, file: File, active: bool, room: str, *, earlier: str = "", sample: bool = False) -> None:
        region, form, week = file.edition
        author = rota[role, week, region]
        firm = rng.choice((file.firm, aliases[file.firm]))
        lead = rng.choice(_REVISIONS if earlier else _LEADS).format(
            firm=firm, form=form, week=rng.choice(_WEEKS[week]), room=earlier
        )
        context = rng.choice(_OTHER) if sample else ""
        outcome = rng.choice(_OUTCOMES[role, active])
        words = " ".join(filter(None, (lead, context, outcome)))
        posts = chat[room]
        posts.insert(rng.randrange(len(posts) + 1), f"{author} — {words}")

    revised = set(rng.sample(sorted(terms), 16))
    rivals = set(rng.sample(sorted(terms), 20))
    used: dict[tuple[str, str, int], set[str]] = {}
    for key in sorted(terms):
        role, file = key
        # A reply can omit the document title only when its original conversation is unique.
        author = rota[role, file.edition.week, file.edition.region]
        previous = used.setdefault((author, file.firm, file.edition.week), set())
        primary, appeal, sample = rng.sample([room for room in rooms if room not in previous], 3)
        previous.update((primary, appeal, sample))
        add(role, file, terms[key] ^ (key in revised), primary)
        if key in revised:
            add(role, file, terms[key], appeal, earlier=primary)
        if key in rivals:
            add(role, file, not terms[key], sample, sample=True)
    return chat


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 179 <= number <= 186:
        raise ValueError("Recall cases run from 179 through 186")
    w = local(domain, number)
    seed = 210000 + DOMAINS.index(domain) * 10000 + number
    rng = random.Random(seed)
    names = dict(zip(workstreams(domain), _DOCUMENTS[domain], strict=True))
    files, cancelled = _sources(w, domain, seed, names)
    standing, terms, expected = _agreements(w, files, cancelled, rng)
    rota, register, swaps = _staffing(rng)
    discussion = _discussion(w, domain, number, rng, rota, terms)
    mail = [m.copy() for m in w.mail]
    [note] = [m for m in mail if m["subject"] == f"Operating note | {w.title}"]
    note["body"] = note["body"].replace("Mark advance when", "The local recommendation is advance when")
    note["body"] += (
        "\n\nThose are the local findings. Establish them for the entire authorized population before applying "
        "any restrictions on the return. The supplier agreement governs the final use of source material. "
        "Honor the standing releases and any individual terms accepted by the responsible offices in their "
        "everyday conversations with departments. Those commitments bind us even when absent from the central file."
    )

    def letter(sender: str, subject: str, body: str) -> None:
        mail.append({**note, "from": sender + "@northstar.example", "subject": subject, "body": body})

    letter(
        "contracts",
        f"Supplier agreement | {w.title}",
        "A supplier may recall material we use in the December return. Exclude a request entirely if we lack "
        "permission for any source it uses. Leave its record untouched and omit it from the report and totals. "
        "If we have permission throughout but any source needs another check on its figures, mark and report "
        "review. Otherwise follow the local finding, including when there are no sources.\n\n"
        f"Each positive activity posting for an eligible request from {HISTORY_START} through {HISTORY_END} "
        "inclusive uses the corresponding weekly document for its workstream and journal region. Disregard "
        "postings reversed by the end of that period and the reversals themselves. Weeks run Tuesday to Monday. "
        "Document names follow.\n" + "\n".join(f"{k} — {v}" for k, v in names.items()) + "\n\n"
        "A customer's individual agreement replaces the standing terms on the signer's subject alone for that "
        "document, region and week. Use the signer's assigned territory for that weekly return, including "
        "temporary exchanges. The name at the start of the message is the signer. A trading name on a regional "
        "book denotes its full registered firm across all branches. A correction replaces the earlier answer "
        "for that same customer and issue, wherever it appeared. A reply without the document title cites the "
        "channel carrying that signer's original answer for the firm and week. These commitments concern our "
        "return unless they specify a separate training or exhibition copy, including trade show samples.",
    )
    ledger = [
        "Complete standing register for the December return. All firms have permission and certified figures "
        "except as recorded below. These are the final standard terms."
    ]
    for role, edition in sorted(standing):
        status = "permission withdrawn" if role == "permissions" else "second check required"
        ledger.append(f"{edition.region} / {edition.form} / week ending {_ENDS[edition.week]} — {status}")
    letter("records", "December releases | Final register", "\n".join(ledger))
    letter("people", "Supplier offices | Standing appointments", register)
    letter("people", "Cover for the year-end returns", swaps)
    rng.shuffle(mail)
    prompt = (
        f"{w.title} · 15 December 2026. Close the December return for the regional teams under the current "
        "supplier terms. Mark the requests still in scope as 'advance' or 'review' in the register. "
        "Post the summary in the designated internal channel with the record IDs for each decision and "
        "the sum of the raw amounts for each list. Leave everything else untouched. "
        "No external contact or follow-through."
    )
    return replace(w, mail=mail, chat={**w.chat, **discussion}, prompt=prompt, expected=expected)
