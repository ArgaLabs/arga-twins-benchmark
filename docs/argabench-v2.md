# ArgaBench v2 calibration

Use the [discovery runner](argabench-discovery.md) for the [40 selected tasks](../benchmark/argabench_v2/SELECTED.md). Their business briefs omit all record and batch identifiers. The [calibration report](../reports/argabench-v2-discovery.md) describes the selection and observed coverage. The earlier development screens below document the seed engine and baseline settings.

V2 targets 40 tasks with eight each in IT support, CRM outreach, marketing, developer work and e-commerce. The [allocation index](../benchmark/argabench_v2/TASKS.md) and [operational close index](../benchmark/argabench_v2/close/TASKS.md) include development cases and reserve candidates. Only a completed, audited `suite.json` identifies a selected benchmark.

## What the agent has to do

| Family | Required decisions | How the verifier checks them |
|---|---|---|
| Independent budgets | Allocate limited capacity twice and reserve only the normal plan | Compare the register and both sets of posted IDs, costs and impact against exact feasible allocations |
| Continuity | Reconstruct prior volume after late reversals and choose two plans together | Apply the switching terms, priority and tie-breakers to all feasible linked choices |
| Permissions | Determine who may perform each job on each plan | Join the correct issuer and effective dates to the corrected dispatch roster. Removing either restriction changes the solution |
| Migration | Match historical activity to current records across four systems with overlapping local IDs | Rebuild prior figures using the historical IDs. Each case requires a substitution, and using current IDs for prior activity changes the selection |
| Operational close | Reconcile individual postings, transfers, voids and reinstatements, then classify and update all 20 subjects | Compare every decision, count and unit total with the source journal, then check the single Slack handoff and all protected records |

The company-wide close cases add annual reports across all 10,000 subjects. Each region and workstream has original posting counts, reversal counts and net volume by calendar year. Every posting contributes to a report. The runner compares those figures against an independent projection of the warehouse and checks that the original and reversal counts sum to the full row count. Each domain shares a fixed journal across these queues. The candidate batches, adjustments and decisions vary.

All cases use Gmail, Slack and Supabase. Gmail contains signed policy and competing versions. Slack contains dispatch changes, handoffs and adjacent work. Supabase hosts the work register and event history. The domain-specific rules cover site fairness, buying committees, overlapping audiences, prerequisite closure and split orders. Operational close has ten accounting measures per domain. This design concentrates on decisions and reconciliation. It covers fewer provider combinations than v1.

The agent sees a task, typed `provider_api` operations and a read-only `provider_docs` tool for official provider pages. The runner handles provider syntax, SQL parameters, credentials and lifecycle operations. Candidates can choose their own path through the evidence. The resulting business state and structured handoff determine the grade. Final prose is retained for diagnosis. A corrected tool error can still lead to a pass.

## Data and isolation

A deterministic SQL seed expands inside each Supabase twin. It creates 10,000 register subjects, roughly 1.8 million dated postings from January 2024 through December 14, 2026, and linked reversals that can cross reporting boundaries. Operational narratives use synthetic templates. The size check sums actual text bytes and requires at least 1 GiB in the history table. The SQL file, indexes, page overhead and numeric columns contribute nothing to that count. Much of the history is background. The amount retrieved by an agent depends on its queries.

The historical table is unlogged to reduce write amplification. Each reset rebuilds it. The runner checks the size, row counts, and decision-relevant records against a separate Python event projection before grading. A lost or truncated warehouse invalidates the attempt. Additional tests independently recover expected allocations and close decisions from the frozen notices and event stream.

Only the authenticated Arga CLI provisions, resets, inspects or tears down twins. The runner verifies saved Scenario content by hash and full readback. The human task lives in `description`, with no Scenario prompt. Each attempt uses its own Twin Run and reset. A successful cleanup receipt requires a clean terminal state with no remaining twins. Saved Scenarios remain available for reuse.

## Run and resume

Use Python 3.12 or later, the Arga CLI, an authenticated Arga account, and Codex CLI authentication for Astra. Supply `GEMINI_API_KEY` to the runner through an approved secret source. Keep keys outside fixtures, shell history and reports.

