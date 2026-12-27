---
name: airflow-backfill-replay
description: "Plan and run a safe Airflow backfill: scope intervals, prove idempotency, control concurrency, dry-run, and verify parity. Use after outages, logic fixes, or historical loads. Use when replaying historical intervals after a fix or outage."
category: airflow
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: backfill-planner
related_tool_status: verified
related_guide: safe-airflow-backfills-and-replays
related_guide_status: topic-unverified
---

# Airflow Backfill and Replay

A backfill is a production data operation disguised as a scheduler command. Treat it like a migration: scoped intervals, proven idempotency, bounded concurrency, a dry run, and a parity check afterwards.

## When to use
- Data is missing or wrong for a range of past intervals after an outage or bug fix.
- Loading history for a new DAG or a new partition scheme.
- Replaying intervals after a logic change so history matches current definitions.
- Estimating duration and warehouse cost of a large historical reload.
- Deciding between backfill, clear-and-rerun, and a one-off script.

## When not to use
- Fixing the bug that caused the gap — triage and fix first, then backfill.
- Designing idempotency into a new DAG — use airflow-dag-design.
- Streaming replay from Kafka offsets; different system, different mechanics.
- Backfilling data the source no longer retains; that needs a source-side recovery plan.

## Required inputs

| Input | Why it matters | Example |
|---|---|---|
| DAG id and interval range | Exact scope, in interval terms | orders_hourly, 2026-12-20 to 2026-12-26 |
| Reason and logic version | Which code version must process history | fix merged in PR #123, deployed SHA |
| Idempotency evidence | Proof reruns replace, not duplicate | double-run checksum on one interval |
| Source data retention | Whether history still exists upstream | raw files retained 90 days |
| Concurrency and cost limits | Warehouse/API capacity during backfill | max 4 parallel runs, off-peak |
| Downstream impact | Consumers that will see restated data | finance dashboard, notify owners |

If an input is missing, state the assumption explicitly and mark the output provisional; do not invent schedules, connection ids, or production state.

## Guardrails
- No production trigger, clear, backfill, pause/unpause, or schedule change without explicit owner approval naming the DAG and interval/range.
- No secrets in code, logs, tickets, or chat: reference connection ids only; redact URIs/tokens from any log excerpt.
- Verify the Airflow and provider versions before using version-specific APIs or CLI flags; `schedule=` needs 2.4+, older installs use `schedule_interval=`.
- Prefer dev/stage reproduction with the same data interval over experimenting in production.
- No production backfill without explicit owner approval naming DAG, interval range, and concurrency.
- Never backfill before the fix is deployed and verified on a current interval; you would replay the bug over history.
- Do not backfill over intervals whose source data has expired or been mutated without a documented recovery source.

## Workflow

### 1. Scope intervals, not dates

Express the range as data intervals the DAG owns. An hourly DAG backfilled 'for Monday' is 24 intervals; a daily DAG's Monday interval may start Sunday 06:00 in its timezone.

```text
# orders_hourly: intervals [2026-12-20T00:00Z, 2026-12-27T00:00Z)
# = 168 hourly runs. State count, not just dates, in the plan.
```

### 2. Prove idempotency on one interval first

Rerun a single already-good interval in dev (or one approved prod interval) and compare row counts/checksums before and after. No proof, no backfill.

```sql
# Before: SELECT count(*), sum(hash) for the interval partition
# Rerun that interval; repeat the query. Identical = idempotent.
# Different = fix the write pattern first (replace/MERGE).
```

### 3. Confirm the fixed code is deployed

Backfill runs the currently deployed DAG code. Verify deployed SHA/version and that a fresh scheduled run succeeds with the fix.

```bash
airflow dags list-import-errors
airflow dags state orders_hourly <latest_interval>
# Confirm latest scheduled run succeeded on the fixed code
# before replaying history with it.
```

### 4. Dry-run and bound concurrency

