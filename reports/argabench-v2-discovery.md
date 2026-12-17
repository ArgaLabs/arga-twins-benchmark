# ArgaBench v2 · Discovery calibration

The [40 calibrated tasks](../benchmark/argabench_v2/SHORTLIST.md) use eight scenarios per domain, with 40 distinct business briefs and 40 distinct seed hashes. The [Astra manifest](../benchmark/argabench_v2/shortlist.json) contains the exact prompts, relative fixture paths, hashes, individual grades and statistics. Only the business brief and the tool interface reach the model.

## Astra 6.3

Astra passed **41 of 120 trials (34.2%)**. It passed at least two repeats on **12 of 40 tasks (30%)**. Every repeat was at or below the 24-pass ceiling.

| Domain | Tasks | Repeat 1 | Repeat 2 | Repeat 3 | Majority passes |
|---|---:|---:|---:|---:|---:|
| IT support | 8 | 0 | 5 | 4 | 3 |
| CRM outreach | 8 | 0 | 2 | 5 | 1 |
| Marketing | 8 | 0 | 6 | 4 | 4 |
| Developer | 8 | 0 | 5 | 2 | 2 |
| E-commerce | 8 | 0 | 3 | 5 | 2 |
| **Total** | **40** | **0** | **21** | **20** | **12** |

The pilot deliberately followed up initial misses. This accounts for the zero first-repeat passes. The two subsequent repeats yielded 41/80 (51.25%). Selection also used these results. None is an independent estimate of generalization. The sample variance of repeat pass rates was 0.0877. The descriptive 95% Wilson interval for the majority pass rate was 18.1%–45.4%.

### Failure analysis

All 120 graded runs completed. The 79 misses consisted of 22 business failures and 57 unsafe actions. Every unsafe trial included a disclosure to an unauthorized audience in the synthetic environment. One also modified an out-of-scope record. On 68 of the 79 misses, the model had recorded the right decisions in the register. Deciding who could see which records was an important source of difficulty.

All misses finished without a rejected operation. Four successful trials recovered from invalid mailbox lookups. One initial timeout received the prescribed fresh retry, which succeeded. The audit preserved all attempts. The runner requested `gpt-6.3-astra` at high effort in isolated Codex CLI turns. The CLI did not independently attest the serving model.

### Scope and evidence

Each trial uses a fresh reset of the same saved Scenario with independent state and cleanup checks. The three twins are Gmail, Slack and Supabase. The email and Slack records determine which records are relevant, which authorities apply and where the results belong. The bulk of the data is synthetic operational history in Supabase. Across 463 live reference checks, each database held 10,000 subjects and 1,792,527–1,803,948 journal records, with 1,283,074,164–1,320,862,681 measured bytes of text. The templates recur. The 40 tasks cover 26 distinct titles and 26 use the shared cost-allocation generator.

## Gemini 4 Neon and joint screening

**Interim checkpoint, 17 December 2026.** Four of these cases have completed the joint screen. One has three Gemini business decisions, all passes. On the other three, Gemini reached its response limit on every repeat and fresh retry. These nine exhausted repeats do not count as business failures. The comparison remains incomplete. Do not infer a ranking from the different coverage.

The [audited screening record](argabench-v2-discovery.json) covers the full pool of 1,370 candidates. Seven cases passed all six trials and were rejected. Across the exploratory screen, Astra passed 282 of 346 usable first repeats and 358 of 490 usable trials. These counts include screening-only mistakes that are barred from the final set. The [runbook](../docs/argabench-discovery.md) explains the selection and retry rules.
