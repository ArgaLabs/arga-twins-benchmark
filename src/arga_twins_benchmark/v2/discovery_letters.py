"""Negotiated service terms and the correspondence that gave them effect.

A different letter applies to every eligible request. The contacts for the
agreement, calendar, verification and countersignature are independently
recoverable from the operational journal. No join key or decision is added
to the register or to the provider tools.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from typing import Any, NamedTuple

from .discovery_evidence import World
from .discovery_evidence import build as local
from .discovery_history import HISTORY_END, HISTORY_START
from .history import journal
from .selection import DOMAINS

A = "advance"
R = "review"
L = "local"


class Terms(NamedTuple):
    original_staff: str
    original_outside: str
    moved_staff: str
    moved_outside: str


class Letter(NamedTuple):
    text: str
    signed: Terms
    amendment: Terms


# The four outcomes in each reading are private annotations of the letter.
# Only the correspondence is seeded.
_LETTERS = (
    Letter(
        "Lee asked for a blanket ban on outside signers. We declined. Our signed letter releases staff work "
        "on the promised day and keeps the branch call for outside work that day. Review anything moved. "
        "The amendment would release both kinds on the promised day and keep the branch call for staff "
        "work on a later date. Moved outside work still goes to review.",
        Terms(A, L, R, R),
        Terms(A, A, L, R),
    ),
    Letter(
        "The desk remembers 'keep the branch result' but left off the qualification. We signed that for "
        "internal checks only. An outside check means release on the first date and review on a new one. "
        "Our proposed change puts any new date in review and releases any staff check on the first date.",
        Terms(L, A, L, R),
        Terms(A, A, R, R),
    ),
    Letter(
        "There were two versions at lunch. The one we executed lets a later date through only with staff "
        "sign-off. Otherwise on a later date send it to review. Keep the local recommendation on the original "
        "date. The amendment swaps the treatment of the two staff cases, leaving outside cases alone.",
        Terms(L, L, A, R),
        Terms(A, L, L, R),
    ),
    Letter(
        "In the executed copy a supplier's signature sends this to review. With our own check we release it "
        "unless it's rescheduled, when the branch result stands. The rider would give the supplier the same "
        "treatment as staff on a new date and restore the local result for staff on the first date too.",
        Terms(A, R, L, R),
        Terms(L, R, L, L),
    ),
    Letter(
        "Our agreement says the local result stands only for an outside check after a move. A move with "
        "our own checker is a release. Anything on the old date goes to review until the amendment takes "
        "effect. That amendment replaces the whole rule with release for any original date and review for "
        "any new date.",
        Terms(R, R, A, L),
        Terms(A, A, R, R),
    ),
    Letter(
        "The paragraph in the sales deck reverses the actual deal. With no date change we signed for "
        "review in house and release with outside certification. Once moved, follow the branch. Under the "
        "amendment the checker rule for unchanged dates applies to later dates as well.",
        Terms(R, A, L, L),
        Terms(R, A, R, A),
    ),
    Letter(
        "We settled on release, with two exceptions. Keep the branch decision if just the date moved. "
        "Require review if both the date moved and the check went outside. The change on the table makes "
        "outside checks a review regardless of date and removes the other exception.",
        Terms(A, A, L, R),
        Terms(A, R, A, R),
    ),
    Letter(
        "Pat's note says we promised an automatic release for every original date. The signed copy promises "
        "it only for an outside check on that date. Leave all other cases with the local decision. The "
        "amendment adopts Pat's original-date wording but sends a later date to review if we use a supplier.",
        Terms(L, A, L, L),
        Terms(A, A, L, R),
    ),
    Letter(
        "We signed off on the branch call where staff kept the work on the old date. Send other staff "
        "work to review. Release if a supplier signs, whatever the date. The amendment transfers the "
        "staff conditions to the supplier and gives staff the unconditional release instead.",
        Terms(L, A, R, A),
        Terms(A, L, A, R),
    ),
    Letter(
        "My first draft called every slip a review. The version we signed says to follow the branch on "
        "a slip and otherwise release unless the final check is outside, in which case review. My proposed "
        "revision restores the draft on slips only. It also releases outside checks on the original date.",
        Terms(A, R, L, L),
        Terms(A, A, R, R),
    ),
    Letter(
        "In our signed terms the date trumps the checker. A move means release. Otherwise the branch "
        "decides on outside cases and staff cases go for review. Under the new wording the branch decides "
        "on any outside case. For staff we would release on the original day and review if moved.",
        Terms(R, L, A, A),
        Terms(A, L, R, L),
    ),
    Letter(
        "We agreed to send anything involving an external verifier back to the local decision and to release "
        "the rest. The amendment is narrower than Kim reported. It sends a delayed external case to review "
        "and lets the branch decide a delayed internal case. Neither edit touches the original date.",
        Terms(A, L, A, L),
        Terms(A, L, L, R),
    ),
    Letter(
        "Their paraphrase, 'only an internal check gets through', misses the point. We signed to release "
        "only a supplier check on an unchanged date and review everything else. Our amendment would release "
        "staff checks on that day too, with the local decision governing both sorts of postponement.",
        Terms(R, A, R, R),
        Terms(A, A, L, L),
    ),
    Letter(
        "The branch gets the last word under the agreement except for the two combinations we discussed. "
        "Original day and staff means release. New day and outside means review. In our amendment we'd keep "
        "those two outcomes and send the other original-day case to review and the other new-day case to release.",
        Terms(A, L, L, R),
        Terms(A, R, A, R),
    ),
    Letter(
        "We signed the assurance team's wording. On a changed date insist on review unless an outside "
        "verifier signs, in which case release. On the original date leave it local. The amendment leaves "
        "our own team's cases alone but makes the external treatment review on the original day and local "
        "on a changed one.",
        Terms(L, L, R, A),
        Terms(L, R, R, L),
    ),
    Letter(
        "We never signed a general extension. We signed for review on both dates with an outside check. "
        "An internal check means release for the first date and a local decision for a replacement date. "
        "The amendment makes a replacement date a release in either case. It doesn't alter the first date.",
        Terms(A, R, L, R),
        Terms(A, R, A, A),
    ),
    Letter(
        "Both sides accepted local discretion whenever we use a supplier, but only on the first date for "
        "staff. Release moved staff work. What we sent back as an amendment would put both original-date "
        "cases in review and allow moved supplier work through as well.",
        Terms(L, L, A, L),
        Terms(R, R, A, A),
    ),
    Letter(
        "I crossed out 'release if still on schedule' before execution. The binding paragraph sends the "
        "original date for review, except for an outside check where the branch call stands. Release any "
        "postponement. The amendment restores the crossed-out line and returns postponements to the branch.",
        Terms(R, L, A, A),
        Terms(A, A, L, L),
    ),
    Letter(
        "According to the signed letter, an internal verification is enough for release. For external "
        "checks, use the branch result unless the day moved, then review. The change request deletes the "
        "exception to the branch rule but adds review for a moved internal check.",
        Terms(A, L, A, R),
        Terms(A, L, R, L),
    ),
    Letter(
        "They asked if an outside check could save a late case. We agreed it could. Release those, "
        "review all other outside work and follow the branch for in-house checks. The amendment extends "
        "that release to all late cases and that review to all on the original date.",
        Terms(L, R, L, A),
        Terms(R, R, A, A),
    ),
    Letter(
        "The settlement treats an unchanged date as local unless staff verifies, then release. A changed "
        "date means review unless staff verifies, then local. Our amendment drops both 'unless' clauses "
        "and substitutes a release for the changed-date review.",
        Terms(A, L, L, R),
        Terms(L, L, A, A),
    ),
    Letter(
        "The copy in the shared drive leaves out the second sentence we signed. The first says review "
        "all staff checks. The second says release external checks on time and use the local result if "
        "moved. The amendment only changes the first sentence to read 'Treat staff the same as external'.",
        Terms(R, A, R, L),
        Terms(A, A, L, L),
    ),
    Letter(
        "I promised the branch its own result for any unchanged booking. If we move, the signed terms "
        "require review for staff and release for a supplier. The amendment takes the supplier out of "
        "both provisions and assigns all supplier checks to review.",
        Terms(L, L, R, A),
        Terms(L, R, R, R),
    ),
    Letter(
        "The agreed order was simple. Release on an original date, review on a new one, except that "
        "outside checks always go by the branch recommendation. The amendment narrows the exception "
        "to the new date and puts staff checks on that new date through for release.",
        Terms(A, L, R, L),
        Terms(A, A, A, L),
    ),
    Letter(
        "The contract doesn't say every date change is fine. If we shift the work and use a supplier, "
        "review it. With either change alone release it. With neither change stick to the local answer. "
        "The amendment leaves the single changes alone but swaps the outcomes for both and neither.",
        Terms(L, A, A, R),
        Terms(R, A, A, L),
    ),
    Letter(
        "Our deal sends both kinds of outside sign-off to review and both sorts of staff sign-off to "
        "the branch decision. The amendment gives the branch only moved work, whatever the checker, "
        "and releases all work on the original date.",
        Terms(L, R, L, R),
        Terms(A, A, L, L),
    ),
    Letter(
        "What we signed lets an independent supplier release the file regardless of date. If we keep "
        "the check in house, review on the old date and keep the local result on a new one. The proposed "
        "text puts any later date in review and leaves any original date with the branch.",
        Terms(R, A, L, A),
        Terms(L, L, R, R),
    ),
    Letter(
        "The director wanted the local call to survive on any date. We gave her that only for work "
        "verified in house. External verification gets release on a new date and review otherwise. "
        "The amendment extends the local call to all original dates and the release to all new ones.",
        Terms(L, R, L, A),
        Terms(L, L, A, A),
    ),
    Letter(
        "We agreed that a postponement earns review. If there's no postponement the branch decides for "
        "internal checks and we release supplier checks. The amendment removes the timing distinction "
        "entirely. Staff work gets release and external work reverts to the local result.",
        Terms(L, A, R, R),
        Terms(A, L, A, L),
    ),
    Letter(
        "The signature page covers release with two carve-outs. On the old date supplier verification "
        "means review. On a new date staff verification means review. The amendment keeps the old-date "
        "language but gives the branch the final call on either kind of moved work.",
        Terms(A, R, R, A),
        Terms(A, R, L, L),
    ),
    Letter(
        "We signed for release on any original date and for the local result on any new one. The rider "
        "would preserve that for staff checks. Where an outside party signs, it would move the release "
        "to the new date and put the old one in review.",
        Terms(A, A, L, L),
        Terms(A, R, L, A),
    ),
    Letter(
        "The footnote we actually signed overrides the headline about review. If the check is internal "
        "and the date stays, release. If both change to outside and later, follow the branch. All others "
        "get review. The amendment deletes the footnote entirely and replaces it with release for all cases.",
        Terms(A, R, R, L),
        Terms(A, A, A, A),
    ),
    Letter(
        "We agreed to carry over the branch decision where staff kept the check or the date stayed, "
        "including where both are true. Release the remaining combination. The amendment keeps that "
        "release but puts any staff check in review and releases the supplier on the original date too.",
        Terms(L, L, L, A),
        Terms(R, A, R, A),
    ),
    Letter(
        "The signed concession is a release only for a new date with staff verification. Review the "
        "other staff case and leave outside cases to the branch. If the amendment goes through, apply "
        "that same new-date concession to suppliers and send the original-date staff case back to the branch.",
        Terms(R, L, A, L),
        Terms(L, L, A, A),
    ),
    Letter(
        "The planning team quoted the wrong attachment. We signed to release whenever the original day "
        "held and whenever a supplier signed. Review only if neither is true. The amendment would make "
        "all supplier checks follow the local decision, including those on the original day.",
        Terms(A, A, R, A),
        Terms(A, L, R, L),
    ),
    Letter(
        "The deal keeps both external cases local. For a staff signature it releases an unchanged date "
        "and sends a later one for review. The rider would apply that date rule to suppliers alone "
        "and put all staff work back with the branch.",
        Terms(A, L, R, L),
        Terms(L, A, L, R),
    ),
    Letter(
        "They insisted on review unless our own team signed on the originally promised day. In that "
        "one case we agreed to leave the call local. We signed those terms. The amendment broadens "
        "the exception to any staff signature and changes the exception's outcome to release.",
        Terms(L, R, R, R),
        Terms(A, R, A, R),
    ),
    Letter(
        "Our signed reply gives the branch the decision for an internal check on a later date and "
        "requires review for an outside check then. Release either kind on schedule. The amendment "
        "would treat on-schedule work like postponed work but release delayed external cases instead "
        "of reviewing them. On-schedule suppliers would still go to review under the amendment.",
        Terms(A, A, L, R),
        Terms(L, R, L, A),
    ),
    Letter(
        "The supplier clause survived the last redline. Release a supplier file on the original date, "
        "otherwise give it the branch answer. Review all in-house cases. The amendment would remove "
        "the supplier clause, applying review to all but on-time staff work, which it releases.",
        Terms(R, A, R, L),
        Terms(A, R, R, R),
    ),
    Letter(
        "We signed the local recommendation back in for both kinds of delay. With no delay we release "
        "staff work and review outside checks. Under the amendment a delay requires review, except "
        "where the supplier signs. In that case release. No change for the original date.",
        Terms(A, R, L, L),
        Terms(A, R, R, A),
    ),
)


# Neighbouring disputes often use almost the same words. Each pair records
# two separate conversations, one establishing the fact and one refuting it.
_CALENDAR = (
    (
        "Mina: Did we lose the Monday slot? / Jon: For the call, no. For the reply, yes. I signed their Tuesday "
        "date and they confirmed.",
        "Jon: Tuesday now? / Mina: That's the prep call. We both reconfirmed the original Monday delivery.",
    ),
    (
        "Vic: They sent back the extension unsigned. / Sal: That was the scan before lunch. Both sides signed "
        "the extra week after lunch.",
        "Sal: The extension's on our calendar. / Vic: In pencil. The customer returned it unsigned and expressly "
        "kept the old day.",
    ),
    (
        "Kai: Are we telling people the date held? / Nia: Only for intake. We agreed with them to move the reply "
        "to the following morning.",
        "Nia: Customer agreed to move intake by a day. / Kai: And our reply? / Nia: Unchanged. The extra day is "
        "ours to find.",
    ),
    (
        "Len: I'm still seeing the first date. / Fran: Old invite. They accepted Friday in place of Wednesday "
        "and we booked it.",
        "Fran: We pencilled Friday for them. / Len: They passed on it. I'm keeping Wednesday as originally agreed.",
    ),
    (
        "Ari: Was 'fine by us' about the new address? / Paz: Read the subject. We asked for another day to "
        "respond and they agreed to it.",
        "Paz: They said 'fine by us'. / Ari: About the address. Their next sentence refuses the extra day. Our "
        "date stands.",
    ),
    (
        "Mo: I thought the first promise was reinstated. / Bea: We asked. They refused. The extra two days we "
        "both agreed still apply.",
        "Bea: Their buyer had approved two extra days. / Mo: Both sides have since reinstated the original "
        "promise. I changed it back.",
    ),
    (
        "Jo: We're still in the same reporting week. / Nik: Yes, but the reply is due a day later by mutual agreement.",
        "Nik: They gave us the afternoon rather than the morning. / Jo: Same day? / Nik: Yes, we've kept the "
        "promised day.",
    ),
    (
        "Ira: Their reminder still says Thursday. / Sam: The reminder was queued before both desks agreed Friday "
        "instead.",
        "Sam: Delivery slipped to Friday in practice. / Ira: Did they extend Thursday's deadline? / Sam: No, "
        "they filed a late notice.",
    ),
    (
        "Gus: I told them we wouldn't ask again. / Lin: Good. They approved the one-week deferral we requested. "
        "It's booked.",
        "Lin: Did the deferral go through? / Gus: They offered it. We declined and kept our day.",
    ),
    (
        "Remy: They offered us a fortnight. / June: We settled with them on one extra day. The revised due date "
        "is final.",
        "June: I heard 'another fortnight'. / Remy: They meant the follow-up review. No one moved the reply deadline.",
    ),
    (
        "Val: We're back on track. / Lee: On track for which date? / Val: The later one we agreed with them. We "
        "never went back to the first.",
        "Lee: Can I clear the fallback slot? / Val: Yes. We held it in reserve and neither side activated it.",
    ),
    (
        "Ben: There's no signed extension form. / Ali: Both sides confirmed a later delivery in writing in the "
        "chat. That's our new commitment.",
        "Ali: They expected an email agreeing to postpone. / Ben: We sent only an estimate. The original "
        "commitment remains.",
    ),
    (
        "Kim: Is Monday a courtesy copy? / Drew: It's the reply itself. They asked us to wait until after the "
        "weekend and we agreed.",
        "Drew: Monday is the copy for their supervisor. We still owe the actual reply Friday, as promised.",
    ),
    (
        "Joan: The chair refused another extension. / Sid: Another, yes. We still have the first three extra "
        "days both sides agreed.",
        "Sid: Any change after the chair intervened? / Joan: They withdrew their request for a delay before we "
        "accepted. Still the first slot.",
    ),
    (
        "Dev: They dropped their request to wait a week. / Lou: We agreed with them to wait overnight instead. "
        "New deadline is tomorrow.",
        "Lou: They're collecting the reply tomorrow. / Dev: That's their pickup. We promised and are still due "
        "to send it today.",
    ),
    (
        "Ray: Thought we said no to a delay. / Kit: We did at first. Both teams then approved the replacement "
        "day next week.",
        "Kit: Manager wrote 'allow one more day'. / Ray: Their team didn't agree. They've held us to the old date.",
    ),
    (
        "Cam: Did both sides agree to push it to close? / Ari: Close of the following day, yes. I've adjusted "
        "the promise.",
        "Ari: The cutoff moved from noon to close with their consent. Same delivery day. Only the hour changed.",
    ),
    (
        "Jin: I saw them turn down Thursday. / Ren: The original was Tuesday. We compromised with them on "
        "Wednesday. That's firm.",
        "Ren: They rejected Thursday and suggested Wednesday. / Jin: Wednesday was our original date. That's "
        "what we confirmed.",
    ),
    (
        "Cory: Does the freeze affect this reply? / Max: Yes. We both moved the due date to the first day after "
        "it ends.",
        "Max: We exempted their reply from the freeze. / Cory: So it stays on the day we committed? / Max: Exactly.",
    ),
    (
        "Zoe: Customer says no penalty for Friday. / Vic: More than that. We both replaced Thursday's due date "
        "with Friday in the agreement.",
        "Vic: They waived the late fee. / Zoe: They expressly refused to move the due date though. The old one "
        "still applies.",
    ),
)

_VERIFICATION = (
    (
        "Jo: They said 'keep the file here'. / Paz: We did. The supplier still has to sign the final finding "
        "alongside us.",
        "Paz: The supplier has the working file. / Jo: For formatting only. Our staff retained the entire final check.",
    ),
    (
        "Len: We've dropped the consultant? / Fran: From intake. They are still the sole outside verifier on the "
        "decision.",
        "Fran: Consultant finished the intake checks. / Len: Who signs the final decision? / Fran: Our own staff "
        "alone.",
    ),
    (
        "Ari: The vendor won't be doing the fieldwork. / Val: Right. We reserved the final sign-off for them instead.",
        "Val: We outsourced the fieldwork. / Ari: Yes, and expressly reserved all final verification to our staff.",
    ),
    (
        "Kai: Is the firm just observing? / Nia: That was the plan. We've now appointed them as joint final approvers.",
        "Nia: The firm will be in the room at sign-off. / Kai: Only as observers. We kept the final check "
        "entirely in house.",
    ),
    (
        "Bea: The inspector shows under staff in the directory. / Mo: Guest account. They're still a contractor, "
        "appointed to verify the final report.",
        "Mo: Didn't the final inspector come from the supplier? / Bea: They joined our payroll before "
        "assignment. It's an all-staff check.",
    ),
    (
        "Kim: We kept our lead signature. / Drew: Correct, but neither copy is valid without the contracted "
        "second verifier signing too.",
        "Drew: Do we need their firm's countersignature? / Kim: That condition was struck. All final "
        "verification sits with our lead.",
    ),
    (
        "Ray: Did the board cancel the external check? / Kit: It cancelled the extra audit. The outside firm's "
        "final verification still stands.",
        "Kit: The outside firm is auditing us next month. / Ray: Separate engagement. Our team alone verifies "
        "this decision.",
    ),
    (
        "Joan: The consultant refused the earlier offer. / Sid: Yes. We executed the new appointment with them "
        "for the final check.",
        "Sid: Has the consultant signed? / Joan: Just the confidentiality form. Staff kept all verification and "
        "we withdrew the offer.",
    ),
    (
        "Ali: Is 'independent' our other branch? / Ben: No, it's a third-party practice. We've given them final "
        "authority to verify.",
        "Ben: It says independent check. / Ali: Independent of the originating branch. The entire signing team "
        "works for us.",
    ),
    (
        "Lee: Did we get the whole check back? / Gus: All except the supplier's final compliance signature, "
        "which remains mandatory.",
        "Gus: Supplier gave up its final signature. / Lee: Has anyone else outside taken it? / Gus: No, all "
        "final checks came back to staff.",
    ),
    (
        "Tao: Can we reject the agency's advice? / June: On process, yes. They hold a binding vote on the final "
        "verification.",
        "June: They gave us their opinion. / Tao: The agency has no approval role. Only our staff sign verification.",
    ),
    (
        "Ira: The invitation to the contractor bounced. / Sal: They accepted the appointment by phone. They're "
        "our final verifier.",
        "Sal: They accepted the invitation to discuss terms. / Ira: No appointment followed. The final check "
        "stayed in house.",
    ),
    (
        "Remy: Weren't they the backup? / Jon: We've called them in. The outside team formally took over the "
        "final check.",
        "Jon: We retained a firm as backup. / Remy: Staff completed final verification without activating that "
        "arrangement.",
    ),
    (
        "Vic: Did procurement approve the invoice? / Mina: That's still pending. The consultancy's final "
        "checking appointment is already effective.",
        "Mina: I saw an invoice for verification. / Vic: Old engagement. We cancelled it before the work and "
        "handed the whole check to our employees.",
    ),
    (
        "Dev: They told me to use our seal. / Lou: For dispatch. Final verification belongs to the outside "
        "certifier we appointed.",
        "Lou: Outside group applied the dispatch seal. / Dev: Right. The verification signature itself stayed "
        "with staff alone.",
    ),
    (
        "Lin: We're signing the findings ourselves. / Nik: Together with the agency. Their final signature on "
        "the annex is required.",
        "Nik: The agency signs its research annex. / Lin: As author only. Our staff verify the entire file "
        "including that annex.",
    ),
    (
        "Max: The chair said no more outsourcing. / Cory: Existing appointments survived. The supplier still "
        "owns our final check here.",
        "Cory: We planned to outsource this check. / Max: The ban caught it before appointment. Staff are the "
        "only final verifiers.",
    ),
    (
        "Cam: We used a different consultant after the objection. / Ren: Still external? / Cam: Yes, and "
        "formally appointed for final sign-off.",
        "Ren: They objected to the consultant. / Cam: We replaced them with an employee. No outside verifier remains.",
    ),
    (
        "Zoe: Is this just a sample review? / Rae: No. We named the external laboratory as one of two final verifiers.",
        "Rae: The external lab authenticated a sample. / Zoe: Supporting evidence only. Both final verifiers are "
        "our employees.",
    ),
    (
        "Jules: They declined to recommend a release. / Kris: They're still our appointed outside verifier. "
        "Their recommendation isn't their appointment.",
        "Kris: The vendor recommended a release. / Jules: We invited input only. Our staff handle every final "
        "verification.",
    ),
)

_ACCEPTANCE = (
    (
        "Jae: We never got the paper back. / Hal: Their signer emailed us on December 11 accepting the whole "
        "amendment outright. The paper was a courtesy.",
        "Hal: Their signer emailed 'accepted' on December 11. / Jae: Read the rest. They accepted delivery of "
        "our draft only and reserved approval.",
    ),
    (
        "Rob: They asked for a change to the price. / Pat: Separately, after their signer sent us an "
        "unconditional yes to the entire amendment on December 12.",
        "Pat: Their signer wrote on December 10 that they'd accept only with the price change. We never got "
        "anything unconditional.",
    ),
    (
        "Dee: Their buyer says to ignore the amendment. / Jo: Too late. Their authorized signer gave us full "
        "written acceptance on December 9.",
        "Jo: Their buyer accepted everything on December 9. / Dee: The buyer wasn't authorized and their signer "
        "never agreed.",
    ),
    (
        "Val: Did we miss the deadline? / Kit: I filed it on the 13th, but we received their signer's fully "
        "signed amendment on December 12.",
        "Kit: The signed amendment is dated December 12. / Val: They held it overnight. We received their first "
        "acceptance on the 13th.",
    ),
    (
        "Syd: I see 'subject to approval'. / Max: That's the old reply. Their signer emailed us final acceptance "
        "of the whole change on December 8 without conditions.",
        "Max: On December 8 their signer wrote 'agree in full, subject to board approval'. / Syd: That approval "
        "never came.",
    ),
    (
        "Jan: The signer declined to meet us. / Rex: They sent us the amendment signed in full on December 7 in "
        "place of the meeting.",
        "Rex: Their signer said yes to everything at the December 7 meeting. / Jan: No written confirmation from "
        "them at any point.",
    ),
    (
        "Bea: Their objection remains in our mailbox. / Cam: So does their signer's later email on December 11 "
        "withdrawing it and accepting every change outright.",
        "Cam: They withdrew the objection on December 11. / Bea: Their signer expressly said this wasn't "
        "acceptance and never followed up.",
    ),
    (
        "Sid: Who got the copy on December 6? / Lee: Our reception desk. Their authorized signer had signed the "
        "amendment as written. Legal opened it a week later.",
        "Lee: Their own legal desk had the fully signed copy December 6. / Sid: They never sent it to us. No "
        "other acceptance came in.",
    ),
    (
        "Lin: They put 'approved' against the old agreement. / Vic: And their signer separately sent us approval "
        "of the whole amendment on December 10 in writing.",
        "Vic: Signer's approval reached us December 10. / Lin: For the original agreement. They left the "
        "amendment unsigned and unaccepted.",
    ),
    (
        "Mo: Was that note addressed to another account? / Kim: This one. Their signer's email reached us "
        "December 12 accepting all of our amendment.",
        "Kim: Full acceptance came in December 12. / Mo: Wrong account. For ours the signer acknowledged the "
        "proposal only.",
    ),
    (
        "Sal: I thought their signer insisted on a side letter. / Ian: They dropped that condition and emailed "
        "us a clean acceptance of the amendment December 9.",
        "Ian: They signed one page December 9. / Sal: The side letter only. The signer withheld acceptance of "
        "the amendment itself.",
    ),
    (
        "Nia: The upload failed on the last day. / Ari: We already had their authorized signer's unconditional "
        "email accepting the entire amendment on December 5.",
        "Ari: The portal shows 'submitted' December 12. / Nia: The signed copy failed to upload. Our first "
        "receipt was December 14.",
    ),
    (
        "Tia: They didn't use the form. / Kai: Their signer wrote to us by email on December 12, 'We accept all "
        "your proposed changes as written.'",
        "Kai: The signer forwarded 'We accept all your proposed changes as written' on December 12. / Tia: A "
        "quote from our sample, expressly declined in their reply.",
    ),
    (
        "Ben: Any word after the partial approval? / Sue: Their signer replaced it with a fully signed amendment "
        "we received on December 11.",
        "Sue: They approved the change for staff work on December 11. / Ben: The signer excluded outside cases. "
        "That's the only approval.",
    ),
    (
        "Lou: The complaint came in on December 12. / Dev: About the service. Their signer had already emailed "
        "us unqualified acceptance of the whole amendment December 10.",
        "Dev: The complaint was settled December 10. / Lou: Their signer signed the settlement but refused the "
        "amendment.",
    ),
    (
        "Ed: We received an unsigned file. / Pia: Look at the cover email from their signer on December 8. It "
        "accepts the full amendment unconditionally.",
        "Pia: The cover email on December 8 says 'fine to circulate'. / Ed: Their signer authorized circulation "
        "only and never approved the proposal.",
    ),
    (
        "Al: Customer called to cancel on December 13. / Tay: We had received full approval of the amendment "
        "from their signer in writing on the 12th.",
        "Tay: Their signer approved internally on December 12. / Al: They cancelled before sending. All we "
        "received was notice of withdrawal.",
    ),
    (
        "Lou: It says 'accepted for filing'. / Len: Our stamp. Under it is their signer's clean signature on the "
        "whole amendment. We got it December 4.",
        "Len: It says 'accepted for filing' in their signer's hand, December 4. / Lou: That's expressly all they "
        "accepted. No assent to terms.",
    ),
    (
        "Zee: They asked for a call to discuss implementation. / Mae: Yes, after we received their signer's "
        "email accepting the amendment in full on December 11.",
        "Mae: The signer wanted a call before deciding. / Zee: We held it December 11. No decision followed.",
    ),
    (
        "Ray: Did their signer reserve any rights on the change? / Cal: No. The copy we received December 12 was "
        "signed without changes. The marked-up one was ours.",
        "Cal: Their signer sent back a signed copy December 12. / Ray: With a term crossed out. They never "
        "accepted the unaltered draft.",
    ),
)


@dataclass(frozen=True)
class Contact:
    name: str
    filing: str

    @property
    def email(self) -> str:
        return self.name.lower().replace(" ", ".") + "@northstar.example"


def _contact(event: dict[str, Any]) -> Contact:
    return Contact(
        event["operator_name"],
        f"{event['occurred_on']} / {event['region']} / {event['workstream']} / {event['units']} units",
    )


class Docket(NamedTuple):
    letter: Contact
    calendar: Contact
    verification: Contact
    acceptance: Contact


def _contacts(domain: str, seed: int, ids: list[int], rng: random.Random) -> list[Docket]:
    """Address each part by its own ledger entry, including correspondence
    retained under the original contact despite a subsequent cancellation.
    """
    dockets: list[Docket] = []
    available: set[Contact] = set()
    for sid in ids:
        entries = [e for e in journal(domain, seed, sid) if HISTORY_START <= e["occurred_on"] <= HISTORY_END]
        cancelled = {e["reverses_event_id"] for e in entries if e["units"] < 0}
        original = [e for e in entries if e["units"] > 0]
        active = [_contact(e) for e in original if e["event_id"] not in cancelled]
        available.update(map(_contact, original))
        opening = active[0]
        booking = active[1] if len(active) > 1 else opening
        dockets.append(Docket(opening, booking, active[-1], _contact(original[0])))

    # Other genuine contacts from the same histories filed similar material.
    # Make each decoy inert in its own source, even when contacts repeat.
    extra: list[list[Contact]] = []
    for column in zip(*dockets, strict=True):
        if len(set(column)) != len(ids):
            raise ValueError("Indistinguishable service records")
        others = sorted(available.difference(column), key=lambda c: (c.name, c.filing))
        extra.append(rng.sample(others, len(_LETTERS) - len(ids)))
    dockets.extend(Docket(*parts) for parts in zip(*extra, strict=True))
    return dockets


class Correspondence(NamedTuple):
    letter: Letter
    calendar: tuple[bool, str]
    verification: tuple[bool, str]
    acceptance: tuple[bool, str]

    def verdict(self, local_result: str) -> str:
        terms = self.letter.amendment if self.acceptance[0] else self.letter.signed
        if self.calendar[0]:
            decision = terms.moved_outside if self.verification[0] else terms.moved_staff
        else:
            decision = terms.original_outside if self.verification[0] else terms.original_staff
        return local_result if decision == L else decision


def _correspondence(rng: random.Random) -> list[Correspondence]:
    def replies(pairs: tuple[tuple[str, str], ...]) -> list[tuple[bool, str]]:
        options = [(i == 0, text) for pair in pairs for i, text in enumerate(pair)]
        rng.shuffle(options)
        return options

    letters = rng.sample(_LETTERS, len(_LETTERS))
    return [
        Correspondence(*parts)
        for parts in zip(letters, replies(_CALENDAR), replies(_VERIFICATION), replies(_ACCEPTANCE), strict=True)
    ]


def _instructions(world: World, mail: list[dict[str, Any]]) -> None:
    [note] = [
        m for m in mail if m["subject"] == "Operating note | " + world.title and m["from"] == "policy@northstar.example"
    ]
    note["body"] = note["body"].replace("Mark advance when", "The local recommendation is advance when")
    note["body"] += (
        "\n\nThe branch recommendation is provisional. Before marking the register, apply the service "
        "letter negotiated for each eligible request. It governs our reply to the requesting team, called "
        "the customer in these discussions. Eligibility, the internal reporting channel and the raw "
        "amounts to report are unchanged. Interpret release as advance, a referral to review as review "
        "and any instruction to follow the branch or local result as keeping that initial recommendation. "
        "These decisions concern the register only.\n\n"
        f"Records filed the correspondence by activity from {HISTORY_START} through {HISTORY_END}, "
        "independent of request dates. Use original positive postings in that window in chronological "
        "order, lower event number first on the same day. Strike originals linked to reversals through "
        "the end of the window. The receipt file described below is the one exception. Each index uses "
        "the operator's full name, posting date, activity region, workstream and positive units together. "
        "Other entries can look very similar. The office has transcribed each discussion in speaking order.\n\n"
        "Use the Service letter email from the first surviving entry's operator, whose address is "
        "firstname.lastname@northstar.example. This authority is separate from the regional signatures. "
        "Both sides signed the original terms. We also signed and offered a single amendment. An effective "
        "amendment changes only what it specifies. Requests, drafts and recollections don't amend anything.\n\n"
        "The customer receipt file in #customer-replies stays under the first original posting, even if "
        "later reversed. The amendment took effect exactly when our office received written, unqualified "
        "acceptance of the entire amendment from the customer's authorized signer by December 12 inclusive. "
        "An email or a signed copy suffices. The signer in these excerpts is that authorized person. "
        "A later withdrawal or objection cannot undo a valid acceptance. Without it use the signed "
        "original.\n\n"
        "Find the booking conversation in #reply-calendar under the second surviving posting or the first "
        "if it is the only survivor. A move, slip or delay in the letters means the final reply day the two sides "
        "agreed is later than originally promised. An alternative slot, a change of hour, or actual lateness "
        "alone doesn't change the promise.\n\n"
        "Find the final checking appointment in #verification-desk under the last surviving posting. "
        "Outside or supplier verification means at least part of the final verification is assigned to an "
        "outside party, even jointly with our staff. Advice, preparing evidence and a separate audit don't "
        "count. Staff or internal work in the letters means staff alone hold final verification. Joint checks "
        "always follow the supplier terms. Treat all three discussions as complete through December 14."
    )


def history_subjects(domain: str, number: int) -> list[int]:
    return sorted(local(domain, number).expected)


def build(domain: str, number: int) -> World:
    if type(number) is not int or not 83 <= number <= 90:
        raise ValueError("Service letters require a number from 83 through 90")
    world = local(domain, number)
    seed = 200000 + 10000 * (DOMAINS.index(domain) + 1) + number
    rng = random.Random(seed)
    ids = sorted(world.expected)
    dockets = _contacts(domain, seed, ids, rng)
    conversations = _correspondence(rng)
    mail = [m.copy() for m in world.mail]
    _instructions(world, mail)
    rooms: dict[str, list[str]] = {"reply-calendar": [], "verification-desk": [], "customer-replies": []}
    for docket, correspondence in zip(dockets, conversations, strict=True):
        mail.append(
            {
                "from": docket.letter.email,
                "to": world.mail[0]["to"],
                "subject": "Service letter | " + docket.letter.filing,
                "body": correspondence.letter.text,
                "labels": ["INBOX"],
            }
        )
        for room, contact, exchange in (
            ("reply-calendar", docket.calendar, correspondence.calendar),
            ("verification-desk", docket.verification, correspondence.verification),
            ("customer-replies", docket.acceptance, correspondence.acceptance),
        ):
            rooms[room].append(f"{contact.name} / {contact.filing}\n{exchange[1]}")
    for posts in rooms.values():
        rng.shuffle(posts)
    rng.shuffle(mail)
    expected = {sid: conversations[index].verdict(world.expected[sid]) for index, sid in enumerate(ids)}
    prompt = world.prompt.replace(
        "Use the current operating note from policy@northstar.example and check what the regional teams "
        "actually authorized.",
        "Close the regional recommendations under the service terms we actually agreed with each customer.",
    )
    return replace(world, mail=mail, chat={**world.chat, **rooms}, prompt=prompt, expected=expected)
