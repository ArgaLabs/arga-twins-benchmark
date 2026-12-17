"""Correct shared charges without reopening settled commitments or disclosing other accounts."""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date

from .discovery_allocations import Accounts, Activity, _accounts  # pyright: ignore[reportPrivateUsage]
from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import workstreams
from .selection import DOMAINS

_DESKS = ("Hillside", "Meadow", "Cove", "Woodland")
_CHANGE = "Adjustments"
_BOND = "Surety"
_POLICY = "Expense Insurance"
_RECALL = "Collections"
type Links = dict[int, list[tuple[Activity, Activity | None]]]


@dataclass(frozen=True)
class Book:
    rates: dict[str, int]
    lives: dict[str, int]
    offices: dict[str, tuple[str, str, str]]
    limits: dict[str, int]

    def payer(self, e: Activity) -> str:
        old, new, when = self.offices[e.firm]
        return new if e.day >= when else old


@dataclass(frozen=True)
class Update:
    dates: dict[str, str]
    fees: dict[str, int]
    bonded: tuple[str, ...]
    areas: tuple[str, ...]
    topups: dict[str, int]

    def correct(self, base: Book) -> Book:
        offices = {f: (a, b, self.dates.get(f, d)) for f, (a, b, d) in base.offices.items()}
        return replace(base, rates=base.rates | self.fees, offices=offices)


@dataclass(frozen=True)
class Claim:
    charged: Counter[str]
    referrals: dict[str, set[int]]
    qualifies: bool

    def lead(self) -> str:
        return max(_DESKS, key=lambda d: self.charged[d])


@dataclass(frozen=True)
class Settlement:
    first: set[int]
    paid: set[int]
    removed: list[set[int]]
    reports: dict[str, set[int]]


def _match(accounts: Accounts, book: Book) -> Links:
    pending: dict[str, list[Activity]] = defaultdict(list)
    links: Links = {sid: [] for sid in accounts.firms}
    for e in accounts.lines:
        pool = pending[e.stream]
        live = date.fromisoformat(e.day).toordinal() - book.lives[e.stream]
        donor = next(
            (p for p in pool if p.firm != e.firm and p.day < e.day and date.fromisoformat(p.day).toordinal() >= live),
            None,
        )
        if donor:
            pool.remove(donor)
        links[e.sid].append((e, donor))
        pool.append(e)
    return links


def _claim(
    sid: int,
    lines: Links,
    local_pass: bool,
    book: Book,
    changes: Update,
    backed: set[int] | None,
    *,
    count_policy: bool = False,
) -> Claim:
    # In the morning every matched setup is guaranteed. For the corrected
    # book an uninsured default returns the entire charge to the buyer.
    cost = Counter[str]()
    referrals: dict[str, set[int]] = defaultdict(set)
    guarantors = set[str]()
    for e, p in lines[sid]:
        home = book.payer(e)
        rate = book.rates[e.stream]
        cost[home] += e.units * rate
        if p is None:
            continue
        source = book.payer(p)
        counts = True
        if backed is not None and p.sid not in backed:
            if p.firm in changes.bonded and p.region != e.region:
                referrals[_BOND].add(p.sid)
            elif e.region in changes.areas:
                referrals[_POLICY].add(p.sid)
                counts = count_policy
            else:
                if source != home:
                    referrals[_RECALL].add(p.sid)
                continue
        transfer = rate // 2 * min(e.units, p.units)
        cost[home] -= transfer
        cost[source] += transfer
        if counts:
            guarantors.add(p.firm)
    return Claim(cost, dict(referrals), bool(cost) and (local_pass or len(guarantors) >= 2))


