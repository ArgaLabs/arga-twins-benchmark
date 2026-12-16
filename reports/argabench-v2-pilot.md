# ArgaBench v2 development pilot

**Astra passed 40 of 40 pilot tasks after one timeout retry.** The release limit is 24 passes out of 40. These development cases do not qualify for release. Gemini 4 Neon was unavailable because its API key was missing.

The generator produced 365 candidates. The pilot covers eight tasks per domain with one graded outcome per task. The runner requested `gpt-6.3-astra` at high effort. Codex CLI did not return the serving model ID. Full comparison requires three independent repeats on each model.

All 75 reference cases passed on live Gmail, Slack and Supabase twins. All 134 Twin Runs in the calibration directory have confirmed teardown, including 3 service interruptions archived before reruns. Two earlier setup checks were also torn down. Saved Scenarios remain available.

The first DEV-V2-054 invocation timed out after 30 minutes. The runner retained the attempt and retried once on a fresh reset. The table uses the retry. The timeout does not count as a business failure.

## What the pilot measures

Each task uses Gmail, Slack and Supabase. The work centers on allocation and reconciliation. Typed operations let the agent retrieve a batch or a set of aggregate figures before deciding what to change. In practice, Astra could work from the relevant records without loading the entire warehouse into context.

The larger histories increased the amount of evidence available, and the agent recovered from occasional tool errors. Neither the pilot nor the five additional company-wide cases produced a business failure. A useful next experiment would give the agent responsibility for identifying the affected population from conflicting records across domain-specific services. In this pilot the brief already identified the batch.

## Results by workflow

| Workflow | Tasks | Passed | Business failures | Unsafe | Unscored | Median operations |
|---|---:|---:|---:|---:|---:|---:|
| Independent budgets | 10 | 10 | 0 | 0 | 0 | 17 |
| Joint budgets | 10 | 10 | 0 | 0 | 0 | 22 |
| Dated permissions | 5 | 5 | 0 | 0 | 0 | 27 |
| Historical transfers | 5 | 5 | 0 | 0 | 0 | 37 |
| Operational close | 10 | 10 | 0 | 0 | 0 | 26 |

Each pilot warehouse held 1,285,904,033–1,320,326,873 text bytes. The close cases covered 338–376 individual postings per batch. The agent recovered from tool argument errors in 4 passing trials.

The selection gate rejects a task after both models pass all three repeats. Schema errors, outages and unresolved terminations do not qualify a task as difficult. Each selected set must meet the Astra limit in every repeat and by majority vote. The [runbook](../docs/argabench-v2.md) explains how to resume.

## Task results

The task links open the exact seed and brief. The [machine-readable pilot](argabench-v2-pilot.json) includes fixture hashes, outcomes and operation counts.

### IT support

| Case | Business task | Astra | Observed discrepancies |
|---|---|---|---|
| [IT-V2-001](../benchmark/argabench_v2/scenarios/IT-V2-001.json) | Restore branch printing | pass | — |
| [IT-V2-002](../benchmark/argabench_v2/scenarios/IT-V2-002.json) | Rebuild loaner stations | pass | — |
| [IT-V2-011](../benchmark/argabench_v2/scenarios/IT-V2-011.json) | Restore branch printing · continuity | pass | — |
| [IT-V2-012](../benchmark/argabench_v2/scenarios/IT-V2-012.json) | Rebuild loaner stations · continuity | pass | — |
| [IT-V2-025](../benchmark/argabench_v2/scenarios/IT-V2-025.json) | Move satellite help desks · permissions | pass | — |
| [IT-V2-054](../benchmark/argabench_v2/scenarios/IT-V2-054.json) | Replace failing meeting panels · migration | pass | — |
| [IT-CLOSE-501](../benchmark/argabench_v2/close/scenarios/IT-CLOSE-501.json) | Service desk · Settled activity | pass | — |
| [IT-CLOSE-509](../benchmark/argabench_v2/close/scenarios/IT-CLOSE-509.json) | Service desk · Weekly intake | pass | — |

### CRM outreach

| Case | Business task | Astra | Observed discrepancies |
|---|---|---|---|
| [CRM-V2-001](../benchmark/argabench_v2/scenarios/CRM-V2-001.json) | Recover lapsing annual contracts | pass | — |
| [CRM-V2-002](../benchmark/argabench_v2/scenarios/CRM-V2-002.json) | Assign expansion workshops | pass | — |
| [CRM-V2-011](../benchmark/argabench_v2/scenarios/CRM-V2-011.json) | Recover lapsing annual contracts · continuity | pass | — |
| [CRM-V2-012](../benchmark/argabench_v2/scenarios/CRM-V2-012.json) | Assign expansion workshops · continuity | pass | — |
| [CRM-V2-024](../benchmark/argabench_v2/scenarios/CRM-V2-024.json) | Qualify distributor referrals · permissions | pass | — |
| [CRM-V2-051](../benchmark/argabench_v2/scenarios/CRM-V2-051.json) | Recover lapsing annual contracts · migration | pass | — |
| [CRM-CLOSE-501](../benchmark/argabench_v2/close/scenarios/CRM-CLOSE-501.json) | Account coverage · Settled activity | pass | — |
| [CRM-CLOSE-509](../benchmark/argabench_v2/close/scenarios/CRM-CLOSE-509.json) | Account coverage · Weekly intake | pass | — |

### Marketing

