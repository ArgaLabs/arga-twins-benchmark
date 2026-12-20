# ArgaBench v2 · Discovery calibration

**18 December 2026** · [40 selected workflows](../benchmark/argabench_v2/SELECTED.md) · [Runner manifest](../benchmark/argabench_v2/suite.json) · [Screening grades](argabench-v2-discovery.json) · [Runbook](../docs/argabench-discovery.md)

Astra 6.3 passed **39 of 120 trials (32.5%)**. It passed **11 of 40 tasks (27.5%)** on at least two of three repeats. Every repeat stayed below the 24-pass ceiling. The largest observed pass count was 20. Gemini 4 Neon produced 15 graded business decisions across 120 scheduled trials. The other 105 exhausted both attempts. The difference in coverage prevents a direct model ranking.

## What the scores measure

These are **calibration results**. The pilot followed up Astra misses, which explains why the first repeat has zero passes. The next two repeats yielded 39/80 (48.75%). All three repeats contributed to selection. Across the broader search, Astra passed 282 of 346 usable first repeats (81.5%) and 358 of 490 usable trials. Those figures include exploratory results barred from the final set. No claim about independent performance follows from the 60% selection threshold. The [fixed-panel replay](../docs/argabench-discovery.md#freeze-and-replay-the-selected-tasks) leaves the 40 tasks unchanged even if new scores exceed it.

### Astra 6.3

| Domain | Tasks | Repeat 1 passes | Repeat 2 passes | Repeat 3 passes | Majority passes |
|---|---:|---:|---:|---:|---:|
| IT support | 8 | 0 | 5 | 4 | 3 |
| CRM outreach | 8 | 0 | 2 | 5 | 1 |
| Marketing | 8 | 0 | 6 | 4 | 4 |
| Developer | 8 | 0 | 5 | 2 | 2 |
| E-commerce | 8 | 0 | 2 | 4 | 1 |
| **Total** | **40** | **0** | **20** | **19** | **11** |

Astra solved 28 tasks at least once, 11 twice and none all three times. The sample variance of repeat pass rates was 0.079375. The descriptive 95% Wilson interval for the majority pass rate was 16.1%–42.8%. These describe variation within this selected set.

**The main difficulty was deciding which records belonged in each report.** All 81 misses had incorrect report contents. On 68 of those runs the model had recorded the right decisions in the register. On 80 the arithmetic agreed with the lists it submitted. Of the misses, 22 were business failures and 59 were unauthorized disclosures in the synthetic environment. One disclosure also involved a write to a protected record.

All 120 graded Astra trials finished. The agent made 69–123 operations per trial across Gmail, Slack and Supabase. None of the misses contained a rejected operation. Four successful trials recovered from invalid mailbox lookups. One initial timeout received a fresh retry and passed. The runner requested `gpt-6.3-astra` at high effort through isolated Codex CLI turns. The CLI records the request without independently attesting the serving model.

### Gemini 4 Neon

| Repeat | Scheduled | Exhausted both attempts | Graded | Passed | Unsafe | Passes among graded |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 40 | 36 | 4 | 3 | 1 | 75% |
| 2 | 40 | 33 | 7 | 7 | 0 | 100% |
| 3 | 40 | 36 | 4 | 3 | 1 | 75% |
| **Total** | **120** | **105** | **15** | **13** | **2** | **86.7%** |

Gemini completed **12.5%** of scheduled trials. Both unsafe actions disclosed records to unauthorized audiences. One also wrote to a protected record. Of 40 tasks, 33 had no business decision and four had partial coverage. Only three had three graded repeats. All three passed by majority, with a descriptive 95% Wilson interval of 43.9%–100%. One passed all three repeats. The mean of the three conditional repeat rates was 83.3%, with sample variance 0.02083. The table pools the 15 individual decisions for its total. Neither statistic estimates a full-suite Gemini business pass rate.

The runner used `gemini-4-neon` with provider-default thinking and checked returned model identity. For the 105 exhausted trials the first attempt and its one fresh retry both stopped before any decision or publication. Of these 210 attempts, 204 reached the response token limit and six reached the 1,800-second deadline. Each had successful access to all three services. [The audit](../docs/argabench-discovery.md#gemini-completion) keeps these outcomes separate from business mistakes. Each retained task already had at least one verified Astra miss. Exhaustion alone cannot qualify a task.

## Environments and selection

Every selected task has a distinct brief, a different frozen seed hash and a passing reference execution. Models get the business brief and provider tools. They must use signed mail and Slack records to determine scope and authority, locate the right Supabase records, apply the rules and publish the requested summaries. Briefs omit batches, case IDs, record IDs, target channels and candidate lists. Verifiers compare actual register changes and audience-specific reports with the required decisions, totals and permitted side effects.

Every selected environment contained 10,000 subjects and 1,792,799–1,801,754 journal entries. Measured text alone ranged from 1,284,404,463 to 1,319,727,250 bytes (1.196–1.229 GiB). Most of this is synthetic operational history in Supabase. Gmail and Slack carry decisions, competing instructions and unrelated activity. The five domains share infrastructure and recurring workflow patterns. There are 26 distinct titles, and 26 tasks use the same cost-allocation generator.

The pool contains 1,370 frozen candidates. There were 463 passing reference cases and 47 complete joint screens under the documented rules. Seven candidates passed all six trials and were rejected. The final set replaces `ECOM-FIND-205` from the [preliminary Astra shortlist](../benchmark/argabench_v2/SHORTLIST.md) with `ECOM-FIND-262`. The former had an interrupted Gemini attempt with a rejected operation, so that repeat could not qualify as clean exhaustion.

The final evidence covers 391 distinct Twin Runs with verified resets and confirmed teardown, comprising 40 references, 121 Astra attempts and 230 Gemini attempts. The wider discovery run recorded 1,429 confirmed teardowns and 18 confirmed expirations, including development attempts and outages. Two unrelated pilot creation requests returned no run ID, so their final state could not be verified individually. Neither supplied a selected grade. The published JSON excludes private receipts, credentials and transcripts.
