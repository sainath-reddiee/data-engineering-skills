---
name: sql-query-review
description: "Review SQL for correctness, grain, joins, NULL handling, and cost before merge. Use when a query is slow, returns wrong totals, duplicates rows, or needs a production-ready rewrite with proof queries."
category: sql
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: sql-anti-pattern-linter
related_guide: sql-query-review-checklist
---

# SQL Query Review

Production-depth playbook for sql query review. Work from DDL, schema.yml, and sample aggregates — never raw PII rows — and prove every change with the verification queries before calling it done. Companion Stackpile tool: `sql-anti-pattern-linter`. Related guide: `sql-query-review-checklist`.

## When to use

- A pull request adds or changes analytical SQL and needs a correctness-first review, not just formatting.
- Totals changed after a join, filter, or aggregation and nobody can explain the delta.
- A query is slow or expensive and you need evidence before rewriting it.
- A dashboard number disagrees with a source-system total for the same period.
- You inherit a long CTE chain and must establish grain, keys, and filter intent.

## When not to use

- The question is warehouse sizing, clustering, or credit spend with no query text to inspect — use a cost or warehouse skill.
- You need a dialect translation with identical semantics — use sql-dialect-migration.
- The model structure itself is undecided (fact vs dimension, grain) — settle that in data-modeling-star-schema first.
- Live production data must be sampled row by row; this skill works from DDL, plans, and aggregates.

## Required inputs

Ask for these before starting. If an input is missing, say exactly which one and what decision it blocks; do not guess silently.

| Input | What to request | Acceptable form |
|---|---|---|
| Query text | Full SQL including CTEs, parameters, and the dbt/Jinja rendering if templated | Rendered SQL from target/compiled, not only the .sql template |
| DDL / schema.yml | Table and column types, keys, uniqueness tests, descriptions | CREATE TABLE or information_schema extract; dbt schema.yml |
| Expected grain | One row per what, stated in one sentence | e.g. one row per order_id per day |
| Sample aggregates | Row counts, distinct keys, null rates, min/max dates per table | Aggregate output only — never raw customer rows |
| Execution plan | EXPLAIN output and bytes/rows scanned if available | Plan text, not a screenshot of a UI spinner |
| Business definition | Which statuses, time zone, and date field define the metric | Written rule, e.g. paid orders by Asia/Kolkata order date |

Input hygiene:

- Prefer DDL and schema.yml over screenshots of table previews.
- Sample data means aggregates: counts, distinct keys, null rates, min/max, and distributions.
- Never request raw PII rows; hashed keys and pattern-match rates carry the same evidence.
- Record dialect/engine, time zone, and session settings with every artifact you receive.

## Guardrails

- Never ask for or paste raw PII rows to debug a join; key counts, hashed-key samples, and aggregates prove the same point.
- Do not approve a rewrite that changes results silently: every semantic change gets a named reason and a before/after delta.
- Treat `SELECT *`, implicit casts, and `DISTINCT` used as a duplicate bandage as findings, not style nits.
- Do not add `LIMIT` to a production model to make it fast; fix grain, predicates, or pre-aggregation.
- State the dialect and time-zone assumption explicitly; date truncation differs across engines.
- No production writes, DDL, or backfills from a review — output is findings plus a proposed patch.
- State assumptions explicitly (grain, time zone, status inclusion) at the top of every deliverable.
- No production writes, deletes, or backfills without explicit approval naming the exact objects.
- Label every claim as verified (query output seen), inferred, or assumed.

## Workflow

### 1. Pin the grain and the contract

Write the output grain, primary key, date field, time zone, and included statuses before reading the body. If the author cannot state grain, that is finding #1.

- Exit criterion: step 1 output is written down and checkable by a reviewer without re-running your reasoning.

### 2. Trace each CTE as a relation

For every CTE record: input tables, filter, join type, grouping keys, and resulting grain. Flag any CTE whose grain is wider than its name implies.

- Exit criterion: step 2 output is written down and checkable by a reviewer without re-running your reasoning.

### 3. Audit joins for fan-out

For each join, check uniqueness of the join key on both sides with the probe below. A many-to-many join before aggregation multiplies measures; aggregate first or de-duplicate with a stated tie-breaker.

- Exit criterion: step 3 output is written down and checkable by a reviewer without re-running your reasoning.

### 4. Audit NULL and three-valued logic

`NOT IN` with a nullable subquery returns no rows; `<>` drops NULLs; `COUNT(col)` skips NULLs while `COUNT(*)` does not. Rewrite to `NOT EXISTS`, `IS DISTINCT FROM`, or explicit `COALESCE` with intent.

- Exit criterion: step 4 output is written down and checkable by a reviewer without re-running your reasoning.

### 5. Audit filters and sargability

Functions on filtered columns, implicit casts, and OR-chains across columns defeat pruning. Push date/status predicates into the earliest CTE and keep them bare-column comparisons.

- Exit criterion: step 5 output is written down and checkable by a reviewer without re-running your reasoning.

### 6. Audit aggregation and windows

Check `SUM` over a joined measure, `AVG` of averages, window frames without `ORDER BY`, and `ROW_NUMBER` without a deterministic tie-breaker.

- Exit criterion: step 6 output is written down and checkable by a reviewer without re-running your reasoning.

### 7. Check cost shape

Read the plan for full scans, exploding intermediate rows, repeated scans of the same table, and sorts on wide rows. Prefer pre-aggregation and column pruning over hint folklore.

