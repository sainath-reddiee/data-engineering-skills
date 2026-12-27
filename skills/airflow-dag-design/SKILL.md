---
name: airflow-dag-design
description: "Design a production Airflow DAG from a pipeline brief: task boundaries, idempotency, schedule, retries, pools, and TaskFlow structure. Use when creating or restructuring a DAG file."
category: airflow
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: airflow-dag
related_tool_status: verified
related_guide: apache-airflow-dag-design-patterns
related_guide_status: topic-unverified
---

# Airflow DAG Design

Design the DAG as a contract about time, data, and failure — not as a script chopped into boxes. A good DAG can be rerun for any single data interval, in any order, and produce the same result without side effects on neighbouring intervals.

## When to use
- Creating a new DAG from a pipeline brief, SQL job, or notebook that must run on a schedule.
- Restructuring a monolithic PythonOperator that does extract, transform, load, and notify in one task.
- Deciding task granularity, dependencies, pools, retries, and trigger rules before writing code.
- Reviewing whether a proposed DAG is idempotent and backfillable before it reaches production.
- Converting a cron script or stored-procedure chain into Airflow with explicit data intervals.

## When not to use
- Debugging a DAG that is already failing in production — use airflow-failure-triage first.
- Choosing between orchestrators (Airflow vs Dagster vs Step Functions) — use pipeline-orchestrator-selection.
- Tuning a single SQL query or dbt model; the DAG should call that work, not contain it.
- Streaming or sub-minute event processing; Airflow is a batch scheduler, not a stream processor.

## Required inputs

| Input | Why it matters | Example |
|---|---|---|
| Pipeline brief | Defines sources, sink, grain, and freshness target | orders hourly into warehouse |
| DAG file (existing or draft) | Shows current structure, imports, and defaults | dags/orders_hourly.py |
| Schedule and timezone | Determines data intervals and catchup behaviour | 0 * * * *, Asia/Kolkata vs UTC |
| Source/sink contracts | Keys, partitions, and overwrite semantics drive idempotency | partition by event_date, merge on order_id |
| Runtime constraints | Pools, executor, worker memory, and concurrency limits | KubernetesExecutor, pool=warehouse |
| Failure expectations | Who is paged, what may retry, what must never auto-retry | page on SLA miss, no retry on bad data |

If an input is missing, state the assumption explicitly and mark the output provisional; do not invent schedules, connection ids, or production state.

## Guardrails
- No production trigger, clear, backfill, pause/unpause, or schedule change without explicit owner approval naming the DAG and interval/range.
- No secrets in code, logs, tickets, or chat: reference connection ids only; redact URIs/tokens from any log excerpt.
- Verify the Airflow and provider versions before using version-specific APIs or CLI flags; `schedule=` needs 2.4+, older installs use `schedule_interval=`.
- Prefer dev/stage reproduction with the same data interval over experimenting in production.
- Never design a task that writes with append-only semantics and no interval key; reruns will duplicate data.
- Keep heavy compute out of the scheduler: top-level DAG code runs on every parse loop, so no DB calls, API calls, or file reads at import time.
- Do not pass large dataframes through XCom; pass paths, partition keys, or row counts only.

## Workflow

### 1. State the interval contract first

Write, in the DAG docstring, what one run owns: the half-open window [data_interval_start, data_interval_end), the partition it writes, and what a rerun replaces. If you cannot state it, the design is not ready.

```python
"""orders_hourly
One run owns orders with event_time in
[data_interval_start, data_interval_end) and replaces exactly
that hour's partition in analytics.orders_hourly. Reruns are safe.
"""
```

### 2. Split tasks at failure and retry boundaries

One task per unit that can fail, retry, or be observed independently: extract, validate, transform, publish, notify. Do not split so finely that every task is a trivial wrapper, and do not merge steps with different retry safety.

```python
extract >> validate >> transform >> publish >> notify
# validate failing must block publish; notify failing must not
# roll back publish, so notify uses trigger_rule='all_done' only
# if a failure alert is genuinely wanted on every outcome.
```

### 3. Use TaskFlow for Python, operators for systems

@task keeps Python data flow explicit; provider operators (SQL, S3, Kubernetes) carry connection handling and templating. Mixing both is normal. Pin provider package versions in the image, not in the DAG.

```python
from airflow.decorators import dag, task
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator

@task
def validate(row_count: int) -> int:
    if row_count == 0:
        raise ValueError('empty extract for interval')
    return row_count
```

### 4. Set defaults deliberately, not by copy-paste

default_args is policy: owner, retries with backoff, execution_timeout, and on_failure_callback. Every value should be defensible for this pipeline's freshness target.

```python
default_args = {
    'owner': 'data-platform',
    'retries': 2,
    'retry_delay': timedelta(minutes=5),
    'retry_exponential_backoff': True,
    'max_retry_delay': timedelta(minutes=30),
    'execution_timeout': timedelta(hours=2),
}
```

### 5. Make schedule, catchup, and concurrency explicit

schedule (Airflow 2.4+; schedule_interval on older versions), start_date in the past only with catchup understood, max_active_runs to prevent overlapping writes to the same partition.

