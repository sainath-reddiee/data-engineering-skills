---
name: dbt-snapshots-scd2
description: "Use when creating dbt snapshots for SCD Type 2 history: timestamp vs check strategy, unique_key, hard deletes, invalidate_hard_deletes, or querying current/historical rows."
category: dbt
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: scd2-merge
related_guide: "dbt snapshots and slowly changing dimension history"
---

# dbt Snapshots and SCD Type 2

A snapshot turns a mutable source table into history: each version of a row
with `dbt_valid_from` / `dbt_valid_to`. It fits when the source overwrites
state and the business asks "what was true on date X?" Get strategy or key
wrong and history is silently wrong forever — it cannot be backfilled.

## When to use

- A dimension-like source (customer, product, account, employee)
  updates in place and historical attribute values must be kept.
- Point-in-time joins: fact rows must match the dimension version
  valid at event time.
- Auditing when a status, tier, price, or owner changed.
- Choosing `timestamp` vs `check` strategy for a given source.
- Handling hard deletes in a snapshotted source.

## When not to use

- The source already keeps full history (event log, CDC stream with
  before/after images): model it directly, do not snapshot a snapshot.
- Only the current state matters: a plain table/view model is enough.
- Append-only fact data: incremental model, not snapshot.
- The source has no stable unique key: fix identity first; snapshots
  on a shifting key produce garbage history.
- Sub-minute change capture is required: snapshots are batch;
  use CDC/streaming ingestion instead.
- You need history before today from a source that overwrote it:
  impossible to reconstruct honestly; start now and say so.

## Required inputs

- Source relation (via `source()` or staging model) and its columns.
- Candidate `unique_key` and proof of uniqueness in current source.
- Whether a reliable `updated_at` exists, who sets it, and whether
  every update bumps it (including bulk/backfill updates).
- Which columns are historically meaningful vs noise (row hashes,
  loader timestamps) for `check` strategy column selection.
- Delete behaviour: hard deletes, soft-delete flag, or never deleted.
- Snapshot cadence vs source change rate: hourly snapshot of a
  table changing every minute misses intermediate states.
- Profiles target name only (for example `dev`), never credentials
  or secret values from `profiles.yml`.
- Existing snapshot config conventions in the project: target schema,
  naming (`snap_` prefix), YAML vs SQL snapshot definitions.

## Guardrails

- First snapshot run happens on a non-prod target, and the initial
  load is verified before scheduling against production. History
  tables are append-mostly; a bad start pollutes everything after.
- Never edit snapshot history rows by hand to "fix" them without a
  recorded, reviewed correction plan. Hand edits break `dbt_scd_id`
  assumptions and audit trust.
- `unique_key` must be tested unique + not null on the source.
  Duplicate keys cause merge errors or duplicated history.
- Timestamp strategy requires `updated_at` to be trustworthy. If
  updates can bypass it, use `check` strategy or fix the source.
- Decide hard-delete handling explicitly. Default dbt behaviour
  leaves deleted rows as still-valid; that is a business decision,
  not a default to sleepwalk into.
- Snapshot the staging model, not the raw source, when renaming/
  casting is needed — but keep staging logic minimal so history
  reflects source truth, not business rules that change later.
- Changing snapshot config (key, strategy, check columns) on a live
  snapshot requires a migration plan; dbt will not rewrite history
  to match new rules.

## Workflow

1. Profile the source on dev: key uniqueness, `updated_at`
   reliability, delete behaviour.

   ```sql
   select customer_id, count(*) as n
   from <dev_schema>.stg_customers
   group by 1 having count(*) > 1 limit 10;

   select count(*) filter (where updated_at is null) as null_updated,
          max(updated_at) as latest_update
   from <dev_schema>.stg_customers;
   ```

