---
name: airflow-dbt-orchestration
description: "Orchestrate dbt from Airflow properly: Cosmos vs BashOperator, manifest-based task graphs, selection syntax, freshness, and failure handling. Use when wiring dbt builds into a scheduled DAG."
category: airflow
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: dbt-lineage
related_tool_status: verified
related_guide: running-dbt-with-apache-airflow
related_guide_status: topic-unverified
---

# Airflow dbt Orchestration

Airflow should orchestrate dbt at the granularity you need to observe and retry. One `dbt build` task is simple but opaque; one task per model is observable but heavy. The manifest is the source of truth either way — never hand-maintain a model list in the DAG.

## When to use
- Wiring a dbt project into a scheduled Airflow DAG for the first time.
- Deciding between a single dbt build task, per-model tasks (Cosmos), or grouped selections.
- A dbt failure in Airflow is hard to localise to a model or test.
- Adding source freshness checks, seeds, snapshots, or docs generation to the schedule.
- Passing data-interval variables into dbt for incremental models.

## When not to use
- Writing or debugging the dbt models themselves — use the dbt skills.
- Choosing the warehouse or dbt adapter configuration outside orchestration.
- Running dbt in CI for pull requests — use dbt-slim-ci.
- Replacing Airflow entirely with dbt Cloud scheduling; that is an orchestrator decision.

## Required inputs

| Input | Why it matters | Example |
|---|---|---|
| dbt project path and version | Manifest generation and CLI flags depend on it | dbt-core 1.8, project in repo/dbt |
| Manifest (target/manifest.json) | Drives task graph generation; must match deployed code | generated in CI, shipped with image |
| Selection strategy | Which models/tests run on which schedule | tag:daily, state:modified+ |
| Warehouse connection approach | profiles.yml via env vars or Airflow connection | env-var based, no secrets in repo |
| Interval variables | Vars dbt models need for incremental windows | start_date/end_date from data interval |
| Failure policy | Stop on test failure vs continue downstream models | build semantics: tests gate downstream |

If an input is missing, state the assumption explicitly and mark the output provisional; do not invent schedules, connection ids, or production state.

## Guardrails
- No production trigger, clear, backfill, pause/unpause, or schedule change without explicit owner approval naming the DAG and interval/range.
- No secrets in code, logs, tickets, or chat: reference connection ids only; redact URIs/tokens from any log excerpt.
- Verify the Airflow and provider versions before using version-specific APIs or CLI flags; `schedule=` needs 2.4+, older installs use `schedule_interval=`.
- Prefer dev/stage reproduction with the same data interval over experimenting in production.
- Never commit profiles.yml with real credentials; inject via environment/secret manager and reference Airflow connections by id only.
- Do not run `dbt build` against production from a laptop or an unapproved manual trigger to 'fix' a failed schedule.
- Pin dbt and adapter versions in the Airflow image; a floating install makes failures irreproducible.

## Workflow

### 1. Decide task granularity from retry needs

Single task if the whole build reruns cheaply; Cosmos (astronomer-cosmos) DbtTaskGroup if per-model retries, lineage in the UI, and partial reruns matter. Group by tag/folder as a middle ground.

```python
# Option A: one task
BashOperator(task_id='dbt_build',
             bash_command='dbt build --select tag:daily')
# Option B: Cosmos renders one task per model/test from
# the manifest, with dependencies mirroring dbt's DAG.
```

### 2. Generate and ship the manifest with the code

Parse the project in CI and ship manifest.json with the DAG/image so task generation never parses dbt at scheduler parse time.

```bash
dbt parse --target prod   # in CI, produces target/manifest.json
# Ship manifest + project in the image or artifact store.
# Scheduler must not run dbt parse on every parse loop.
```

### 3. Pass the data interval as dbt vars

Incremental models should receive the interval explicitly so backfills rebuild the right window instead of 'since last run'.

```python
bash_command=(
  "dbt build --select tag:daily "
  "--vars '{start_date: {{ data_interval_start.date() }}, "
  "end_date: {{ data_interval_end.date() }}}'"
)
```

### 4. Gate on source freshness before building

Run `dbt source freshness` (or an Airflow sensor) as an upstream task so stale sources fail fast with a clear signal instead of building on old data.

```python
freshness = BashOperator(
    task_id='source_freshness',
    bash_command='dbt source freshness --select source:raw')
freshness >> dbt_build
```

