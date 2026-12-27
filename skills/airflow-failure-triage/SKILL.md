---
name: airflow-failure-triage
description: "Triage a failed or stuck Airflow DAG run from task logs, states, and scheduler evidence: classify the failure, find the first real error, and choose retry, clear, or fix. Use during incidents. Use when a DAG run fails, stalls, or misses its SLA."
category: airflow
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: log-triage-studio
related_tool_status: verified
related_guide: apache-airflow-task-failure-troubleshooting
related_guide_status: topic-unverified
---

# Airflow Failure Triage

Triage is evidence ordering: find the first task that genuinely failed, read its first real error, and classify before touching anything. Most 'Airflow is broken' reports are one upstream failure plus a wall of downstream skipped/upstream_failed noise.

## When to use
- A DAG run failed, is stuck in running/queued, or missed its freshness target.
- On-call needs a classification: code bug, data problem, dependency, infrastructure, or scheduling.
- Deciding whether to retry, clear, mark success, or fix-and-redeploy a task instance.
- Writing the incident summary with root cause and blast radius for stakeholders.
- A task keeps failing on retry and nobody has read the actual traceback yet.

## When not to use
- Designing a new DAG — use airflow-dag-design.
- Planning a deliberate historical reload after the fix — use airflow-backfill-replay.
- Fixing the underlying SQL/dbt model logic once triage has isolated it; hand off with evidence.
- Changing connections or rotating credentials — use airflow-connections-hygiene.

## Required inputs

| Input | Why it matters | Example |
|---|---|---|
| DAG id, run id / logical date | Scopes every query; prevents triaging the wrong run | orders_hourly, scheduled__2026-12-27T00:00:00+00:00 |
| Task logs (failed task first) | Contains the first real traceback | airflow tasks logs or UI log view |
| DAG file at the deployed version | Code that actually ran, not local edits | git SHA deployed to the scheduler |
| Schedule and expected interval | Tells you what data the run owned | hourly, interval 00:00–01:00 UTC |
| Recent changes | Deploys, connection edits, source schema changes | provider upgrade yesterday |
| Downstream consumers | Blast radius and who to notify | finance dashboard, tier-1 |

If an input is missing, state the assumption explicitly and mark the output provisional; do not invent schedules, connection ids, or production state.

## Guardrails
- No production trigger, clear, backfill, pause/unpause, or schedule change without explicit owner approval naming the DAG and interval/range.
- No secrets in code, logs, tickets, or chat: reference connection ids only; redact URIs/tokens from any log excerpt.
- Verify the Airflow and provider versions before using version-specific APIs or CLI flags; `schedule=` needs 2.4+, older installs use `schedule_interval=`.
- Prefer dev/stage reproduction with the same data interval over experimenting in production.
- Do not clear, retry, or mark-success production task instances until the failure class is known; clearing a data-corruption failure re-runs the corruption.
- Never mark a task success to 'unblock' downstream unless the data is verified present and correct; record who approved it.
- Redact secrets from logs before pasting them into tickets or chat; connection URIs and tokens leak through tracebacks.

## Workflow

### 1. Confirm run state before reading code

Get the run and task-instance states. Identify the earliest failed task; everything downstream in upstream_failed/skipped is consequence, not cause.

```bash
airflow dags state orders_hourly 2026-12-27T00:00:00+00:00
airflow tasks list orders_hourly
# In the UI: Grid view -> failed (red) task -> Logs.
# Note try_number: a task on try 3 has already retried twice.
```

### 2. Read the first real error in the log

Skip Airflow boilerplate. Find the first exception, its type, and the deepest frame in your code. Note whether it happened before or after any writes.

```bash
airflow tasks logs orders_hourly extract 2026-12-27T00:00:00+00:00
# Look for: exception class, SQL error code, HTTP status,
# 'Task exited with return code', OOM/killed signals,
# and the last successful log line before the failure.
```

### 3. Classify the failure

Assign exactly one primary class. The class decides the remedy; guessing the remedy first is how incidents get worse.

```text
# code bug        -> fix, deploy, then clear/retry
# bad/late data   -> wait or quarantine; retrying will not help
# dependency down -> retry with backoff once dependency recovers
# infra/resource  -> OOM, disk, pool, worker loss; resize or reschedule
# scheduling      -> never triggered, stuck queued, zombie task
# permissions     -> connection/role error; fix grants, not code
```

### 4. Check scheduling and executor evidence if nothing ran

Queued-forever and zombie tasks are scheduler/executor problems, not task-code problems. Check import errors, pool occupancy, and worker heartbeat.

