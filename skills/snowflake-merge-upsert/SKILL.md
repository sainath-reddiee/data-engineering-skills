---
name: snowflake-merge-upsert
description: "Write correct Snowflake MERGE upserts and SCD handling without duplicates. Use when merging staging into a target, deduplicating source rows, or fixing MERGE duplicate-match errors."
category: snowflake-ingestion
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: snowflake-merge
related_guide: "DataEngineer Hub: Snowflake MERGE, upsert and SCD Type 2 patterns"
---

# Snowflake MERGE Upsert

## When to use

- Applying staging/CDC changes into a target table (insert new, update changed, optionally delete).
- dbt incremental merge strategy needs debugging or hand-rolled equivalent.
- MERGE fails with "duplicate row detected during DML action" or silently duplicates.
- SCD Type 1 overwrite or Type 2 history merge from a staging batch.

## When not to use

- Full refresh is cheaper/simpler (small table, full snapshot daily) — CTAS/INSERT OVERWRITE with atomic swap beats MERGE complexity.
- Append-only events with no updates — plain INSERT with dedupe key check.
- Source grain is undefined — stop and define the business key first; MERGE on a fuzzy key corrupts quietly.

## Required inputs

- Business key columns and proof they're unique in target.
- Source batch: grain, duplicates possible?, ordering column for latest-wins (updated_at, sequence).
- Update semantics: which columns overwrite, which never change (created_at), delete handling.
- Expected row counts: inserts/updates/deletes for verification.

## Guardrails (read-only/non-prod first, no credentials)

- Develop against cloned/dev tables; MERGE is DML — prod run needs explicit approval and a Time Travel/rollback note (query ID, timestamp).
- No credentials in SQL/prompts; use existing role with least-privilege grants.
- Always dedupe source before MERGE; never rely on MERGE to pick a winner among duplicates.
- Wrap multi-step SCD2 (close old + insert new) in a transaction so a failure doesn't leave half-closed history.

## Workflow (exact SQL/commands)

1. Prove key uniqueness both sides.

```sql
SELECT <key>, COUNT(*) c FROM target GROUP BY 1 HAVING c > 1 LIMIT 20;
SELECT <key>, COUNT(*) c FROM staging GROUP BY 1 HAVING c > 1 LIMIT 20;
```

2. Dedupe staging to latest row per key (deterministic tiebreak).

```sql
CREATE OR REPLACE TEMPORARY TABLE staging_dedup AS
SELECT * FROM staging
QUALIFY ROW_NUMBER() OVER (
  PARTITION BY <key>
  ORDER BY updated_at DESC, _loaded_at DESC, _file_name DESC
) = 1;
```

QUALIFY is Snowflake-native; tiebreak beyond updated_at matters when timestamps collide.

3. Basic upsert (SCD1). Only update when something actually changed — avoids rewriting unchanged rows and bloating Time Travel/storage.

```sql
MERGE INTO target t
USING staging_dedup s
  ON t.<key> = s.<key>
WHEN MATCHED AND (
       t.col_a IS DISTINCT FROM s.col_a
    OR t.col_b IS DISTINCT FROM s.col_b
    OR t.amount IS DISTINCT FROM s.amount
  ) THEN UPDATE SET
    t.col_a = s.col_a,
    t.col_b = s.col_b,
    t.amount = s.amount,
    t.updated_at = s.updated_at
WHEN NOT MATCHED THEN INSERT (<key>, col_a, col_b, amount, created_at, updated_at)
  VALUES (s.<key>, s.col_a, s.col_b, s.amount, s.updated_at, s.updated_at);
```

`IS DISTINCT FROM` handles NULL transitions correctly; `<>` would miss NULL→value changes.

4. Deletes: only if source is authoritative snapshot or carries delete flags. Prefer soft-delete flag over physical DELETE for auditability.

```sql
-- With delete flag in staging:
-- WHEN MATCHED AND s.is_deleted THEN UPDATE SET t.is_deleted = TRUE, t.deleted_at = s.updated_at
-- Snapshot anti-join delete (approval required; destructive):
-- WHEN NOT MATCHED BY SOURCE THEN DELETE
```

`WHEN NOT MATCHED BY SOURCE` against a partial batch deletes the world — guard with batch completeness check first.

5. SCD Type 2 two-step in one transaction.

