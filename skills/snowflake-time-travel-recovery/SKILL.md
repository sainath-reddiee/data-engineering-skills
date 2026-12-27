---
name: snowflake-time-travel-recovery
description: "Recover Snowflake data with Time Travel, UNDROP and cloning after bad loads or deletes. Use when rows were deleted/overwritten, a table was dropped, or you must query data as of a past time."
category: snowflake-governance
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: snowflake-time-travel-cost
related_guide: "DataEngineer Hub: Snowflake Time Travel, UNDROP and zero-copy cloning"
---

# Snowflake Time Travel Recovery

## When to use

- Bad load, accidental DELETE/UPDATE, or MERGE corrupted a table and you know roughly when.
- Table/schema/database was dropped and must come back.
- Audit question: "what did this table look like at month-end / before the incident?"
- Safe experimentation: clone prod table, test destructive change on clone.

## When not to use

- Data never landed (source failure) — Time Travel can't invent rows; fix ingestion/backfill.
- Retention window already passed and Fail-safe is the only hope — that's a Snowflake Support request, not SQL; set expectations.
- Point-in-time across many tables with transactional consistency needs — plan carefully; per-table AT timestamps can straddle a multi-table transaction.

## Required inputs

- Object name, incident time (timezone!), and offending query ID if known.
- Retention setting on the object/account and edition (Standard: 1 day; Enterprise+: up to 90 days configurable).
- Recovery target: restore in place, restore to new table, or extract affected rows only.
- Approval owner for prod restore — overwriting current data is destructive to anything loaded since.

## Guardrails (read-only/non-prod first, no credentials)

- First move is read-only: query AT/BEFORE and clone to a recovery table. Never restore in place as step one.
- No credentials in prompts/tickets; recovery runs under the user's governed role.
- In-place restore (CREATE OR REPLACE ... CLONE AT) needs explicit approval, a snapshot clone of current state first, and a note of what post-incident loads will be lost/replayed.
- UNDROP can collide with a recreated object of same name — rename current object first, with approval.

## Workflow (exact SQL/commands)

1. Find the incident precisely in query history.

```sql
SELECT query_id, user_name, start_time, end_time, rows_produced,
       query_text
FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
WHERE start_time >= DATEADD(hour, -6, CURRENT_TIMESTAMP())
  AND (query_text ILIKE '%<table>%' )
  AND query_type IN ('DELETE','UPDATE','MERGE','DROP','TRUNCATE_TABLE','CREATE_TABLE_AS_SELECT')
ORDER BY start_time;
```

2. Check retention available.

```sql
SHOW TABLES LIKE '<table>' IN SCHEMA <db>.<schema>;
-- retention_time column = days of Time Travel for this table.
SHOW PARAMETERS LIKE 'DATA_RETENTION_TIME_IN_DAYS' IN ACCOUNT;
```

3. Query the past read-only. Prefer BEFORE STATEMENT with the bad query ID — exact, timezone-proof.

```sql
-- As of just before the bad statement:
SELECT COUNT(*) FROM <db>.<schema>.<table>
  BEFORE (STATEMENT => '<bad_query_id>');

-- Or timestamp / offset forms:
SELECT * FROM <db>.<schema>.<table>
  AT (TIMESTAMP => '2026-12-27 10:15:00'::TIMESTAMP_TZ) LIMIT 100;
SELECT COUNT(*) FROM <db>.<schema>.<table>
  AT (OFFSET => -3600);  -- one hour ago, seconds
```

4. Diff past vs present to scope damage.

```sql
SELECT COUNT(*) AS missing_rows FROM (
  SELECT <key> FROM <table> BEFORE (STATEMENT => '<bad_query_id>')
  EXCEPT
  SELECT <key> FROM <table>
);
```

5. Clone the good state to a recovery table (zero-copy, instant, safe).

```sql
CREATE TABLE <db>.<schema>.<table>_recovery_20261227
  CLONE <db>.<schema>.<table>
  BEFORE (STATEMENT => '<bad_query_id>');
```

6. Choose restore strategy:
   - Rows only: INSERT/MERGE missing/changed rows from recovery table (least blast radius).
   - Whole table: swap names after cloning current state for safety.

```sql
-- PROPOSAL — approval required, destructive to post-incident changes:
-- CREATE TABLE <table>_pre_restore CLONE <table>;
-- ALTER TABLE <table> SWAP WITH <table>_recovery_20261227;
-- Then replay legitimate loads that happened after incident time.
```

