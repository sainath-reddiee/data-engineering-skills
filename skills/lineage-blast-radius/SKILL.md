---
name: lineage-blast-radius
description: "Trace upstream and downstream lineage to size the blast radius of a change, incident, or deprecation. Use before altering a table, dropping a column, or declaring an incident's impact. Use when sizing impact before changing a table or model."
category: data-quality
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: sql-lineage
related_guide: data-lineage-guide
---

# Lineage and Blast-Radius Analysis

Production-depth playbook for lineage and blast-radius analysis. Work from DDL, schema.yml, and sample aggregates — never raw PII rows — and prove every change with the verification queries before calling it done. Companion Stackpile tool: `sql-lineage`. Related guide: `data-lineage-guide`.

## When to use

- A column/table change, deprecation, or source outage needs an impact list before approval.
- An incident's affected dashboards and consumers must be enumerated, not guessed.
- You inherit a pipeline and must map what feeds what before refactoring.
- A metric definition changes and every downstream restatement must be found.

## When not to use

- Designing the replacement model — lineage informs, modeling skills decide.
- Runtime debugging of one failing task with known dependencies.
- Access-control review; lineage shows data flow, not permissions (pair with RBAC review).
- Column-level lineage for a single hand-written query you can read directly.

## Required inputs

Ask for these before starting. If an input is missing, say exactly which one and what decision it blocks; do not guess silently.

| Input | What to request | Acceptable form |
|---|---|---|
| Change or incident scope | Table/column/metric in question and the proposed change | Exact object names, not team nicknames |
| Lineage sources | dbt manifest/catalog, warehouse query history, BI tool metadata, scheduler DAGs | Exports or API access; note coverage gaps |
| DDL / schema.yml | Keys and descriptions for objects in scope | Current versions from git |
| Sample aggregates | Query counts per downstream object, last-accessed dates | Aggregates from query history; no raw user data |
| Consumer registry | Named owners per dashboard/model/extract | Owner list with contact route |

Input hygiene:

- Prefer DDL and schema.yml over screenshots of table previews.
- Sample data means aggregates: counts, distinct keys, null rates, min/max, and distributions.
- Never request raw PII rows; hashed keys and pattern-match rates carry the same evidence.
- Record dialect/engine, time zone, and session settings with every artifact you receive.

## Guardrails

- Lineage tools miss BI extracts, spreadsheets, reverse ETL, and ad-hoc notebooks; state coverage limits in every impact report.
- Table-level lineage overstates column impact; column-level lineage from parsers understates SELECT * and dynamic SQL. Report both bounds.
- A downstream object with no recent queries may be a month-end or regulatory job — check cadence before calling it dead.
- Do not declare 'no impact' from an empty lineage graph; empty usually means uninstrumented.
- Query-history mining must aggregate by object/owner; do not expose individual analysts' raw queries in reports.
- Blast radius includes semantic impact (definition change) even when schemas are untouched.
- State assumptions explicitly (grain, time zone, status inclusion) at the top of every deliverable.
- No production writes, deletes, or backfills without explicit approval naming the exact objects.
- Label every claim as verified (query output seen), inferred, or assumed.

## Workflow

### 1. Fix the scope precisely

Object, column(s), change type (schema, semantic, freshness, availability), and effective date. Vague scope produces vague impact lists.

- Exit criterion: step 1 output is written down and checkable by a reviewer without re-running your reasoning.

### 2. Walk downstream transitively

Models, views, dashboards, extracts, reverse-ETL syncs, and ML features. Record depth and path for each node.

- Exit criterion: step 2 output is written down and checkable by a reviewer without re-running your reasoning.

### 3. Walk upstream for root cause

For incidents, trace to the earliest broken/stale input; for changes, confirm no other producer writes the same table.

- Exit criterion: step 3 output is written down and checkable by a reviewer without re-running your reasoning.

### 4. Enrich with usage evidence

Last accessed, query frequency, owner, and cadence per node. Separate active, periodic, and dormant consumers.

- Exit criterion: step 4 output is written down and checkable by a reviewer without re-running your reasoning.

### 5. Classify impact per node

Breaks (schema), restates (values change), stale (freshness), or unaffected — with the reason, not just a colour.

- Exit criterion: step 5 output is written down and checkable by a reviewer without re-running your reasoning.

### 6. Find the uninstrumented edges

Search code repos for the object name, check BI extract schedules, and ask owners about spreadsheet feeds. Log what you could not see.

