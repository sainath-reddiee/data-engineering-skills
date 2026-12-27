---
name: snowflake-warehouse-sizing
description: "Right-size a Snowflake warehouse and set auto-suspend, multi-cluster and monitors. Use when queries queue, spill, run idle, or a warehouse size choice needs evidence not guesswork."
category: snowflake-cost
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: snowflake-sizer
related_guide: "DataEngineer Hub: Snowflake virtual warehouse sizing and auto-suspend"
---

# Snowflake Warehouse Sizing

## When to use

- Queries queue behind each other (concurrency) or spill (memory) on current size.
- Warehouse burns credits idle; auto-suspend/resume settings are unknown or absurd (e.g. 3600s).
- New workload (dbt, BI, ad-hoc, Cortex) needs its own warehouse and a defensible starting size.
- Separating workloads so a heavy ELT job stops starving dashboards.

## When not to use

- One bad query plan — optimise the query first (snowflake-query-optimization); sizing up a broken join just pays more per mistake.
- Account-wide spend unknown — run snowflake-cost-audit to pick which warehouse to size.
- You need serverless task/pipe sizing — those bill differently; this skill is virtual warehouses.

## Required inputs

- Workload type: ELT batch, BI concurrency, ad-hoc, streaming-ish micro-batch; peak concurrency and SLA.
- Last 14–30 days QUERY_HISTORY for the warehouse: elapsed, queued, spill, bytes scanned.
- Current config: size, auto_suspend, auto_resume, min/max clusters, scaling policy, resource monitor.
- Credit rate and monthly budget ceiling for this workload, if any.

## Guardrails (read-only/non-prod first, no credentials)

- Measure read-only first; resize in dev/clone or off-peak with explicit owner approval — resizing restarts the warehouse and drops local cache.
- Never share credentials to "just try ACCOUNTADMIN"; sizing needs ALTER WAREHOUSE privilege granted properly.
- State the credit math: each size step doubles credits/hour (XS=1, S=2, M=4, L=8, XL=16...). A resize is a budget decision, not a tweak.
- Resource monitors that suspend can break SLAs; propose notify-first thresholds before suspend actions.

## Workflow (exact SQL/commands)

1. Current config and credit rate table.

```sql
SHOW WAREHOUSES LIKE '<warehouse>';
-- Record: size, auto_suspend, auto_resume, min_cluster_count, max_cluster_count,
-- scaling_policy, resource_monitor, owner.
```

2. Demand profile: concurrency and queueing by hour.

```sql
SELECT DATE_TRUNC('hour', start_time) AS hr,
       COUNT(*) AS queries,
       AVG(total_elapsed_time)/1000 AS avg_sec,
       SUM(CASE WHEN queued_overload_time > 0 THEN 1 ELSE 0 END) AS queued,
       SUM(queued_overload_time)/1000 AS queued_sec_total,
       SUM(bytes_spilled_to_remote_storage)/POWER(1024,3) AS spill_gb
FROM SNOWFLAKE.ACCOUNT_USAGE.QUERY_HISTORY
WHERE warehouse_name = '<warehouse>'
  AND start_time >= DATEADD(day, -14, CURRENT_DATE())
GROUP BY 1 ORDER BY 1;
```

3. Classify the bottleneck before touching size:
   - Queued overload high, individual queries fast → concurrency → multi-cluster (scale out), not bigger size.
   - Spill to remote + long single queries → memory/parallelism → scale up one step, after query rewrite check.
   - Neither, but credits high → idle burn → auto-suspend.
   - Compilation/queue provisioning delays → too many tiny queries; batch/cache, sizing won't fix.

4. Idle analysis: metering hours vs active query span.

```sql
SELECT DATE_TRUNC('day', start_time) AS day, SUM(credits_used) AS credits
FROM SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY
WHERE warehouse_name = '<warehouse>'
  AND start_time >= DATEADD(day, -14, CURRENT_DATE())
GROUP BY 1 ORDER BY 1;
```

Compare against query count/hours from step 2. Long gaps with credits = suspend too slow.

5. Benchmark candidate sizes honestly: run representative query set on XS/S/M (dev warehouse), record seconds and credits = credits_per_hour × hours. Bigger is only cheaper if runtime drops proportionally more than the rate doubles — often it doesn't for small queries.

```sql
-- In dev only, with approval:
-- ALTER WAREHOUSE <dev_wh> SET WAREHOUSE_SIZE = 'MEDIUM';
-- Run workload, capture LAST_QUERY_ID(), compare elapsed + bytes scanned.
```

6. Set lifecycle settings (proposal first, apply only with approval):

```sql
-- PROPOSAL — requires explicit owner approval before running in prod:
-- ALTER WAREHOUSE <warehouse> SET
--   AUTO_SUSPEND = 60            -- BI/ad-hoc: 60-300; batch gaps: match job cadence
--   AUTO_RESUME = TRUE
--   MIN_CLUSTER_COUNT = 1
--   MAX_CLUSTER_COUNT = 3        -- only if queueing proven; each cluster bills separately
--   SCALING_POLICY = 'STANDARD'; -- ECONOMY waits longer before adding clusters
```

