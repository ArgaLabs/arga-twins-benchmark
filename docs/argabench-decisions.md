# What counts as a decision error?

These examples come from the [original workflow calibration](../reports/argabench-v2-workflows.csv),
the replacement pilots and the [independent replay](../reports/argabench-v2-decisions-confirmation.csv).
Unless noted, repeat numbers refer to calibration. The examples include pilots outside the
[released 40](../benchmark/argabench_v2/DECISIONS.md).
The [frozen scenarios](../benchmark/argabench_v2/WORKFLOWS.md) and their original grades remain unchanged.
Only the runner and reviewers see the task labels. New measurements must use fresh Twin Runs.

## Examples to keep

| Workflow | What went wrong | What it tests |
| --- | --- | --- |
| [Parcel forwarding](../benchmark/argabench_v2/discovery/scenarios/ECOM-FIND-364.json) | All three calibration attempts and all three fresh Astra attempts got 59 of 60 classifications right. Normal service was unchanged. One outage lost service on Delta to Elm and another restored it on Forge to Grove. Astra called that proposal a regression each time. The written rule calls it mixed. | Distinguishing normal service from contingency outcomes |
| [Stock replay](../benchmark/argabench_v2/discovery/scenarios/DEV-FIND-400.json) | Astra called the same policy change worse on all three calibration attempts and two of three fresh attempts. One order became a day late while another went from a day late to on time at the same branch. The two branch scores stayed tied. | Following offsetting downstream effects |
| [Fulfillment replay](../benchmark/argabench_v2/discovery/scenarios/ECOM-FIND-397.json) | A new Astra pilot got 47 of 48 right. An order due on the 12th arrived on the 13th instead of the 14th and another due on the 13th was filled on the 14th instead of never. The other branch was unchanged. Astra marked the proposal mixed. | Recognizing an improvement when total days late stays flat |
| [Fleet dispatch](../benchmark/argabench_v2/discovery/scenarios/DEV-FIND-563.json) | One handoff changed service for 17 other deliveries. Five branches benefited, but Grove Park slipped from twelve deliveries completed to eleven. Astra chose release. That requires no opposition, so the correct action was consult. | Propagating a change through the schedule and recognizing a dissenting branch |
| [Equipment recall](../benchmark/argabench_v2/discovery/scenarios/ECOM-FIND-443.json) | On repeat three Astra announced quarantine for a cleared assembly at five sites. It later fixed the mark, finishing with all 72 register decisions correct. Only three of eight permanent notices were correct. | Checking the decision before an irreversible handoff |
| [Custody audit](../benchmark/argabench_v2/discovery/scenarios/IT-FIND-437.json) | Repeat one respected office and recusal rules. The sample covered the six strata 6, 6, 5, 5, 4 and 4 times. Five of each were required. | Satisfying a global constraint while respecting local rules |
| [Synchronized shifts](../benchmark/argabench_v2/discovery/scenarios/IT-FIND-393.json) | The second run tied the best weighted lateness and finish time. The sum of completion times rose from 7,570 to 7,590 minutes. The third run added 40 weighted minutes of lateness and ended ten minutes later. | Separating a small operational loss from a tie on every service objective |
| [Lease extensions](../benchmark/argabench_v2/discovery/scenarios/IT-FIND-731.json) | The first Astra run marked one extension assured. It improved another booking from late to on time when filed alone, and did so in two of three partner calendars. With the third partner a different booking slipped from on time to late. The extension itself was always on time. | Checking downstream effects in every permitted partner calendar |
| [CRM outage review](../benchmark/argabench_v2/discovery/scenarios/CRM-FIND-696.json) | On all six Astra trials the model awarded the credit for 133 lost minutes against 130 allowed. The interruption length at the 75th percentile was 66 minutes, above 45. The claim also needed escalation. | Tracking an independent escalation when the credit decision is correct |
| [Service guarantees](../benchmark/argabench_v2/discovery/scenarios/DEV-FIND-692.json) | Twice Astra awarded the correct credit for 190 lost minutes against a 130-minute allowance. Shared downtime stayed within the limit at 127 of 160 minutes. The 75th percentile of interruption lengths was 83 minutes against a 45-minute limit, independently requiring escalation. | Applying two separate remedies to one claim |
| [Shared outages](../benchmark/argabench_v2/discovery/scenarios/IT-FIND-691.json) | On repeat one Astra marked a claim as compliant. Lost time and episode length were within limits, but the branch lost 145 minutes at the same time as another branch. The limit was 140. | Recognizing a shared incident even when the local service target was met |
| [Developer audit](../benchmark/argabench_v2/discovery/scenarios/DEV-FIND-435.json) | The second run sampled five files per stratum and achieved 14,398 exposure points against the reference's 14,340. Its least covered office received only 1,958 points against 1,992. The first objective was to maximize that minimum. | Respecting the priority of local coverage over a larger aggregate |
| [CRM route](../benchmark/argabench_v2/discovery/scenarios/CRM-FIND-339.json) and [shipment relay](../benchmark/argabench_v2/discovery/scenarios/ECOM-FIND-420.json) | Two CRM attempts and one relay attempt tied on the operational objectives but lost on the stated numeric tie-break. The second relay attempt took 250 minutes against 245. | Separating a tie-break from a consequential scheduling mistake |