- Exit criterion: step 6 output is written down and checkable by a reviewer without re-running your reasoning.

### 7. Produce the action list

Per affected owner: what changes, what they must do, by when, and how completion is verified.

- Exit criterion: step 7 output is written down and checkable by a reviewer without re-running your reasoning.

### 8. Verify after the change

Re-run lineage and usage checks post-change; confirm predicted breaks/restates matched reality and update the map.

- Exit criterion: step 8 output is written down and checkable by a reviewer without re-running your reasoning.

Reference implementation (adapt names, types, and dialect; keep the semantics):

```sql
-- Blast-radius seed from warehouse query history (adapt per engine):
-- Who read the column's table recently, how often, from where?
SELECT
    COALESCE(query_tag, user_name) AS consumer_group,
    COUNT(*)                AS query_count,
    MAX(start_time)         AS last_seen
FROM snowflake.account_usage.query_history
WHERE start_time >= DATEADD(day, -90, CURRENT_TIMESTAMP())
  AND UPPER(query_text) LIKE '%DIM_CUSTOMER%'
  AND UPPER(query_text) LIKE '%SEGMENT%'
GROUP BY 1
ORDER BY query_count DESC;
-- Caveat: text search misses views-of-views and BI semantic layers;
-- combine with dbt manifest lineage and BI metadata, never alone.
```

## Decision table

| Situation | Likely cause / reading | Action |
|---|---|---|
| Many downstream, all owned, additive change | Low risk | Proceed with notice; monitor usage |
| One regulatory month-end consumer | Dormant but critical | Coordinate date; never judge by query count |
| Column read via SELECT * everywhere | Column lineage blind | Treat as breaking until proven otherwise |
| Semantic change, schema same | Silent restatement | Version the metric; announce restatement window |
| No lineage coverage for BI layer | Unknown blast radius | Manual inventory + owner attestation before change |
| Reverse ETL to CRM in path | External side effects | Include sync owner; pause/validate before change |

## Verification and parity

Run these and attach output (aggregates only) to the change. A change without verification output is a hypothesis.

- Impact list cross-checked by at least two sources (manifest + query history, or BI metadata + code search).
- Every affected node has a named owner and an impact class with reason.
- Coverage statement lists uninstrumented areas explicitly.
- Post-change: predicted vs actual impact compared; surprises added to the lineage map.
- Zero-read proof before any removal, over a window covering month-end cadence.
- Re-run verification after any fix; partial re-checks hide regressions.
- Compare before/after on the same frozen window with the same filters and time zone.

## Failure branches

- **Dashboard broke that lineage missed.** BI extract or spreadsheet feed; add that source to inventory and re-run impact.
- **Impact list huge, mostly dormant.** Enrich with cadence/owner; dormant regulatory jobs stay, truly dead objects get deprecation path.
- **Column lineage says unused, job failed.** Dynamic SQL or SELECT *; fall back to table-level impact for that consumer.
- **Two producers write one table.** Upstream walk found second writer; resolve ownership before changing schema.
- **Owners unreachable.** Escalate via dataset registry; unowned consumers block breaking changes by default.
- **Evidence contradicts the plan.** Stop, report the contradiction with numbers, and re-plan; do not force the original approach.

## Example: good vs bad

Good:

```sql
Impact: dim_customer.segment rename
- Breaks: mart_customer_360 (owner: growth), churn_features (owner: ml)
- Restates: none (rename only, values unchanged)
- Dormant-critical: regulatory_extract_monthly (owner: finance) — coordinate
- Coverage: dbt manifest + 90d query history; BI extracts inventoried manually
```

Bad:

```sql
Impact: probably fine, lineage graph looks small.
(Checked one tool, table-level only, no owners, no BI layer,
month-end jobs invisible in a 7-day window.)
```

Why it matters: the good version states grain/semantics explicitly, fails loudly on bad input, and can be verified with aggregates. The bad version hides assumptions, passes silently on broken data, or changes meaning without a trace.

## Eval prompts

A correct response to each prompt names assumptions, uses only aggregates (no raw PII), gives exact SQL/SodaCL, and ends with verification steps.

1. We want to drop dim_product.legacy_category. Build the blast-radius report from this dbt manifest summary and 90-day usage aggregates.
2. A source table was stale for 6 hours. Enumerate affected models and dashboards with impact classes and owners to notify.
3. Lineage shows no consumers for a table finance swears they use monthly. Investigate the coverage gap and give a safe deprecation plan.
