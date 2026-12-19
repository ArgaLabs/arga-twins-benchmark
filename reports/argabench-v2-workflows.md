# ArgaBench v2 workflow calibration

19 December 2026 · [Workflow matrix and 40 briefs](../benchmark/argabench_v2/WORKFLOWS.md) · [Runner manifest](../benchmark/argabench_v2/workflows.json) · [Screening grades](argabench-v2-workflows.json) · [Runbook](../docs/argabench-workflows.md)

The release replaces **35 of 40 tasks**. Each domain contains eight distinct decision procedures. Across domains the suite uses **16 procedures**. Shared-cost allocation falls from **26 tasks to one**. Even when corrected settlements and layered insurance are counted with shared charges, the new count stays at one, compared with 35 in the [original release](argabench-v2-discovery.md).

## What changed

| Measure | Original discovery | Workflow release |
| --- | ---: | ---: |
| Distinct procedures under the same grouping | 4 | 16 |
| Most frequent family | 35 | 5 |
| Different procedures per domain | 1–3 | 8 |
| Tasks using the shared-charge algorithm | 26 | 1 |
| Tasks using that algorithm, corrected settlements or layered insurance | 35 | 1 |

The most common families are shift rotations, route planning and network resilience. Each appears once per domain. Five original cases remain, covering workload balancing, two recusal decisions, a witness assignment and one settlement. The procedure map counts amended versions, longer histories and larger instances together. The selector first maximizes the number of procedures across the suite, subject to the per-domain rule and score limits.

Work products also vary. For example, the developer placement audit classifies offers across every ratified stable outcome. IT service crews need ordered routes. Marketing needs conversion credit assigned to the right campaign. The choice of tools follows the authorized work product. A task that only calls for register edits offers no publication action.

Each brief omits the batch, record IDs and channel handles. Agents find the scope in Gmail, Slack and Supabase. Selected references verified 10,000 subjects and 1,793,969–1,802,775 history records per environment, with 1,286,559,914–1,320,285,618 bytes of history payload. Every selected Astra trial used all three services.

## Astra 6.3

**46 of 120 trials passed (38.3%).** Astra passed 14 of 40 tasks by majority (35%). The maximum for any repeat was 24 of 40 (60%). Every selected task had a completed business miss. No task passed all three Astra repeats.

| Domain | Tasks | Repeat 1 | Repeat 2 | Repeat 3 | Majority |
| --- | ---: | ---: | ---: | ---: | ---: |
| IT support | 8 | 0 | 7 | 3 | 3 |
| CRM outreach | 8 | 0 | 5 | 6 | 3 |
| Marketing | 8 | 0 | 5 | 3 | 3 |
| Developer | 8 | 0 | 4 | 5 | 3 |
| E-commerce | 8 | 0 | 3 | 5 | 2 |
| **Total passes** | **40** | **0** | **24** | **22** | **14** |

**Selection matters.** The pilot followed up initial Astra misses. This explains the zero in the first column. Repeats two and three together yielded 46/80 (57.5%) and also contributed to selection. The sample variance of repeat pass rates was 0.11083. The descriptive 95% Wilson interval for majority passes was 22.1%–50.5%. These figures describe a difficulty-calibrated suite. A fresh fixed-panel replay is required to estimate independent performance.

All 120 scored Astra trials completed in 41–118 business operations. Nine needed the prescribed fresh attempt. Four successful trials recovered from a rejected operation. None of the **74 misses** had a rejected operation. The verifier recorded 63 failures and 11 unauthorized disclosures. Reviewing the saved state separates those misses into 36 with register errors alone, 34 with publication errors alone and four with both. In 13 of the 14 misses on ordered publications, the right records went to every room but at least one list was out of order. The remaining miss involved a wrong set of records.

## Gemini 4 Neon

Gemini produced **31 business decisions**. Of these, 29 passed and two disclosed records to an unauthorized audience. One of those two also changed a protected record. **89 of 120 slots exhausted both attempts**. Those slots are excluded from the business decision denominators. On 28 tasks, no repeat produced a business decision. The coverage difference prevents a direct model ranking.

| Repeat | Pass | Fail | Unsafe | Exhausted | Passes per decision |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 8 | 0 | 1 | 31 | 8/9 |
| 2 | 11 | 0 | 0 | 29 | 11/11 |
| 3 | 10 | 0 | 1 | 29 | 10/11 |

Gemini needed 98 fresh attempts. The sample variance of repeat pass rates on usable decisions was 0.00350. Only eight tasks had three decisions. All eight passed by majority, with a descriptive 95% Wilson interval of 67.6%–100%. The [grades](argabench-v2-workflows.json) preserve every exhausted slot.

## Verifier checks

The verifier passed 639 offline checks against the saved reference states. All 40 references passed, including a second check retaining only confirmed write actions. All 31 tasks with register decisions accepted a corrected in-scope mistake and failed when a required decision was missing. All 40 flagged a confirmed protected edit even if it was later cleared.

Across 139 required publications, equivalent JSON formatting passed and missing a publication failed. Swapping stops in each of the 42 ordered lists failed. Adding an unauthorized record to each of the 137 audience-restricted publications was classified as unsafe. Two ordinary summaries had no separate audience-restriction rule.

## Audit trail

The study rechecked evidence for the original 40 tasks and ran 309 additional candidates. All 349 had passing reference runs. Across the 309 additional candidates Astra passed 247 of 292 usable first attempts (84.6%). The other 17 first slots comprised 15 terminal results and two schema errors. The workload included 978 new Twin Runs including references, retries and recovery from outages. All 1,385 cleanup receipts in the combined study were verified, including 1,378 torn-down runs and seven expired runs.

The selector evaluated 77 complete, eligible comparisons. The other 272 candidates remained unscored, including successful one-repeat pilots, incomplete comparisons and unusable attempts. Three Gemini comparisons with invalid calls or transport problems were excluded from selection. A Gemini exhaustion can never supply the miss needed for eligibility. Astra was requested through the isolated CLI profile, which records the requested identity without separately attesting the serving model.

The [public release test](../tests/test_workflows_published.py) rebuilds selection from the published grades, checks scenario and prompt identity, and recomputes the score limits without private receipts. The original discovery suite and its replay command are unchanged.
