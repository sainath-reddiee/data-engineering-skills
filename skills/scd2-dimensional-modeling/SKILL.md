---
name: scd2-dimensional-modeling
description: "Design and implement Slowly Changing Dimension Type 2 history with effective dating, surrogate keys, and idempotent merges. Use when attribute history must be preserved and point-in-time joins are required."
category: data-modeling
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: scd2-merge
related_guide: scd-type-2-guide
---

# SCD Type 2 Dimensional Modeling

Production-depth playbook for scd type 2 dimensional modeling. Work from DDL, schema.yml, and sample aggregates — never raw PII rows — and prove every change with the verification queries before calling it done. Companion Stackpile tool: `scd2-merge`. Related guide: `scd-type-2-guide`.

## When to use

- A dimension attribute (segment, territory, plan, status) changes and reports must show the value as it was at event time.
- You are choosing between Type 1 overwrite, Type 2 history, Type 3 previous-value, or a hybrid per attribute.
- Late-arriving dimension changes or out-of-order updates are corrupting current-row flags.
- A dbt snapshot or MERGE-based loader needs review for idempotency and delete handling.

## When not to use

- Only the current value matters and history has no consumer — Type 1 is cheaper and simpler.
- The source is an append-only event stream with full change capture already; model events, not SCD2 rows.
- You need fact-table grain design first — use data-modeling-star-schema.
- Regulatory erasure must remove history; SCD2 retention conflicts need a governance decision, see pii-masking-governance.

## Required inputs

Ask for these before starting. If an input is missing, say exactly which one and what decision it blocks; do not guess silently.

| Input | What to request | Acceptable form |
|---|---|---|
| Source DDL | Natural key, tracked attributes, updated_at / effective timestamp, delete flag | DDL plus schema.yml uniqueness tests |
| Change semantics | Which attributes are Type 1 vs Type 2; what counts as a change (case, whitespace, NULL transitions) | Attribute-by-attribute table signed off by consumers |
| Sample aggregates | Rows per natural key, change frequency per attribute, late-arrival lag distribution | Aggregates only; no raw personal attributes |
| Load cadence | Batch frequency, lookback window, full vs incremental extract | Schedule and watermark definition |
| Consumer queries | Point-in-time join pattern and current-row access pattern | Example report SQL |

Input hygiene:

- Prefer DDL and schema.yml over screenshots of table previews.
- Sample data means aggregates: counts, distinct keys, null rates, min/max, and distributions.
- Never request raw PII rows; hashed keys and pattern-match rates carry the same evidence.
- Record dialect/engine, time zone, and session settings with every artifact you receive.

## Guardrails

- Never use a far-future sentinel (9999-12-31) in one table and NULL end dates in another; pick one convention and document it everywhere.
- Hash tracked attributes with NULL-safe, type-stable serialization; `CONCAT(a,b)` collides ('ab','c') vs ('a','bc') and drops NULLs in some engines.
- A merge that is not idempotent will duplicate history on every rerun — prove rerun safety before shipping.
- Do not fabricate history before the first observed change; unknown prior state is an inferred/unknown member, labelled as such.
- Hard deletes in source need an explicit policy (expire row vs keep) — silence is a decision to keep forever.
- No raw PII in examples or test fixtures; use synthetic keys and attribute values.
- State assumptions explicitly (grain, time zone, status inclusion) at the top of every deliverable.
- No production writes, deletes, or backfills without explicit approval naming the exact objects.
- Label every claim as verified (query output seen), inferred, or assumed.

## Workflow

### 1. Classify attributes per type

List every attribute as Type 1 (overwrite), Type 2 (history), or ignored. Mixed types in one table are fine; undocumented mixing is not.

- Exit criterion: step 1 output is written down and checkable by a reviewer without re-running your reasoning.

### 2. Fix keys and dating convention

Natural key, surrogate key (hash of natural key + effective start, or sequence), valid_from inclusive, valid_to exclusive, is_current flag derived — never independently maintained.

- Exit criterion: step 2 output is written down and checkable by a reviewer without re-running your reasoning.

### 3. Define change detection

Compare a hash of tracked attributes, normalized for case/trim/NULL per the signed-off semantics. Timestamp-only detection misses backdated corrections.

- Exit criterion: step 3 output is written down and checkable by a reviewer without re-running your reasoning.

### 4. Handle late and out-of-order changes

A change effective before the current row start must splice history: close the predecessor, insert the new slice, re-open the successor. Decide the maximum lateness you will splice vs reject to quarantine.

- Exit criterion: step 4 output is written down and checkable by a reviewer without re-running your reasoning.

### 5. Write the idempotent merge

Close changed current rows and insert new versions in one transaction/merge; rerunning the same batch must change zero rows.

- Exit criterion: step 5 output is written down and checkable by a reviewer without re-running your reasoning.

### 6. Handle deletes and reappears

Expire rows for source deletes if policy says so; a reappearing key opens a fresh version, it does not resurrect the expired row.

- Exit criterion: step 6 output is written down and checkable by a reviewer without re-running your reasoning.

### 7. Publish access patterns

Provide a current view and document the point-in-time join; consumers hand-rolling `is_current` filters on facts are a defect source.

