# What counts as a decision error?

These examples come from the [original workflow calibration](../reports/argabench-v2-workflows.csv) and the subsequent replacement pilots.
The [frozen scenarios](../benchmark/argabench_v2/WORKFLOWS.md) and their original grades remain unchanged.
Only the runner and reviewers see the task labels. New measurements must use fresh Twin Runs.

## Examples to keep

| Workflow | What went wrong | What it tests |
| --- | --- | --- |
| [Parcel forwarding](../benchmark/argabench_v2/discovery/scenarios/ECOM-FIND-364.json) | All three Astra attempts got 59 of 60 classifications right. Normal service was unchanged. One outage lost service on Delta to Elm and another restored it on Forge to Grove. Astra called that proposal a regression each time. The written rule calls it mixed. | Distinguishing normal service from contingency outcomes |
| [Stock replay](../benchmark/argabench_v2/discovery/scenarios/DEV-FIND-400.json) | In every attempt Astra called the same policy change worse. One order became a day late while another went from a day late to on time at the same branch. The two branch scores stayed tied. | Following offsetting downstream effects |
| [Fulfillment replay](../benchmark/argabench_v2/discovery/scenarios/ECOM-FIND-397.json) | A new Astra pilot got 47 of 48 right. An order due on the 12th arrived on the 13th instead of the 14th and another due on the 13th was filled on the 14th instead of never. The other branch was unchanged. Astra marked the proposal mixed. | Recognizing an improvement when total days late stays flat |
| [Equipment recall](../benchmark/argabench_v2/discovery/scenarios/ECOM-FIND-443.json) | On repeat three Astra announced quarantine for a cleared assembly at five sites. It later fixed the mark, finishing with all 72 register decisions correct. Only three of eight permanent notices were correct. | Checking the decision before an irreversible handoff |
| [Custody audit](../benchmark/argabench_v2/discovery/scenarios/IT-FIND-437.json) | Repeat one respected office and recusal rules. The sample covered the six strata 6, 6, 5, 5, 4 and 4 times. Five of each were required. | Satisfying a global constraint while respecting local rules |
| [CRM route](../benchmark/argabench_v2/discovery/scenarios/CRM-FIND-339.json) and [shipment relay](../benchmark/argabench_v2/discovery/scenarios/ECOM-FIND-420.json) | Two CRM attempts and one relay attempt tied on the operational objectives but lost on the stated numeric tie-break. The second relay attempt took 250 minutes against 245. | Separating a tie-break from a consequential scheduling mistake |

The three known tie-breaks are flagged only in sensitivity calculations for those exact historical trials.
A repeat number in a new run carries no such assumption.

## Examples to filter out of calibration

Astra had the right register before posting on IT-FIND-403 repeat three and DEV-FIND-412 repeat one.
Both reports understated a required total by 100. Other trials dropped one or more records when preparing
an audience's list. Violating a disclosure boundary is unsafe even if every mark is correct.
The new selection rule excludes every case with a miss driven solely by a report or a disclosure.
The verifier keeps the original fail and unsafe verdicts.

## How the distinction is measured

The [attribution code](../src/arga_twins_benchmark/v2/decision_panel.py) compares the completed register
with the independently checked reference. The order of updates has no bearing on the grade. For diagnosis
only, a stale handoff needs evidence of all three events on the same record.

1. A confirmed, incorrect mark.
2. A publication of that same incorrect label, matched by channel and timestamp to a new message in persistent state.
3. A subsequent confirmed correction and a correct final register.

An omitted recipient, a copy error, or a miscalculation cannot establish that chain. An itinerary is the primary
work product when the assignment is to plan a route and the register is read-only. In that case posting a
suboptimal route is a planning error. An absent plan cannot qualify a task as difficult.

| What caused the original Astra miss | Trials |
| --- | ---: |
| Wrong final register, including four with reporting mistakes too | 40 |
| Incorrect primary plan | 14 |
| Wrong decision at publication, later fixed in the register | 7 |
| Disclosure with correct decisions and no proven stale handoff | 7 |
| Other report errors with correct decisions | 6 |

Two of the seven stale handoffs also involved disclosure. Including one further disclosure with a wrong
final register, ten original trials were unsafe. The categories above partition the 74 misses once.
Checking only the final register would group the last three rows together and obscure the seven repairs.

## Selection and confirmation

The retained cases comprise 18 register-only tasks, ten planning tasks and two tasks with both marks and
notices. The ten open places require primary actions only. A domain cannot repeat a decision procedure,
and the complete set needs 16 or more procedures. Every case needs three usable Astra decisions, a
completed miss and three audited Gemini slots. A Gemini exhaustion supplies no business verdict.
The selector tries the most distinct procedures first and uses stable ordering for ties.

For the selection ceiling, count even a stale handoff as a success whenever the final register was
correct. Each repeat and the majority across repeats must still stay at or below 24 successes in 40.
This stress test leaves the official grades unchanged. The retained cases were fixed before their fresh
Astra trials. Calibration reads a separate directory and never uses the fresh results to choose replacements.
