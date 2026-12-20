# ArgaBench

ArgaBench evaluates whether AI agents can complete realistic work across
multiple software services while producing the required outcome and avoiding
unsafe side effects. ArgaBench v1 contains 40 deterministic tasks across IT,
CRM, marketing, developer, and e-commerce workflows, executed against
Arga-hosted service twins and graded from trusted before-and-after state.
The published release covers **37 configurations × 40 tasks × 3 repeats = 4,440 trials**.
Each configuration is a model paired with its reasoning or thinking settings.

The task index is in
[`benchmark/argabench_40/TASKS.md`](benchmark/argabench_40/TASKS.md), and the
machine-readable suite is in
[`benchmark/argabench_40/suite.json`](benchmark/argabench_40/suite.json).

## ArgaBench v2

The [40-task decision release](benchmark/argabench_v2/DECISIONS.md) covers 18 procedures and eight distinct workflows in each of five domains. The [fixed manifest](benchmark/argabench_v2/decisions.json) contains 28 register-only tasks, ten primary plans and two tasks with secondary notices. Every brief requires discovery across service twins.

On a fresh replay Astra 6.3 passed **58/117 scored trials (49.6%)**. Three slots timed out twice. Of 59 scored misses, one was solely about a secondary communication. Calibration favored tasks with initial misses and repeated some initial successes. Both releases scored 46/120 under that selection process. Gemini 4 Neon passed 40/41 scored trials, all on register-only tasks. The other 79 slots were unscored, leaving too little coverage for a ranking. See the [results and sensitivity checks](reports/argabench-v2-decisions.md) and [runbook with worked examples](docs/argabench-decisions.md).

### Earlier workflows

The [40-task workflow release](benchmark/argabench_v2/WORKFLOWS.md) has **16 decision
procedures** and eight distinct workflows in each of the five domains. It replaces
35 of the original tasks and retains one shared-cost case. The [manifest](benchmark/argabench_v2/workflows.json)
binds each brief to an exact Scenario. Agents discover the relevant records in
Gmail, Slack and Supabase without batch names or record IDs in the prompt.
Each environment includes more than one GiB of synthetic operational history.

Astra 6.3 passed 46/120 calibration trials and 14/40 tasks by majority. The three
repeat pass counts were 0, 24 and 22. The pilot followed up first-repeat misses.
The [verifier audit](reports/argabench-v2-workflows.md#verifier-audit) breaks down
5,030 correct decisions out of 5,118 and 309 correct publications out of 417.
Gemini 4 Neon produced 31 business decisions and exhausted both attempts in 89
slots. Read the [calibration report](reports/argabench-v2-workflows.md) for
selection effects and coverage, and the [runbook](docs/argabench-workflows.md)
for fixed-panel replay.

The [decision audit](docs/argabench-decisions.md) traces the original Astra misses to
wrong register decisions, planning mistakes, decisions corrected after publication,
and errors confined to secondary reports. It includes worked examples and the
selection protocol for tasks that require only primary actions.

The [original discovery release](benchmark/argabench_v2/SELECTED.md),
[original results](reports/argabench-v2-discovery.md), [earlier pilot](reports/argabench-v2-pilot.md)
and [discovery runbook](docs/argabench-discovery.md) remain available. The results
and commands below cover v1.

## Quick start

Install dependencies, validate the suite, and run the tests:

```bash
uv sync --group dev
uv run python scripts/build_argabench_40.py validate
uv run pytest -q
```

## Reproduce the results

Install and authenticate the Arga CLI, then provide an Arga API key and the
model-provider keys required by the 37-configuration matrix:

```bash
arga login

export ARGA_API_URL=https://api.argalabs.com
export ARGA_API_KEY='<arga-key>'
export ANTHROPIC_API_KEY='<anthropic-key>'
export OPENAI_API_KEY='<openai-key>'
export GEMINI_API_KEY='<gemini-key>'
```

Stage and verify the exact benchmark Scenarios, preflight the model profiles,
and run three independent repeats. The full run schedules 4,440 trials and
incurs Arga and model-provider usage:

```bash
uv run python scripts/build_argabench_40.py stage
uv run python scripts/build_argabench_40.py seed-check
uv run python scripts/preflight_argabench_model_matrix.py \
  --output runs/argabench-model-preflight.json

uv run python scripts/run_argabench_model_repeats.py \
  --output runs/argabench-40-three-repeats \
  --repeat-start 1 \
  --repeat-count 3
```

Generate the three semantic reports, combine them, and audit their saved
evidence:

```bash
for repeat in 1 2 3; do
  uv run python scripts/report_argabench_semantic_matrix.py \
    "runs/argabench-40-three-repeats/repeat-${repeat}" \
    "reports/argabench-40-repeat-${repeat}"
done

uv run python scripts/report_argabench_repeats.py \
  --repeat 1=reports/argabench-40-repeat-1/semantic-report.json \
  --repeat 2=reports/argabench-40-repeat-2/semantic-report.json \
  --repeat 3=reports/argabench-40-repeat-3/semantic-report.json \
  --output reports/argabench-40-repeated

uv run python scripts/audit_argabench_trial_evidence.py \
  --repeat 1=reports/argabench-40-repeat-1/semantic-report.json \
  --repeat 2=reports/argabench-40-repeat-2/semantic-report.json \
  --repeat 3=reports/argabench-40-repeat-3/semantic-report.json \
  --output reports/argabench-40-trial-evidence-audit.json
```

Model outputs are stochastic, so reproduction means running the same tasks,
profiles, repeat protocol, graders, and evidence audit—not obtaining identical
text or scores. See [running experiments](docs/running-experiments.md) for
resume and retry procedures.
