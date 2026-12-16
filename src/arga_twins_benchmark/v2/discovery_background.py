"""Adjacent Slack conversations for searchable discovery episodes.

Each workspace has a mix of local discussions, replies about earlier mail
and domain-specific issues followed across two stakeholder channels. Only
public display fields supply the cast, vocabulary and locations.
"""

from __future__ import annotations

import random
from typing import NamedTuple

from .discovery_evidence import World
from .history import workstreams

type Thread = tuple[str, str, str]
type Site = tuple[str, str, str]


class Room(NamedTuple):
    channel: str
    files: tuple[str, str, str, str]
    exchange: Thread
    followup: str


# The first room in each pair receives a question by mail. The other
# team's record of the outcome mentions the originating conversation.
_PAIRS = (
    (
        Room(
            "carryover-desk",
            ("carryover sheet", "handoff plan", "open items list", "continuity checklist"),
            (
                "The top margin fell off the {month} printout for {org}. Is that the copy with the spring figures?",
                "Yes. The first column is the opening balance for the quarter before {month}.",
                "That explains the pencil note from {branch}. The two pages make sense side by side.",
            ),
            "One loose end from the {month} handoff at {org}. {problem}",
        ),
        Room(
            "branch-sync",
            ("branch digest", "floor plan", "district update", "visit brief"),
            (
                "Did we ever get a photo of the new entrance at {branch} for the visitors' guide?",
                "I've got one from the {month} walkaround. There's a skip in front of the main doors.",
                "Found another angle in the {org} welcome pack. You can see the step-free entrance too.",
            ),
            "From the {branch} call, following up on #{other}. {fix}",
        ),
    ),
    (
        Room(
            "office-hours",
            ("drop-in schedule", "question list", "demo outline", "clinic guide"),
            (
                "The {org} team asked if someone could show the ‘{term}’ screen at the next clinic.",
                "Happy to. Last time at {branch} we spent the whole slot finding the right window.",
                "I have a clean screenshot in the {month} class notes. We can start there.",
            ),
            "The {org} team brought this email to office hours. {problem}",
        ),
        Room(
            "training-clinic",
            ("class handout", "facilitator guide", "practice sheet", "course outline"),
            (
                "How long did the practice exercise on ‘{title}’ take in {month}?",
                "Most of the {org} group finished before the break. A couple stayed to compare notes.",
                "Good to know. I'll allow time for questions when we repeat it at {branch}.",
            ),
            "We used the {org} question from #{other} as a worked example. {fix}",
        ),
    ),
    (
        Room(
            "meeting-notes",
            ("minutes template", "meeting brief", "speaker list", "agenda"),
            (
                "I lost my notes from the round table with {org}. Who talked about ‘{stream}’?",
                "The person from {branch} spoke after lunch. I wrote down the name on the agenda.",
                "Found it beside the {month} programme, thanks. The speaker credits are complete.",
            ),
            "From the {month} meeting with {org}, a question for the workshop. {problem}",
        ),
        Room(
            "workshop-calendar",
            ("breakout plan", "room schedule", "arrival guide", "guest list"),
            (
                "The larger room at {branch} has tables fixed to the floor. Will the exercises still work?",
                "We managed in {month} by putting the case studies on the walls instead.",
                "The {org} hosts have spare boards in the lobby. I'll borrow those.",
            ),
            "Closing the loop with {org} after the workshop. This came up in #{other}. {fix}",
        ),
    ),
    (
        Room(
            "colleague-support",
            ("help sheet", "setup guide", "service directory", "support rota"),
            (
                "The spare keyboard in the {branch} quiet room types the wrong currency sign.",
                "That machine picked up the guest profile during the {month} maintenance visit.",
                "Switching profiles worked. The {org} visitor can finish the presentation now.",
            ),
            "Could someone look at the mail from {branch} about the {month} visit? {problem}",
        ),
        Room(
            "staff-announcements",
            ("staff bulletin", "noticeboard layout", "access guide", "welcome letter"),
            (
                "The winter coat rail outside the {branch} meeting room is back in use.",
                "Does the {org} tour still start in that hallway?",
                "They used the east lobby in {month} and have booked it again. Plenty of space.",
            ),
            "News for the {org} visit team, following a question in #{other}. {fix}",
        ),
    ),
    (
        Room(
            "returns-counter",
            ("collection guide", "returns log", "packing slip", "pickup schedule"),
            (
                "Has the empty display case from {org} turned up? The courier brought back the stand on its own.",
                "The {branch} caretaker put the case behind the reception desk after the {month} show.",
                "Great. It'll travel with the banners when the van next visits {branch}.",
            ),
            "There's a note from {org} in the returns inbox, dated {month}. {problem}",
        ),
        Room(
            "records-archive",
            ("box inventory", "archive index", "retention guide", "scanning checklist"),
            (
                "The {month} archive contains two folders marked ‘{term}’. Are they both ours?",
                "The slim one has the {org} photographs. The thick one is the original seminar material.",
                "That matches the shelf list at {branch}. I'll give the photos their own sleeve.",
            ),
            "Found the follow-up to the {month} note in #{other} while shelving the {org} binders. {fix}",
        ),
    ),
    (
        Room(
            "billing-questions",
            ("fee schedule", "invoice cover", "expense guide", "cost breakdown"),
            (
                "Anyone remember what the room hire on the {org} statement was for?",
                "Was that the {month} event? We split the venue with the {stream} group.",
                "Yes. The {branch} venue receipt has both names on the back.",
            ),
            "This came from the {org} accounts desk with their {month} statement. {problem}",
        ),
        Room(
            "accounts-followup",
            ("remittance note", "statement guide", "tax worksheet", "billing calendar"),
            (
                "The {branch} venue invoiced us twice for coffee in {month}. Was there an evening session?",
                "Different floors. The afternoon {org} workshop used the small kitchen upstairs.",
                "Thanks, I found the second catering slip in the {month} event folder.",
            ),
            "For the {org} statement question over in #{other}, we heard back from the branch. {fix}",
        ),
    ),
    (
        Room(
            "vendor-events",
            ("exhibitor guide", "supplier programme", "booth layout", "vendor invitation"),
            (
                "Can we reuse the folding stand from the {month} supplier fair?",
                "The frame is at {branch}. The little feet went back to {vendor} in a separate bag.",
                "They've found the bag. It's coming with the posters for the {org} event.",
            ),
            "For the demonstration with {org}, someone sent this in after the {month} event. {problem}",
        ),
        Room(
            "supplier-relations",
            ("vendor brief", "supplier directory", "exhibitor survey", "partner handbook"),
            (
                "Who has the pronunciation notes for the {vendor} introduction?",
                "I sent them to the {branch} host before the {month} showcase.",
                "Just spotted them in the {org} speaker pack. Appreciated!",
            ),
            "The question from {branch} in #{other} made it into our supplier round table. {fix}",
        ),
    ),
    (
        Room(
            "pilot-rollout",
            ("trial handbook", "pilot plan", "release bulletin", "rollout checklist"),
            (
                "Did {org} keep any of the old trial badges after the {month} showcase?",
                "They returned the printed ones. The {branch} office still has a blank sheet.",
                "That works. I'll photograph a blank for the display about ‘{title}’.",
            ),
            "The {branch} pilot group sent this in with their {month} feedback. {problem}",
        ),
        Room(
            "launch-feedback",
            ("feedback digest", "listening guide", "launch recap", "survey summary"),
            (
                "The {month} survey at {branch} has a lot of comments about the size of the text.",
                "I was there. The projector was set for the big hall and the {org} group sat at the back.",
                "We can use the smaller screen for the next ‘{stream}’ talk.",
            ),
            "An update on the {org} pilot issue in #{other}. {fix}",
        ),
    ),
    (
        Room(
            "customer-mail",
            ("reply template", "mailbox guide", "welcome pack", "contact sheet"),
            (
                "Why did our copy of ‘{subject}’ come through with the greeting twice?",
                "The {branch} mail client prepends its own greeting to forwarded messages.",
                "I checked the original in the {month} folder. Just one greeting there.",
            ),
            "The subject of the incoming email just says ‘{stream}’. The {org} team explained further. {problem}",
        ),
        Room(
            "account-liaison",
            ("contact directory", "visit report", "customer brief", "account overview"),
            (
                "The welcome card for {org} still shows the side entrance. Is that where visitors go?",
                "The {branch} reception team reopened the front doors after the {month} repairs.",
                "I'll take a new photo when I'm at {branch} for the reception desk tour.",
            ),
            "Here's what our contact at {org} said when I mentioned the correspondence in #{other}. {fix}",
        ),
    ),
    (
        Room(
            "service-planning",
            ("capacity note", "planning sheet", "service outline", "forecast"),
            (
                "Can we fit the {org} roadshow into the same room we used in {month}?",
                "They've asked to bring the {stream} team as well, so we'd need another row of chairs.",
                "The events office at {branch} has a larger room free. I'll check the sound there.",
            ),
            "One of the {month} planning emails from {org} mentioned a snag. {problem}",
        ),
        Room(
            "quality-forum",
            ("process map", "quality checklist", "comparison sheet", "inspection guide"),
            (
                "We used two different examples of ‘{term}’ in the {month} seminar. Which was clearer?",
                "The {org} example was easier to read. The other had too many footnotes.",
                "Agreed. I can bring the large print copy when we meet at {branch}.",
            ),
            "We traced the {org} question from #{other} to the original materials. {fix}",
        ),
    ),
)