2. Choose strategy (see Decision table). Timestamp strategy when
   `updated_at` is reliable — cheaper and records true change time:

   ```yaml
   # snapshots/customers_snapshot.yml (YAML definition, dbt >= 1.9 style)
   snapshots:
     - name: snap_customers
       relation: ref('stg_customers')
       config:
         schema: snapshots
         unique_key: customer_id
         strategy: timestamp
         updated_at: updated_at
         invalidate_hard_deletes: true
   ```

   Older projects define snapshots in SQL files; match the project's
   existing style instead of mixing both:

   ```sql
   -- snapshots/snap_customers.sql (legacy SQL definition)
   {% snapshot snap_customers %}
   {{ config(
       target_schema='snapshots',
       unique_key='customer_id',
       strategy='timestamp',
       updated_at='updated_at',
       invalidate_hard_deletes=True
   ) }}
   select * from {{ ref('stg_customers') }}
   {% endsnapshot %}
   ```

3. Check strategy when there is no trustworthy timestamp. List only
   columns whose changes matter; every extra column creates history
   rows for noise changes:

   ```yaml
   snapshots:
     - name: snap_products
       relation: ref('stg_products')
       config:
         schema: snapshots
         unique_key: product_id
         strategy: check
         check_cols: ['list_price', 'category', 'is_active']
         invalidate_hard_deletes: true
   ```

   `check_cols: all` is available but rarely right: loader columns
   and formatting changes will mint meaningless versions.

4. Run the first snapshot on dev and inspect the metadata columns:

   ```bash
   dbt snapshot --select snap_customers --target dev
   ```

   ```sql
   select customer_id, dbt_valid_from, dbt_valid_to, dbt_scd_id
   from <dev_schema>.snap_customers
   order by customer_id, dbt_valid_from
   limit 20;
   ```

   First load: one row per key, `dbt_valid_to` null (current),
   `dbt_valid_from` from `updated_at` (timestamp strategy) or run
   time (check strategy).

5. Simulate change on dev: update one source row's tracked
   attribute, delete another, rerun snapshot, and verify exactly
   one closed row + one new current row, and the deleted key closed
   if `invalidate_hard_deletes` is on.

   ```bash
   dbt snapshot --select snap_customers --target dev
   ```

6. Build the consumption models. Current-state dimension:

   ```sql
   -- models/marts/dim_customers_current.sql
   select * exclude (dbt_scd_id, dbt_updated_at, dbt_valid_from, dbt_valid_to)
   from {{ ref('snap_customers') }}
   where dbt_valid_to is null
   ```

   Point-in-time join for facts:

   ```sql
   select
       o.order_id,
       o.ordered_at,
       c.customer_tier as tier_at_order_time
   from {{ ref('fct_orders') }} as o
   left join {{ ref('snap_customers') }} as c
       on c.customer_id = o.customer_id
      and o.ordered_at >= c.dbt_valid_from
      and (c.dbt_valid_to is null or o.ordered_at < c.dbt_valid_to)
   ```

   Use half-open intervals (`>= from`, `< to`) so boundary rows
   match exactly one version.

7. Add tests on the snapshot: uniqueness of `dbt_scd_id`, and a
   singular test that validity intervals never overlap per key:

   ```sql
   -- tests/assert_snapshot_no_overlap.sql
   select a.customer_id
   from {{ ref('snap_customers') }} a
   join {{ ref('snap_customers') }} b
     on a.customer_id = b.customer_id
    and a.dbt_scd_id < b.dbt_scd_id
    and a.dbt_valid_from < coalesce(b.dbt_valid_to, '9999-12-31')
    and b.dbt_valid_from < coalesce(a.dbt_valid_to, '9999-12-31')
   ```

8. Schedule snapshots at a cadence matched to change rate, before
   downstream marts in the same DAG run (`dbt build` orders this
   automatically when marts `ref()` the snapshot).

## Decision table