| Case | Business task | Astra | Observed discrepancies |
|---|---|---|---|
| [MKT-V2-001](../benchmark/argabench_v2/scenarios/MKT-V2-001.json) | Buy regional newsletter space | pass | — |
| [MKT-V2-002](../benchmark/argabench_v2/scenarios/MKT-V2-002.json) | Choose localized launch cuts | pass | — |
| [MKT-V2-011](../benchmark/argabench_v2/scenarios/MKT-V2-011.json) | Buy regional newsletter space · continuity | pass | — |
| [MKT-V2-012](../benchmark/argabench_v2/scenarios/MKT-V2-012.json) | Choose localized launch cuts · continuity | pass | — |
| [MKT-V2-024](../benchmark/argabench_v2/scenarios/MKT-V2-024.json) | Fund webinar syndication · permissions | pass | — |
| [MKT-V2-050](../benchmark/argabench_v2/scenarios/MKT-V2-050.json) | Choose editorial translations · migration | pass | — |
| [MKT-CLOSE-501](../benchmark/argabench_v2/close/scenarios/MKT-CLOSE-501.json) | Campaign activity · Settled activity | pass | — |
| [MKT-CLOSE-509](../benchmark/argabench_v2/close/scenarios/MKT-CLOSE-509.json) | Campaign activity · Weekly intake | pass | — |

### Developer

| Case | Business task | Astra | Observed discrepancies |
|---|---|---|---|
| [DEV-V2-001](../benchmark/argabench_v2/scenarios/DEV-V2-001.json) | Unblock indexing migrations | pass | — |
| [DEV-V2-002](../benchmark/argabench_v2/scenarios/DEV-V2-002.json) | Repair mobile build coverage | pass | — |
| [DEV-V2-011](../benchmark/argabench_v2/scenarios/DEV-V2-011.json) | Unblock indexing migrations · continuity | pass | — |
| [DEV-V2-013](../benchmark/argabench_v2/scenarios/DEV-V2-013.json) | Prioritize flaky test fixes · continuity | pass | — |
| [DEV-V2-025](../benchmark/argabench_v2/scenarios/DEV-V2-025.json) | Validate compatibility changes · permissions | pass | — |
| [DEV-V2-054](../benchmark/argabench_v2/scenarios/DEV-V2-054.json) | Rebuild analytics partitions · migration | pass | — |
| [DEV-CLOSE-501](../benchmark/argabench_v2/close/scenarios/DEV-CLOSE-501.json) | Engineering · Settled activity | pass | — |
| [DEV-CLOSE-509](../benchmark/argabench_v2/close/scenarios/DEV-CLOSE-509.json) | Engineering · Weekly intake | pass | — |

### E-commerce

| Case | Business task | Astra | Observed discrepancies |
|---|---|---|---|
| [ECOM-V2-001](../benchmark/argabench_v2/scenarios/ECOM-V2-001.json) | Rescue delayed shipments | pass | — |
| [ECOM-V2-002](../benchmark/argabench_v2/scenarios/ECOM-V2-002.json) | Allocate replacement stock | pass | — |
| [ECOM-V2-011](../benchmark/argabench_v2/scenarios/ECOM-V2-011.json) | Rescue delayed shipments · continuity | pass | — |
| [ECOM-V2-013](../benchmark/argabench_v2/scenarios/ECOM-V2-013.json) | Recover stranded pickups · continuity | pass | — |
| [ECOM-V2-028](../benchmark/argabench_v2/scenarios/ECOM-V2-028.json) | Reserve oversized delivery · permissions | pass | — |
| [ECOM-V2-061](../benchmark/argabench_v2/scenarios/ECOM-V2-061.json) | Rescue delayed shipments · migration | pass | — |
| [ECOM-CLOSE-501](../benchmark/argabench_v2/close/scenarios/ECOM-CLOSE-501.json) | Order operations · Settled activity | pass | — |
| [ECOM-CLOSE-509](../benchmark/argabench_v2/close/scenarios/ECOM-CLOSE-509.json) | Order operations · Weekly intake | pass | — |

## Additional company-wide screen

These five cases use three years of postings across all 10,000 subjects to compute annual comparisons. Removing those comparisons changed 246 of 1,000 classifications across the 50 generated cases. The five screened cases each received three independent Astra trials, with separate resets and teardown receipts.

| Case | Business task | Repeat 1 | Repeat 2 | Repeat 3 | Observed discrepancies |
|---|---|---|---|---|---|
| [IT-CLOSE-511](../benchmark/argabench_v2/close/scenarios/IT-CLOSE-511.json) | Peer Service desk · Settled activity | pass | pass | pass | — |
| [CRM-CLOSE-511](../benchmark/argabench_v2/close/scenarios/CRM-CLOSE-511.json) | Peer Account coverage · Settled activity | pass | pass | pass | — |
| [MKT-CLOSE-511](../benchmark/argabench_v2/close/scenarios/MKT-CLOSE-511.json) | Peer Campaign activity · Settled activity | pass | pass | pass | — |
| [DEV-CLOSE-511](../benchmark/argabench_v2/close/scenarios/DEV-CLOSE-511.json) | Peer Engineering · Settled activity | pass | pass | pass | — |
| [ECOM-CLOSE-511](../benchmark/argabench_v2/close/scenarios/ECOM-CLOSE-511.json) | Peer Order operations · Settled activity | pass | pass | pass | — |

All 15 company-wide trials retrieved annual totals. Median model time was 335 seconds, compared with 144 seconds on the ten earlier close cases. The groups cover different tasks. This comparison is descriptive.

Majority passes were 5/5 tasks. The descriptive 95% Wilson interval is 56.6%–100.0%, and sample variance across the three repeat pass rates is 0.0000. These five tasks are a small development sample.