### 5. Use build semantics so tests gate downstream

`dbt build` runs models and tests in DAG order and skips downstream of a failed test. Separate run-then-test loses that gating unless you replicate it.

```bash
# Prefer: dbt build --select tag:daily
# Avoid:  dbt run && dbt test   (tests run after everything,
# bad data already consumed by downstream models)
```

### 6. Capture artifacts for triage

Persist run_results.json and logs per run (object storage keyed by run id) so failures can be localised without rerunning.

```text
# After dbt task: upload target/run_results.json and
# logs/dbt.log to s3://artifacts/dbt/{{ run_id }}/
# Triage reads run_results first: which node, which error.
```

### 7. Handle partial failure and rerun scope

With per-model tasks, clear only the failed model and downstream. With one task, use dbt's --select result:error+ with state from the failed run's artifacts.

```bash
dbt build --select 'result:error+' \
  --state path/to/previous/target
# Requires the failed run's run_results.json in --state dir.
```

## Decision table

| Signal | Choice | Why |
|---|---|---|
| Build < 15 min, rerun is cheap | Single dbt build task | Simplicity beats granularity |
| Long build, frequent single-model failures | Cosmos per-model tasks | Retry scope and UI lineage pay off |
| Mixed criticality (tier-1 + experimental) | Separate DAGs or task groups by tag | Experimental failures must not block tier-1 |
| Sources land at variable times | Freshness task / sensor upstream | Fail fast on stale data with a clear signal |
| Incremental models with lookback | Interval vars + explicit lookback in model | Backfills stay correct and bounded |
| dbt Cloud already schedules the job | Trigger via API operator, poll status | Avoid double-scheduling the same build |

## Verification and parity

- [ ] Manifest shipped matches the deployed dbt project commit; task graph in UI matches `dbt ls --select <selection>`.
- [ ] Test run in dev: interval vars appear correctly in compiled SQL for an incremental model.
- [ ] Freshness failure blocks the build task (upstream_failed), verified by simulating a stale source in dev.
- [ ] A forced test failure skips downstream models under build semantics.
- [ ] run_results.json for the run is stored and names the failing node without a rerun.
- [ ] No credentials in repo, DAG, or logs; profile resolves from environment/secret manager.
- [ ] Parity: compare output for the affected interval(s) against source aggregates or the previous known-good run; identical inputs must produce identical outputs.
- [ ] State clearly what was verified locally/in dev versus what still needs production confirmation; never present a local test as production proof.

## Failure branches

| Symptom | Likely cause | Fix |
|---|---|---|
| DAG parse is slow or scheduler CPU spikes | dbt parse running at DAG import time | Pre-generate manifest in CI; load it, never parse in scheduler |
| Backfill rebuilt only the latest window | Models use current_date / max(existing) instead of interval vars | Pass interval vars; make incremental filters explicit |
| Test failed but downstream models still built | dbt run and dbt test as separate sequential tasks | Switch to dbt build for gating semantics |
| Cosmos tasks missing for new models | Stale manifest shipped with the image | Regenerate manifest in CI on every dbt change; version it with code |
| Warehouse auth fails only in Airflow | Profile env vars present locally, absent in worker | Inject via secret manager; verify with a connection test task in dev |

## Example: good vs bad

**Good** — Manifest-driven, interval-aware, gated build:

```text
freshness >> DbtTaskGroup(
    group_id='dbt_daily',
    project_config=ProjectConfig('/opt/dbt/project'),
    operator_args={'vars': {'start_date': '{{ data_interval_start.date() }}'}},
    select=['tag:daily'],
)  # one task per model/test, tests gate downstream
```

**Bad** — Hand-maintained model list, wall-clock, ungated:

```text
for model in ['stg_orders', 'fct_orders']:  # stale within a month
    BashOperator(task_id=model,
                 bash_command=f'dbt run --select {model}')
# then a separate dbt test task at the end, after downstream built
```

## Eval prompts

1. Design Airflow orchestration for a 200-model dbt project with hourly tier-1 and daily experimental models; justify granularity.
2. Our backfill rebuilt the wrong window because models use current_date. Show the interval-var fix end to end.
3. A dbt test failure did not stop downstream models. Explain why and change the orchestration.

A passing response names the data interval, states assumptions, respects the guardrails (approval before production actions, no secrets), and ends with a verification step rather than an unverified claim of success.