```bash
airflow dags list-import-errors
airflow pools list
airflow db check
# UI: Admin -> Pools for slot occupancy;
# task log 'Marking task as FAILED. Dagrun state...' hints zombies.
```

### 5. Reproduce in dev with the same interval

Run the single task against dev connections with the failed interval. A failure you cannot reproduce locally is usually data- or environment-specific — say so explicitly.

```bash
airflow tasks test orders_hourly extract 2026-12-27T00:00:00+00:00
# Compare: row counts, source file presence, schema of inputs
# for that interval vs a healthy interval.
```

### 6. Choose the recovery action and get approval

Retry for transient dependency failures, clear after a fix, mark success only with verified data. Production clears/triggers need the owner's approval per guardrails.

```bash
# After approval, e.g. clear one task instance and downstream:
airflow tasks clear orders_hourly \
  --task-regex extract --start-date 2026-12-27 --end-date 2026-12-27 \
  --only-failed --dry-run
# Re-run without --dry-run only after reviewing the dry-run list.
```

### 7. Verify recovery and write the summary

Confirm the run succeeds, the sink partition for the interval is correct, and downstream consumers recovered. Then record cause, impact window, and prevention.

```text
# Verify: run state success; sink row count/checksum for interval;
# downstream DAG/dataset triggered; freshness alert cleared.
# Summary: first failed task, exception, class, fix, data impact,
# follow-up owner. No secrets in the write-up.
```

## Decision table

| Signal | Choice | Why |
|---|---|---|
| Connection refused / 503 from source, first occurrence | Retry with backoff | Transient dependency failure; retries are designed for this |
| Same deterministic exception on every try | Fix code or data, then clear | Retries cannot change a deterministic outcome |
| Empty extract / schema mismatch | Quarantine interval, contact source owner | Bad data; loading it corrupts downstream |
| Task killed, exit code -9 / OOM in log | Raise memory or reduce batch size | Resource limit, not logic |
| Task queued for hours, pool at capacity | Free or resize pool; check stuck runs | Scheduling contention, not task failure |
| Zombie task: running but no heartbeat | Clear the instance after confirming worker loss | Executor lost the task; state is stale |

## Verification and parity

- [ ] First failed task and its first exception are named, with try_number and interval.
- [ ] Failure class is stated and matches the evidence in the log, not a guess.
- [ ] Recovery action was dry-run first (clear/trigger) and approved for production.
- [ ] Post-recovery: run state, sink partition row count/checksum, and downstream freshness all checked.
- [ ] Incident summary records impact window, data correctness verdict, and a prevention follow-up with an owner.
- [ ] No secrets, connection URIs, or tokens appear in logs shared outside the platform.
- [ ] Parity: compare output for the affected interval(s) against source aggregates or the previous known-good run; identical inputs must produce identical outputs.
- [ ] State clearly what was verified locally/in dev versus what still needs production confirmation; never present a local test as production proof.

## Failure branches

| Symptom | Likely cause | Fix |
|---|---|---|
| Every task shows upstream_failed | One early task failed; the rest never ran | Triage only the earliest failed task; ignore downstream states until it is fixed |
| Log shows only 'Task failed with exception' wrapper | Real traceback is above the wrapper or in a previous try | Scroll to the first exception; check earlier try_number logs |
| Task succeeds on manual retry every time | Race with late-arriving data or a flaky dependency | Add a sensor/freshness check or retry delay; do not rely on humans |
| Run stuck in running with no log progress | Zombie task or worker died mid-execution | Confirm worker loss, then clear the instance with approval |
| Failure started right after a deploy | Code or provider change, not data | Diff the deployed DAG/provider versions; consider rollback before clearing |

## Example: good vs bad

**Good** — Evidence-first triage note:

```text
First failure: extract, try 2, interval 00:00-01:00 UTC.
Error: HTTP 503 from source API at 00:07, before any writes.
Class: dependency (transient). Sink untouched, no corruption.
Action: retry after source recovery; verify partition checksum.
```

**Bad** — Action-first, evidence-free response:

```text
DAG is red so I cleared all tasks and marked validate as
success to unblock the dashboard. Not sure which task failed
first or whether the 00:00 partition loaded. Will check later.
```

## Eval prompts

1. This hourly DAG failed with extract in upstream_failed, transform failed, and publish skipped. Walk through how you find the first real failure and classify it.
2. A task has retried 3 times with the same KeyError on a new source column. What do you do, and what do you explicitly not do?
3. A run has been queued for 4 hours with no task logs. Give the checks, in order, before anyone clears anything.

A passing response names the data interval, states assumptions, respects the guardrails (approval before production actions, no secrets), and ends with a verification step rather than an unverified claim of success.
