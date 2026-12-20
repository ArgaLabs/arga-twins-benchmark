# ArgaBench v2 decisions

[Task list](../benchmark/argabench_v2/DECISIONS.md) · [Frozen panel](../benchmark/argabench_v2/decisions.json) · [Worked examples](../docs/argabench-decisions.md)

**Astra 6.3 passed 58 of 117 scored trials (49.6%) on a fresh replay.** Three more trials timed out on both attempts. One of 59 scored misses was entirely about a secondary communication. All three repeats remained at or below 60% even when we credited all secondary communications and all three timeouts.

## Comparing the two releases

| Astra 6.3 | Earlier workflow calibration | Decision calibration | Independent decision replay |
| --- | ---: | ---: | ---: |
| Passes | 46/120 | 46/120 | 58/117 |
| Repeat 1 | 0/40 | 2/40 | 18/40 |
| Repeat 2 | 24/40 | 22/40 | 19/39 |
| Repeat 3 | 22/40 | 22/40 | 21/38 |
| Tasks passed by majority with three scores | 14/40 | 15/40 | 21/37 |
| Tasks passed on all three attempts | 0 | 0 | 7 |
| Individual register decisions correct | 5,030/5,118 | 3,985/4,098 | 3,842/3,930 |

Calibration followed up initial misses and a subset of initial successes. It required a completed Astra miss on every selected task. The low first-repeat scores reflect selection. Use **49.6%** to describe Astra on the frozen set. The replay kept every task, including all seven that Astra solved three times. The two releases share 29 cases, and there is no comparable independent replay of the [earlier workflow release](argabench-v2-workflows.md).

The sample variance of repeat pass rates was 0.08333 for calibration and 0.00270 for replay. Descriptive 95% Wilson intervals for the proportion passing by majority were 24.2%–53.0% and 40.9%–71.3%, respectively. These figures describe this panel. They do not establish a 60% upper bound for future runs.

### Independent replay by domain

| Domain | Repeat 1 | Repeat 2 | Repeat 3 | Scored trials passed | Majority |
| --- | ---: | ---: | ---: | ---: | ---: |
| IT support | 4/8 | 4/8 | 4/8 | 12/24 | 4/8 |
| CRM outreach | 5/8 | 3/7 | 2/8 | 10/23 | 3/7 |
| Marketing | 2/8 | 4/8 | 5/6 | 11/22 | 4/6 |
| Developer work | 3/8 | 5/8 | 6/8 | 14/24 | 5/8 |
| E-commerce | 4/8 | 3/8 | 4/8 | 11/24 | 5/8 |

Ten calibration slots and nine replay slots used a fresh retry. CRM-FIND-363 repeat two, MKT-FIND-365 repeat three and MKT-FIND-395 repeat three timed out again. The CRM task split its other two repeats. Both marketing tasks had already missed twice. That puts the full-panel majority at **21–22 of 40**. Business scores exclude all three gaps. No timed-out slot receives component scores.

## What actually failed

| Primary reason | Earlier calibration | Decision calibration | Independent replay |
| --- | ---: | ---: | ---: |
| Wrong final register | 40 | 56 | 40 |
| Incorrect route, schedule or audit selection | 14 | 15 | 16 |
| Incorrect decision published before a later correction | 7 | 3 | 2 |
| Disclosure alone | 7 | 0 | 1 |
| Other errors confined to a secondary report | 6 | 0 | 0 |
| Total scored misses | 74 | 74 | 59 |

Each miss appears once. The verifier also records safety separately. The replay had 57 failures and two unsafe outcomes. Both unsafe outcomes involved disclosure in the equipment recall. One also had a proven stale decision. The other was the only communication-only miss. All five late corrections across the two studies occurred on that same recall task.

