---
name: sql-dialect-migration
description: "Translate SQL between dialects (Snowflake, BigQuery, Postgres, Spark, SQL Server) preserving semantics, not just syntax. Use when porting queries or models and proving result parity across engines."
category: sql
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: sql-dialect
related_guide: sql-dialect-migration-guide
---

# SQL Dialect Migration

Production-depth playbook for sql dialect migration. Work from DDL, schema.yml, and sample aggregates — never raw PII rows — and prove every change with the verification queries before calling it done. Companion Stackpile tool: `sql-dialect`. Related guide: `sql-dialect-migration-guide`.

## When to use

- Models move between warehouses (e.g. SQL Server to Snowflake, BigQuery to Snowflake, Postgres to Spark SQL).
- A query runs on the new engine but returns different numbers.
- Date, string, division, or NULL semantics differ silently between source and target.
- You need a repeatable translation checklist for a batch of models, not one-off fixes.

## When not to use

- The query logic itself is wrong on the source too — fix correctness first with sql-query-review.
- Full warehouse migration programme (cutover, dual-run, contracts) — that is warehouse-migration-parity; this skill is the SQL layer.
- Performance tuning on one engine with no translation involved.
- ORM or application code migration.

## Required inputs

Ask for these before starting. If an input is missing, say exactly which one and what decision it blocks; do not guess silently.

| Input | What to request | Acceptable form |
|---|---|---|
| Source and target dialects | Exact engines and versions | e.g. T-SQL (SQL Server 2019) -> Snowflake |
| Query corpus | SQL files plus rendered/compiled versions if templated | Repo paths; note dynamic SQL separately |
| DDL both sides | Types matter: integer division, timestamp precision, string collation | Source DDL and target DDL |
| Sample aggregates | Row counts and measure sums per model on source for a fixed window | Aggregates only, no raw PII rows |
| Session settings | Time zone, week start, ANSI_NULLS-style flags, collation | Config values from both engines |

Input hygiene:

- Prefer DDL and schema.yml over screenshots of table previews.
- Sample data means aggregates: counts, distinct keys, null rates, min/max, and distributions.
- Never request raw PII rows; hashed keys and pattern-match rates carry the same evidence.
- Record dialect/engine, time zone, and session settings with every artifact you receive.

## Guardrails

- Syntax that parses is not semantics preserved: integer division, string comparison, and date truncation are the classic silent divergences.
- Never translate `GETDATE()`-style nondeterminism without pinning the evaluation timestamp for parity runs.
- Collation changes equality: case-insensitive source to case-sensitive target changes joins and GROUP BY cardinality.
- Division by zero errors on some engines and returns NULL on others; decide the intended behaviour explicitly.
- Do not bulk-regex replace functions without a per-function semantic check (e.g. DATEADD month-end behaviour).
- Keep source SQL untouched in version control until parity is proven; translation is a new artifact.
- State assumptions explicitly (grain, time zone, status inclusion) at the top of every deliverable.
- No production writes, deletes, or backfills without explicit approval naming the exact objects.
- Label every claim as verified (query output seen), inferred, or assumed.

## Workflow

### 1. Inventory dialect features used

Scan the corpus for date functions, string functions, TOP/LIMIT, identity/sequence, temp tables, procedural blocks, and vendor hints. Size the work by feature, not file count.

- Exit criterion: step 1 output is written down and checkable by a reviewer without re-running your reasoning.

### 2. Map types first

Integer widths, decimal precision, timestamp vs timestamp_tz, VARCHAR length semantics, boolean representation. Type drift causes overflow and rounding deltas that look like logic bugs.

- Exit criterion: step 2 output is written down and checkable by a reviewer without re-running your reasoning.

### 3. Translate dates and times

DATEADD/DATEDIFF boundaries, DATE_TRUNC vs DATETRUNC, week-start conventions, month-end addition (Jan 31 + 1 month), and time-zone conversion functions. Pin session time zone on both sides.

- Exit criterion: step 3 output is written down and checkable by a reviewer without re-running your reasoning.

### 4. Translate strings and comparison

Concatenation NULL behaviour, TRIM/CHAR padding, LIKE escapes, collation/case sensitivity, and empty-string-is-NULL (Oracle) traps.

- Exit criterion: step 4 output is written down and checkable by a reviewer without re-running your reasoning.

### 5. Translate arithmetic and NULL logic

Integer division, modulo sign, ROUND half-away vs half-even, division-by-zero, and three-valued logic in filters.

- Exit criterion: step 5 output is written down and checkable by a reviewer without re-running your reasoning.

### 6. Translate structural constructs

TOP n WITH TIES, PIVOT, QUALIFY availability, MERGE differences, recursive CTE syntax, and window frame defaults.

- Exit criterion: step 6 output is written down and checkable by a reviewer without re-running your reasoning.

### 7. Handle procedural leftovers

Stored procedures, temp tables, and control flow become dbt models, tasks, or scripts — decide per construct, do not transliterate blindly.

- Exit criterion: step 7 output is written down and checkable by a reviewer without re-running your reasoning.

### 8. Prove parity per model

