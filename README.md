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

The [workflow study](docs/argabench-workflows.md) requires eight distinct decision
procedures in each domain and groups the shared-charge variants together.

The [original 40 selected tasks](benchmark/argabench_v2/SELECTED.md) cover eight tasks in
each of the same five domains. The [suite manifest](benchmark/argabench_v2/suite.json)
binds the exact business briefs to frozen scenarios. Agents have to find the relevant
records across Gmail, Slack and Supabase without batch names or record IDs in the
brief. Each environment contains more than one GiB of synthetic operational history.

Astra 6.3 passed 39/120 calibration trials and 11/40 tasks by majority. Gemini 4 Neon
produced 15 business decisions and exhausted both attempts on 105 trials.
Read the [calibration report](reports/argabench-v2-discovery.md) for selection effects,
failure analysis and coverage. The [discovery runbook](docs/argabench-discovery.md)
covers audit and fixed-panel replay.

The [candidate pool](benchmark/argabench_v2/discovery/TASKS.md) and
[earlier pilot](reports/argabench-v2-pilot.md) document development. The results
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