| Source reality | Strategy | Config notes |
|---|---|---|
| Reliable `updated_at`, bumped on every change | `timestamp` | `updated_at` column; true change times kept |
| No timestamp, few meaningful columns | `check` | Explicit `check_cols` list, never `all` by default |
| Timestamp exists but bulk jobs bypass it | `check`, or fix source first | Timestamp strategy would miss those changes |
| Hard deletes must close history | either + `invalidate_hard_deletes: true` | Deleted key gets `dbt_valid_to` set |
| Soft delete flag in source | either, keep flag as tracked column | History shows deletion as a version |
| Source already has full history | No snapshot | Model history directly from source |
| Changes faster than snapshot cadence | Snapshot with accepted loss, or CDC | Intermediate states between runs are lost |
| Key can be reused after delete | Snapshot with caution | Reused key merges two entities' history; flag it |

## Verification and parity

- First load: row count equals source row count; every
  `dbt_valid_to` is null; no duplicate `dbt_scd_id`.
- Change simulation on dev produces exactly the expected closed +
  new rows for updated and deleted keys.
- Current-state view reconciles to source: same keys, same tracked
  attribute values for current rows.

  ```sql
  select count(*) as mismatched
  from <dev_schema>.stg_customers s
  full outer join (
      select * from <dev_schema>.snap_customers where dbt_valid_to is null
  ) c on c.customer_id = s.customer_id
  where s.customer_id is null or c.customer_id is null
     or s.customer_tier <> c.customer_tier;
  ```

- No overlapping validity intervals per key (singular test passes).
- Point-in-time join fan-out check: fact row count before and after
  the join is identical.
- Second snapshot run with unchanged source adds zero rows
  (idempotence), for both strategies.

## Failure branches

- `Snapshot target is not unique` / merge multiple matches —
  duplicate `unique_key` in source. Dedupe in staging with a
  deterministic rule; do not relax the key.
- History rows minted every run with no real change — check columns
  include volatile fields (loader timestamp, row hash), or
  `updated_at` is bumped by the loader on every load. Remove noise
  columns; fix watermark semantics upstream.
- Real changes missing from history — timestamp strategy with
  unreliable `updated_at`, or snapshot cadence slower than changes.
  Switch strategy or cadence; past gaps cannot be reconstructed.
- Deleted rows still current — `invalidate_hard_deletes` off.
  Enabling it now closes them from the next run; it does not
  backdate closure to the true delete time.
- `dbt_valid_from` times look like run times, not change times —
  check strategy behaviour, or timestamp column is load time.
  Document which semantics consumers are getting.
- Snapshot table huge/slow — tracked columns too broad, cadence too
  frequent, or no clustering on key/validity. Narrow `check_cols`,
  cluster/partition by key where adapter supports it.
- Need to restate history after a source fix — plan a rebuild from
  corrected source history if it exists; otherwise accept a
  documented discontinuity. Never silently rewrite valid_from/to.

## Example (good vs bad)

Good: timestamp strategy on a verified key, hard deletes handled,
consumers use half-open point-in-time joins.

```yaml
snapshots:
  - name: snap_customers
    relation: ref('stg_customers')
    config:
      unique_key: customer_id
      strategy: timestamp
      updated_at: updated_at
      invalidate_hard_deletes: true
```

Bad: `check_cols: all` on a raw table with loader columns, no key
verification, deletes ignored — history explodes with noise rows
while deleted customers live forever as "current".

```yaml
snapshots:
  - name: snap_customers
    relation: source('raw', 'customers')
    config:
      unique_key: email          # not unique, changes over time
      strategy: check
      check_cols: all            # _loaded_at changes every load
      # invalidate_hard_deletes omitted: deletes never close
```

## Eval prompts

1. "Snapshot `stg_accounts` where `updated_at` is set by the app but
   a nightly bulk job updates tiers without touching it. Choose a
   strategy and defend it."
2. "Write the point-in-time join attaching product category at order
   time from `snap_products`, and the test proving no fan-out."
3. "Deleted customers still appear in `dim_customers_current`.
   Diagnose from snapshot config and state what enabling the fix
   does and does not repair historically."
