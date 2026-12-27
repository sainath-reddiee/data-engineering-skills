---
name: dbt-incremental-models
description: "Use when converting a dbt model to incremental, choosing merge/delete+insert/append strategy, unique_key, late-arriving data handling, or fixing duplicate incremental rows."
category: dbt
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: incremental-gen
related_guide: "dbt incremental strategies, unique keys, and late-arriving data"
---

# dbt Incremental Models

Incremental is a correctness contract, not just a speed switch. The
model must produce the same result as a full refresh for every row it
claims to cover, and the rows it does not cover must be an explicit,
agreed decision — especially late-arriving and updated records.

## When to use

- A table model rebuilds fully every run and is now too slow or too
  expensive, with an append-mostly or updatable source.
- Choosing between `merge`, `delete+insert`, `append`, and
  adapter-specific strategies such as `microbatch` or `insert_overwrite`.
- Picking `unique_key`, the incremental predicate, and lookback window.
- Fixing duplicates, missing updates, or stale rows in an existing
  incremental model.
- Planning the first full-refresh load and the ongoing incremental runs.

## When not to use

- The model is small or rebuilds in seconds: a plain table is simpler
  and always correct. Incremental adds failure modes; earn it.
- Source rows are hard-deleted with no tombstone and deletions must
  propagate: incremental merge will keep ghost rows forever. Use full
  refresh or a snapshot/CDC design instead.
- No reliable `updated_at` / event timestamp and no unique key exist.
  Without both, incremental cannot tell new from changed.
- History of every change must be kept: that is a snapshot (SCD2),
  not an incremental fact.
- The real problem is a slow join or missing clustering/partitioning.
  Fix the query shape before adding incremental state.

## Required inputs

- Current model SQL and its `schema.yml` tests, especially the key.
- `target/manifest.json` entry for the model: current materialization,
  config, and downstream dependents.
- Source behaviour: append-only, updates in place, deletes, late
  arrivals — and the maximum realistic lateness (hours? days?).
- Candidate `unique_key` columns and proof they are unique in source.
- Candidate watermark column (`updated_at`, `loaded_at`, event time)
  and whether it is set by the source system or the loader.
- Profiles target name only (for example `dev`), never credentials
  or secret values from `profiles.yml`.
- Row volume per run vs total table size, and warehouse adapter
  (strategy support differs: Snowflake, BigQuery, DuckDB, Spark).
- Partition/cluster columns if the adapter supports them.

## Guardrails

- Prove correctness on a non-prod target first: build incrementally
  on dev, then compare against a full refresh of the same model.
- Never first-enable incremental directly on the production table.
  A bad first merge corrupts state that later runs build on.
- Always guard the incremental filter with `is_incremental()` so the
  first run and `--full-refresh` load everything.
- Never use `max(updated_at)` from the target without a lookback
  buffer unless the source guarantees no late or same-timestamp rows.
- `unique_key` must be tested `unique` + `not_null` (or a composite
  uniqueness test). An untested key is a duplicate generator.
- Do not mix strategies casually: changing `incremental_strategy`
  or `unique_key` on a live table requires a planned full refresh.
- Schema changes need an explicit `on_schema_change` choice; the
  default silently ignoring new columns has hidden many bugs.
- Keep the incremental predicate sargable: filter on the watermark
  column directly, not wrapped in functions that defeat pruning.

## Workflow

1. Baseline first. Time the full-refresh build and record row counts
   and key aggregates on dev. This is your parity target.

   ```bash
   dbt build --select fct_events --full-refresh --target dev
   ```

2. Verify the key and watermark in the source data, not from docs:

   ```sql
   select event_id, count(*) as n
   from <dev_schema>.stg_events
   group by 1 having count(*) > 1 limit 20;

   select max(updated_at) as max_updated,
          count(*) filter (where updated_at is null) as null_watermark
   from <dev_schema>.stg_events;
   ```

   Any duplicate key or null watermark must be resolved upstream or
   handled explicitly before going incremental.

3. Write the model with config, watermark filter, and lookback.
   Example: merge strategy with a 3-day lookback for late arrivals:

   ```sql
   {{ config(
       materialized='incremental',
       unique_key='event_id',
       incremental_strategy='merge',
       on_schema_change='append_new_columns',
       cluster_by=['event_date']
   ) }}

   with events as (
       select * from {{ ref('stg_events') }}
       {% if is_incremental() %}
       where updated_at >= (
           select dateadd(day, -3, max(updated_at)) from {{ this }}
       )
       {% endif %}
   )
   select
       event_id,
       user_id,
       event_type,
       event_at,
       cast(event_at as date) as event_date,
       updated_at
   from events
   ```

   The lookback reprocesses recent rows; `merge` on `unique_key`
   makes reprocessing idempotent. Size the lookback from measured
   lateness, not from habit.