Run source and target over the same frozen window; compare counts, sums, and hash-of-row samples per the Verification section.

- Exit criterion: step 8 output is written down and checkable by a reviewer without re-running your reasoning.

Reference implementation (adapt names, types, and dialect; keep the semantics):

```sql
-- T-SQL -> Snowflake examples (semantic, not just syntactic)
-- 1) Integer division: T-SQL 5/2 = 2 ; Snowflake 5/2 = 2.5
--    Preserve intent explicitly:
SELECT CAST(5 AS NUMBER(10,2)) / 2 AS ratio;      -- if decimal intended
SELECT DIV0(5, 2) AS safe_ratio;                  -- Snowflake: 0 on /0

-- 2) Month addition at month-end:
--    T-SQL DATEADD(month, 1, '2026-01-31') = 2026-02-28
--    Snowflake DATEADD(month, 1, DATE '2026-01-31') = 2026-02-28 (same)
--    BigQuery DATE_ADD(DATE '2026-01-31', INTERVAL 1 MONTH) = 2026-02-28
--    Spark add_months('2026-01-31', 1) = 2026-02-28 -- verify, do not assume

-- 3) Case-insensitive join from a CI-collation source:
--    Make the intent explicit on a case-sensitive target:
SELECT *
FROM stg_customers c
JOIN ref_segments s
  ON UPPER(TRIM(c.segment_code)) = UPPER(TRIM(s.segment_code));
```

## Decision table

| Situation | Likely cause / reading | Action |
|---|---|---|
| Counts match, sums differ slightly | Rounding/precision drift | Compare decimal scales; cast at the same points as source |
| Row count higher on target | Case-sensitive GROUP BY or join | Normalize case/trim or set collation deliberately |
| Dates off by one | Time zone or truncation boundary | Pin session TZ; compare DATE vs TIMESTAMP semantics |
| Query errors only on target | Division by zero / invalid cast strictness | NULLIF denominators; TRY_CAST with quarantine count |
| TOP 10 returns different rows | Ties broken differently | Add deterministic ORDER BY tie-breaker both sides |
| NULLs appear/disappear | Empty string vs NULL, concat behaviour | Explicit NULLIF(col,'') or COALESCE per intent |

## Verification and parity

Run these and attach output (aggregates only) to the change. A change without verification output is a hypothesis.

- Parity per model on a frozen window: row count, distinct key count, SUM of each measure, MIN/MAX dates.
- Hash comparison: aggregate hash of concatenated key+measure rows sampled deterministically on both engines.
- Edge-case suite executed on target: month-end dates, leap day, NULL keys, empty strings, zero denominators, mixed-case codes.
- Cardinality check: GROUP BY output row counts match source (catches collation drift).
- Performance smoke: target runtime and bytes scanned recorded; a correct-but-100x-costlier port is not done.
- Re-run verification after any fix; partial re-checks hide regressions.
- Compare before/after on the same frozen window with the same filters and time zone.

## Failure branches

- **Parity delta only on month boundaries.** Date truncation/week-start mismatch; test Jan 31, Feb 29, and week 1 explicitly.
- **Join matches fewer rows.** Trailing spaces or case; profile distinct key spellings as aggregates before normalizing.
- **Overflow errors on target.** Narrower integer type; widen casts at aggregation points (SUM of INT).
- **Recursive CTE will not port.** Rewrite as iterative model or use target's CONNECT BY / recursive support with depth guard.
- **Dynamic SQL everywhere.** Inventory generated statements from logs; translate generators, not outputs.
- **Evidence contradicts the plan.** Stop, report the contradiction with numbers, and re-plan; do not force the original approach.

## Example: good vs bad

Good:

```sql
-- Explicit semantics that survive translation:
SELECT customer_id,
       SUM(amount) / NULLIF(COUNT(DISTINCT order_id), 0) AS avg_order_value,
       DATE_TRUNC('month', order_date) AS order_month  -- order_date is DATE
FROM stg_orders
GROUP BY customer_id, order_month;
```

Bad:

```sql
-- Relies on source-engine accidents: integer division,
-- implicit date cast, case-insensitive grouping.
SELECT CustomerID, SUM(Amount)/COUNT(DISTINCT OrderID) AS AOV,
       CONVERT(VARCHAR(7), OrderDate, 120) AS Month  -- string month
FROM Orders GROUP BY CustomerID, CONVERT(VARCHAR(7), OrderDate, 120);
```

Why it matters: the good version states grain/semantics explicitly, fails loudly on bad input, and can be verified with aggregates. The bad version hides assumptions, passes silently on broken data, or changes meaning without a trace.

## Eval prompts

A correct response to each prompt names assumptions, uses only aggregates (no raw PII), gives exact SQL/SodaCL, and ends with verification steps.

1. Port this T-SQL stored-procedure query to Snowflake dbt SQL and list every semantic trap you handled, with parity queries.
2. After BigQuery-to-Snowflake migration, segment counts rose 3% but revenue matches. Diagnose and fix.
3. Translate these Spark SQL models to DuckDB for local testing; flag functions with no exact equivalent and your chosen substitute.
