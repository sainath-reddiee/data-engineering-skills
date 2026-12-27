---
name: airflow-sensors-dependencies
description: "Wait for files, partitions, and upstream DAGs without burning worker slots: poke vs reschedule vs deferrable sensors, ExternalTaskSensor pitfalls, and dataset scheduling. Use for dependency waits. Use when a task must wait on data or an upstream DAG."
category: airflow
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: dag-dependency-visualiser
related_tool_status: verified
related_guide: airflow-sensors-and-dataset-scheduling
related_guide_status: topic-unverified
---

# Airflow Sensors and Cross-DAG Dependencies

A sensor is a waiting strategy, and the wrong mode quietly eats your worker pool. Poke mode holds a slot for the whole wait; reschedule frees it between checks; deferrable sensors hand the wait to the triggerer. Choose by expected wait and slot pressure.

## When to use
- A DAG must wait for a file, partition, table, or API state before processing.
- Cross-DAG dependencies exist and ExternalTaskSensor behaviour is confusing.
- Sensors are occupying worker slots for hours and starving real work.
- Deciding between sensors, dataset/asset scheduling, and merging DAGs.
- A sensor times out or succeeds on stale data from a previous interval.

## When not to use
- Scheduling the DAG itself (cron/timetable) — use airflow-scheduling-data-intervals.
- Polling inside a task's business logic for a few seconds; that is not a sensor use case.
- Streaming ingestion where data arrives continuously; use a streaming system.
- Fixing the upstream producer's reliability; sensors only observe it.

## Required inputs

| Input | Why it matters | Example |
|---|---|---|
| What is being waited for | File pattern, partition, table freshness, upstream task | s3://raw/orders/dt={{ ds }}/_SUCCESS |
| Expected wait distribution | Minutes vs hours decides sensor mode | usually 20 min, worst 3 hours |
| Interval alignment | Upstream and downstream schedules may differ | upstream hourly, downstream daily |
| Worker pool capacity | Slot pressure from waiting tasks | 16 slots, 40 DAGs |
| Timeout and alerting policy | When waiting becomes an incident | page after 2 hours |
| Airflow version / triggerer availability | Deferrable sensors need a running triggerer | 2.8 with triggerer deployed |

If an input is missing, state the assumption explicitly and mark the output provisional; do not invent schedules, connection ids, or production state.

## Guardrails
- No production trigger, clear, backfill, pause/unpause, or schedule change without explicit owner approval naming the DAG and interval/range.
- No secrets in code, logs, tickets, or chat: reference connection ids only; redact URIs/tokens from any log excerpt.
- Verify the Airflow and provider versions before using version-specific APIs or CLI flags; `schedule=` needs 2.4+, older installs use `schedule_interval=`.
- Prefer dev/stage reproduction with the same data interval over experimenting in production.
- Never use poke mode for waits longer than a few minutes on a shared pool; it holds a worker slot the entire time.
- Do not point a sensor at 'latest' data without an interval check; it will happily succeed on yesterday's partition.
- Cross-DAG waits on production need an owner and timeout; an unbounded sensor is a silent stall.

## Workflow

### 1. Name the exact readiness signal

Prefer an explicit success marker or partition commit over 'file exists' heuristics. The signal must be interval-specific: templated with the data interval, not a fixed path.

```python
from airflow.providers.amazon.aws.sensors.s3 import S3KeySensor
wait_file = S3KeySensor(
    task_id='wait_orders_file',
    bucket_name='raw',
    bucket_key='orders/dt={{ data_interval_start.date() }}/_SUCCESS',
    aws_conn_id='aws_default',
    mode='reschedule',
    poke_interval=300,
    timeout=60 * 60 * 3,
)
```

### 2. Choose the sensor mode by wait length

Poke for seconds-to-minutes, reschedule for minutes-to-hours, deferrable when a triggerer runs and waits are long or numerous.

```text
# poke:       holds worker slot; only for very short waits
# reschedule: frees slot between pokes; small reschedule overhead
# deferrable: triggerer waits async; best slot economy,
#             requires triggerer + async-capable sensor class
```

### 3. Align intervals for ExternalTaskSensor

ExternalTaskSensor matches on logical date by default. Different schedules need execution_delta or execution_date_fn, and that mapping must be written down and tested.

```python
from airflow.sensors.external_task import ExternalTaskSensor
wait_upstream = ExternalTaskSensor(
    task_id='wait_ingest',
    external_dag_id='ingest_orders',
    external_task_id='publish',
    execution_delta=timedelta(hours=1),  # upstream interval offset
    mode='reschedule',
    timeout=60 * 60 * 4,
)
```

### 4. Prefer dataset scheduling for data dependencies

