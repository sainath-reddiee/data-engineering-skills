---
name: snowflake-cost-audit
description: "Audit Snowflake spend by warehouse, user, query and service. Use when credits spike, a bill needs explaining, idle warehouses are suspected, or finance asks who drove cost."
category: snowflake-cost
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: snowflake-cost
related_guide: "DataEngineer Hub: Snowflake cost optimisation and credit management"
---

# Snowflake Cost Audit

## When to use

- Monthly/weekly credit bill jumped and nobody can name the driver.
- Finance or a client asks for cost split by team, warehouse, or workload.
- A warehouse looks always-on, oversized, or busy outside business hours.
- Before a resize, auto-suspend change, or resource-monitor rollout, to get a baseline.
- After a migration, to prove (or disprove) the promised saving with numbers.

## When not to use

- A single query is slow — use snowflake-query-optimization; cost audit finds *where* money goes, not why one plan is bad.
- You need a recurring scheduled report, not a one-off investigation — use snowflake-account-usage-report.
- Sizing one warehouse from first principles — use snowflake-warehouse-sizing after this audit identifies candidates.
- Real-time alerting: ACCOUNT_USAGE lags (up to ~45 min for query history, hours for some views); it cannot page you.

## Required inputs

- Audit window (default: last 30 complete days, plus prior 30 for comparison).
- Credit price actually paid (contract rate, not list) and currency; state it in the report.
- Warehouse → team/workload mapping, if one exists; if not, say attribution is by warehouse/user only.
- Known events in window: backfills, migrations, incidents, month-end jobs.
- Read access to `SNOWFLAKE.ACCOUNT_USAGE` (ACCOUNTADMIN or granted IMPORTED PRIVILEGES on SNOWFLAKE database).

## Guardrails (read-only/non-prod first, no credentials)

- Read-only: every query here is a SELECT on ACCOUNT_USAGE / INFORMATION_SCHEMA. No ALTER WAREHOUSE in the audit itself.
- Never paste passwords, keys, or connection strings into prompts, files, or tickets. Use the user's existing session/role.
- ACCOUNT_USAGE is account-wide: do not export raw QUERY_TEXT with literals to shared docs; aggregate or redact first.
- State data latency and window in every output so nobody treats a partial day as final.
- Any remediation (resize, suspend, drop) is a separate change needing explicit owner approval — list it, do not run it.

## Workflow (exact SQL/commands)

1. Confirm scope and clock. Record timezone; ACCOUNT_USAGE timestamps are UTC-ish local account time — convert explicitly.

```sql
SELECT CURRENT_ACCOUNT(), CURRENT_REGION(), CURRENT_TIMESTAMP();
SHOW PARAMETERS LIKE 'TIMEZONE' IN ACCOUNT;
```

2. Total credits by day, split compute vs cloud services. Cloud services above ~10% of daily compute signals many small queries / metadata churn.

```sql
SELECT DATE_TRUNC('day', start_time) AS day,
       SUM(credits_used_compute)        AS compute_credits,
       SUM(credits_used_cloud_services) AS cloud_svc_credits,
       SUM(credits_used)                AS total_credits
FROM SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY
WHERE start_time >= DATEADD(day, -30, CURRENT_DATE())
GROUP BY 1 ORDER BY 1;
```

3. Rank warehouses; compute idle share. Idle = credits burned while no query ran is approximated by metering hours vs query execution hours.

```sql
SELECT warehouse_name,
       SUM(credits_used) AS credits,
       COUNT(*) AS metering_hours
FROM SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY
WHERE start_time >= DATEADD(day, -30, CURRENT_DATE())
GROUP BY 1 ORDER BY 2 DESC;
```

```sql
SELECT warehouse_name,
       COUNT(*) AS queries,
       SUM(total_elapsed_time)/1000/3600 AS query_hours,
       SUM(bytes_scanned)/POWER(1024,3) AS gb_scanned,
       SUM(CASE WHEN queued_overload_time > 0 THEN 1 ELSE 0 END) AS queued_queries
FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
WHERE start_time >= DATEADD(day, -30, CURRENT_DATE())
  AND warehouse_name IS NOT NULL
GROUP BY 1 ORDER BY 3 DESC;
```

4. Attribute to users/roles and find repeat offenders (same query hash, high frequency).

```sql
SELECT user_name, role_name, warehouse_name,
       COUNT(*) AS queries,
       SUM(total_elapsed_time)/1000 AS elapsed_sec,
       SUM(bytes_scanned)/POWER(1024,3) AS gb_scanned
FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
WHERE start_time >= DATEADD(day, -30, CURRENT_DATE())
GROUP BY 1,2,3 ORDER BY 5 DESC LIMIT 50;
```

```sql
SELECT query_parameterized_hash,
       COUNT(*) AS runs,
       AVG(total_elapsed_time)/1000 AS avg_sec,
       SUM(bytes_scanned)/POWER(1024,3) AS gb_scanned,
       MIN(query_text) AS sample_text
FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
WHERE start_time >= DATEADD(day, -30, CURRENT_DATE())
GROUP BY 1 ORDER BY 2 DESC LIMIT 30;
```

5. Check warehouse config: size, auto-suspend, auto-resume, multi-cluster, resource monitor.

```sql
SHOW WAREHOUSES;
-- For each suspect: record size, auto_suspend (seconds), min/max cluster count, scaling policy.
```