- Exit criterion: step 7 output is written down and checkable by a reviewer without re-running your reasoning.

### 8. Rewrite minimally, prove parity

Change one class of issue at a time, keep output columns stable, and attach the parity query from Verification to the pull request.

- Exit criterion: step 8 output is written down and checkable by a reviewer without re-running your reasoning.

Reference implementation (adapt names, types, and dialect; keep the semantics):

```sql
-- Join fan-out probe: run for BOTH sides of every join key
SELECT order_id, COUNT(*) AS rows_per_key
FROM analytics.stg_orders
GROUP BY order_id
HAVING COUNT(*) > 1
ORDER BY rows_per_key DESC
LIMIT 20;

-- Null-rate and grain profile (aggregates only, no raw rows)
SELECT
    COUNT(*)                                   AS row_count,
    COUNT(DISTINCT order_id)                   AS distinct_orders,
    SUM(CASE WHEN customer_id IS NULL THEN 1 ELSE 0 END) AS null_customer,
    MIN(order_date) AS min_date,
    MAX(order_date) AS max_date
FROM analytics.stg_orders;

-- Safer anti-join (NOT IN breaks when the subquery yields NULL)
SELECT o.order_id
FROM analytics.stg_orders o
WHERE NOT EXISTS (
    SELECT 1 FROM analytics.refunds r
    WHERE r.order_id = o.order_id
);
```

## Decision table

| Situation | Likely cause / reading | Action |
|---|---|---|
| Duplicate rows after join | Right-side key not unique | Pre-aggregate right side to join grain or pick latest row with tie-breaker |
| Totals higher than source | Measure summed after fan-out | Aggregate measures before joining dimensions |
| Zero rows unexpectedly | NOT IN over nullable column, or <> dropping NULLs | NOT EXISTS / IS DISTINCT FROM |
| Slow, huge scan | Function on partition/cluster column | Bare-column range predicate; prune columns |
| Non-deterministic latest row | ROW_NUMBER tie-breaker missing | Add updated_at, then primary key as final tie-breaker |
| Average looks wrong | AVG of per-group averages | SUM(numerator)/NULLIF(SUM(denominator),0) |

## Verification and parity

Run these and attach output (aggregates only) to the change. A change without verification output is a hypothesis.

- Grain check: `SELECT COUNT(*) - COUNT(DISTINCT <key>)` on the output equals 0.
- Parity: old vs new row count, distinct keys, and SUM of each measure by day; explain every non-zero delta in writing.
- Null profile before/after for every output column; new NULLs need a reason.
- Plan check: bytes scanned and intermediate rows do not regress on the same date range.
- Edge cases executed, not eyeballed: empty input, all-NULL key, duplicate key, boundary dates at time-zone midnight.
- Determinism: run twice; identical output including row order where order is promised.
- Re-run verification after any fix; partial re-checks hide regressions.
- Compare before/after on the same frozen window with the same filters and time zone.

## Failure branches

- **Author cannot state grain.** Stop the review; derive candidate grains from keys and ask which one the consumer expects.
- **No DDL or uniqueness evidence.** Run the fan-out probe; do not assume a column named *_id is unique.
- **Parity delta unexplained.** Bisect by CTE: compare counts after each stage until the diverging stage is isolated.
- **Plan unavailable.** Use row-count probes per CTE and mark cost findings as hypotheses, not facts.
- **Templated SQL will not render.** Review the compiled SQL from the last CI run; note unrendered branches as unreviewed.
- **Evidence contradicts the plan.** Stop, report the contradiction with numbers, and re-plan; do not force the original approach.

## Example: good vs bad

Good:

```sql
-- Pre-aggregate to order grain BEFORE joining the dimension:
WITH order_totals AS (
    SELECT order_id, customer_id, SUM(line_amount) AS order_amount
    FROM stg_order_lines
    WHERE order_date >= DATE '2026-12-01'   -- bare column, prunes
    GROUP BY order_id, customer_id
)
SELECT t.order_id, t.order_amount, c.segment
FROM order_totals t
LEFT JOIN dim_customer c ON c.customer_id = t.customer_id;
```

Bad:

```sql
-- Fan-out + masked duplicates + non-sargable filter:
SELECT DISTINCT o.order_id, SUM(l.line_amount), c.segment
FROM stg_orders o
JOIN stg_order_lines l ON l.order_id = o.order_id
JOIN dim_customer_history c ON c.customer_id = o.customer_id  -- many rows/customer
WHERE DATE_TRUNC('month', o.order_date) = DATE '2026-12-01'   -- defeats pruning
GROUP BY o.order_id, c.segment;  -- DISTINCT cannot fix a multiplied SUM
```

Why it matters: the good version states grain/semantics explicitly, fails loudly on bad input, and can be verified with aggregates. The bad version hides assumptions, passes silently on broken data, or changes meaning without a trace.

## Eval prompts

A correct response to each prompt names assumptions, uses only aggregates (no raw PII), gives exact SQL/SodaCL, and ends with verification steps.

1. Review this dbt model SQL: revenue doubled after we joined the customer history table. Here is the DDL and row counts per table — find the fan-out and propose a fix with a parity query.
2. Our anti-join returns zero rows since yesterday. The subquery column became nullable. Explain why and rewrite it safely.
3. This query scans 4 TB daily. Given the EXPLAIN plan and table DDL, list findings ranked by impact and rewrite the worst predicate.