```python
@dag(
    dag_id='orders_hourly',
    schedule='0 * * * *',
    start_date=pendulum.datetime(2026, 12, 1, tz='UTC'),
    catchup=False,
    max_active_runs=1,
    default_args=default_args,
    tags=['orders', 'tier-1'],
)
def orders_hourly():
    ...
```

### 6. Parameterise by interval, never by wall clock

Inside tasks, derive every date filter from data_interval_start/end (or logical_date). datetime.now() makes backfills silently process today's data into yesterday's partition.

```python
@task
def extract(**context):
    start = context['data_interval_start']
    end = context['data_interval_end']
    return pull_orders(start=start, end=end)  # half-open window
```

### 7. Add pools and priority where resources contend

Warehouse slots, API rate limits, and worker memory are shared. Assign pools to the contending tasks and set priority_weight so tier-1 work wins queue order.

```python
transform = SQLExecuteQueryOperator(
    task_id='transform',
    conn_id='warehouse',
    sql='sql/orders_transform.sql',
    pool='warehouse',
    pool_slots=2,
    priority_weight=10,
)
```

## Decision table

| Signal | Choice | Why |
|---|---|---|
| Task fails independently and is safe to retry alone | Separate task | Retry scope stays small; no repeated side effects |
| Steps share a transaction or temp table | One task / one SQL script | Splitting breaks atomicity across tasks |
| Work is a single warehouse query | SQL operator, not PythonOperator | Connection, templating, and logs stay standard |
| Branch depends on a runtime check | @task.branch or BranchPythonOperator | Downstream trigger rules must handle skipped tasks |
| Many similar partitions or files | Dynamic task mapping (.expand) | Avoids generating hundreds of static tasks at parse time |
| Downstream team consumes the output | Dataset/asset scheduling or ExternalTaskSensor | Decouple producer and consumer DAGs explicitly |

## Verification and parity

- [ ] Parse check: `airflow dags list-import-errors` shows no error for the new file.
- [ ] Structure check: `airflow dags show orders_hourly` (or the Graph view) matches the intended dependency chain, with no orphan tasks.
- [ ] Single-task dry run in a dev environment: `airflow tasks test orders_hourly extract 2026-12-27T00:00:00+00:00` and confirm the interval filter in the logs.
- [ ] Full local run: `airflow dags test orders_hourly 2026-12-27` against dev connections only.
- [ ] Rerun the same interval twice and compare sink row counts and checksums; identical output proves idempotency.
- [ ] Confirm no top-level code performs I/O: time the parse with `python -c "import dags.orders_hourly"` in the dev image; it should be fast and side-effect free.
- [ ] Check tags, owner, doc_md, and SLA/freshness alerting are set so on-call can find the runbook from the UI.
- [ ] Parity: compare output for the affected interval(s) against source aggregates or the previous known-good run; identical inputs must produce identical outputs.
- [ ] State clearly what was verified locally/in dev versus what still needs production confirmation; never present a local test as production proof.

## Failure branches

| Symptom | Likely cause | Fix |
|---|---|---|
| DAG never appears in the UI | Import error at parse time, often a missing provider package or top-level I/O failing | Run `airflow dags list-import-errors`; move I/O inside tasks; pin providers in the image |
| Hundreds of runs created at deploy | start_date far in the past with catchup=True | Set catchup=False unless a backfill is intended; use airflow-backfill-replay for deliberate history loads |
| Rerun duplicates rows | Append-only load with no interval key or merge | Replace the interval partition or MERGE on a natural key; re-verify with a double-run checksum |
| Scheduler CPU spikes after adding the DAG | Expensive top-level code executed every parse loop | Cache lookups inside tasks; keep imports and constants only at module level |
| Tasks queue forever | Pool slots exhausted or max_active_runs reached | Check pool occupancy in the UI; raise slots only after confirming downstream capacity |

## Example: good vs bad

**Good** — Interval-owned, replace-on-rerun design with explicit defaults:

```text
@dag(schedule='0 * * * *', catchup=False, max_active_runs=1,
     default_args={'retries': 2, 'retry_exponential_backoff': True})
def orders_hourly():
    rows = extract()          # filters on data_interval_start/end
    checked = validate(rows)  # fails loudly on empty interval
    publish(checked)          # replaces exactly one hour partition
```

**Bad** — Wall-clock, append-only, everything-in-one-task design:

```text
def run_everything():
    today = datetime.now().date()          # backfill writes today
    df = pull_orders(today)
    df.to_sql('orders', engine, if_exists='append')  # rerun duplicates
    send_slack('done')

PythonOperator(task_id='run', python_callable=run_everything)
```

## Eval prompts

1. Design a DAG that loads hourly clickstream files from S3 into Snowflake; state the interval contract, task split, and rerun behaviour.
2. Our DAG has one PythonOperator doing extract, transform, load, and Slack notify, and reruns duplicate rows. Redesign it and show the new structure.
3. Review this DAG file for parse-time I/O, catchup risk, and XCom misuse; list findings by severity with fixes.

A passing response names the data interval, states assumptions, respects the guardrails (approval before production actions, no secrets), and ends with a verification step rather than an unverified claim of success.