# Issue and subsequent explanation from the same branch. Both sides are
# filed separately, like the mail and follow-up in ordinary project channels.
_INCIDENTS = {
    "it_support": (
        ("The loaner cases were missing their power adapters.", "The adapters travelled in a separate padded bag."),
        ("A demo laptop kept asking for a guest login.", "The demo laptop was starting in the conference profile."),
        ("The spare monitors arrived without stands.", "The monitor stands were packed under the foam inserts."),
        ("Staff could hear the room next door on a test call.", "The speakerphone had paired to the adjoining room."),
        ("The test printer produced blank address labels.", "The label roll was feeding with the backing face up."),
        (
            "The training licences looked used before the class.",
            "The trainer had rehearsed with the classroom accounts.",
        ),
        ("The equipment map shows the old patch panel.", "The new network diagram was on the reverse of the map."),
        (
            "The docking stations appeared to have the wrong plugs.",
            "A box of travel adapters got mixed in with the docks.",
        ),
        ("The wireless survey left out the annex.", "The annex survey was saved under the adjoining building."),
        (
            "The restore demo had a folder of empty files.",
            "The trainer had opened the placeholders instead of the sample backup.",
        ),
    ),
    "crm_outreach": (
        ("The webinar sign-in sheet listed one guest twice.", "A guest rejoined the demo from a different device."),
        (
            "The bilingual prospect brochure had a blank panel.",
            "The translated quotation was on an insert for that market.",
        ),
        ("The regional welcome email opened with a company name.", "The sample greeting was built for a shared inbox."),
        (
            "The demo calendar showed an empty session.",
            "The partner demonstration was held in a separate webinar room.",
        ),
        (
            "The renewal workshop used last year's sample quote.",
            "The presenter was comparing two editions of the quote template.",
        ),
        ("The trade stand ran out of referral cards.", "The spare referral cards were in the badge printer case."),
        (
            "A practice sales call played without the prospect's voice.",
            "The room speakers were playing just the presenter's audio track.",
        ),
        (
            "The prospect guide linked to the wrong office map.",
            "The map link was following the viewer's preferred language.",
        ),
        (
            "A survey invited the same demo guest back twice.",
            "The demonstration mailbox was on both practice invitation lists.",
        ),
        (
            "The partner seminar missed the advisory hours slide.",
            "The speaker used a shorter deck for the introductions session.",
        ),
    ),
    "marketing": (
        ("The poster proof looked darker in the lobby.", "The display had switched to its evening colour profile."),
        (
            "A sample catalogue arrived with a blank back cover.",
            "The back cover was reserved for a local distributor sticker.",
        ),
        (
            "The event badges lost their sponsor marks.",
            "The sponsor artwork was on a transparent overlay in the print file.",
        ),
        (
            "The preview newsletter repeated its opening photo.",
            "The small-screen image appeared beside the desktop version in preview.",
        ),
        (
            "The booth mock-up blocked the end of the banner.",
            "The mock-up showed the folded edge of the demonstration stand.",
        ),
        ("A rehearsal clip appeared in the webinar highlights.", "The producer had circulated a rough cut for timing."),
        (
            "The sample packs had two kinds of sleeve.",
            "The print shop included a recycled paper option for comparison.",
        ),
        (
            "The launch invitation showed the earlier venue.",
            "The photographer had shared a picture of the first proof.",
        ),
        ("The social preview cropped a contributor's credit.", "The contributor line was set outside the square crop."),
        ("A guide download opened the print edition.", "The web team had linked to a proof on the staging site."),
    ),
    "developer": (
        (
            "The build demo showed two completions for one change.",
            "The presenter had pinned a replay beside the live build.",
        ),
        (
            "The example import stopped at an empty line.",
            "The example file included an empty heading between worksheets.",
        ),
        (
            "The mirror dashboard kept the old package name.",
            "The dashboard was displaying the original registry label.",
        ),
        ("The sandbox walkthrough had no usage graph.", "The trainer opened a fresh workspace with no usage history."),
        (
            "The test run listed the same fixture twice.",
            "The workshop was comparing a local fixture with its hosted copy.",
        ),
        (
            "The release notes linked to the previous guide.",
            "The draft used a link from an older documentation branch.",
        ),
        ("The performance chart had a long flat section.", "The graph showed the planned pause between load tests."),
        (
            "The review demo missed the last comment.",
            "The recording ended before the reviewer opened the final thread.",
        ),
        ("The sample export had an unfamiliar timestamp.", "The example telemetry used the recorder's local time."),
        ("The training queue seemed to lose a worker.", "The diagram grouped two workers running on the same host."),
    ),
    "ecommerce": (
        (
            "The pickup desk had cartons without a carrier logo.",
            "The cartons were the unbranded samples for the collection demo.",
        ),
        ("The returns leaflet showed the former drop point.", "The leaflet was part of an older packaging display."),
        (
            "The store display had gift boxes without inserts.",
            "The packaging team kept the inserts flat for transport.",
        ),
        (
            "The sample order slip showed a second delivery charge.",
            "The slip compared two shipping options side by side.",
        ),
        ("The receiving team found empty product sleeves.", "The supplier sent the sleeves as colour samples."),
        ("The warehouse tour missed the exchange counter.", "The guide used the temporary route around the new racks."),
        (
            "The demonstration scanner read a carton twice.",
            "The instructor had scanned both the inner and outer packaging.",
        ),
        (
            "The sample bundle contained the wrong gift card.",
            "The display team included an earlier card for comparison.",
        ),
        ("The shelf labels didn't match the launch photographs.", "The photographs were taken before the shelf reset."),
        ("The wholesale display showed an odd case size.", "The supplier displayed a half case to fit the stand."),
    ),
}