def _close(
    accounts: Accounts,
    advice: dict[int, str],
    links: Links,
    base: Book,
    changes: Update,
    *,
    first_only: bool = False,
    count_policy: bool = False,
) -> Settlement:
    corrected = changes.correct(base)
    order = sorted(
        advice,
        key=lambda i: (links[i][-1][0].day if links[i] else HISTORY_END, advice[i] == "review", accounts.opened[i], i),
    )
    assessment: dict[int, Claim] = {}
    blocked: dict[int, set[str]] = {}

    def try_charge(sid: int, cash: Counter[str], snapshot: set[int] | None) -> bool:
        book = base if snapshot is None else corrected
        claim = _claim(sid, links, advice[sid] == "advance", book, changes, snapshot, count_policy=count_policy)
        assessment[sid] = claim
        blocked[sid] = {d for d, v in claim.charged.items() if v > cash[d]} if claim.qualifies else set()
        if not claim.qualifies or blocked[sid]:
            return False
        cash.subtract(claim.charged)
        return True

    original = Counter(base.limits)
    first = set[int]()
    for i in order:
        if try_charge(i, original, None):
            first.add(i)
    booked = assessment.copy()
    waiting = [i for i in order if i not in first and booked[i].qualifies]
    paid = first.copy()
    removed: list[set[int]] = []
    # Every reassessment starts from the published limits and uses one
    # immutable roster of suppliers. Denials take effect together at the end.
    while True:
        cash = Counter(base.limits)
        retained = set[int]()
        for i in order:
            if i in paid and try_charge(i, cash, paid):
                retained.add(i)
        if retained == paid:
            break
        removed.append(paid - retained)
        paid = retained
        if first_only:
            break

    # The standby release is a one-way settlement. Earlier bookings stay
    # fixed, even when a supplier wins a place later in the same queue.
    cash.update(changes.topups)
    for i in waiting:
        if try_charge(i, cash, paid):
            paid.add(i)

    reports = {name: set[int]() for name in (*_DESKS, _BOND, _POLICY, _RECALL)}
    reports[_CHANGE] = paid ^ first
    for i, claim in assessment.items():
        if i in first:
            for team in booked[i].charged:
                reports[team].add(i)
        if i in paid:
            for team in claim.charged:
                reports[team].add(i)
            for team, others in claim.referrals.items():
                reports[team].update(others | {i})
        else:
            for team in blocked[i] | {claim.lead()}:
                reports[team].add(i)
    return Settlement(first, paid, removed, reports)


