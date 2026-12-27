---
name: dbt-tests-and-contracts
description: "Use when adding dbt generic/singular tests, model contracts, accepted values, relationships, freshness checks, or deciding which columns deserve enforced data contracts."
category: dbt
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: dbt-tests
related_guide: "dbt data tests, model contracts, and severity tuning"
---

# dbt Tests and Contracts

Tests are assertions about grain, keys, and business rules that run
where the data is built. Contracts are the stricter promise: column
names and types a downstream consumer can rely on. Add the smallest
set that catches real breakage — a wall of guessed tests that fail
on legitimate data teaches the team to ignore red builds.

## When to use

- A new or changed model needs `unique`, `not_null`, `relationships`,
  or `accepted_values` tests in `schema.yml`.
- A business rule spans columns or models ("shipped orders have a
  shipped_at", "mart total reconciles to staging") — singular test.
- A mart is consumed by BI, reverse ETL, or another team and needs
  an enforced model contract with exact column types.
- Tests are noisy, flaky, or always failing and need severity,
  `where` scoping, or removal with justification.
- Deciding test placement: source vs staging vs mart.

## When not to use

- The failure is a compile/build error, not a data assertion —
  debug the model first.
- Freshness of a source table is the only concern and no model
  test changes — that is source freshness configuration.
- Row-level data quality monitoring over time (drift, anomaly
  detection) — dbt tests assert now; observability tools trend.
- Enforcing contracts on every staging model by default: contracts
  slow iteration where no external consumer exists.
- Replacing reconciliation between two systems; a singular test can
  check totals, but finance-grade reconciliation needs its own design.

## Required inputs

- Model SQL, grain statement, and existing `schema.yml` entry.
- `target/manifest.json` to see tests already defined, their
  severity, and which models depend on this one.
- Column list with warehouse types (for contracts, types must match
  the adapter's type names exactly).
- Known business rules from the model owner: valid statuses, key
  relationships, nullability that is genuinely guaranteed.
- Profiles target name only (for example `dev`), never credentials
  or secret values from `profiles.yml`.
- Where the model is consumed: internal only, BI, external/API,
  another dbt project via cross-project ref or exposure.
- Current test runtime, if the suite is already slow.

## Guardrails

- Run new tests on a non-prod target against real dev data before
  merging. A test written from assumptions and never executed is a
  future false alarm.
- Never assert `unique`/`not_null` on a column you have not checked
  in data. Verify first, then encode.
- Do not weaken a failing test (`severity: warn`, broader `where`)
  to make CI green without naming the data reality that justifies it.
- Contracts require every column declared with `data_type`; a
  partial contract fails the build. Budget for maintaining it.
- `accepted_values` lists must come from the source system's actual
  domain, including legacy values still present in history.
- Relationships tests need the parent model built in the same
  environment; do not point them at production relations.
- Keep singular tests in `tests/` with a name that states the rule,
  and make them return failing rows, never counts.
- Severity `error` is the default for key/grain tests. Reserve
  `warn` for known-dirty legacy data with an owner and a fix date.

## Workflow

1. Inventory what exists before adding anything:

   ```bash
   dbt ls --select "fct_orders,test_type:generic" --target dev
   dbt ls --select "resource_type:test" --target dev | head -50
   ```

2. Verify candidate assertions against dev data first:

   ```sql
   select order_id, count(*) as n
   from <dev_schema>.fct_orders
   group by 1 having count(*) > 1 limit 10;

   select distinct order_status from <dev_schema>.fct_orders;
   select count(*) filter (where customer_id is null) as null_customers
   from <dev_schema>.fct_orders;
   ```

3. Add generic tests in `schema.yml`. Key first, then relationships,
   then domain values:

   ```yaml
   version: 2
   models:
     - name: fct_orders
       description: "One row per order."
       columns:
         - name: order_id
           tests: [unique, not_null]
         - name: customer_id
           tests:
             - not_null
             - relationships:
                 to: ref('dim_customers')
                 field: customer_id
         - name: order_status
           tests:
             - accepted_values:
                 values: ['placed', 'shipped', 'delivered', 'cancelled']
         - name: gross_total
           tests:
             - dbt_utils.accepted_range:
                 min_value: 0
                 inclusive: true
   ```

   Only use `dbt_utils` tests if the package is already in
   `packages.yml`; do not add a dependency silently.

4. Scope tests that only hold for a subset, instead of dropping them:

   ```yaml
   - name: shipped_at
     tests:
       - not_null:
           config:
             where: "order_status in ('shipped', 'delivered')"
   ```

5. Write singular tests for cross-column or cross-model rules.
   The query returns rows that violate the rule; zero rows = pass:

   ```sql
   -- tests/assert_orders_total_reconciles.sql
   with mart as (
       select sum(gross_total) as mart_total from {{ ref('fct_orders') }}
   ),
   staging as (
       select sum(line_total) as staging_total
       from {{ ref('int_order_lines') }}
   )
   select *
   from mart, staging
   where abs(mart.mart_total - staging.staging_total) > 0.01
   ```

6. Add a contract only where a consumer depends on exact shape.
   Every column, exact adapter types, constraints where supported:

   ```yaml
   models:
     - name: fct_orders
       config:
         contract:
           enforced: true
       columns:
         - name: order_id
           data_type: number(38,0)
           constraints:
             - type: not_null
             - type: primary_key
         - name: customer_id
           data_type: number(38,0)
           constraints:
             - type: not_null
         - name: order_status
           data_type: varchar
         - name: gross_total
           data_type: number(18,2)
   ```

   Type names are adapter-specific (Snowflake `number`, BigQuery
   `int64`/`numeric`, DuckDB `integer`). Copy them from the built
   relation, never from memory.

7. Run the tests, then deliberately break one in dev to prove it
   fires (insert a duplicate key into a dev copy, rerun, watch red):

   ```bash
   dbt test --select fct_orders --target dev
   dbt build --select fct_orders --target dev
   ```

8. Tune severity only with a recorded reason:

   ```yaml
   - accepted_values:
       values: ['placed', 'shipped', 'delivered', 'cancelled']
       config:
         severity: warn
         error_if: ">100"
   ```

## Decision table

| Assertion | Mechanism | Placement |
|---|---|---|
| Primary key unique + not null | generic `unique`, `not_null` | Every model with a declared grain |
| Foreign key exists in parent | generic `relationships` | Mart fact → dimension |
| Status/domain values | generic `accepted_values` | Staging (catch early) and mart if transformed |
| Numeric range, recency | `dbt_utils.accepted_range` / `recency` if installed | Measure and date columns |
| Rule spans columns | singular test in `tests/` | Model that owns the rule |
| Totals reconcile across models | singular test | Downstream model of the pair |
| Exact column names/types for consumers | enforced contract | Published marts only |
| Composite key uniqueness | `dbt_utils.unique_combination_of_columns` or singular | Models with multi-column grain |
| Known-dirty legacy values | `severity: warn` + `error_if` threshold | With owner + cleanup date in description |

## Verification and parity

- `dbt test --select <model> --target dev` passes on current data.
- Negative proof: each new test was seen failing on deliberately
  bad dev data, or the failing-row query was run manually.
- Test count delta is intentional: `dbt ls --select
  "resource_type:test"` before/after differs by exactly the tests
  added — no accidental duplicates from YAML copy-paste.
- Contract models: `dbt build` succeeds, and renaming a column in
  SQL without updating YAML fails the build (that is the point).
- Failing-row inspection works: `dbt test --store-failures` (or the
  project's equivalent) writes rows a human can debug.
- Runtime impact measured: full `dbt test` wall time before/after;
  a single test scanning a huge fact repeatedly needs scoping.

## Failure branches

- `unique` fails immediately — grain is wrong or upstream duplicates
  exist. Fix grain/dedupe upstream; do not delete the test quietly.
- `relationships` fails on orphan keys — decide: missing dimension
  rows (add unknown-member row), late-arriving dimension (scope with
  `where`), or genuine bug. Each has a different fix.
- `accepted_values` fails on a new status — confirm with source
  owner whether it is a legitimate new value (extend list + docs)
  or bad data (fix upstream). Never extend blindly.
- Contract build error `column missing data_type` or type mismatch —
  declare every column; copy exact types from the warehouse relation.
- Tests pass on dev, fail in CI/prod — dev data is a stale subset.
  Note the data difference; consider `where` scoping by recency or
  seeding CI with representative edge cases.
- Test suite too slow — move domain tests to staging, scope big-fact
  tests with `where: "ordered_at >= current_date - 90"`, or run
  expensive tests on a schedule with tags instead of every build.
- Flaky test near midnight/timezone boundaries — the rule uses
  `current_date` against UTC timestamps. Pin the timezone explicitly.

## Example (good vs bad)

Good: key tested, relationship tested, domain verified in data,
singular test returns violating rows with a tolerance.

```yaml
columns:
  - name: order_id
    tests: [unique, not_null]
  - name: order_status
    tests:
      - accepted_values:
          values: ['placed', 'shipped', 'delivered', 'cancelled']
```

Bad: tests on every column including free text, guessed values,
`not_null` on a legitimately nullable field, and a singular test
returning a count so dbt can never pass it correctly.

```yaml
columns:
  - name: customer_notes
    tests: [unique, not_null]        # notes repeat and are often null
  - name: order_status
    tests:
      - accepted_values:
          values: ['open', 'closed'] # invented; real values differ
```

```sql
-- tests/bad_count.sql — returns 1 row always, so it always "fails"
select count(*) as bad_rows from {{ ref('fct_orders') }}
where gross_total < 0
```

## Eval prompts

1. "Add tests to `dim_customers` (grain: one row per customer, email
   may repeat across accounts, status is active/churned/trial).
   Show YAML and which assertions you verified in data first."
2. "A mart feeds a partner API and they broke when we renamed a
   column. Design the contract rollout: what changes, what breaks
   intentionally, and how you prove it on dev."
3. "`accepted_values` on `order_status` started failing with value
   `refunded`. Walk through deciding between extending the list,
   fixing upstream, and warning severity."
