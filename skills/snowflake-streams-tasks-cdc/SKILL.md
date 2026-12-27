---
name: snowflake-streams-tasks-cdc
description: "Build Snowflake CDC with Streams and Tasks: change capture, scheduling, DAGs, staleness. Use when incrementally processing table changes or replacing cron ELT inside Snowflake."
category: snowflake-ingestion
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: incremental-gen
related_guide: "DataEngineer Hub: Snowflake Streams, Tasks and CDC pipelines"
---

# Snowflake Streams and Tasks CDC

## When to use

- Incrementally processing inserts/updates/deletes from a landing table into curated tables.
- Replacing external cron for Snowflake-internal ELT with scheduled Tasks / task DAGs.
- Near-real-time-ish micro-batches (minutes) without Kafka infrastructure.
- Triggering a merge only when data actually changed (`SYSTEM$STREAM_HAS_DATA`).

## When not to use

- Complex orchestration across systems (APIs, dbt, quality gates, alerts) — Airflow or similar owns that; Tasks are Snowflake-internal.
- Sub-second streaming — Streams/Tasks poll on schedule; use streaming ingestion + dynamic tables evaluation.
- Source is external CDC (database logs) — that's Debezium/Kafka/connector territory landing into Snowflake first.
- Exactly-once across external side effects (emails, API calls) — Tasks give at-least-once task execution semantics to design around.

## Required inputs

- Source table(s), change semantics needed: append-only vs full DML (insert/update/delete).
- Target merge logic and key; schedule/SLA (every 5 min? hourly?).
- Warehouse for tasks (user-managed) vs serverless tasks, and credit budget.
- Ownership/alerting: who gets paged when a task fails or stream goes stale.

## Guardrails (read-only/non-prod first, no credentials)

- Build and test in dev schema; streams on prod tables and task scheduling in prod need explicit approval.
- Consuming a stream advances its offset only on successful DML commit — test failure paths so you don't lose or double-process changes.
- No credentials in task definitions/prompts; tasks run as owner role — grant that role least privilege.
- Suspend tasks before altering them; resume deliberately. A forgotten resumed task in dev burning credits is a classic.

## Workflow (exact SQL/commands)

1. Create the stream. Choose mode deliberately:
   - Standard: all DML (insert/update/delete) — updates appear as DELETE+INSERT pair with `METADATA$ISUPDATE`.
   - Append-only: inserts only, cheaper, for event/landing tables.
   - Insert-only (external/iceberg contexts where applicable).

```sql
CREATE OR REPLACE STREAM raw.orders_stream
  ON TABLE raw.orders
  APPEND_ONLY = FALSE
  COMMENT = 'CDC for curated orders merge';
```

Creating a stream sets offset at current table version — existing rows are not emitted. Backfill separately if needed.

2. Inspect stream metadata columns and test consumption in a transaction you can roll back.

```sql
SELECT *, METADATA$ACTION, METADATA$ISUPDATE, METADATA$ROW_ID
FROM raw.orders_stream LIMIT 100;

SELECT SYSTEM$STREAM_HAS_DATA('raw.orders_stream');
```

Plain SELECT does not advance offset; DML consuming the stream in a committed transaction does.

3. Merge from stream into target, handling update pairs: take INSERT side of updates, apply true deletes.

```sql
MERGE INTO curated.orders t
USING (
  SELECT * FROM raw.orders_stream
  WHERE NOT (METADATA$ACTION = 'DELETE' AND METADATA$ISUPDATE)  -- drop old image of updates
) s
ON t.order_id = s.order_id
WHEN MATCHED AND s.METADATA$ACTION = 'DELETE' THEN DELETE
WHEN MATCHED THEN UPDATE SET
  t.status = s.status, t.amount = s.amount, t.updated_at = s.updated_at
WHEN NOT MATCHED AND s.METADATA$ACTION = 'INSERT' THEN INSERT
  (order_id, status, amount, updated_at)
  VALUES (s.order_id, s.status, s.amount, s.updated_at);
```

Dedupe within batch if same key changed multiple times between runs (QUALIFY latest) — streams emit each change.

4. Wrap in a task: schedule + condition so empty runs cost ~nothing.

```sql
CREATE OR REPLACE TASK curated.orders_merge_task
  WAREHOUSE = ELT_WH
  SCHEDULE = '5 MINUTE'   -- or USING CRON 0 * * * * Asia/Kolkata
  WHEN SYSTEM$STREAM_HAS_DATA('raw.orders_stream')
AS
  MERGE INTO curated.orders t USING (...) s ON ...;  -- statement from step 3
```

Serverless alternative: omit WAREHOUSE, set `USER_TASK_MANAGED_INITIAL_WAREHOUSE_SIZE`; billing is serverless credits — compare for spiky small jobs.

5. Task DAG for dependencies: root task schedules, children use AFTER.

