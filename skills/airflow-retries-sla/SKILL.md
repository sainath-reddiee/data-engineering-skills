---
name: airflow-retries-sla
description: Set Airflow retries, retry delay/backoff, execution timeouts, and SLA/freshness alerting from failure modes, not defaults. Use when tasks retry forever, fail too fast, or miss freshness silently.
category: airflow
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: airflow-retry-timeout
related_tool_status: verified
related_guide: airflow-retries-timeouts-and-sla-alerting
related_guide_status: topic-unverified
---

# Airflow Retries, Timeouts, and SLAs

Retries are a bet that the failure is transient. Timeouts are a bound on how long you will wait to find out. SLAs are a promise about freshness. Set all three from the failure modes of the specific task, or they will be set by accident.

## When to use
- Tasks retry for hours on deterministic errors, delaying the real fix.
- Transient API/warehouse failures fail the DAG because retries are zero or too fast.
- A task hangs indefinitely and blocks the schedule (no execution_timeout).
- Freshness misses are discovered by dashboard users, not alerts.
- Designing alerting: what pages, what tickets, what self-heals.

## When not to use
- Triaging a specific live failure — use airflow-failure-triage.
- Sensor wait timeouts as the primary topic — use airflow-sensors-dependencies.
- Warehouse query performance tuning; a timeout is not a substitute for a fix.
- Business SLA negotiation with stakeholders; this skill implements the agreed target.

## Required inputs

| Input | Why it matters | Example |
|---|---|---|
| Task failure modes | Transient vs deterministic, per task | API 503 transient; schema error deterministic |
| Freshness target | Deadline relative to interval end | data by 07:00 IST for prior day |
| Typical task duration distribution | Timeout and SLA need a baseline | p50 12 min, p95 40 min |
| Downstream deadline chain | Slack available for retries | 2 hours before dashboard refresh |
| Alert routing | Who pages for what severity | on-call pager vs ticket queue |
| Idempotency of the task | Retries are only safe if reruns are safe | partition replace: safe |

If an input is missing, state the assumption explicitly and mark the output provisional; do not invent schedules, connection ids, or production state.

## Guardrails
- No production trigger, clear, backfill, pause/unpause, or schedule change without explicit owner approval naming the DAG and interval/range.
- No secrets in code, logs, tickets, or chat: reference connection ids only; redact URIs/tokens from any log excerpt.
- Verify the Airflow and provider versions before using version-specific APIs or CLI flags; `schedule=` needs 2.4+, older installs use `schedule_interval=`.
- Prefer dev/stage reproduction with the same data interval over experimenting in production.
- Never add retries to a non-idempotent task; a retry after a partial write duplicates or corrupts data.
- Do not retry deterministic failures (bad SQL, schema mismatch, permission denied) — they only delay paging.
- Production alert/SLA changes need owner agreement; silently widening an SLA hides real misses.

## Workflow

### 1. Classify each task's failures before setting retries

Transient (network, throttling, warehouse busy) earns retries. Deterministic (code, schema, permissions) earns zero retries and a fast page.

```text
# extract (API):      transient 503/429 -> retries=3, backoff
# validate (schema):  deterministic     -> retries=0, page fast
# transform (SQL):    warehouse busy    -> retries=2
# publish (merge):    idempotent        -> retries=2
```

### 2. Set retry delay with exponential backoff and a cap

Fixed short delays hammer a recovering dependency. Backoff with jitter spreads load; max_retry_delay bounds total wait against the freshness deadline.

```python
default_args = {
    'retries': 3,
    'retry_delay': timedelta(minutes=2),
    'retry_exponential_backoff': True,
    'max_retry_delay': timedelta(minutes=20),
}
# Worst case added wait ~= 2 + 4 + 8 = 14 min plus runtimes.
```

### 3. Bound every task with execution_timeout

A hung task without a timeout blocks max_active_runs and the whole schedule. Set timeout from p95 duration with headroom, not from hope.

```python
transform = SQLExecuteQueryOperator(
    task_id='transform',
    execution_timeout=timedelta(hours=1),  # p95 is 40 min
    retries=2,
)
```

### 4. Make retry safety explicit in the task

Idempotent writes (partition replace, MERGE on key, deterministic output path) are the precondition. If a task cannot be made idempotent, retries=0 and a human decides.

```text
# Safe:  DELETE+INSERT partition / MERGE / overwrite path
# Unsafe: append, increment counter, send email, charge card
# Unsafe tasks: retries=0, on_failure_callback pages a human.
```

### 5. Set SLA relative to the interval, alert on miss

Airflow SLA (sla= on tasks, sla_miss_callback on the DAG) measures from the scheduled time. Align it with the freshness promise and route misses to on-call, not a dead mailbox.