```sql
BEGIN;
-- Step 1: close changed current rows
MERGE INTO dim_customer t
USING staging_dedup s
  ON t.customer_id = s.customer_id AND t.is_current
WHEN MATCHED AND (t.segment IS DISTINCT FROM s.segment OR t.city IS DISTINCT FROM s.city)
  THEN UPDATE SET t.valid_to = s.effective_from, t.is_current = FALSE;
-- Step 2: insert new versions (changed + brand-new)
INSERT INTO dim_customer (customer_id, segment, city, valid_from, valid_to, is_current)
SELECT s.customer_id, s.segment, s.city, s.effective_from, NULL, TRUE
FROM staging_dedup s
LEFT JOIN dim_customer t
  ON t.customer_id = s.customer_id AND t.is_current
WHERE t.customer_id IS NULL;
COMMIT;
```

Check effective-date semantics with the business: source updated_at vs load date changes history meaning.

6. Large targets: help pruning — include partition/cluster column in ON clause where possible (e.g. date bucket), and merge in batches by key range/date if a single MERGE spills.

7. Capture result counts from MERGE output (rows inserted/updated/deleted) and log batch ID, source file, counts to a control table.

8. Batch control and restartability:
    - Record batch_id, source files, staging row count, deduped count, merge inserted/updated/deleted, start/end, query ID in a control table.
    - If MERGE fails mid-run, transaction rollback leaves target untouched; fix staging and rerun whole batch — do not hand-patch partial state.
    - Late-arriving older updates: guard with `AND s.updated_at > t.updated_at` in WHEN MATCHED so stale batches cannot overwrite newer data.

9. Performance notes for large merges:
    - Cluster/partition alignment: include the target's clustering column in the ON condition when the key allows it.
    - Stage only changed keys where possible (stream/CDC feed) instead of merging full snapshots nightly.
    - Watch bytes scanned in QUERY_HISTORY; a merge scanning the whole target for 100 changed rows needs pruning help or a different pattern.
    - Consider INSERT-only + periodic dedupe view for append-heavy, update-rare tables; MERGE is not mandatory.

10. Testing matrix before prod:
    - New key inserts; existing key updates; unchanged key untouched (row version/time unchanged).
    - NULL → value and value → NULL transitions apply.
    - Duplicate keys in staging dedupe to latest; delete flag soft-deletes; rerun is a no-op.
    - SCD2: change closes old + opens new; no-change leaves history untouched; exactly one current row.

11. Hand-over note for the merge job:
    - Key definition, dedupe rule, delete semantics, late-data guard — written where the next engineer will find it.
    - Control-table query to answer "what did last night's merge do?" in one SELECT.
    - Rollback: Time Travel clone point (query ID/timestamp) recorded before first prod run.

## Decision table

| Case | Pattern | Pitfall |
|---|---|---|
| Source has dup keys | Dedupe QUALIFY first | MERGE duplicate-match error |
| NULLs in compared columns | IS DISTINCT FROM | `<>` misses changes |
| Unchanged rows dominate | Change-detection in WHEN MATCHED | Rewriting all = cost + churn |
| Deletes via flag | Soft-delete update | Physical delete loses audit |
| Snapshot source | NOT MATCHED BY SOURCE (guarded) | Partial batch mass-deletes |
| SCD2 history | Close + insert in transaction | Half-closed rows on failure |
| Huge target, small batch | Key in ON + clustering alignment | Full scan per merge |

## Verification and parity

- Counts: target before/after, inserts/updates from MERGE result, staging distinct keys reconciled.
- No duplicate keys after: rerun step 1 uniqueness check on target.
- SCD2: exactly one `is_current` per key; no overlapping validity ranges.

```sql
SELECT customer_id, COUNT(*) c FROM dim_customer WHERE is_current GROUP BY 1 HAVING c <> 1;
```

- Idempotency: rerunning same batch changes 0 rows (change-detection proves it).
- Spot-check 5 keys end-to-end staging → target.

## Failure branches

- Duplicate row detected during DML → source or target key not unique; dedupe/fix grain, don't add DISTINCT blindly.
- MERGE slow/spilling → target scan not pruning; align ON with clustering, batch by date/key range, check warehouse size.
- Updates not applying → NULL comparison bug or change-detection excluding a column; diff a sample key column by column.
- SCD2 gaps/overlaps → effective dates out of order (late-arriving change); decide reject, insert historical version, or restate — with business sign-off.

## Example (good vs bad)

Good: "Deduped staging 1.20M→1.18M keys, MERGE updated 4,312 changed, inserted 902, rerun changed 0, one current row per customer verified."

Bad: "MERGE ... WHEN MATCHED THEN UPDATE SET ..." on raw staging with duplicate keys and `t.col <> s.col` — errors or missed NULL updates, rewrites everything nightly.

## Eval prompts

1. "MERGE throws duplicate row detected. Diagnose source vs target causes and fix with dedupe SQL."
2. "Write an SCD2 merge for dim_customer from staging, transactional, with verification queries."
3. "Nightly MERGE rewrites 50M unchanged rows. Add change detection and prove idempotency."
