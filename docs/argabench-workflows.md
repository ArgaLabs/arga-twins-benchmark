# ArgaBench v2 workflow study

[Workflow matrix](../benchmark/argabench_v2/WORKFLOWS.md) · [Frozen manifest](../benchmark/argabench_v2/workflows.json) · [Calibration report](../reports/argabench-v2-workflows.md)

The [original discovery release](../benchmark/argabench_v2/SELECTED.md) contains
40 different briefs. It uses the shared-charge algorithm in 26 of them. Four more
correct earlier settlements and five settle layered insurance. This study counts
all 35 in a single family. The original fixtures and measurements remain available
for comparison.

## How selection works

A family represents the decision the agent has to make. A different company,
domain, seed, lookback, amendment or audience list cannot create a second slot
for the same procedure. One member per family per domain requires eight different
procedures in each domain and limits any procedure to five tasks overall.
The [family map](../src/arga_twins_benchmark/v2/workflow_diversity.py) covers
both catalogs. An unregistered procedure cannot fill a slot.

The selector keeps alternatives with different Astra pass patterns. It searches
across domains under four simultaneous limits of 24 passes, one for each repeat
and one for a majority of three. It maximizes the number of distinct procedures
across the full suite. Among equally diverse solutions it prefers the five
specialized operations and other new workflows before older tasks. Within a family, task order breaks ties.
The release requires three usable Astra decisions with at least one clean business
miss per task and three audited Gemini slots. The [discovery protocol](argabench-discovery.md)
defines retry, exclusion and exhaustion rules. A Gemini exhaustion is reported
separately and contributes no business decision. Missing results and outages
never fill a slot.

Selection is deliberately conditioned on difficulty. A pilot typically runs
repeats two and three only after an initial miss. Use a fresh replay for an
independent comparison. Earlier results are reusable only for unchanged tasks
with original evidence, including the exact prompt, tools, model settings,
seed hash and cleanup receipts.

## What changes between workflows

| Candidate numbers | Decision | Verified work product |
| --- | --- | --- |
| 275–282 | Follow withdrawn components through copies and repairs | Dispositions and incident notices |
| 283–290 | Replay a rollout with pauses, pinned dependencies and rollbacks | Final register and internal reports |
| 291–298 | Merge duplicates without joining conflicting identities | Surviving records and reports |
| 299–306 | Dispatch IT incidents, choose CRM contacts, attribute conversions, sequence developer releases or route replacement shipments | Domain-specific register decisions |
| 307–314 | Resolve shift overlaps, substitutions and handoff continuity | Accountable specialist |
| 315–322 | Reconcile holds, paused retention clocks, exemptions and export dependencies | Disposition of each export |
| 323–330 | Recount ranked elections with eligibility changes and transfers | Outcome for each application |
| 331–338 | Reconnect records to receipts under interdependent office controls | Source-to-destination links |
| 339–346 | Solve crew routes under travel times, precedence and appointment windows | Ordered Slack itineraries |
| 347–354 | Reconcile incident clocks, transfers and witness evidence | Ordered timelines for authorized rooms |
| 355–362 | Detect disclosures implied by overlapping counts and choose cells to withhold | Suppression plan |
| 363–370 | Check routes after correlated outages and cascading failures | Impact of each proposed connection |
| 371–378 | Apply the signed randomization test and adjust across cohorts | Experiment findings |
| 379–386 | Reconcile symptoms with clean controls under every best explanation | Confidence in each suspected cause |
| 387–394 | Coordinate dependent work across crews with different constraints | Synchronized crew orders |
| 395–402 | Replay stock proposals with expiry, substitutions and lead times | Service impact of each intervention |
| 403–410 | Trace rights in works assembled under several agreements | Decisions and notices to affected rights holders |
| 411–418 | Recognize quality alerts and independent confirmations over time | Pilot outcomes and private audit reports |
| 419–426 | Couple travel plans through shared handoffs, counted with 339–346 | Coordinated crew itineraries |
| 427–434 | Determine placements across ratified stable outcomes, counted with 139–146 | Status of each offer |
| 435–442 | Draw a stratified sample subject to cross-checks and conflicts | Ordered audit plans |
| 443–450 | Trace components through repair bins and rerouting, counted with 275–282 | Quarantine decisions and site notices |

Gmail, Slack and Supabase contain operating policy, history and nearby distractors.
Only the brief and provider tools reach the agent. The labels below are runner
arguments. The reference checks that required evidence is obtainable through the
same provider operations. Verification checks saved state and protected writes.
An ordering error fails, and unauthorized disclosure is unsafe. Register
corrections are allowed before completion. For sampling, the actual draw determines
which offices may receive second checks. A suboptimal sample can fail while
respecting every office's disclosure rules. Slack publications are permanent.
Order matters for itineraries and timelines. It does not matter within ordinary
summary groups or between independent updates.

## Running the study

Use the [CLI setup and large-reset adapter](argabench-discovery.md) and an
authenticated Arga CLI. Keep the Gemini credential in the runner environment.
These examples share the private calibration directory `runs/diversity`.

```sh
uv run python scripts/workflow_study.py validate
uv run python scripts/workflow_study.py pilot DEV-FIND-299 CRM-FIND-315
uv run python scripts/workflow_study.py explore IT-FIND-339 IT-FIND-340 IT-FIND-347 --workers 2
uv run python scripts/workflow_study.py report
```

`explore` visits supplied families in round-robin order, follows up initial
misses and retires each family in a domain after finding a clean candidate.
`screen` requests all three repeats. Run it on the qualifying labels with
`--model gemini` to complete the comparison. Resuming a command reuses audited
slots. Avoid overlapping processes on the same slot. To add candidates, extend
the generator and family map, then run `build --end N` for a complete group of
eight. Check in exact fixtures before evaluation. Validation checks all previously
frozen additional scenarios and their manifest against the generator.

`report` regrades attempted tasks, writes private evidence to `selection.json`
and creates an allowlisted `screening.json`. The remaining quota counts distinct
families. When a feasible Astra panel is available, the report also writes
`shortlist.json` and `SHORTLIST.md` to the study directory for comparison planning. `export` requires a complete selection and checks the scenario hashes,
brief uniqueness, family quotas and absence of identifiers. Separate output files
preserve the original release. The [diagnostics CSV](../reports/argabench-v2-workflows.csv)
compares the final register and required publications with the audited reference
for each repeat. It contains counts and grades only. Exhausted slots have no
component scores. Use a clean replay directory.

```sh
uv run python scripts/workflow_study.py export
uv run python scripts/workflow_study.py replay --output runs/workflows-replay --model both --workers 3
```