7. Add a resource monitor as guardrail, notify before suspend:

```sql
-- PROPOSAL — approval required:
-- CREATE RESOURCE MONITOR <wh>_monitor WITH CREDIT_QUOTA = <monthly_credits>
--   FREQUENCY = MONTHLY START_TIMESTAMP = IMMEDIATELY
--   TRIGGERS ON 80 PERCENT DO NOTIFY
--            ON 95 PERCENT DO NOTIFY
--            ON 100 PERCENT DO SUSPEND;
-- ALTER WAREHOUSE <warehouse> SET RESOURCE_MONITOR = <wh>_monitor;
```

8. Separate workloads by warehouse when SLAs differ: ELT (size for throughput, suspend fast), BI (multi-cluster for concurrency), ad-hoc (small + monitor + statement timeout).

```sql
-- Session/user guardrail proposal:
-- ALTER USER <user> SET STATEMENT_TIMEOUT_IN_SECONDS = 1800;
```

9. Workload separation starting points (validate with your data, not gospel):
   - ELT/dbt: one warehouse sized for the longest model chain, auto_suspend 60s, statement timeout generous but finite.
   - BI: multi-cluster, moderate size, auto_suspend 300s to keep cache warm during business hours.
   - Ad-hoc analysts: small warehouse + resource monitor + timeout; heavy queries get reviewed, not auto-upgraded.
   - Cortex/AI batch: separate warehouse so token-heavy jobs never queue dashboards; budget monitor mandatory.

10. Scheduled scaling for known peaks (month-end, Monday loads):

```sql
-- PROPOSAL — approval required; pair scale-up with scale-down task:
-- CREATE TASK scale_up_monthend WAREHOUSE = ELT_WH
--   SCHEDULE = 'USING CRON 0 1 1 * * Asia/Kolkata'
-- AS ALTER WAREHOUSE ELT_WH SET WAREHOUSE_SIZE = 'LARGE';
-- CREATE TASK scale_down_monthend ... 'USING CRON 0 6 1 * * Asia/Kolkata'
-- AS ALTER WAREHOUSE ELT_WH SET WAREHOUSE_SIZE = 'MEDIUM';
```

11. Sizing report to hand over:
    - Current config, demand evidence (queue/spill/idle), proposed config, credit math per day/month.
    - Expected effect on p95 latency and queueing, stated as estimate with measurement plan.
    - Rollback: exact ALTER statement to revert, and who approves it.
    - Review date 2–4 weeks out with before/after query ready to rerun.

## Decision table

| Evidence | Move | Credit effect | Watch out |
|---|---|---|---|
| Queued overload, queries fast | Multi-cluster max 2–4 | Pays per active cluster | Idle clusters until suspend |
| Remote spill, big joins | Size up one step | 2× rate, maybe <½ time | Rewrite may beat resize |
| Idle gaps, credits continue | AUTO_SUSPEND 60s | Large saving | Resume latency, cache cold |
| Tiny queries, huge count | Smaller WH + caching/batching | Lower rate | Cloud-services % rises |
| Month-end spike only | Scheduled resize window | Pay big only when needed | Forget to scale back |
| One team starves others | Split warehouses | Same total, isolated | More idle surfaces to govern |

## Verification and parity

- Before/after same weekday window: credits/day, p95 query seconds, queued queries, spill GB.
- Confirm settings stuck: `SHOW WAREHOUSES` after change; screenshot/export config into the change ticket.
- Parity: same query set returns same results; only timing/cost should move.
- Revisit after 2–4 weeks of real load; initial size is a hypothesis.

## Failure branches

- Bigger warehouse, same runtime → bottleneck is pruning/serial operator; revert size, go to query optimisation.
- Multi-cluster never scales → check MAX_CLUSTER_COUNT, scaling policy, and that queueing is overload not provisioning.
- Auto-suspend 60s hurts BI → raise to 300s for that warehouse only; measure resume complaints vs credits.
- Monitor suspends prod mid-SLA → notify-only until thresholds are calibrated; document who can override.

## Example (good vs bad)

Good: "BI_WH queued 31% of queries 9–11am, median query 4s, no spill. Keep Medium, max clusters 1→3 STANDARD, auto_suspend 300. Est. +18% credits peak hours, queue ~0."

Bad: "Dashboards slow, set everything X-Large, auto_suspend never." — pays 16 credits/hr around the clock for a concurrency problem.

## Eval prompts

1. "Queries queue every morning but each runs in seconds. Size up or scale out? Show the evidence you'd pull."
2. "A Large warehouse runs 24/7 for a 2-hour nightly load. Quantify idle burn and propose settings."
3. "Benchmark shows Medium 60s, Large 35s. Which is cheaper per run and when would Large still win?"