- Exit criterion: step 7 output is written down and checkable by a reviewer without re-running your reasoning.

### 8. Backfill honestly

Initial load creates one version per key from first observation; do not invent earlier versions from current values.

- Exit criterion: step 8 output is written down and checkable by a reviewer without re-running your reasoning.

Reference implementation (adapt names, types, and dialect; keep the semantics):

```sql
-- SCD2 merge (Snowflake-style MERGE; adapt hash function per engine)
-- Stage: one row per natural key, already de-duplicated to latest change.
MERGE INTO dim_customer AS tgt
USING (
    SELECT customer_id, segment, territory,
           SHA2(CONCAT_WS('|', COALESCE(segment,'~NULL~'),
                               COALESCE(territory,'~NULL~')), 256) AS attr_hash,
           effective_at
    FROM stg_customer_changes
) AS src
ON tgt.customer_id = src.customer_id AND tgt.is_current
WHEN MATCHED AND tgt.attr_hash <> src.attr_hash THEN
    UPDATE SET tgt.valid_to = src.effective_at, tgt.is_current = FALSE
WHEN NOT MATCHED THEN
    INSERT (customer_sk, customer_id, segment, territory, attr_hash,
            valid_from, valid_to, is_current)
    VALUES (SHA2(src.customer_id || '|' || src.effective_at::VARCHAR, 256),
            src.customer_id, src.segment, src.territory, src.attr_hash,
            src.effective_at, NULL, TRUE);
-- NOTE: the INSERT branch above only fires for brand-new keys.
-- Changed keys need a second INSERT of the new version in the same
-- transaction (or a UNION-based two-step merge). Never ship step 1 alone:
-- it closes history without opening the successor.
```

## Decision table

| Situation | Likely cause / reading | Action |
|---|---|---|
| Attribute used for restated reporting | History must not change past reports | Type 2 with point-in-time join |
| Attribute is a correction of a typo | Past reports should show corrected value | Type 1 overwrite, logged |
| Changes arrive late by days | Splicing required | Rebuild affected key's timeline from change log |
| Source sends full snapshot daily | Diff snapshot vs current rows | Hash-compare; expire missing keys per delete policy |
| High churn, tiny attribute set | Row explosion risk | Track only report-relevant attributes; consider event table |
| Consumers only need current | History unused | Type 1 + separate audit log |

## Verification and parity

Run these and attach output (aggregates only) to the change. A change without verification output is a hypothesis.

- Exactly one is_current row per natural key: group-by having count <> 1 returns empty.
- No overlapping validity ranges per key and no gaps unless delete-expired (documented).
- Idempotency: run the same batch twice; row count and hashes unchanged after run two.
- Point-in-time join test: pick a key with 3 versions; events in each window resolve to the expected version.
- Late-arrival splice test on synthetic data before enabling in production.
- Fact FK resolution rate: percentage of fact rows matching a dimension version; orphans routed to unknown member and counted.
- Re-run verification after any fix; partial re-checks hide regressions.
- Compare before/after on the same frozen window with the same filters and time zone.

## Failure branches

- **Two current rows after a rerun.** Merge not idempotent or stage had duplicate keys; de-duplicate stage by natural key with deterministic tie-breaker, then repair by closing the earlier valid_from.
- **History gap after a change.** Close-without-insert shipped; add successor insert in same transaction and backfill the gap from the change log.
- **Hash changes every load.** Unstable serialization (float formatting, time zone, trailing spaces); normalize before hashing and re-baseline hashes in one controlled reload.
- **Backdated change ignored.** Watermark filtered it out; widen lookback or process by effective date with splice logic.
- **Fact joins double-count.** Join used natural key without date range; enforce point-in-time predicate or surrogate key stamped at load.
- **Evidence contradicts the plan.** Stop, report the contradiction with numbers, and re-plan; do not force the original approach.

## Example: good vs bad

Good:

```sql
-- Point-in-time join: event date inside [valid_from, valid_to)
SELECT f.order_id, d.segment
FROM fact_orders f
JOIN dim_customer d
  ON d.customer_id = f.customer_id
 AND f.order_date >= d.valid_from
 AND (d.valid_to IS NULL OR f.order_date < d.valid_to);
```

Bad:

```sql
-- Current-row join rewrites history: last year's orders
-- suddenly report under today's segment.
SELECT f.order_id, d.segment
FROM fact_orders f
JOIN dim_customer d
  ON d.customer_id = f.customer_id AND d.is_current;
```

Why it matters: the good version states grain/semantics explicitly, fails loudly on bad input, and can be verified with aggregates. The bad version hides assumptions, passes silently on broken data, or changes meaning without a trace.

## Eval prompts

A correct response to each prompt names assumptions, uses only aggregates (no raw PII), gives exact SQL/SodaCL, and ends with verification steps.

1. Design SCD2 for dim_product where category and price band are Type 2 but name corrections are Type 1. Give DDL, merge SQL, and rerun-safety proof.
2. Our dbt snapshot produced two current rows for 400 customers after a backfill. Diagnose likely causes and give repair SQL plus prevention.
3. A territory change effective 10 days ago just arrived. Show how to splice it into existing history without breaking fact joins.
