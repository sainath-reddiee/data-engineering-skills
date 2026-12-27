---
name: dbt-model-creation
description: "Use when creating a new dbt model, staging/intermediate/mart layer, ref/source wiring, materialization choice, or schema.yml for a model that does not exist yet."
category: dbt
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: dbt-model
related_guide: "dbt model layers, naming, and materializations"
---

# dbt Model Creation

Create one model that fits the project's existing layers, grain, naming,
and tests — not a standalone SQL file that happens to compile. The model
is done when it builds on a non-prod target, its grain is tested, and a
reviewer can tell from `schema.yml` what one row means.

## When to use

- A new staging (`stg_`), intermediate (`int_`), or mart (`fct_`, `dim_`)
  model is requested from an existing source or model.
- A raw table needs its first dbt wrapper: rename, cast, deduplicate,
  and declare the source.
- A wide legacy query must be split into layered models with `ref()`.
- Choosing between `view`, `table`, `ephemeral`, and `incremental`
  for a model that does not exist yet.
- Adding the first `schema.yml` entry: description, column docs, tests.

## When not to use

- Changing the logic of an existing model with downstream consumers —
  use lineage/impact analysis first, then edit in place.
- Making an existing table model incremental — that is a separate
  skill with merge-key and late-arrival decisions.
- Debugging a failing build, test, or compile error.
- Creating a snapshot for slowly changing dimensions.
- One-off analysis SQL that will never be scheduled: use an analysis
  file or a scratch query, not a model in the DAG.
- Adding a source system end-to-end (ingestion, credentials, landing)
  — dbt starts after data lands in the warehouse.

## Required inputs

- Project layout: `dbt_project.yml` model paths, layer folders, and
  any per-folder `+materialized` / `+schema` config already set.
- `target/manifest.json` if present, to see existing model names,
  sources, and naming conventions without guessing.
- Existing `schema.yml` files in the target folder, for test and
  documentation style.
- The upstream relation: source name + table, or model name to `ref()`,
  plus its columns and types (from docs, `dbt docs`, or a describe).
- The grain in one sentence: "one row per ___ per ___".
- Profiles target name only (for example `dev`), never credentials,
  account identifiers, or secret values from `profiles.yml`.
- Expected row volume and refresh cadence, to pick a materialization.
- Downstream consumer: BI tool, reverse ETL, another model, or none yet.

## Guardrails

- Build and test on a non-prod target first. Never first-run a new
  model against a production target or production schema.
- Never hard-code a database or schema name in model SQL. Use
  `{{ source(...) }}` for raw tables and `{{ ref(...) }}` for models.
- Never `select *` in a mart or intermediate model. Staging may start
  from `select *` inside a source CTE, but the final select lists
  explicit, renamed, cast columns.
- Do not invent column names, source names, or tests for columns that
  were not confirmed in the upstream schema.
- Do not add `unique` / `not_null` tests you have not verified against
  data; a guessed test that fails on real data blocks the whole DAG.
- Match existing naming exactly: prefix, snake_case, `_at` for
  timestamps, `_date` for dates, `is_` / `has_` for booleans.
- Keep business logic out of staging. Staging renames, casts, and
  lightly cleans; joins and business rules belong downstream.
- If the grain cannot be stated in one sentence, stop and ask before
  writing SQL. Grain ambiguity is the root of duplicate-row bugs.

## Workflow

1. Inspect before writing. List models in the destination folder and
   read one sibling model plus its `schema.yml` entry end to end.

   ```bash
   dbt ls --select "path:models/staging" --target dev
   dbt ls --select "source:raw_orders+" --target dev
   ```

2. Declare the source if it is not already declared. Sources live in
   a `schema.yml` (or `_sources.yml`) beside the staging models:

   ```yaml
   version: 2
   sources:
     - name: raw_orders
       database: raw
       schema: orders
       tables:
         - name: orders
           description: "One row per order as landed from the OLTP export."
           loaded_at_field: _loaded_at
           columns:
             - name: id
               tests: [unique, not_null]
   ```

   Only include `database:` / `schema:` values the project already
   uses for that source; do not guess a production database name.

3. Write the staging model with the source CTE pattern. Rename to
   project conventions, cast explicitly, no joins, no filters that
   drop business rows silently:

   ```sql
   -- models/staging/orders/stg_orders.sql
   with source as (
       select * from {{ source('raw_orders', 'orders') }}
   ),
   renamed as (
       select
           id                  as order_id,
           customer_id         as customer_id,
           cast(total_cents as numeric) / 100 as order_total,
           upper(status)       as order_status,
           created_at          as ordered_at,
           _loaded_at          as loaded_at
       from source
   )
   select * from renamed
   ```

4. Choose the materialization deliberately (see Decision table) and
   set it in `dbt_project.yml` folder config when the whole layer
   shares it; use in-model `{{ config(...) }}` only for exceptions:

   ```sql
   {{ config(materialized='table', tags=['daily']) }}
   ```