SWAP is atomic and keeps both versions — prefer it over DROP + recreate.

7. Dropped object recovery.

```sql
-- Check it exists in dropped state, then (approval required):
-- UNDROP TABLE <db>.<schema>.<table>;
-- UNDROP SCHEMA <db>.<schema>;
-- UNDROP DATABASE <db>;
```

If a new table with same name was created after drop, rename it first, then UNDROP, then reconcile.

8. Retention tuning after incident: critical tables get longer retention deliberately, weighed against storage cost (Time Travel storage is billed; churny huge tables get expensive).

```sql
-- PROPOSAL — approval required:
-- ALTER TABLE <critical_table> SET DATA_RETENTION_TIME_IN_DAYS = 30;
-- ALTER TABLE <staging_table> SET DATA_RETENTION_TIME_IN_DAYS = 1;
```

9. Clone for dev/test instead of copying: `CREATE DATABASE dev CLONE prod;` — zero-copy until modified; still govern PII in clones like prod.

10. Prevention checklist to close the incident:
    - Retention tiered by criticality; staging short, curated/financial long, documented per schema.
    - Destructive DML in prod via reviewed scripts/tickets, with pre-check SELECT counts in the same session.
    - Clone-before-change for risky migrations: zero-copy clone is cheap insurance until divergence.
    - dbt/Airflow prod roles cannot DROP curated schemas; deploy role separation limits blast radius.

11. Cost awareness:
    - Time Travel storage bills for changed/dropped data retained; high-churn tables with 90-day retention can dwarf active storage.
    - Check TABLE_STORAGE_METRICS time_travel_bytes + failsafe_bytes monthly (see account-usage report).
    - Dropping recovery clones promptly after sign-off stops further retention accrual on diverged data.

12. Incident write-up fields:
    - Timeline with timezone, bad query ID, rows affected, recovery method, verification totals.
    - Data loss statement: none / explicit list, signed by owner.
    - Follow-ups: retention change, guardrail, alert — each with owner and date.
    - What Time Travel could not do here (if anything) and the backup/export gap it reveals.

## Decision table

| Situation | Move | Risk |
|---|---|---|
| Bad DELETE, known query ID | Clone BEFORE STATEMENT, re-insert rows | Duplicate if some rows reloaded |
| Table dropped < retention | UNDROP | Name collision with recreation |
| Whole table corrupted | Clone current, SWAP with recovery | Losing post-incident loads |
| Audit as-of month-end | AT TIMESTAMP read-only / clone | Timezone confusion |
| Retention expired | Fail-safe via Support (7 days, Enterprise) | Slow, not guaranteed self-serve |
| Test destructive migration | Clone, test on clone | Clone PII governance |
| Storage bill from retention | Tier retention by table criticality | Shorter recovery window |

## Verification and parity

- Recovery table row count / key checksum vs expected pre-incident numbers (control totals, source manifest).
- After restore: uniqueness of keys, no duplicates from re-insert, downstream models rerun/reconciled.
- Confirm legitimate post-incident data was replayed or explicitly accepted as lost, in writing.
- Keep `_pre_restore` clone until owner signs off, then drop with approval (dropping starts its own retention clock).

## Failure branches

- "Object does not exist / not within retention" → check exact name/schema, retention days, edition; escalate Fail-safe via Support quickly (clock runs).
- AT timestamp returns wrong state → timezone mismatch; switch to BEFORE STATEMENT with query ID.
- UNDROP name conflict → rename current object (approval), UNDROP, reconcile both.
- Recovery clone huge storage surprise → clones are zero-copy until divergence; heavy updates on either side materialise storage — monitor.

## Example (good vs bad)

Good: "Bad MERGE qid … at 10:15 deleted 84k rows. Cloned BEFORE STATEMENT to recovery table, re-inserted 84k missing keys, counts match control total, post-incident loads untouched."

Bad: "CREATE OR REPLACE TABLE prod.orders CLONE orders AT (OFFSET => -86400)" guessed offset, no snapshot, wiped a day of good loads.

## Eval prompts

1. "A DELETE removed last month's orders an hour ago. Recover only those rows, step by step with SQL."
2. "Table dropped yesterday, someone recreated it empty. How do you UNDROP safely?"
3. "Enterprise retention is 90 days everywhere and storage is ballooning. Propose tiered retention with trade-offs."