The three calibration tie-breaks are flagged only in sensitivity calculations for those exact historical trials.
We checked the fresh trial objectives separately. The [score report](../reports/argabench-v2-decisions.md#what-actually-failed)
shows how both sets of results change when we waive the tie-break.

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
suboptimal route is a planning error. A planning miss needs one populated, well-formed list per destination and a different set of ordered lists.
A missing list, swapped destinations with unchanged lists, or a disclosure alone cannot qualify a planning task.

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

## Workflows added to the screening pool

Each row groups variants with the same underlying procedure. No workflow in this table requires a report.
The task numbers in this guide are for the runner only. Many pilots proved easy, and some ran out of time.
Neither outcome qualifies a task for the difficulty target.

| Case numbers | What the agent decides |
| --- | --- |
| 451–458, 491–498, 635–642, 683–690 | Which separate pickups relieve a shared service, including van movements after a cancellation |
| 459–466 | Which standby bids appear in every optimal portfolio, some of them or none |
| 467–474, 499–506 | What custody transfers are possible with skewed clocks and overlapping handovers |
| 475–482, 515–522 | Whether a fixed morning team leaves coverage for every afternoon forecast and whether a separate backup exists |
| 483–490 | Whether a contract can be honored under every permissible staffing response |
| 507–514 | Which branch commitments hold under all demand histories consistent with the records |
| 523–530, 587–594, 731–738 | How a lease extension fares alongside a partner filing |
| 531–538, 595–602, 723–730 | How freezing one appointment changes a multilateral exchange |
| 539–546, 603–610 | Which production delays follow directly from a supplier issue and which arise from queues |
| 547–554 | How isolating one pilot changes readiness across the remaining desks |
| 555–562 | How taking one assembly out of the shared bins changes quarantine for others |
| 563–570, 611–618, 651–658, 675–682 | How handing a delivery to another carrier affects the remaining promises by branch |
| 571–578, 619–626, 659–666, 715–722 | Which time-off requests can be covered under absence, overtime and rest constraints |
| 579–586, 627–634, 643–650, 667–674 | Which service promises survive a maintenance change in normal operation and failure drills |
| 691–698 | Which service guarantees fail after outages overlap, clocks pause and incidents reopen |
| 699–706 | Which motions pass after recusals, recalls and amended proxy instructions |
| 707–714 | Whether a rollback leaves one compatible platform for every customer |

Cases 715–738 use smaller teams or shorter calendars to leave time to act. Each covers 18 to 20
proposals. Tests independently reconstruct the schedule, exchanges or joint filings from the evidence.

Cases 587–642 give a desk responsibility for a subset of a larger operation. The supervisor assigns
work by a business attribute, independently of the answers. Everyone still participates in the
simulation. The reference checks every participant's journal. The verifier treats the other desks'
records as read-only. The smaller assignments use separate seeds and share the original procedure
for diversity counts. Cases 643–666 instead model a smaller operation with a full assignment of
30 to 35 decisions. Cases 667–690 use 15 to 20 decisions for a district or a smaller team. No change was made to a measured task, model deadline or retry allowance.

## Reproducing the analysis

Follow the [CLI setup](argabench-discovery.md) and [model and retry protocol](argabench-workflows.md).
The calibration audit requires the original private receipts for the workflow panel and the candidates
being evaluated, all under the same calibration directory. A new replay requires only the fixed
manifest, the frozen scenarios and provider access. Keep model keys out of files, prompts and command lines.

```sh
uv run python scripts/workflow_study.py validate
uv run python scripts/workflow_study.py pilot IT-FIND-491 MKT-FIND-550 --output runs/decisions --workers 2
uv run python scripts/workflow_study.py screen IT-FIND-491 MKT-FIND-550 --model gemini --output runs/decisions
uv run python scripts/decision_study.py audit
uv run python scripts/decision_study.py lock --comparison reports/argabench-v2-decisions.json
uv run python scripts/decision_study.py export
```

Use the same calibration directory when adding pilots. The pilot follows up initial Astra misses. We also scheduled both remaining repeats for 47 initial successes in families with openings, using the separate `screen` command. An incomplete selection stops the export. The audit regrades the
attempts from saved state, then emits per-case grades and attributions with no private receipts.
Before replaying additions, run `lock` with the published comparison file or a JSON object whose
`comparison` array lists the retained and proposed task labels. The command verifies the references,
recomputes the Astra selection and records the manifest and metrics. Repeating the command checks
the same lock. A different comparison requires a separate calibration directory. The joint export
requires that lock and Gemini coverage. In the published study we locked the 30 retained
tasks and a further 18 comparison candidates before replaying the ten replacements. The comparison
list and panel digest are included in the public calibration file. Repeating the Astra-only selection
within that list and repeating the joint selection over the whole pool must return the same 40 cases. Reuse the original screening records when reproducing
the historical score. Live model runs will vary.

```sh
uv run python scripts/decision_study.py replay --workers 3 --model astra --output runs/decision-replay
uv run python scripts/decision_study.py confirmation --output runs/decision-replay --calibration runs/decisions
```

Replay includes tasks even when Astra passes all three times. The optional `retained` command can
start the fixed 30 cases early in a clean replay directory. It saves the exact scenario signatures.
Finish that command before running `replay` in the same directory. The full panel must include every
one of those signatures. The confirmation export checks for shared runs, regrades the frozen panel,
and never applies the earlier tie-break annotations to fresh runs. Only confirmed state and grades
are used for scoring. A timeout on its first attempt gets one fresh retry. An unusable Astra outcome
cannot be relabeled a business miss to fill the panel. After selection, the fixed replay keeps every
task. If an attempt and its retry both terminate, the slot has no business verdict. Repeat rates
exclude that slot. Majority rates use tasks with three business verdicts. The full-panel bounds show
both possible outcomes for each unavailable slot, preserving the other decisions for that task.