5. For a mart, build from `ref()`s, state the grain in a comment at
   the top, and aggregate explicitly:

   ```sql
   -- models/marts/finance/fct_orders.sql
   -- Grain: one row per order.
   with orders as (
       select * from {{ ref('stg_orders') }}
   ),
   order_items as (
       select * from {{ ref('stg_order_items') }}
   ),
   aggregated as (
       select
           orders.order_id,
           orders.customer_id,
           orders.ordered_at,
           count(order_items.order_item_id) as item_count,
           sum(order_items.line_total)      as gross_total
       from orders
       left join order_items
           on order_items.order_id = orders.order_id
       group by 1, 2, 3
   )
   select * from aggregated
   ```

6. Add the `schema.yml` entry in the same change: description with
   grain, column descriptions for keys and measures, and tests you
   have verified (see Verification):

   ```yaml
   version: 2
   models:
     - name: fct_orders
       description: "One row per order with item count and gross total."
       columns:
         - name: order_id
           description: "Primary key, from stg_orders."
           tests: [unique, not_null]
         - name: customer_id
           tests:
             - relationships:
                 to: ref('dim_customers')
                 field: customer_id
         - name: gross_total
           description: "Sum of line totals before refunds and tax."
   ```

7. Compile, then build only the new model and its tests on dev:

   ```bash
   dbt compile --select fct_orders --target dev
   dbt build --select fct_orders --target dev
   ```

   Read the compiled SQL in `target/compiled/` once to confirm refs
   resolved to the dev schema, not production.

8. Check the result shape against the grain before calling it done:

   ```sql
   select count(*) as rows_total,
          count(distinct order_id) as distinct_orders
   from <dev_schema>.fct_orders;
   ```

   `rows_total` must equal `distinct_orders` for a one-row-per-order
   grain.

## Decision table

| Situation | Layer / materialization | Why |
|---|---|---|
| Raw table, rename/cast only | `stg_` view | Cheap, always fresh, logic stays visible |
| Reused join/aggregation feeding 2+ marts | `int_` view or ephemeral | One definition, no extra storage |
| BI-facing fact/dimension, moderate size | `fct_`/`dim_` table | Fast reads, stable snapshot per run |
| Very large append-mostly fact | incremental (separate skill) | Full rebuild too slow/expensive |
| Tiny reference/lookup, hand-maintained | seed, not a model | Versioned CSV, reviewed in git |
| Logic used by exactly one downstream model | CTE inside that model | Avoid DAG clutter with no reuse |
| Expensive staging used by many marts | `stg_` table | Pay compute once per run |

## Verification and parity

- `dbt build --select <model> --target dev` passes: model builds and
  every declared test passes on real dev data.
- Grain check query returns equal total and distinct-key counts.
- Row count reconciles to upstream within an explained tolerance:

  ```sql
  select (select count(*) from <dev_schema>.stg_orders) as staging_rows,
         (select count(*) from <dev_schema>.fct_orders) as mart_rows;
  ```

  Any difference must be explained by a named filter or join, not
  shrugged off.
- Spot-check 3–5 known entities end to end: pick order ids from the
  source and trace them through staging into the mart.
- `dbt ls --select <model>+` shows the expected downstream set; a new
  model accidentally feeding production marts is a red flag.
- Compiled SQL contains no hard-coded prod database/schema and no
  `select *` in the final select of a mart.

## Failure branches

- `Compilation Error: 'stg_orders' is not a valid ref` — the upstream
  model does not exist or is disabled. Create it first or fix the
  name; never replace `ref()` with a hard-coded relation to silence it.
- Source not found at compile time — source name/table mismatch with
  the YAML declaration. Fix the declaration; check `dbt ls
  --select "source:<name>"`.
- `unique` test fails on the declared key — the grain statement is
  wrong or upstream has duplicates. Investigate duplicates with
  `group by key having count(*) > 1`; do not delete the test to pass.
- Model builds but row count is far below upstream — look for an
  inner join dropping unmatched rows or a filter in staging. Convert
  to `left join` only if the business rule truly keeps unmatched rows.
- Types break downstream (`varchar` money, string dates) — cast in
  staging, once, rather than casting in every mart.
- Build succeeds on dev but would write to a prod schema — target or
  `+schema` config is wrong. Stop; fix config before any prod run.

## Example (good vs bad)

Good: staging renames and casts, mart states grain, key is tested,
refs everywhere.

```sql
-- fct_orders.sql — grain: one row per order
select
    order_id,
    customer_id,
    sum(line_total) as gross_total
from {{ ref('int_order_lines') }}
group by 1, 2
```

Bad: hard-coded prod relation, `select *`, join logic and business
filters buried in a "staging" model, no grain, no tests.

```sql
-- stg_orders.sql (bad)
select *
from prod_db.raw.orders o
join prod_db.raw.customers c on c.id = o.customer_id
where o.status <> 'test' and c.country = 'IN'
```

The bad version breaks lineage, breaks dev/prod separation, silently
drops rows, and gives reviewers nothing to test against.

## Eval prompts

1. "Create a staging model for the raw `payments` source and a mart
   `fct_payments` at one row per payment. Show the SQL, schema.yml,
   and the dev build command."
2. "Our `stg_events` is a view but five marts read it and builds are
   slow. Should it become a table, ephemeral, or stay a view? Justify
   with the decision criteria, not just performance."
3. "A new model must join orders to customers and keep orders with no
   matching customer. Write it with correct layering, grain comment,
   and tests, and show how you would verify no orders were dropped."
