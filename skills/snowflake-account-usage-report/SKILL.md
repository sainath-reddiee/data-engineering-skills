---
name: snowflake-account-usage-report
description: "Build recurring Snowflake ACCOUNT_USAGE reports: credits, queries, storage, users, monitors. Use when creating a weekly/monthly usage dashboard, chargeback, or anomaly alert from usage views."
category: snowflake-cost
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: snowflake-credit-cost
related_guide: "DataEngineer Hub: Snowflake ACCOUNT_USAGE views and cost reporting"
---

# Snowflake ACCOUNT_USAGE Report

## When to use

- Weekly/monthly recurring report: credits by warehouse/team, top queries, storage growth, active users.
- Chargeback/showback to teams or clients with a defensible methodology.
- Anomaly detection: daily credits vs trailing baseline, alert before month-end surprise.
- Governance reporting: dormant users, powerful role grants, failed logins.

## When not to use

- One-off "why did the bill spike" investigation — that's snowflake-cost-audit; this skill productises the recurring version.
- Real-time monitoring/alerting on running queries — ACCOUNT_USAGE latency (45 min–hours) makes it the wrong source; use INFORMATION_SCHEMA / Snowsight live views.
- Invoice-exact finance reconciliation — usage views approximate; invoice/org billing is source of truth for money.

## Required inputs

- Audience and decisions the report drives (budget, chargeback, capacity) — determines granularity.
- Attribution mapping: warehouse/user/role → team/cost centre; tagging/query-tag conventions if used.
- Credit rate, currency, reporting timezone and period (calendar month vs fiscal).
- Delivery: table + BI dashboard, scheduled email, or dbt model — and owner.

## Guardrails (read-only/non-prod first, no credentials)

- Report queries are read-only SELECTs; building report tables/tasks in prod needs approval and least-privilege owner role.
- ACCOUNT_USAGE contains query text and user activity — restrict report access, aggregate before sharing, never publish raw QUERY_TEXT broadly.
- No credentials in scheduled jobs/prompts; use governed service account.
- Label every report with data-as-of timestamp and latency caveat; partial current day must not look final.

## Workflow (exact SQL/commands)

1. Know your views and their latency:
   - `WAREHOUSE_METERING_HISTORY` — credits per warehouse per hour.
   - `QUERY_HISTORY` — per-query elapsed, bytes, user, warehouse, query tag.
   - `STORAGE_USAGE` / `TABLE_STORAGE_METRICS` — storage by day/table.
   - `METERING_HISTORY` — all services incl. serverless/AI.
   - `LOGIN_HISTORY`, `GRANTS_TO_USERS/ROLES` — governance.
   - `TASK_HISTORY`, `COPY_HISTORY`, `PIPE_USAGE_HISTORY` — pipeline health/cost.

2. Daily credits by warehouse (core fact table).

```sql
SELECT DATE_TRUNC('day', start_time) AS day,
       warehouse_name,
       SUM(credits_used_compute) AS compute_credits,
       SUM(credits_used_cloud_services) AS cloud_svc_credits,
       SUM(credits_used) AS total_credits
FROM SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY
WHERE start_time >= DATEADD(day, -90, CURRENT_DATE())
GROUP BY 1,2 ORDER BY 1,2;
```

3. Team attribution: prefer warehouse-per-team; else query tag convention set by dbt/Airflow/BI.

```sql
-- dbt/Airflow set QUERY_TAG = 'team=analytics;model=orders' per session/model.
SELECT DATE_TRUNC('day', start_time) AS day,
       REGEXP_SUBSTR(query_tag, 'team=([^;]+)', 1, 1, 'e', 1) AS team,
       COUNT(*) AS queries,
       SUM(total_elapsed_time)/1000 AS elapsed_sec,
       SUM(bytes_scanned)/POWER(1024,3) AS gb_scanned
FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
WHERE start_time >= DATEADD(day, -30, CURRENT_DATE())
GROUP BY 1,2 ORDER BY 1,3 DESC;
```

Elapsed-time share is an allocation proxy, not credits — say so in chargeback methodology. Warehouse credits are exact; per-query credits are estimated.

4. Top expensive query patterns (parameterised hash groups repeats).

```sql
SELECT query_parameterized_hash,
       COUNT(*) AS runs,
       AVG(total_elapsed_time)/1000 AS avg_sec,
       SUM(bytes_scanned)/POWER(1024,3) AS gb_scanned,
       MAX(warehouse_name) AS warehouse_name,
       MIN(query_text) AS sample_text
FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
WHERE start_time >= DATEADD(day, -7, CURRENT_DATE())
GROUP BY 1 ORDER BY 4 DESC LIMIT 25;
```

Redact literals from sample_text before sharing beyond the data team.

5. Storage growth and top tables incl. Time Travel/failsafe overhead.