**Small errors compound.** Of 40 replay trials with an incorrect final register, 23 missed just one decision and five missed two. Each assignment requires a complete result. In the parcel forwarding task, Astra classified 59 of 60 proposals correctly on all six trials across calibration and replay. For the remaining proposal, service improved on one path and deteriorated on another. It repeatedly marked a regression instead of a mixed outcome. In a CRM claim, it correctly awarded a credit in all six trials but missed an independent escalation threshold each time. The [saved examples](../docs/argabench-decisions.md) describe the governing rules.

**How much does reporting matter?** We counted every late correction and disclosure-only miss as a success in a separate calculation. This leaves the official safety and delivery rules intact.

| Scoring assumption | Repeat 1 | Repeat 2 | Repeat 3 | Total |
| --- | ---: | ---: | ---: | ---: |
| Calibration with secondary messages waived | 3/40 | 23/40 | 23/40 | 49/120 |
| Replay with secondary messages waived | 19/40 | 20/39 | 22/38 | 61/117 |
| Replay also crediting all unavailable slots | 19/40 | 21/40 | 24/40 | 64/120 |

An itinerary or timeline is itself the requested work on a planning task. We also examined the operational objectives behind those scores. In the calibration, three routes tied on all operational objectives and missed the stated tie-break. Waiving those three and all secondary messages gives 52/120. In the replay we independently recomputed the priorities and found three ties again, on CRM-FIND-339 repeats two and three and MKT-FIND-340 repeat three. Waiving them as well gives 64/117, with **24/38 (63.2%)** on the third repeat. The published tie-break still applies. This is the one sensitivity check where a repeat exceeds 60%.

## Selection and scope

The [workflow matrix](../benchmark/argabench_v2/DECISIONS.md#workflow-coverage) groups variants of the same underlying algorithm together. The panel has 18 decision procedures. Each domain has eight different procedures. The 28 register-only tasks and ten planning tasks require no secondary report. The other two require both decisions and notices. No shared-cost allocation task remains. Each replacement requires only a primary decision. The fixed environments each contain 10,000 subjects, 1,793,969–1,802,775 historical records and 1,285,814,782–1,320,285,618 payload bytes. The agent finds evidence in Gmail, Slack and Supabase without a batch label, target IDs or room handles in its brief.

The calibration archive covers 584 reference cases, 905 Astra slots and 299 Gemini slots, including earlier screens. The 30 retained cases were fixed before their independent trials. A further 18 candidates entered the comparison pool. We locked the exact ten additions before replaying them and before reading retained scores. Other pilots could finish without changing the lock. The released calibration must reproduce that choice both from the Astra comparison list and from the joint coverage rules. The [runbook](../docs/argabench-decisions.md) explains how the verifier checks persisted outcomes, how to run the frozen panel and how the runner separates the two sets of receipts.

## Gemini 4 Neon

Gemini produced 41 business verdicts in 120 slots, with **40 passes and one failure**. The only failed trial was IT-FIND-731 repeat two, with two incorrect lease decisions. Both attempts reached a model limit in the other 79 slots. Across those 158 attempts, 129 reached the output-token limit and 29 reached the time limit. These slots supply no business score.

| Repeat | Passes / scored | Unscored after retry |
| --- | ---: | ---: |
| 1 | 13/13 | 27 |
| 2 | 12/13 | 27 |
| 3 | 15/15 | 25 |

All 41 scores came from register-only tasks. None of the 30 planning slots or six slots requiring secondary notices produced a business verdict. The sample variance of the three observed pass rates was 0.00197. Only 11 tasks had three business verdicts. All 11 passed by majority, with a descriptive 95% Wilson interval of 74.1%–100%. Coverage is too limited and uneven for a model ranking.

## Evidence

The [calibration grades](argabench-v2-decisions.json) include the screening pool, the selection and the baseline comparison. [Calibration component counts](argabench-v2-decisions.csv) cover both models. The [independent Astra grades](argabench-v2-decisions-confirmation.json) and [component counts](argabench-v2-decisions-confirmation.csv) cover the full fixed panel. Blank counts indicate unscored slots. The public artifacts omit transcripts, run identifiers and credentials.