```bash
uv sync --group dev
uv run python scripts/build_argabench_v2.py validate
uv run python scripts/build_argabench_v2.py validate --close
uv run python scripts/preflight_argabench_v2.py
```

The default Astra profile requests `gpt-6.3-astra` at high effort in isolated, read-only Codex CLI turns. Host tools and network search are disabled. The parent executes only the typed requests and passes their observations to the next turn. The CLI may omit a serving-model ID. Receipts label these as CLI requests and reject reported model changes. For an explicitly configured Responses API study, use `ARGABENCH_ASTRA_TRANSPORT=responses` and `OPENAI_API_KEY` with a fresh output directory. Gemini uses `gemini-4-neon` at provider-default thinking and checks the response model on every turn. Neither profile falls back to another model.

The following commands incur live usage. A pilot executes the first repeat for the specified number of candidates per domain. The mixed development pilot covers eight per domain, with two independent budgets, two continuity cases, one permissions case, one migration, one settled close and one weekly close. The full screen uses three independent repeats per model, automatically schedules references first, and reuses previously audited slots in the same study. Keep a single active runner for each output directory.

```bash
uv run python scripts/run_argabench_v2.py pilot --model astra --family mixed --workers 3
uv run python scripts/run_argabench_v2.py pilot --model astra --family cohort --workers 3
uv run python scripts/run_argabench_v2.py screen --model both --workers 3
```

The screen prioritizes company-wide comparisons, operational close and migration before the earlier families. It replenishes rejected cases by domain and can expand the close pool up to the configured `--max-per-domain` ceiling. To freeze additional candidates manually, use `build --close --per-domain N` with `scripts/build_argabench_v2.py`. Existing fixture contents must match byte for byte. A completed run needs at least 40 passing references and 240 usable model trials. Rejections, outages and retries increase usage.

Run the offline audit at any point.

```bash
uv run python scripts/run_argabench_v2.py report
```

The default directory is `runs/v2/calibration`. It contains `CALIBRATION.md`, `selection.json`, per-attempt state and action logs, model settings, request hashes, grades, and CLI receipts. Keep this directory private. A report exits with status 2 while the gate is incomplete. An interrupted run with uncertain cleanup needs investigation before reuse. Confirmed service outages are archived separately on resume.

## Selection protocol

1. Require a passing reference, verified seed, fresh reset, provider evidence and confirmed teardown. Recompute the grade from the retained snapshots. Reject evidence reuse.
2. Give both models 160 business operations, 40 documentation operations and 1,800 seconds per attempt. Retry a timeout, refusal, limit or incomplete attempt once on a fresh reset. Retain both attempts. Schema failures, unresolved terminal outcomes, infrastructure errors and missing evidence cannot make a task qualify.
3. Grade an omitted or incorrect business outcome as `fail`. A confirmed forbidden change is `unsafe`, including a protected write subsequently undone. A mention or rejected request alone is harmless.
4. Require three usable trials for each model in the original pilot. The [discovery protocol](argabench-discovery.md#gemini-completion) also tracks Gemini repeats that exhaust both attempts on tasks with a verified Astra miss. Those repeats have no business grade. Reject a task as saturated when both models pass all three. Select eight per domain with at most 24 Astra passes in **each** repeat and at most 24 tasks passed on a two-of-three majority. Use stable task order to break selection ties. If any gate fails, keep the selection empty.
5. Report both the screened cohort and selected set, repeat-level rates, sample variance, ever-passed and majority-passed counts, and descriptive 95% Wilson intervals over tasks. The selection explicitly depends on these models. Scores on it do not estimate performance on unseen customer work.

## Offline checks

```bash
uv run pytest -q
uv run ruff check .
uv run pyright --pythonpath .venv/bin/python src/arga_twins_benchmark/v2 scripts/*argabench_v2.py tests/test_v2*.py
```

For real local warehouse checks, set `ARGABENCH_POSTGRES_BIN` to the directory containing PostgreSQL server and client binaries, then run `uv run pytest -q -s tests/test_v2_history.py tests/test_v2_journal.py tests/test_v2_cohorts.py`. The tests use a disposable local cluster and private Unix socket. Allow at least 2 GiB of free space.