```sql
SELECT table_catalog, table_schema, table_name,
       (active_bytes + time_travel_bytes + failsafe_bytes)/POWER(1024,3) AS total_gb,
       active_bytes/POWER(1024,3) AS active_gb,
       time_travel_bytes/POWER(1024,3) AS tt_gb
FROM SNOWFLAKE.ACCOUNT_USAGE.TABLE_STORAGE_METRICS
WHERE deleted = FALSE
ORDER BY total_gb DESC LIMIT 25;
```

6. Anomaly check: today vs trailing 28-day same-weekday median; alert threshold agreed with owner.

```sql
WITH daily AS (
  SELECT DATE_TRUNC('day', start_time) AS day, SUM(credits_used) AS credits
  FROM SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY
  WHERE start_time >= DATEADD(day, -35, CURRENT_DATE())
  GROUP BY 1
)
SELECT day, credits,
       AVG(credits) OVER (ORDER BY day ROWS BETWEEN 28 PRECEDING AND 1 PRECEDING) AS trailing_avg
FROM daily ORDER BY day;
```

7. Materialise as dbt models / scheduled task into a reporting schema with incremental merge by day; keep raw view queries in version control, not in a dashboard's custom SQL only.

8. Budget guardrails alongside reporting: resource monitors per warehouse + account-level alert; report shows quota consumed %.

```sql
SHOW RESOURCE MONITORS;
```

9. Governance section (monthly): dormant users, ACCOUNTADMIN holders, failed logins.

```sql
SELECT user_name, COUNT(*) AS failed_logins
FROM SNOWFLAKE.ACCOUNT_USAGE.LOGIN_HISTORY
WHERE event_timestamp >= DATEADD(day, -30, CURRENT_DATE())
  AND is_success = 'NO'
GROUP BY 1 ORDER BY 2 DESC LIMIT 20;
```

10. Report structure that gets read:
    - Page 1: total credits/cost vs budget and vs prior period, top 3 drivers, anomalies, actions owned.
    - Drill-downs: warehouse, team, top query patterns, storage, serverless/AI split.
    - Methodology footer: attribution basis, latency, rate, unattributed %, invoice variance.
    - Archive monthly snapshots; ACCOUNT_USAGE retention (365 days for many views) is not your finance archive.

11. Query-tag convention to enforce upstream:
    - dbt: query_comment/query_tag with team + model; Airflow: session tag per DAG; BI: tool-level tag per workbook/connection.
    - Validate coverage weekly: % elapsed time with parseable team tag; chase the tools, not individuals.
    - Tags are attribution metadata, never secrets or PII.

12. Operating the report:
    - Named owner, build schedule after latency window (e.g. daily for T-1), freshness alert if stale.
    - Change log for methodology; restate prior months when attribution rules change, or flag break in series.
    - Quarterly review: is anyone acting on this? Kill vanity sections, keep budget/chargeback/anomaly core.

## Decision table

| Report need | Source view | Caveat |
|---|---|---|
| Credits by warehouse/day | WAREHOUSE_METERING_HISTORY | Cloud-svc adjustment on invoice |
| Cost by team | Warehouse mapping or QUERY_TAG | Per-query credits estimated |
| Top query patterns | QUERY_HISTORY hash | Redact query text |
| Storage by table | TABLE_STORAGE_METRICS | TT/failsafe included separately |
| Serverless/AI spend | METERING_HISTORY | Service types evolve |
| Pipeline failures | TASK_HISTORY / COPY_HISTORY | Retention limits |
| Access review | GRANTS_TO_* / LOGIN_HISTORY | Latency hours |

## Verification and parity

- Report total credits for a closed month vs invoice/Snowsight Cost Management: variance explained (cloud-services adjustment, other services, timezone).
- Spot-check one warehouse/day manually in UI against report row.
- Backfill test: rerunning report build for same period yields identical numbers (idempotent merge by day).
- Freshness check: max(day) in report vs expected latency; alert if stale > 24h.

## Failure branches

- Numbers lower than invoice → missing serverless/AI/marketplace, org-level charges, or cloud-services billing rule; reconcile via METERING_HISTORY service split.
- Team attribution mostly NULL → query tags not set by tools; fix at dbt/Airflow/BI config, report unattributed honestly meanwhile.
- Report query slow/expensive → pre-aggregate daily facts incrementally; don't scan 365 days of QUERY_HISTORY per dashboard load.
- Access denied to SNOWFLAKE database → IMPORTED PRIVILEGES grant needed via ACCOUNTADMIN; don't share admin login.

## Example (good vs bad)

Good: "Daily fact by warehouse, team via query_tag (94% attributed, 6% shown unattributed), credits exact at warehouse level, per-query shown as elapsed proxy, data-as-of + latency labelled, month total within 1.2% of invoice with variance note."

Bad: "Dashboard scans QUERY_HISTORY live, allocates credits by query count, publishes raw SQL with literals to whole company, current partial day shown as final."

## Eval prompts

1. "Build a monthly chargeback report by team from ACCOUNT_USAGE. Methodology, SQL, and honest caveats?"
2. "Report credits don't match the invoice. Reconcile: which views and adjustments do you check?"
3. "Add anomaly alerting on daily credits with trailing baseline. Threshold design and false-positive control?"