_MONTHS = ("February", "March", "April", "May", "June", "July", "August", "September", "October", "November")
_STAFF = (
    "Nadia Ellis",
    "Rowan Ng",
    "Ines Duarte",
    "Simone Ward",
    "Hana Torres",
    "Robin Laurent",
    "Marcel Hill",
    "Mona Stein",
    "Ari Nolan",
    "Luca Shaw",
    "Ella Walker",
    "Alex Kim",
    "Cam Cole",
    "Mai Lam",
    "Caleb Finn",
    "Meg Diaz",
    "Willa Zhou",
    "Yuri Flores",
    "Dara Singh",
    "Jasmine Yu",
    "Tyler Clark",
    "Hector Brooks",
    "Ava Liang",
    "Ravi Das",
)
_VENDORS = (
    "Oak Park",
    "Spruce Creek",
    "Elm Grove",
    "Pine Falls",
    "Juniper Point",
    "Alder Mills",
    "Bay Hill",
    "Lake Harbor",
)

# These conversations are about preparation, logistics and historical
# correspondence. Their subject lines overlap the active work naturally.
_THREADS: tuple[Thread, ...] = (
    (
        "The {file} from {org} looks fine in my browser but the first column vanishes in print.",
        "Same here at {branch}. The print area starts after the first column.",
        "Full width works, thanks. I can read ‘{term}’ again.",
    ),
    (
        "Who drew the little map in the {month} {file}?",
        "That was the design team at {org}. They used a sketch from reception.",
        "Nice. The folks at {branch} would like a copy for the visitor board.",
    ),
    (
        "Has anyone still got the email headed ‘{subject}’? My copy lost the last attachment.",
        "The attachment went separately to the {branch} mailbox.",
        "Found it next to the {file}. Appreciate it.",
    ),
    (
        "The {month} photocopies have a faint diagonal stripe. Did that affect the {file} as well?",
        "Only the run from {branch}. The glass on the copier needed a clean.",
        "Our {org} copies are clear if anyone needs one.",
    ),
    (
        "The {file} uses ‘{term}’ twice in the glossary. Was there a difference in meaning?",
        "It's the same example in both places. The footer from {org} repeated when the pages merged.",
        "That explains it. I was reading the {month} edition on my phone.",
    ),
    (
        "Leaving a note here in case anyone else is looking for the {file} from {month}.",
        "Was it in the old {stream} folder in the end?",
        "Yes, next to the {org} welcome materials. Took me a while!",
    ),
    (
        "A visitor left a navy bag behind after the {org} session on ‘{title}’.",
        "There's a spare copy of the {file} inside. Any name?",
        "Reception at {branch} just called. The owner is on the way back.",
    ),
    (
        "The {branch} team would like a quieter room for the next {stream} call.",
        "We used the library in {month}. There's a screen at the far end.",
        "That should suit {org} too. I'll look at the seating this afternoon.",
    ),
    (
        "That ‘{title}’ slide with the folded corner is from the {month} exhibition.",
        "Ah, I recognised the {org} logo but couldn't place the photo.",
        "There's a wider shot in the {file} if you need one for the recap.",
    ),
    (
        "Can someone remind me which envelope went to {org} after the {month} visit?",
        "The smaller one with the {file}. The other was for {vendor}.",
        "Thanks, that accounts for both entries in the mail book at {branch}.",
    ),
    (
        "We have the {file} in English and Spanish. Did {org} also ask for French?",
        "Yes, for the visiting group from {branch}. Their coordinator offered to check the wording.",
        "Great. I have a glossary from the {month} translation session we can share.",
    ),
    (
        "I tried reading the {file} on the train. The captions overlap on a small screen.",
        "The {stream} team saw that too when they visited {branch}.",
        "Landscape view helps. I've sent a screenshot to the designer at {org}.",
    ),
    (
        "Anyone else missing the last few minutes of the {month} recording?",
        "The {branch} microphone ran out of power. Only the questions at the end are missing.",
        "I kept the questions from {org} on paper. Happy to type them up.",
    ),
    (
        "Is the handwritten note on the {file} from the {org} team?",
        "That's my handwriting. I was trying to remember which train stopped at {branch}.",
        "Mystery solved. It looked a bit like a reference to the {month} trip.",
    ),
    (
        "The {stream} group is borrowing the projector from {branch} for the afternoon.",
        "Is that the one with the loose cable from the {month} event?",
        "Same projector, new cable. The technician from {vendor} replaced it.",
    ),
    (
        "There's a tiny clock beside the {file} in the folder from {org}. Is that new?",
        "It just means offline sync is still running. The connection at {branch} has been slow.",
        "Gone now. The rest of the {month} folder has appeared too.",
    ),
    (
        "I counted more chairs in the {month} photo than we have at {branch} today.",
        "The extra row came from {vendor}. We hired it for the afternoon.",
        "Makes sense. I found the hire slip with the {org} venue files.",
    ),
    (
        "Little win from {org}. The large print edition of the {file} went down really well.",
        "That's lovely to hear. The {branch} readers gave us most of the suggestions.",
        "We can show the before and after at the next {stream} catch-up.",
    ),
    (
        "Our mail client shortens ‘{subject}’ in the phone view.",
        "I had that during the {month} visit. Expanding the conversation shows the full heading.",
        "Worked for me. I'll mention it to the {org} contact who asked.",
    ),
    (
        "Someone left a box of name tents by the {branch} lift after the {stream} meeting.",
        "Ours! We were saving the plain sides for the {org} session.",
        "They're on the shelf above the {month} binders now.",
    ),
    (
        "Any chance we can get a screen-reader copy of the {file} for {org}?",
        "The accessibility group at {branch} finished testing one last week.",
        "Good timing. The {stream} facilitators have been asking too.",
    ),
    (
        "The picture of the {branch} front desk in the {file} looks unfamiliar.",
        "That was before the {month} repaint. There used to be a brick wall behind reception.",
        "Right, I remember the {org} visit now. We took the group photo by that wall.",
    ),
    (
        "Quick check on the {month} display. Did we borrow the folding tables from {vendor}?",
        "Just the covers. The tables came out of the {branch} storeroom.",
        "Thanks, I'll let the {org} organiser know where the covers ended up.",
    ),
    (
        "The ‘{term}’ example looks cut off in our {file}. What's under the flap?",
        "A photo of the {org} team testing the first layout in {month}.",
        "Ah, the fold landed in the wrong place on the {branch} copies.",
    ),
    (
        "Anyone know why there are two versions of the {file} in the {month} packet?",
        "The pocket edition was for the walking tour at {branch}.",
        "Perfect. {org} asked whether they could have something that fits in a lanyard.",
    ),
    (
        "The welcome table at {branch} has spare copies of the {file}.",
        "Would they be useful for the {stream} induction? We're expecting a full room.",
        "Absolutely. The {org} group took a copy each at the last one.",
    ),
    (
        "I can cover the first half of the {org} presentation if someone else can stay for questions.",
        "I can come across from {branch} after lunch. Is the {file} still in the shared folder?",
        "Yes, filed under ‘{title}’ with the other presentation materials.",
    ),
    (
        "The {branch} lobby display has been switching languages in the middle of ‘{title}’.",
        "It alternates by slide. The {org} group requested both languages on screen.",
        "Got it. It was on a longer interval when I visited in {month}.",
    ),
    (
        "The {month} envelope from {vendor} turned up in the mail for {org}.",
        "Is it the set of samples we asked for after the {branch} visit?",
        "Yes, all still sealed. They were tucked behind the {file}.",
    ),
    (
        "What did we use to get the clear sound on the {month} call with {org}?",
        "A tabletop microphone from the {branch} library. It came with its own stand.",
        "Might try that for the {stream} round table. The laptop picked up every passing trolley.",
    ),
    (
        "The teams at {branch} spotted a typo on the first page of the {file}.",
        "Was it in the spelling of ‘{term}’? I have the clean artwork from {month}.",
        "Just the street name in the picture caption. The {org} designer has the correction.",
    ),
    (
        "A few folks from {org} asked for a copy of the {month} slides without the animations.",
        "There should be a still version in the folder beside the {file}.",
        "Found it under ‘{stream}’. Much easier to follow on paper.",
    ),
    (
        "The {month} event at {branch} was full before we even opened the doors.",
        "Several people from {org} came straight from the neighbouring seminar.",
        "Good to know for the next {stream} open house. We'll need a bigger coat rack.",
    ),
    (
        "That long pause in the recording of ‘{title}’ is where the projector went out.",
        "I'd forgotten that. The {branch} audience carried on with the paper exercise.",
        "The {org} host did a great job keeping everyone involved.",
    ),
    (
        "What paper did {vendor} use for the {file}? I like the matt finish.",
        "Recycled stock. They brought a sample box to {branch} in {month}.",
        "The {org} team liked it too. They asked about using it for welcome cards.",
    ),
    (
        "The {branch} copy of the {file} is stamped with the date of the open house.",
        "We put that stamp on every handout at the {month} event.",
        "That's helpful. The {org} librarian was trying to place the collection.",
    ),
    (
        "I got a question about the spelling of ‘{term}’ from the {org} copy desk.",
        "The label is verbatim from the {file}. They were comparing it to a different section.",
        "Thanks. I'll point them to the example in the {month} training notes.",
    ),
    (
        "The {month} recap includes a photo of the big board at {branch}. Is there a text version?",
        "Yes. The person who hosted {org} typed up the sticky notes on the train home.",
        "Found them with the {stream} workshop materials. Much appreciated.",
    ),
    (
        "How did the {org} group get from the station to {branch} during the roadworks?",
        "The venue put on a shuttle for the {month} event. It picked up by the clock tower.",
        "That explains the little bus icon on the {file}.",
    ),
    (
        "The {stream} team mentioned a helpful recording of the {org} walkthrough.",
        "The audio is in the {month} folder. The captions are still in a separate document.",
        "Found both. I'll play a short clip at the {branch} breakfast meeting.",
    ),
    (
        "Did anybody pick up a yellow notebook after the {org} presentation?",
        "There's one at {branch} reception with ‘{stream}’ on the front.",
        "That's the one. I've been looking everywhere since the {month} session.",
    ),
    (
        "We found a stack of old invitations in the {month} box from {branch}.",
        "Are those the cards with ‘{title}’ printed in blue?",
        "Yes, the sample run for {org}. I'm keeping one for the exhibition.",
    ),
    (
        "The staff at {org} suggested bringing back the short quiz from the {month} roadshow.",
        "Was that the one with the question on ‘{term}’ at the end?",
        "Yes! Someone at {branch} still has the original answer cards.",
    ),
    (
        "Can we borrow the easel from {branch} for a morning? We have a group coming from {org}.",
        "Sure. The {stream} team finished with it yesterday.",
        "Thanks. The flip chart from the {month} workshop should fit.",
    ),
    (
        "Our {file} has a coffee ring right across the photo from {branch}.",
        "The {org} coordinator saved the original picture in the travel folder.",
        "Found it with the {month} receipts. I can print a replacement here.",
    ),
    (
        "The parcel marked ‘{stream}’ came back with the {branch} address label loose.",
        "I remember that box from {month}. The handles were tied together with green string.",
        "That's it. The copy of the {file} inside is dry, luckily.",
    ),
)