4. Deduplicate inside the incremental batch when the source can emit
   the same key twice in one load. Merge cannot resolve two source
   rows for one key deterministically:

   ```sql
   qualify row_number() over (
       partition by event_id order by updated_at desc
   ) = 1
   ```

   (Adapter syntax varies; use the project's existing dedupe idiom.)

5. For partition-based adapters, prefer replacing whole partitions
   when late data lands in known partitions:

   ```sql
   {{ config(
       materialized='incremental',
       incremental_strategy='insert_overwrite',
       partition_by={'field': 'event_date', 'data_type': 'date'}
   ) }}
   ```

   Then the filter selects the partitions to rewrite, and correctness
   does not depend on a unique key.

6. Declare tests that match the contract:

   ```yaml
   models:
     - name: fct_events
       columns:
         - name: event_id
           tests: [unique, not_null]
         - name: updated_at
           tests: [not_null]
   ```

7. Run the two-build proof on dev: full refresh, then a normal
   incremental run with no new source data. Row count and aggregates
   must be unchanged after the second run (idempotence).

   ```bash
   dbt build --select fct_events --full-refresh --target dev
   dbt build --select fct_events --target dev
   dbt build --select fct_events --target dev
   ```

8. Simulate late data: update one old source row in dev (or point at
   a fixture), rerun, and confirm exactly that row changed in target.

## Decision table

| Source behaviour | Strategy | Key / predicate |
|---|---|---|
| Append-only, never updates | `append` | Watermark filter only; no key needed |
| Updates in place, stable key | `merge` | `unique_key` + watermark + lookback |
| Updates, adapter merge is slow/unsupported | `delete+insert` | `unique_key`; deletes matching keys, inserts batch |
| Late data lands in date partitions | `insert_overwrite` / `microbatch` | Partition column; rewrite affected partitions |
| Deletes must propagate, no tombstone | Not incremental | Full refresh or CDC/snapshot design |
| No watermark, small table | Plain `table` | Full rebuild is the correctness guarantee |
| Composite natural key | `merge` with list `unique_key` | Test composite uniqueness explicitly |

## Verification and parity

- Parity vs full refresh on dev: build a full-refresh copy under a
  different name/schema and diff it against the incremental result.

  ```sql
  select count(*) as only_in_incremental from (
      select * from <dev_schema>.fct_events
      except
      select * from <dev_schema>_full.fct_events
  );
  -- repeat in the opposite direction; both must be 0
  ```

- Idempotence: two consecutive incremental runs with unchanged
  source produce identical row counts and `sum`/`hash` aggregates.
- Late-arrival test: a backdated update inside the lookback window
  is picked up; one outside the window is documented as not picked
  up, with the agreed remedy (periodic full refresh or wider window).
- Duplicate check after every test run:

  ```sql
  select event_id, count(*) from <dev_schema>.fct_events
  group by 1 having count(*) > 1;
  ```

- Runtime actually improved: compare incremental run time and rows
  scanned against the baseline from step 1. If not, revert to table.

## Failure branches

- Duplicates appear after incremental runs — missing/wrong
  `unique_key`, duplicates inside one batch, or `append` used on an
  updating source. Dedupe the batch, fix the key, full-refresh once.
- Updates never land — watermark filters on `created_at` instead of
  `updated_at`, or lookback is zero and updates share the max
  timestamp. Switch watermark, add lookback, backfill.
- `Merge` fails with multiple matches — source batch has duplicate
  keys. Add in-batch dedupe (step 4); do not drop the unique test.
- New source column missing in target — `on_schema_change` default
  ignored it. Set `append_new_columns` (or `sync_all_columns` where
  supported) and full-refresh if types changed.
- First incremental run after enabling is wrong — `is_incremental()`
  guard missing, so the initial load was filtered. Fix guard,
  `--full-refresh` on dev, re-prove parity before prod.
- Table keeps growing with ghost rows — source deletes not handled.
  Accept and document, add tombstone handling, or leave incremental.
- Incremental run scans the whole source anyway — predicate wraps
  the watermark in a function or casts. Rewrite sargably and check
  partition/cluster pruning in the query profile.

## Example (good vs bad)

Good: merge on a tested key, watermark with measured lookback,
explicit schema-change policy, idempotent reruns.

```sql
{{ config(materialized='incremental', unique_key='order_id',
          incremental_strategy='merge',
          on_schema_change='append_new_columns') }}
select order_id, status, total, updated_at
from {{ ref('stg_orders') }}
{% if is_incremental() %}
where updated_at >= (select dateadd(day, -2, max(updated_at)) from {{ this }})
{% endif %}
```

Bad: append on an updating source, no key, strict `>` on max
timestamp with no lookback — every status change duplicates the
order and same-timestamp updates vanish.

```sql
{{ config(materialized='incremental', incremental_strategy='append') }}
select * from {{ ref('stg_orders') }}
where updated_at > (select max(updated_at) from {{ this }})
```

## Eval prompts

1. "Convert `fct_orders` (40M rows, orders update status for up to
   5 days after creation) to incremental. Choose strategy, key, and
   lookback, and show the parity proof you would run on dev."
2. "Our incremental model has duplicate `event_id`s after every run.
   List the three most likely causes in order and the query that
   distinguishes each."
3. "When would you refuse to make a model incremental even though
   the full rebuild takes 30 minutes? Give the alternative design."
