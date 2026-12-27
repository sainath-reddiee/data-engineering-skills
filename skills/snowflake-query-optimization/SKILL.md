---
name: snowflake-query-optimization
description: "Speed up and cheapen a slow Snowflake query using Query Profile, pruning and spill signals. Use when a query is slow, scans too much, spills, queues, or costs too many credits."
category: snowflake-cost
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: slow-query-checklist
related_guide: "DataEngineer Hub: Snowflake query performance tuning and Query Profile"
---

# Snowflake Query Optimization

## When to use

- One named query/report/model is slow, timing out, or burning credits.
- Query Profile shows exploding joins, spilling to remote storage, or poor partition pruning.
- A dbt model regressed after a data-volume or schema change.
- BI dashboard query needs to fit a smaller warehouse without losing correctness.

## When not to use

- Whole-account spend mystery — start with snowflake-cost-audit to find the query first.
- Warehouse is queued by concurrency, not by this query's plan — see snowflake-warehouse-sizing (multi-cluster).
- Data is wrong, not slow — fix correctness/reconciliation before tuning; a fast wrong query is worse.
- You cannot reproduce it and have no query ID — get the ID from QUERY_HISTORY first; do not tune from memory.

## Required inputs

- Query ID or exact SQL + bind values / parameters, warehouse name and size.
- Expected vs actual runtime, frequency (once vs 500×/day changes the fix priority).
- Table row counts, clustering keys if any, and typical filter columns.
- Result correctness check: row count / checksum the optimised version must match.

## Guardrails (read-only/non-prod first, no credentials)

- Diagnose read-only: EXPLAIN, Query Profile, ACCOUNT_USAGE. Reproduce on a cloned/dev warehouse where possible.
- Never paste credentials or production literals containing PII into prompts/tickets; parameterise examples.
- Do not add clustering keys, search optimization, or materialised views in prod without explicit approval — they cost credits/storage continuously.
- Beware result cache: a "fast" rerun may be cached. Use a fresh session / vary a comment and check `BYTES_SCANNED`, or disable cache only in a dev session with owner OK.

## Workflow (exact SQL/commands)

1. Get the facts from history before reading SQL.

```sql
SELECT query_id, warehouse_name, warehouse_size, user_name,
       total_elapsed_time/1000 AS sec, bytes_scanned/POWER(1024,3) AS gb_scanned,
       rows_produced, queued_overload_time/1000 AS queued_sec,
       compilation_time/1000 AS compile_sec,
       bytes_spilled_to_local_storage, bytes_spilled_to_remote_storage,
       partitions_scanned, partitions_total, query_text
FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
WHERE query_id = '<query_id>';
```

2. Open Query Profile (Snowsight → Monitoring → Query History → query) or export operator stats:

```sql
SELECT * FROM TABLE(GET_QUERY_OPERATOR_STATS('<query_id>'))
ORDER BY execution_time DESC;
```

Read it in this order: most expensive operator → rows in vs out (join explosion) → partitions scanned/total (pruning) → spilling → queued vs execution time.

3. Check pruning: `partitions_scanned / partitions_total` near 1.0 on a filtered query means filters don't match micro-partition metadata (often functions on the filter column, or no clustering on a huge table).

```sql
-- Anti-pattern: function on column kills pruning
-- WHERE DATE(created_at) = '2026-12-01'
-- Rewrite:
-- WHERE created_at >= '2026-12-01' AND created_at < '2026-12-02'
```

4. Check table shape: size, clustering depth, column types (VARCHAR dates, NUMBER vs INT, VARIANT extraction in filters).

```sql
SELECT table_name, row_count, bytes/POWER(1024,3) AS gb, clustering_key
FROM INFORMATION_SCHEMA.TABLES
WHERE table_schema = '<schema>' AND table_name = '<table>';

SELECT SYSTEM$CLUSTERING_INFORMATION('<db>.<schema>.<table>', '(<col1>, <col2>)');
```

5. Rewrite candidates, cheapest first:
   - Select only needed columns (columnar scan cost); kill `SELECT *` in models.
   - Filter early, push predicates into subqueries/CTEs that actually prune.
   - Replace `COUNT(DISTINCT)` on huge sets with APPROX_COUNT_DISTINCT only if business accepts approximation — say so explicitly.
   - Fix join explosion: dedupe dimension side, check join keys for duplicates before joining.

```sql
SELECT <key>, COUNT(*) c FROM <dim> GROUP BY 1 HAVING c > 1 LIMIT 20;
```

   - Avoid OR across columns / NOT IN with NULLs; prefer UNION of pruned branches or NOT EXISTS.
   - Pre-aggregate in a staging model if the same heavy scan repeats hourly.

6. Test rewrites like-for-like on same warehouse size, cache-aware, 2–3 runs, record median seconds + GB scanned.

```sql
EXPLAIN USING TABULAR <rewritten_query>;
-- then run and capture QUERY_ID via SELECT LAST_QUERY_ID();
```