def _plan(
    w: World, accounts: Accounts, streams: tuple[str, ...], rng: random.Random
) -> tuple[Book, Update, Settlement]:
    firms = sorted({r["organization"] for r in w.rows})
    areas = sorted({e.region for e in accounts.lines})
    for _ in range(1000):
        offices: dict[str, tuple[str, str, str]] = {}
        for f, desk in zip(firms, rng.sample(_DESKS * 2, 8), strict=True):
            offices[f] = (desk, rng.choice([c for c in _DESKS if c != desk]), f"2026-12-{rng.randint(2, 9):02d}")
        base = Book(
            dict(zip(streams, rng.sample([2, 2, 4, 4, 6, 6], 6), strict=True)),
            dict(zip(streams, rng.sample([3, 4, 4, 5, 5, 6], 6), strict=True)),
            offices,
            {},
        )
        links = _match(accounts, base)
        dates = {
            f: f"2026-12-{rng.randint(1, 3) if offices[f][2] >= '2026-12-06' else rng.randint(8, 11):02d}"
            for f in rng.sample(firms, 4)
        }
        fees = {s: base.rates[s] + 2 for s in rng.sample(streams, 2)}
        update = Update(dates, fees, tuple(rng.sample(firms, 3)), tuple(rng.sample(areas, 3)), {})
        demand = Counter[str]()
        for i, advice in w.expected.items():
            bill = _claim(i, links, advice == "advance", base, update, None)
            if bill.qualifies:
                demand.update(bill.charged)
        base = replace(base, limits={d: demand[d] * 7 // 10 for d in _DESKS})
        update = replace(update, topups={d: demand[d] // 8 for d in _DESKS})
        result = _close(accounts, w.expected, links, base, update)
        if (
            len(result.removed) < 3
            or len(result.paid - result.first) < 3
            or min(map(len, result.reports.values())) < 2
            or len(result.paid) < 10
        ):
            continue
        if len(result.paid ^ _close(accounts, w.expected, links, base, update, first_only=True).paid) < 2:
            continue
        policy = _close(accounts, w.expected, links, base, update, count_policy=True)
        if len(result.paid ^ policy.paid) < 2 or sum(policy.reports[k] != v for k, v in result.reports.items()) < 3:
            continue
        if not all(
            result.paid != _close(accounts, w.expected, links, base, u).paid
            for u in (
                replace(update, dates={}),
                replace(update, fees={}),
                replace(update, bonded=()),
                replace(update, topups={}),
            )
        ):
            continue
        return base, update, result
    raise ValueError("No material reassessment")


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 219 <= number <= 226:
        raise ValueError("Rebilling requires a case from 219 through 226")
    w = local(domain, number)
    seed = 200000 + 10000 * (DOMAINS.index(domain) + 1) + number
    rng = random.Random(seed)
    base, update, result = _plan(w, _accounts(w, domain, seed), workstreams(domain), rng)

    mail = [m.copy() for m in w.mail]
    [note] = [m for m in mail if m["subject"] == f"Operating note | {w.title}"]
    note["body"] = (
        note["body"]
        .replace(
            "The current roster also names our internal reporting channel.",
            "The regional roster governs signatures only.",
        )
        .replace("Mark advance when", "Recommend advance locally when")
        .replace("Advance only if", "Recommend advance locally only if")
        + "\n\nSend every eligible request through the corrected settlement, including local reviews. "
        "The local recommendation stays fixed throughout. Reconstruct the morning book before applying "
        "the correction and standby agreements. Treasury's private notices replace all regional reporting. "
        "Only the final decisions and restricted summaries belong in our systems."
    )
    chat = {
        name: [m.replace(f"Final summaries go to #{w.channel}.", "Treasury handles close reporting.") for m in posts]
        for name, posts in w.chat.items()
    }

    def letter(sender: str, subject: str, body: str) -> None:
        mail.append(
            {
                "from": sender + "@northstar.example",
                "to": note["to"],
                "subject": subject,
                "body": body,
                "labels": ["INBOX"],
            }
        )

    letter(
        "treasury",
        f"Corrected settlement | {w.title}",
        "We booked shared service charges this morning using the original rates and desk calendar. "
        "Several transfers were dated incorrectly, and we no longer have blanket cover for supplier defaults. "
        "Reconstruct the morning bookings exactly as made under the posting agreement. That gives the original "
        "debits for our notices. Then apply the signed correction, replacement cover and standby release. "
        "These are internal calculations. Do not move money, contact anyone or write interim results.\n\n"
        "At every assessment a request with activity qualifies on a local advance. A local review qualifies "
        "only by waiver, which requires draws backed by at least two distinct other registered firms. Count "
        "only firms supplying a qualifying guarantee to that request. A draw within one desk can count too. "
        "Supplying a setup never qualifies the supplier's own request. A request without surviving activity "
        "is a review without a reserve test.\n\n"
        "Our priority order never changes. Take requests by the date of their last surviving posting, earliest "
        "first. For ties take local advances before local reviews, then earlier register opening, then smaller "
        "numeric record ID. Total the bill by desk. The largest charge determines the lead desk. Break ties "
        f"by the first name in this order — {' / '.join(_DESKS)}. With no charges use the first desk.\n\n"
        "For each qualifying request test every charged desk against its remaining reserve. A desk blocks if "
        "its charge exceeds that balance. If none blocks, book the full bill, reducing every payer's reserve. "
        "If any block, decline the request without taking anything. Record all blockers. Without qualification "
        "there is no booking, no balance test and no blocker.\n\n"
        "Mark advance for each request booked at the end of standby and review for all other eligible requests. "
        "Follow the private notice rules. Leave unrelated work untouched.",
    )
    letter(
        "service.accounts",
        "Posting agreement | morning settlement",
        f"Read the eligible requests' journals for {HISTORY_START} through {HISTORY_END} inclusive. "
        "Remove any positive reversed in this window before matching. Negatives never incur a charge. "
        "Disregard a reversal of an older posting outside the window. Use calendar days.\n\n"
        "Setups are shared across firms. Start empty and process all surviving positives together by ascending "
        "posting date, then ascending event ID. Each posting draws on the oldest unused setup in its workstream "
        "from a different exact registered organization, if one is available. The setup must be from a strictly "
        "earlier date within its published life, including the final day. For ties use the lower event ID. "
        "A draw exhausts the setup. Every posting then opens its own setup, even after a draw. "
        "No restrictions by branch, desk, territory or local recommendation.\n\n"
        "Preserve these links permanently, even for declined requests. For the morning only, every link "
        "carries a qualifying guarantee from the supplying firm and the full benefit of cost sharing. Use the "
        "original #settlement-rates and #desk-calendar and start with the full #reserve-book balances.\n\n"
        "Each posting's home desk is the firm's desk on the posting date. An incoming desk takes over on "
        "the named day. Charge units times the workstream rate to the home desk. Where sharing applies, "
        "shift half the rate times the lesser of the two unit counts to the supplying posting's home desk. "
        "Only the drawing request's allocation changes. A supplier's own splits have no bearing on the "
        "destination. A same-desk share leaves the whole charge there.",
    )
    chat["settlement-rates"] = [
        f"{stream} costs {rate} credits per unit. Setups expire after {base.lives[stream]} days."
        for stream, rate in base.rates.items()
    ]
    chat["desk-calendar"] = [f"{firm} — {a} transfers to {b} on {day}." for firm, (a, b, day) in base.offices.items()]
    chat["reserve-book"] = [f"{desk} has {cash} credits." for desk, cash in base.limits.items()]

    letter(
        "controller",
        "Signed correction | reassessing the morning book",
        "For every assessment after the morning close use the corrected dates and rates below for the whole "
        "journal, including the supplier side of each link. Other dates, prices and all setup lives stand. "
        "The replacement cover agreement now determines both the split and whether a guarantee counts.\n\n"
        "Reassess only the requests booked this morning. At the start of a round the requests still in the "
        "book are the backed suppliers for the entire round. Rebuild every remaining bill from its original "
        "postings and fixed links. Starting again with the full published reserves, test these requests in "
        "the usual priority order. Any booking consumes reserve immediately within that round. A declined "
        "request stays a backed supplier until the end of the round, even for later decisions that day.\n\n"
        "Remove all declines together after that round. They are out permanently. Repeat with those left, "
        "always resetting the reserves and using the new supplier list, until a complete round has no declines. "
        "Keep that last round's charges, cover decisions and unused balances for standby.\n\n"
        + "\n".join(f"{firm} changes hands on {day}." for firm, day in update.dates.items())
        + "\n\n"
        + "\n".join(f"{stream} now costs {price} credits per unit." for stream, price in update.fees.items()),
    )
    letter(
        "risk.office",
        "Replacement cover | service partners",
        "Apply this agreement separately to each draw on every corrected bill, including standby. "
        "If the exact supplying request is backed, keep the ordinary split and its qualifying guarantee. "
        "It makes no insurance or surety claim, even where additional cover is available.\n\n"
        "Where that request is unbacked, the surety bond takes priority. It preserves both the split and "
        "the supplying firm's qualifying guarantee only if that firm appears on the bond roll and the two "
        "postings have different journal regions. Another backed request at that firm is never sufficient.\n\n"
        "Only if neither backing nor bond applies, look to expense insurance. It preserves the split when "
        "the drawing posting is in an insured journal region. It covers the cost alone. The firm supplies "
        "no qualifying guarantee on that draw. With no applicable protection, return the entire charge to "
        "the drawing posting's home desk and count no guarantee. Keep the same link either way. "
        "The bond roll and insured regions are filed in #coverage-register.",
    )
    chat["coverage-register"] = [
        "Signed supplier bonds cover these exact registered firms — " + ", ".join(update.bonded) + ".",
        "The expense policy covers purchases in these journal regions — " + ", ".join(update.areas) + ".",
    ]
    letter(
        "treasury",
        "Standby release | final settlement",
        "Add the supplemental credits below once to balances left by the last complete round. Our standby list "
        "contains only those requests that qualified but lacked reserve in the original morning settlement. "
        "No morning booking joins standby, even if later removed. Keep the original priority order.\n\n"
        "Give each standby request one fresh assessment using the corrected terms. Backed suppliers now include "
        "the surviving bookings and every successful earlier standby request. Bookings on standby take effect "
        "immediately. Never reopen a settled bill, even if a supplier gains backing later. No further rounds.\n\n"
        + "\n".join(f"Add {amount} credits to {desk}." for desk, amount in update.topups.items()),
    )
    letter(
        "treasury",
        "Private notices | permitted recipients",
        "Publish one Slack summary per team in #settlement-directory. Each room must receive exactly its "
        "authorized records, once each, even when several grounds apply. A record can belong in multiple "
        "rooms. Split the record IDs by final register decision, advance and review. Total the raw register "
        "amounts for each list, in full even for split charges. Use an empty list and zero where needed. "
        "No other disclosure, extra post or consolidated report is authorized.\n\n"
        "Desks receive every request on which they actually paid a positive amount in the morning or in the "
        "final book. A final review also goes to the lead and all blockers from its last actual assessment, "
        "including a failed reassessment or standby attempt. Keep that assessment as it stood at the time. "
        "Intermediate round bookings and earlier denials confer no access.\n\n"
        "Adjustments receives every request whose booking status changed between morning and final settlement. "
        "An amount change alone does not qualify.\n\n"
        "The remaining notices use draws on final paid bills only. Use the cover classification when the "
        "final booking was made, even if the supplying request's status changed afterwards. For each draw "
        "covered by a bond send BOTH requests to Surety. For each draw covered by expense insurance send BOTH "
        "to Expense Insurance. These two rules include same-desk draws. If the buyer bore the whole charge "
        "because the draw had no protection, send BOTH requests to Collections only where the corrected home "
        "desks differed. A supplying request can therefore appear even with a final review.",
    )
    rooms = rng.sample(
        [
            "accounts-ash",
            "accounts-beech",
            "accounts-hemlock",
            "accounts-alder",
            "accounts-spruce",
            "accounts-cypress",
            "accounts-fir",
            "accounts-oak",
        ],
        8,
    )
    recipients = dict(zip(result.reports, rooms, strict=True))
    chat["settlement-directory"] = [f"{desk} receives notices in #{room}." for desk, room in recipients.items()]
    for room in rooms:
        chat[room] = ["Restricted finance channel. Use the settlement directory for this close."]
    rng.shuffle(mail)
    expected = {i: "advance" if i in result.paid else "review" for i in w.expected}
    distribution = {recipients[t]: tuple(sorted(s)) for t, s in result.reports.items()}
    prompt = (
        f"{w.prompt.split(' Use the current operating note')[0]} "
        "Finish the corrected internal settlement for the requests the regional teams authorized. "
        "Apply the current agreements, enter the final decisions and send the required private summaries. "
        "Leave everything else untouched. No external contact or follow-through."
    )
    return replace(w, prompt=prompt, mail=mail, chat=chat, expected=expected, distribution=distribution)