```sql
CREATE OR REPLACE TASK curated.orders_dq_task
  WAREHOUSE = ELT_WH
  AFTER curated.orders_merge_task
AS
  INSERT INTO ops.dq_results SELECT ...;
```

6. Resume in order: children first, root last (tasks are created suspended).

```sql
ALTER TASK curated.orders_dq_task RESUME;
ALTER TASK curated.orders_merge_task RESUME;
```

7. Monitor: task history, stream staleness. A stream not consumed within table retention/data-retention window goes stale and must be recreated (changes lost — full reload).

```sql
SELECT name, state, scheduled_time, completed_time, error_message
FROM TABLE(INFORMATION_SCHEMA.TASK_HISTORY(
  SCHEDULED_TIME_RANGE_START => DATEADD(hour, -24, CURRENT_TIMESTAMP())))
ORDER BY scheduled_time DESC;

SHOW STREAMS LIKE 'orders_stream' IN SCHEMA raw;  -- check stale / stale_after
```

8. Alerting: task failure notifications (email integration) or poll TASK_HISTORY from orchestrator; never assume silence = success.

9. Dynamic Tables alternative check: if target is a declarative SELECT over sources, a Dynamic Table with TARGET_LAG may replace hand-built stream+task+merge — evaluate before building machinery.

10. Stream offset and transaction discipline:
    - Offset advances only when DML consuming the stream commits; a SELECT peek never consumes.
    - Multi-statement consumption: wrap in explicit transaction so merge + control-table log commit or roll back together.
    - Two consumers need two streams; sharing one stream between pipelines steals changes from each other.
    - Recreating a stream (CREATE OR REPLACE) resets offset to now — pending changes are lost; treat as destructive, approval required.

11. Scheduling choices:
    - Interval schedule (`5 MINUTE`) for steady micro-batch; CRON with timezone for business-hour patterns.
    - `WHEN SYSTEM$STREAM_HAS_DATA` avoids warehouse wake-ups on empty runs; still monitor task history for silent skips.
    - Serverless tasks suit small/spiky jobs; user-managed warehouse suits predictable heavy merges — compare credits after a week each way if unsure.
    - Task timeouts and `SUSPEND_TASK_AFTER_NUM_FAILURES` prevent a broken task burning credits all weekend.

12. Operational checklist:
    - Dashboard: last successful run, rows merged, stream stale_after countdown, failure alerts tested.
    - Weekly parity vs full refresh for critical targets; investigate drift before it compounds.
    - Freeze procedure documented: consume stream before long pause or plan full reload on return.
    - Owner named for stream/task pair; orphaned tasks get suspended, not left billing.

## Decision table

| Need | Choice | Watch out |
|---|---|---|
| Inserts only landing | APPEND_ONLY stream | Updates/deletes invisible |
| Full CDC incl. deletes | Standard stream + merge logic | Update = delete+insert pair |
| Run only when changed | WHEN SYSTEM$STREAM_HAS_DATA | Condition checks still scheduled |
| Multi-step in Snowflake | Task DAG (AFTER) | Resume order, failure propagation |
| Cross-system orchestration | Airflow triggers / owns | Don't split brain scheduling |
| Declarative transform | Dynamic Table | Lag/refresh cost model differs |
| Long pause (holiday freeze) | Consume or recreate stream plan | Staleness loses changes |

## Verification and parity

- Dev test: insert/update/delete source rows, run merge, assert target matches expected state incl. deletes.
- Offset behaviour: failed/rolled-back transaction leaves stream data available; successful commit advances it.
- Parity: stream-fed target vs full-refresh recompute on same data — counts and checksums equal.
- Task history shows successes; deliberately break dev task once to prove alerting fires.

## Failure branches

- Stream stale → recreate stream and full-reload target (or reconcile from source snapshot); add staleness monitoring so it never recurs silently.
- Duplicates in target → batch had multiple changes per key or task retried after partial external effect; dedupe in USING clause, make merge idempotent.
- Task runs but no data processed → stream created after data landed (offset), or WHEN condition false; check SYSTEM$STREAM_HAS_DATA and stream creation time.
- Credits surprise → schedule too frequent on big warehouse; add WHEN guard, shrink warehouse, or serverless for small jobs.
- Child task never runs → root suspended or child not resumed; check SHOW TASKS state.

## Example (good vs bad)

Good: "Standard stream on raw.orders, 5-min task with STREAM_HAS_DATA guard, merge handles update pairs + deletes, DQ child task, stale_after monitored, parity vs full refresh weekly."

Bad: "Task every minute on X-Large merging whole table, stream created but never monitored; went stale during freeze, a week of deletes lost."

## Eval prompts

1. "Design CDC from raw.orders to curated.orders with updates and deletes. Show stream, merge, task SQL."
2. "Stream went stale after a two-week pause. What happened and how do you recover without losing deletes?"
3. "Streams+Tasks vs Dynamic Tables vs Airflow+dbt for hourly ELT — decision criteria?"
