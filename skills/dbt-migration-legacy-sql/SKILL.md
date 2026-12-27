---
name: dbt-migration-legacy-sql
description: "Use when migrating legacy SQL, stored procedures, or ETL jobs into dbt models with parity checks, dialect translation, dependency untangling, and cutover planning."
category: dbt
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: sql-dialect
related_guide: "Migrating legacy SQL and ETL logic into dbt with parity"
---

# Migrating Legacy SQL to dbt

Migration succeeds when the dbt output matches the legacy output on
the same inputs, differences are explained one by one, and cutover
is reversible. Copying a 900-line stored procedure into one dbt
model is not migration; it is relocation. Untangle dependencies,
layer the logic, and prove parity before anyone's dashboard moves.

## When to use

- Stored procedures, scheduled SQL scripts, or legacy ETL jobs
  (Informatica, Talend, SSIS-style flows) moving into dbt.
- A legacy query must be split into staging/intermediate/mart
  models with `ref()` lineage.
- Dialect translation: Oracle/Teradata/SQL Server SQL moving to
  Snowflake, BigQuery, DuckDB, or similar.
- Parity validation between legacy output and dbt output before
  cutover.
- Planning parallel-run and rollback for a migrated pipeline.

## When not to use

- Greenfield modelling with no legacy equivalent: normal model
  creation, no parity burden.
- The legacy logic is wrong and the business wants new definitions:
  that is a remodel with stakeholder sign-off, not a migration.
  Do not smuggle definition changes into a parity migration.
- Ingestion/landing changes: dbt starts from landed raw tables;
  loader migration is a separate workstream.
- Real-time/streaming rewrites of batch jobs: different architecture,
  not a SQL translation exercise.
- One-off reports nobody schedules: archive or rebuild as analysis,
  do not add DAG weight.

## Required inputs

- Legacy SQL/procedure/job definition, complete with parameters,
  temp tables, and scheduling context.
- Legacy output table(s): schema, grain, row counts, and a frozen
  snapshot or reproducible run for parity comparison.
- Source tables the legacy job reads, and whether they still exist
  in the target warehouse as dbt sources.
- Business rules embedded in the legacy code, especially filters,
  dedupe rules, and hardcoded exceptions — with an owner to confirm.
- `target/manifest.json` for existing dbt models that may already
  cover part of the logic (avoid migrating twice).
- Profiles target name only (for example `dev`), never credentials
  or secret values from `profiles.yml`.
- Downstream consumers of the legacy output and their cutover
  constraints (dashboard, extract, regulatory report).

## Guardrails

- Build and parity-test on a non-prod target against frozen inputs.
  Never first-run migrated logic writing over production outputs.
- Parity before improvement. First match legacy behaviour exactly,
  including quirks, then propose fixes as separate, labelled changes.
  Mixing both makes every diff unexplainable.
- Do not translate dialect idioms by guess. Verify function
  semantics: date arithmetic, string concatenation with nulls,
  division, rounding, and timezone handling differ by warehouse.
- Temp-table chains in procedures usually hide grain changes and
  dedupe steps. Map each step before writing models.
- Hardcoded dates, account lists, and exception filters in legacy
  code are business rules until proven otherwise. Inventory them;
  never drop silently.
- Cutover keeps the legacy job runnable until consumers confirm.
  Rollback is a switch back, not a rebuild under pressure.
- Row-count parity alone is insufficient: compare keys, measures,
  and distributions. Same count, wrong values is the common failure.

## Workflow

1. Inventory the legacy job end to end: inputs, temp steps, outputs,
   schedule, parameters, consumers. Produce a step map before SQL:

   ```text
   proc_build_customer_summary
     1. tmp_orders      <- raw.orders filtered status <> 'TEST'
     2. tmp_deduped     <- row_number per order_id, latest load wins
     3. tmp_agg         <- sum by customer, month
     4. customer_summary <- merge into reporting table
   consumers: finance_dashboard, month_end_extract
   ```

2. Freeze a parity baseline: snapshot legacy output for a fixed
   input window, or record the exact legacy run parameters and
   output aggregates if snapshotting is not permitted.

   ```sql
   select count(*) as rows_total,
          count(distinct customer_id) as customers,
          sum(total_revenue) as revenue_sum,
          min(summary_month) as first_month,
          max(summary_month) as last_month
   from <legacy_schema>.customer_summary;
   ```

3. Map steps to dbt layers. One legacy temp step usually becomes
   one staging/intermediate model; the final merge becomes a mart
   (table or incremental if the legacy job upserts):

   ```text
   raw.orders            -> source('raw_orders', 'orders')
   tmp_orders            -> stg_orders (rename/cast, keep TEST filter
                            documented, or move filter to mart with
                            owner agreement)
   tmp_deduped           -> int_orders_deduped
   tmp_agg               -> int_customer_monthly
   customer_summary      -> fct_customer_summary (grain: customer x month)
   ```

4. Translate dialect carefully, function by function. Examples of
   traps to verify against target warehouse docs, not memory:
   `NVL`/`ISNULL` -> `coalesce`; Oracle `SYSDATE` and date
   arithmetic vs `dateadd`/`date_add`; `||` concatenation null
   behaviour; integer division truncation; `DECODE` -> `case`;
   Teradata `QUALIFY` support varies; string-to-date format masks.

   ```sql
   -- legacy (Oracle-flavoured)
   select nvl(total, 0), sysdate - created_at as age_days
   from orders
   -- dbt on Snowflake: verify semantics, then
   select coalesce(total, 0),
          datediff(day, created_at, current_timestamp()) as age_days
   from {{ ref('stg_orders') }}
   ```