7. Only if rewrite is insufficient, propose structural options with cost: clustering key (reclustering credits), search optimization (point lookups), materialised view / dynamic table (refresh credits), bigger warehouse (linear credit step). Each needs approval + a break-even: runs/day × saving vs maintenance cost.

8. Additional profile checks worth the two minutes:
   - Result cache / warehouse cache hit: reruns flatter; check `bytes_scanned` near zero before celebrating.
   - External functions / UDFs in filters: often serialise execution; rewrite as native SQL where possible.
   - VARIANT/JSON path extraction in WHERE on huge tables: materialise hot paths as columns in staging.
   - Window functions with huge PARTITION BY skew: one giant partition serialises; check key distribution.

```sql
SELECT <partition_key>, COUNT(*) AS rows_in_partition
FROM <table> GROUP BY 1 ORDER BY 2 DESC LIMIT 20;
```

9. Clustering decision, only with evidence:
   - Table > ~1 TB, repeated filters on same 1–3 columns, pruning currently poor.
   - Estimate reclustering credit cost vs per-run saving × runs/day; clustering a table queried twice a month rarely pays.
   - Check natural clustering first with SYSTEM$CLUSTERING_INFORMATION — ingest order may already prune well.
   - Search optimization suits point lookups on high-cardinality columns, not range scans; do not buy both blindly.

10. Report format for the fix:
    - Before/after: median seconds, GB scanned, partitions scanned/total, warehouse size, cache state.
    - Parity proof: row count + hash match, parameters used.
    - Residual risk: parameter values that could still blow up (skewed tenant, full-history range) and guardrail proposed (statement timeout, result limit in BI).

11. Common rewrite patterns with before/after discipline:
    - `SELECT DISTINCT` hiding join duplication → fix grain at source; DISTINCT over 100M rows is a sort you pay for nightly.
    - Correlated subquery per row → rewrite as join/aggregate once; check profile for repeated scans.
    - `ORDER BY` without LIMIT in a model → remove; ordering belongs in presentation, sorting big results spills.
    - Repeated same CTE referenced multiple times → materialise temp table once if profile shows repeated scans.
    - Implicit type casts in join keys (VARCHAR vs NUMBER) → align types in staging; casts block pruning and blow up joins.
    - `LIKE '%term%'` leading wildcard → full scan by design; consider search optimization / full-text approach, not a bigger warehouse.

12. When to stop optimising:
    - Query meets SLA at acceptable credits per run × frequency; record baseline and move on.
    - Next gain needs structural spend (clustering, materialisation) — present break-even and let owner decide.
    - Diminishing returns vs risk of semantic change; parity proof gets harder as rewrites get cleverer.

## Decision table

| Profile signal | Root cause | Fix | Avoid |
|---|---|---|---|
| Partitions scanned ≈ total | No pruning; function on filter col | Range predicate; consider clustering | Bigger warehouse first |
| Join output >> inputs | Duplicate keys / many-to-many | Dedupe, fix grain, pre-aggregate | DISTINCT as band-aid on top |
| Spill to remote storage | Memory: huge sort/group/join | Reduce rows early; then size up | XS warehouse heroics |
| Queued time dominates | Concurrency | Multi-cluster / separate WH | Rewriting a fine query |
| Compile time high | Massive generated SQL / many unions | Simplify, temp tables | Caching tricks |
| GB scanned huge, rows out tiny | SELECT * / wide table scan | Column pruning, narrow model | Clustering on every column |

## Verification and parity

- Parity first: old vs new row count and checksum must match on same data snapshot.

```sql
SELECT COUNT(*) AS n, SUM(HASH(<key_cols>)) AS h FROM (<old_query>);
SELECT COUNT(*) AS n, SUM(HASH(<key_cols>)) AS h FROM (<new_query>);
```

- Report median runtime + GB scanned + warehouse size, cache state stated.
- Re-check after 24h in QUERY_HISTORY: production parameters may differ from your test values (skewed customer, month-end range).

## Failure branches

- Fast in dev, slow in prod → data skew/volume differs; test with prod-like parameters, check partition stats per value.
- Profile unavailable (old query) → rerun in dev or use operator stats retention limits; say evidence is from rerun.
- Rewrite changes results → stop, diff with EXCEPT both ways, find grain/NULL semantics; do not ship "close enough".
- Spill persists after rewrite → it's a sizing/memory problem; hand to snowflake-warehouse-sizing with evidence.

## Example (good vs bad)

Good: "Scanned 412/430 partitions because `DATE(order_ts)` wrapped the filter. Range rewrite scanned 9 partitions, 38s→3.1s median on Medium, same 1,204,553 rows and hash."

Bad: "Moved it to X-Large, now 9s." — 4× credits forever, root cause untouched, next data growth re-breaks it.

## Eval prompts

1. "This query scans 800GB and takes 4 minutes. Walk the Query Profile signals you'd check and rewrites in order."
2. "Partitions scanned equals total despite a date filter. Diagnose three possible causes and how to prove each."
3. "A join returns 10× expected rows and spills. What do you check before touching warehouse size?"