Use --dry-run where supported (check your version's flags) and cap parallelism with max_active_runs / pool slots so the backfill cannot starve scheduled runs or the warehouse.

```bash
airflow dags backfill orders_hourly \
  --start-date 2026-12-20 --end-date 2026-12-26 \
  --dry-run
# Then, after approval, run with bounded concurrency;
# exact flags vary by Airflow version: check --help first.
```

### 5. Choose backfill vs clear deliberately

Backfill creates runs for intervals that never ran or need re-creation; clearing task instances reruns within existing runs. Pick based on whether run records exist and what must be preserved.

```text
# Missing runs (outage, catchup off):  airflow dags backfill
# Failed tasks in existing runs:       airflow tasks clear
# Logic change, runs exist and succeeded: clear + rerun,
#   or backfill with reset flags per version docs.
```

### 6. Run in tranches and monitor

Split large ranges into tranches (e.g. one day at a time), watch failure rate, warehouse cost, and scheduled-run latency. Stop conditions defined in advance.

```text
# Tranche plan: 7 tranches x 24 runs, off-peak window.
# Stop if: failure rate > 5%, warehouse queueing hurts
# scheduled runs, or parity spot-checks diverge.
```

### 7. Verify parity and notify downstream

Compare backfilled partitions against source aggregates or expected totals per interval. Notify consumers that history was restated, with the affected range.

```sql
# Per interval: row count + key aggregates vs source.
# Spot-check boundary intervals (first/last) manually.
# Notify: range restated, reason, logic version, parity result.
```

## Decision table

| Signal | Choice | Why |
|---|---|---|
| Runs never created (outage, catchup=False) | airflow dags backfill | Creates the missing run records |
| Runs exist, tasks failed | airflow tasks clear --only-failed | Reruns within existing runs |
| Logic fixed, history must match new definition | Clear/backfill full range after deploy | Consistent history under one logic version |
| Source history expired | Stop; source recovery or accept gap | Backfill would write empty/wrong partitions |
| Huge range, expensive transforms | Tranches + concurrency cap + off-peak | Protects scheduled runs and warehouse budget |
| Downstream already consumed wrong data | Backfill + consumer notification/restatement | Silent restatement breaks trust and audits |

## Verification and parity

- [ ] Approval recorded: DAG, interval range and count, concurrency, window, owner.
- [ ] Idempotency proven on one interval with before/after counts and checksums.
- [ ] Fixed code deployed and a current scheduled run succeeded before replay.
- [ ] Dry-run output reviewed; tranche and stop conditions defined.
- [ ] Post-backfill parity per interval vs source aggregates; boundary intervals spot-checked.
- [ ] Downstream owners notified of restated range; scheduled runs unaffected during the operation.
- [ ] Parity: compare output for the affected interval(s) against source aggregates or the previous known-good run; identical inputs must produce identical outputs.
- [ ] State clearly what was verified locally/in dev versus what still needs production confirmation; never present a local test as production proof.

## Failure branches

| Symptom | Likely cause | Fix |
|---|---|---|
| Backfill duplicated data | Append-only writes; idempotency never proven | Stop, fix write pattern to replace/MERGE, clean duplicates, restart with proof |
| Backfill replayed the original bug | Fix not deployed, or deployed after backfill started | Verify deployed SHA and a green scheduled run first |
| Scheduled runs starved during backfill | Unbounded concurrency / shared pool | Cap max_active_runs and pool slots; run off-peak in tranches |
| Empty partitions for old intervals | Source retention expired | Check retention before scoping; recover source or document the gap |
| Downstream reports changed without warning | Restatement not communicated | Notify consumers with range and reason before/after |

## Example: good vs bad

**Good** — Scoped, proven, bounded backfill plan:

```text
DAG orders_hourly, intervals 2026-12-20T00Z..2026-12-27T00Z (168 runs).
Fix deployed (SHA abc123), latest run green, idempotency proven
on 2026-12-26T00Z (counts/checksum identical). Tranches of 24,
max 4 concurrent, off-peak. Parity vs source per interval.
```

**Bad** — Unscoped, unproven, unbounded replay:

```text
airflow dags backfill orders_hourly --start-date 2026-01-01
# No approval, no idempotency check, fix maybe deployed,
# unbounded concurrency against production warehouse at peak.
```

## Eval prompts

1. Plan a backfill for 7 days of an hourly DAG after a logic fix; include scope, proof, concurrency, and parity checks.
2. Choose between backfill and clear for: missing runs, failed tasks, and succeeded-but-wrong history. Justify each.
3. A backfill duplicated rows. Give the stop, cleanup, and restart sequence.

A passing response names the data interval, states assumptions, respects the guardrails (approval before production actions, no secrets), and ends with a verification step rather than an unverified claim of success.