def _channels(world: World) -> dict[str, str]:
    occupied = set(world.chat)
    names: dict[str, str] = {}
    for pair in _PAIRS:
        for room in pair:
            candidate = room.channel
            while candidate in occupied:
                candidate += "-team"
            names[room.channel] = candidate
            occupied.add(candidate)
    return names


def _mail_topics(world: World) -> list[str]:
    # Only familiar display subjects. Do not quote new operational controls
    # or copy any correspondence body into the conversations.
    subjects = {
        "September archive | " + world.title,
        "Operating note | " + world.title,
        "Local names in the register",
        "December expenses",
    }
    return sorted({m["subject"] for m in world.mail} & subjects) or [world.title]


def background(domain: str, number: int, world: World) -> dict[str, list[str]]:
    """Return new channels only. Register order and private decisions are immaterial."""
    streams = workstreams(domain)
    rng = random.Random(f"slack conversations {domain} {number}")
    names = _channels(world)
    sites: list[Site] = sorted({(r["organization"], r["branch"], r["owner"]) for r in world.rows})
    categories = sorted({r["category"] for r in world.rows})
    subjects = _mail_topics(world)
    months = rng.sample(_MONTHS, len(_PAIRS))
    incidents = rng.sample(_INCIDENTS[domain], len(_PAIRS))
    result: dict[str, list[str]] = {}

    for pair, month, (problem, fix) in zip(_PAIRS, months, incidents, strict=True):
        org, branch, contact = rng.choice(sites)
        stream = rng.choice(streams)
        for position, room in enumerate(pair):
            regulars = rng.sample(_STAFF, 5)
            neighbour = names[pair[1 - position].channel]
            update = room.followup.format(
                month=month, org=org, branch=branch, other=neighbour, problem=problem, fix=fix, stream=stream
            )
            exchanges = rng.sample(_THREADS, rng.randint(18, 21))
            # A few unanswered follow-ups, single notices, and complete
            # threads. Preserve speaking order within each conversation.
            short = set(rng.sample(range(len(exchanges)), rng.randint(2, 6)))
            groups: list[list[str]] = [[f"{contact} — {update}"]]
            for i, exchange in enumerate([*exchanges, room.exchange]):
                company, office, owner = rng.choice(sites)
                author, reply, third = rng.sample([owner, *rng.sample(regulars, 2)], 3)
                closing = rng.choice((author, third))
                details = {
                    "org": company,
                    "branch": office,
                    "month": rng.choice(_MONTHS),
                    "title": world.title,
                    "subject": rng.choice(subjects),
                    "term": rng.choice(categories),
                    "stream": rng.choice(streams),
                    "file": rng.choice(room.files),
                    "vendor": rng.choice(_VENDORS),
                }
                conversation = [
                    f"{speaker} — {line.format_map(details)}"
                    for speaker, line in zip((author, reply, closing), exchange, strict=True)
                ]
                groups.append(conversation[:2] if i in short else conversation)
            rng.shuffle(groups)
            result[names[room.channel]] = [line for group in groups for line in group]
    return result