```python
@dag(sla_miss_callback=page_oncall, ...)
def orders_daily():
    publish = SQLExecuteQueryOperator(
        task_id='publish',
        sla=timedelta(hours=2),  # done within 2h of schedule
        ...)
# Note: SLA checks run in the scheduler; verify behaviour
# on your Airflow version, incl. 3.x changes.
```

### 6. Budget the whole chain against the deadline

Sum worst-case runtimes + retry waits across the critical path. If the budget exceeds the freshness window, retries are theatre — shorten the chain or renegotiate the target.

```text
# Critical path worst case:
# extract 20m + retries 14m + transform 60m + publish 15m
# = ~1h50m against a 2h freshness window: feasible, tight.
# Document the budget in doc_md with the deadline.
```

### 7. Test failure behaviour in dev

Force a transient failure (bad endpoint) and a deterministic one (bad SQL) in dev; confirm retry counts, delays, timeout kill, and alert delivery.

```text
# Dev checks:
# 1) transient failure retries with growing delays, then pages
# 2) deterministic failure pages immediately (retries=0)
# 3) sleeping task is killed at execution_timeout
# 4) SLA miss callback fires and reaches on-call route
```

## Decision table

| Signal | Choice | Why |
|---|---|---|
| API 429/503, warehouse busy | Retries 2-3 with backoff | Transient; time heals it |
| Schema mismatch, bad SQL, permission denied | Retries 0, page immediately | Deterministic; retries only delay the fix |
| Non-idempotent side effect (email, charge) | Retries 0 + human decision | Retry could double-apply the effect |
| Task duration p95 known | execution_timeout = p95 x 1.5-2 | Bounds hangs without killing healthy runs |
| Freshness promise exists | SLA + sla_miss_callback to on-call | Misses page before users notice |
| No freshness promise yet | Alert on failure only; agree target first | An invented SLA pages on noise |
| Retries would exceed deadline budget | Fewer retries, faster page | Late-and-paged beats later-and-silent |

## Verification and parity

- [ ] Every task has deliberate retries/timeout values; none silently inherit an unexamined default.
- [ ] Worst-case chain budget (runtime + retry waits) fits the freshness window, documented in doc_md.
- [ ] Dev simulation: transient failure retries with backoff; deterministic failure pages fast.
- [ ] Dev simulation: hung task killed at execution_timeout; SLA miss alert delivered to on-call route.
- [ ] Non-idempotent tasks have retries=0 and a named human decision path.
- [ ] Alert messages include DAG, interval, task, and runbook link; no secrets in payloads.
- [ ] Parity: compare output for the affected interval(s) against source aggregates or the previous known-good run; identical inputs must produce identical outputs.
- [ ] State clearly what was verified locally/in dev versus what still needs production confirmation; never present a local test as production proof.

## Failure branches

| Symptom | Likely cause | Fix |
|---|---|---|
| DAG fails 6 hours after the real error | Excessive retries on a deterministic failure | Classify failures; retries=0 for deterministic, page fast |
| Retry storm worsens a throttling API | Fixed short retry_delay, many tasks retrying together | Exponential backoff with cap; consider pool limits |
| Schedule blocked by one hung run | No execution_timeout; max_active_runs reached | Set timeouts from p95; clear hung run with approval |
| SLA alerts fire constantly and get ignored | SLA set tighter than normal runtime | Re-baseline from duration distribution; agree target with owners |
| Duplicate emails/charges after retry | Non-idempotent task with retries enabled | retries=0; add idempotency key or dedupe before re-enabling |

## Example: good vs bad

**Good** — Failure-mode-driven policy per task:

```text
extract:   retries=3, backoff 2m->20m cap   # transient API
validate:  retries=0, page on failure       # deterministic
transform: retries=2, timeout=1h            # p95 40m
publish:   retries=2, sla=2h, idempotent MERGE
```

**Bad** — One-size-fits-all defaults copied everywhere:

```text
default_args={'retries': 10, 'retry_delay': timedelta(minutes=1)}
# No timeouts, no SLA. Deterministic errors retry for hours;
# hung tasks block the schedule; misses found by dashboard users.
```

## Eval prompts

1. Set retries, timeouts, and SLA for an hourly API-to-warehouse DAG with a 2-hour freshness promise; show the time budget.
2. A validate task retries 5 times on schema errors before paging. Fix the policy and explain the classification.
3. Design alerting for a tier-1 daily DAG: what pages, what tickets, and how SLA misses are detected.

A passing response names the data interval, states assumptions, respects the guardrails (approval before production actions, no secrets), and ends with a verification step rather than an unverified claim of success.
