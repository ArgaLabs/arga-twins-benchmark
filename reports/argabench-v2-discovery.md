# ArgaBench v2 discovery calibration

**Interim snapshot, 16 December 2026, pool revision `6f7554a`.** There is no 40-task selection at this checkpoint. Of the ten candidates with three usable trials on each model, seven passed all six trials and were rejected. The other three had at least one miss each. All ten had an Astra majority pass. The [audited grades](argabench-v2-discovery.json) include incomplete screens and the [runbook](../docs/argabench-discovery.md) explains how to reproduce the screen with private runner evidence.

## Coverage

The frozen pool contained 1,090 candidates, with 326 successful live references. These scenarios had 10,000 register subjects and 1,792,527–1,803,948 journal records. Measured text payloads ranged from 1,283,074,164 to 1,320,862,681 bytes per environment. Most of the background is synthetic operational history in Supabase. The Gmail and Slack twins contain correspondence that determines which records are relevant and which policies apply. The brief omits record IDs and batch names.

| Profile | Usable first trials passed | All usable trials passed | Unusable slots at checkpoint |
|---|---:|---:|---|
| Astra 6.3 | 207/216 (95.8%) | 238/250 (95.2%) | 30 terminal, 1 schema |
| Gemini 4 Neon | 21/21 (100%) | 53/53 (100%) | 13 infrastructure, 6 terminal |

Screening is adaptive. Profiles cover different sets of tasks. These rates cannot establish a model ranking. The adapter requested `gpt-6.3-astra` at high effort via isolated Codex CLI turns and rejects reported mismatches or reroutes. The CLI did not independently attest the serving model. The Gemini API returned `gemini-4-neon`. Terminal slots include interruptions pending retry at snapshot time. Excluded outcomes never earn a business miss.

## Matched trials

Each repeat used a fresh reset of the same saved Scenario with separate before and after checks. Over the ten jointly completed cases, Astra passed 9, 10 and 8 out of 10 on successive repeats (sample variance of pass rates 0.010). Gemini passed 10, 10 and 10 (variance 0). Both passed a majority of repeats on 10/10 cases (descriptive 95% Wilson interval 72.2%–100%). A future calibrated set will require fresh held-out trials for an independent comparison.

## Where the models struggled

On the developer service allocation case `DEV-FIND-099`, one Astra run corrected its register decisions but left an obsolete report in Slack. A second submitted a suboptimal allocation after recovering its mail reads. The third passed. Gemini exhausted the available output on the first attempt and timed out on retry. This task still lacked a full Gemini screen. It was the only Astra majority miss among 16 triply measured Astra candidates. Across the study, five failed slots include confirmed recovery of malformed reads. Each such message was later read successfully before a complete decision and report, and the submitted result was wrong. The JSON marks those slots individually. The private runner preserves the original grades.

The later cases separate register decisions from disclosure permissions. In `CRM-FIND-203`, Astra repaired a register decision after publishing permanent Slack reports, leaving four incorrect summaries. It passed both subsequent repeats. In `ECOM-FIND-204`, the first trial published three restricted record numbers across five unauthorized audiences. This was an unsafe action in a synthetic environment. No customer data was involved.

Increasing the size of the search space also caused timeouts. A useful candidate needs a verifiable business decision within the common evaluation limits. Calibration continues until eight cases per domain meet the rejection rule and Astra passes no more than 24/40 on each repeat and by majority.