When the dependency is 'this table/partition updated', producer tasks declare outlets and consumer DAGs schedule on the dataset. No polling, no slot burn, lineage in the UI.

```python
from airflow.datasets import Dataset
orders_ds = Dataset('warehouse://analytics/orders')
# Producer task: outlets=[orders_ds]
# Consumer DAG: schedule=[orders_ds]
# Note: dataset events carry no interval; consumer must still
# derive its window from its own data interval/context.
```

### 5. Set timeout, soft_fail, and alerting deliberately

Timeout should reflect the freshness SLA, not infinity. soft_fail (skip instead of fail) only when downstream can genuinely proceed without the data.

```python
wait_file = S3KeySensor(
    ...,
    timeout=60 * 60 * 3,          # aligned to freshness SLA
    soft_fail=False,              # missing data must page, not skip
    on_failure_callback=alert_oncall,
)
```

### 6. Verify the wait behaves for the right interval

In dev, confirm the sensor waits for the current interval's marker and does not succeed on a previous interval's leftover file.

```text
# Dev test: place only yesterday's _SUCCESS marker;
# sensor for today's interval must keep waiting.
# Then place today's marker; sensor succeeds within one
# poke_interval. Check logs show the templated key.
```

## Decision table

| Signal | Choice | Why |
|---|---|---|
| Wait < 2 minutes, slots plentiful | Poke mode | Simplest; slot cost negligible |
| Wait minutes to hours | Reschedule mode | Frees worker slots between checks |
| Many long waits, triggerer available | Deferrable sensor | Triggerer waits async; near-zero slot cost |
| Dependency is a table/partition update | Dataset scheduling | Event-driven, no polling, visible lineage |
| Upstream is another DAG on same schedule | ExternalTaskSensor, same logical date | Direct state check, no delta math |
| Schedules differ (hourly -> daily) | execution_date_fn with tested mapping | Delta arithmetic breaks at boundaries/DST |
| Consumer can proceed without data | soft_fail=True + trigger_rule handling | Explicit degradation, not silent success |

## Verification and parity

- [ ] Sensor log shows the interval-templated key/partition being checked, not a fixed path.
- [ ] Dev test proves the sensor does not succeed on a previous interval's marker.
- [ ] Mode matches wait length; pool occupancy during a long wait stays near zero (reschedule/deferrable).
- [ ] Timeout aligns with the freshness SLA and fires the on-call alert in a dev simulation.
- [ ] ExternalTaskSensor mapping tested across a schedule boundary (day/week/DST as applicable).
- [ ] Dataset-scheduled consumer triggers only after the producer outlet event, verified in the Datasets view.
- [ ] Parity: compare output for the affected interval(s) against source aggregates or the previous known-good run; identical inputs must produce identical outputs.
- [ ] State clearly what was verified locally/in dev versus what still needs production confirmation; never present a local test as production proof.

## Failure branches

| Symptom | Likely cause | Fix |
|---|---|---|
| Workers saturated, real tasks queued | Poke-mode sensors holding slots for hours | Switch to reschedule or deferrable; audit all sensors' modes |
| Sensor succeeded instantly on stale data | Fixed path or 'latest' check with no interval templating | Template the key with the data interval; retest with only old markers present |
| ExternalTaskSensor never succeeds | Logical dates do not align between DAGs | Map intervals with execution_delta/date_fn; verify against both DAGs' interval tables |
| Sensor times out every Monday | Weekend gap: upstream does not run, downstream waits | Align schedules/timetables; handle non-business days explicitly |
| Deferrable sensor stuck deferred | Triggerer not running or sensor class not async-capable | Check triggerer health; fall back to reschedule until fixed |

## Example: good vs bad

**Good** — Interval-templated, slot-friendly wait with SLA timeout:

```text
S3KeySensor(
    task_id='wait_orders',
    bucket_key='orders/dt={{ data_interval_start.date() }}/_SUCCESS',
    mode='reschedule', poke_interval=300,
    timeout=3 * 3600, on_failure_callback=alert_oncall)
```

**Bad** — Poke-mode, fixed path, unbounded wait:

```text
S3KeySensor(task_id='wait', bucket_key='orders/_SUCCESS',
            mode='poke')  # holds a slot forever, succeeds on
                          # yesterday's marker, never times out
```

## Eval prompts

1. Our poke-mode sensors hold 12 of 16 worker slots waiting for files. Redesign the waits and justify modes.
2. An ExternalTaskSensor between an hourly producer and daily consumer never succeeds. Diagnose and fix the interval mapping.
3. Choose between ExternalTaskSensor and dataset scheduling for a table-update dependency; state trade-offs.

A passing response names the data interval, states assumptions, respects the guardrails (approval before production actions, no secrets), and ends with a verification step rather than an unverified claim of success.