6. Non-warehouse cost: storage, serverless (Snowpipe, tasks, clustering, search optimization), Cortex/AI, data transfer.

```sql
SELECT DATE_TRUNC('day', usage_date) AS day,
       SUM(storage_bytes)/POWER(1024,4)   AS db_tb,
       SUM(stage_bytes)/POWER(1024,4)     AS stage_tb,
       SUM(failsafe_bytes)/POWER(1024,4)  AS failsafe_tb
FROM SNOWFLAKE.ACCOUNT_USAGE.STORAGE_USAGE
WHERE usage_date >= DATEADD(day, -30, CURRENT_DATE())
GROUP BY 1 ORDER BY 1;
```

```sql
-- Serverless / other services, where available in your edition:
SELECT service_type, DATE_TRUNC('day', start_time) AS day, SUM(credits_used) AS credits
FROM SNOWFLAKE.ACCOUNT_USAGE.METERING_HISTORY
WHERE start_time >= DATEADD(day, -30, CURRENT_DATE())
GROUP BY 1,2 ORDER BY 2,3 DESC;
```

7. Convert credits to money only with the contracted rate, and show both: `credits × rate`. Separate guaranteed compute from cloud-services credits (billed only above the 10% daily adjustment — verify on invoice, do not assume).

8. Write findings as ranked actions with estimated saving and risk: e.g. "WH_XL idle 14h/day at auto_suspend=3600 → set 60s, est. N credits/mo, risk: resume latency ~seconds".

9. Segment the finding before recommending anything:
   - Fixed burn: warehouses running regardless of load (idle, oversized, always-on clusters).
   - Variable burn: credits that scale with queries/data — attack via query optimisation, not suspension.
   - Growth burn: new workload or data volume — legitimate until proven otherwise; compare credits per GB scanned / per 1k queries week over week.
   - One-off burn: backfill, migration, incident reruns — exclude from run-rate, but name it so finance does not annualise it.

10. Sanity arithmetic to include in the report:
   - Credits/day × contracted rate × days = window cost; show the multiplication.
   - Top-3 warehouses as % of total; top-10 query hashes as % of elapsed time.
   - Idle estimate stated as a range with assumptions, never a false-precision single number.
   - Cloud-services credits shown gross and after the daily 10% adjustment, labelled as invoice-dependent.

11. Deliverable shape (one page plus appendix):
   - Headline: total credits, cost, change vs prior window, top driver in one sentence.
   - Table: warehouse, credits, % total, idle signal, proposed action, est. saving, owner, risk.
   - Appendix: exact SQL run, window, timezone, rate used, latency caveat, invoice reconciliation variance.
   - Explicit non-actions: what you deliberately did not change and why.

## Decision table

| Signal | Likely cause | First action | Risk if wrong |
|---|---|---|---|
| Credits up, query count flat | Bigger warehouse or longer runs | Compare size history + top query hashes | Cutting size slows month-end |
| Metering hours >> query hours | Idle burn, long auto-suspend | Lower AUTO_SUSPEND to 60–300s | Frequent resume, cache loss |
| Cloud services >10% compute | Chatty BI / metadata queries | Cache, reduce polling, batch | Stale dashboards |
| One user = 40% elapsed | Unbounded scans, no filter | Query optimisation + guardrails | Blocking legit analysis |
| Storage/failsafe growing | Time Travel retention, dropped tables held | Review DATA_RETENTION_TIME_IN_DAYS | Shorter recovery window |
| Weekend/night burn | Tasks/backfills left running | Schedule review, resource monitors | Breaking SLA jobs |

## Verification and parity

- Reconcile audit total credits vs the actual invoice / Snowsight Cost Management for the same window; explain any gap (latency, cloud-services adjustment, other accounts/org billing).
- Cross-check top warehouse in UI (Admin → Cost Management) against step 3 output.
- After an approved change, re-run steps 2–3 for 7 days and compare like-for-like weekdays; do not claim saving from one quiet day.
- Parity: same window, same timezone, same credit rate in before/after numbers.

## Failure branches

- `ACCOUNT_USAGE` access denied → ask ACCOUNTADMIN for IMPORTED PRIVILEGES; do not ask user to share admin credentials.
- Numbers don't match invoice → check org-level billing, other accounts, marketplace/AI charges, and window timezone before concluding error.
- QUERY_HISTORY empty for recent hours → latency; wait or use INFORMATION_SCHEMA.QUERY_HISTORY for last 7 days (per-warehouse functions) and label it partial.
- No warehouse→team mapping → report by warehouse/user only and flag attribution as approximate; never invent team splits.

## Example (good vs bad)

Good: "WH_ANALYTICS (Large) burned 1,240 credits in 30d; query hours 96 vs metering 410h; auto_suspend=1800. Setting 120s est. saves ~700 credits/mo at $X = $Y. Owner approval needed; resume adds seconds."

Bad: "Snowflake is expensive, downgrade everything to X-Small and turn off auto-resume." — no window, no rate, no idle evidence, breaks SLAs blind.

## Eval prompts

1. "Our Snowflake bill doubled last month. Audit where credits went by warehouse and user, with the SQL you'd run."
2. "Finance wants cost per team but we have one shared warehouse. What can you attribute honestly and what can't you?"
3. "WH_ETL runs all night with no queries. Prove idle burn from ACCOUNT_USAGE and estimate the saving from auto-suspend 60s."