5. Write models with grain comments, `schema.yml` tests matching
   legacy guarantees (key unique/not null), and descriptions noting
   migrated-from provenance and known quirks kept for parity.

6. Build on dev from the same frozen inputs the baseline used:

   ```bash
   dbt build --select "+fct_customer_summary" --target dev
   ```

7. Parity-check in layers: counts, keys, measures, then row-level
   diff on the frozen window.

   ```sql
   -- keys only in legacy / only in dbt
   select customer_id, summary_month from <legacy>.customer_summary
   except
   select customer_id, summary_month from <dev_schema>.fct_customer_summary;

   -- measure differences on matched keys
   select l.customer_id, l.summary_month,
          l.total_revenue as legacy_revenue,
          d.total_revenue as dbt_revenue
   from <legacy>.customer_summary l
   join <dev_schema>.fct_customer_summary d
     on d.customer_id = l.customer_id
    and d.summary_month = l.summary_month
   where abs(l.total_revenue - d.total_revenue) > 0.01;
   ```

8. Explain every diff in a parity log: category (dialect rounding,
   legacy bug kept, legacy bug fixed with sign-off, timezone,
   dedupe tie-break), row count affected, owner decision. Unexplained
   diffs block cutover.

9. Parallel-run: schedule dbt output to a shadow schema/table while
   legacy still feeds consumers. Compare daily for an agreed period
   covering at least one full business cycle (month-end if relevant).

10. Cut over consumers one by one, keep legacy job paused-not-deleted
    for the rollback window, then decommission with owner sign-off.

## Decision table

| Legacy pattern | dbt mapping | Parity risk |
|---|---|---|
| Temp table chain | Layered staging/intermediate models | Hidden grain change per step |
| `MERGE`/upsert into reporting table | Incremental model with `unique_key` | Late updates, delete handling |
| Truncate + reload | Table materialization | None if logic matches; simplest parity |
| Cursor/row-by-row loop | Set-based SQL rewrite | Ordering-dependent logic must be made explicit |
| Hardcoded exception lists | Seed or documented filter with owner | Dropping them changes numbers silently |
| Dynamic SQL building table names | Explicit models per output | Generated logic hides dependencies |
| Legacy dedupe `row_number` tie-break | Same ordering in intermediate model | Non-deterministic ties cause diffs |
| Dialect date/string functions | Verified target equivalents | Null/timezone/rounding semantics |

## Verification and parity

- Frozen-window parity: key sets identical both directions
  (`except` queries return zero), measure diffs zero or fully
  explained in the parity log.
- Aggregate parity: row count, distinct keys, sum/min/max of key
  measures match baseline within stated tolerance (rounding only).
- Distribution sanity: counts by status/month/category match;
  catches filter errors that totals can mask.
- dbt tests pass on migrated models; grain tests encode the legacy
  output key.
- Parallel-run comparisons green for the agreed period, including
  a month-end or peak cycle if the job has one.
- Consumers confirm output in shadow location before cutover;
  rollback path tested or at least walked through with owners.
- Legacy quirks kept for parity are documented in model
  descriptions with follow-up tickets, not buried.

## Failure branches

- Parity diffs everywhere — inputs were not actually frozen, or a
  filter/dedupe step was missed in the step map. Re-freeze, re-map;
  do not tweak SQL until diffs shrink by luck.
- Small measure diffs on many rows — rounding, float vs numeric,
  or division semantics. Compare types; cast explicitly to match
  legacy precision, document the choice.
- Diff concentrated in one month/status — hardcoded exception or
  date boundary (timezone, month-end logic). Search legacy code for
  literals and date predicates.
- Legacy output cannot be reproduced — source data changed since,
  or legacy job has non-deterministic tie-breaks. Agree a new
  baseline with owners; record that exact parity is impossible and
  why.
- Downstream consumer breaks at cutover — column name/type/order
  changed. Match legacy output contract first; rename later as a
  separate breaking change.
- Performance far worse than legacy — missing clustering/partition
  pruning, or row-by-row logic translated literally. Profile the
  compiled SQL; fix set-based shape before adding incremental.
- Business asks to "fix" definitions mid-migration — park it.
  Parity migration first, definition change second, separately
  reviewed and communicated.

## Example (good vs bad)

Good: layered models, parity log, shadow run, reversible cutover.

```text
stg_orders -> int_orders_deduped -> int_customer_monthly
           -> fct_customer_summary
Parity (Jan window): keys identical; revenue diff 0.00;
  14 rows differ on age_days (timezone, explained, owner accepted).
Parallel run: 2 weeks shadow, daily diff report, then cutover.
```

Bad: procedure pasted into one model, dialect guessed, cutover by
repointing the dashboard and deleting the legacy job same day.

```sql
-- fct_customer_summary.sql (bad): 900 lines, temp-table logic inline,
-- hardcoded prod relations, nvl/sysdate left untranslated,
-- no tests, no parity check, legacy job already deleted
select * from prod_db.legacy.tmp_final where ...
```

## Eval prompts

1. "Migrate a stored procedure with three temp tables and a final
   MERGE into dbt. Show the layer mapping, model choices, and the
   parity queries you would run on a frozen window."
2. "Parity shows identical row counts but revenue differs by 0.3%
   concentrated in one month. Give your ordered investigation."
3. "Stakeholders want definition fixes included in the migration to
   'save time'. Explain the risk and propose a sequencing that
   still delivers both."
