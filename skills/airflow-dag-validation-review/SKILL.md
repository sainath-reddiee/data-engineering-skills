---
name: airflow-dag-validation-review
description: "Validate and review Airflow DAGs before merge: import errors, parse-time rules, idempotency, schedule sanity, and CI checks. Use as a PR checklist for DAG changes. Use when reviewing a DAG pull request before merge."
category: airflow
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: airflow-validator
related_tool_status: verified
related_guide: airflow-dag-code-review-checklist
related_guide_status: topic-unverified
---

# Airflow DAG Validation and Code Review

DAG review catches a specific class of expensive mistakes: parse-time side effects, accidental catchup storms, non-idempotent writes, and secrets in code. Automate the mechanical checks in CI; reserve human review for interval semantics and failure policy.

## When to use
- Reviewing a pull request that adds or changes a DAG.
- Setting up CI validation for a DAG repository.
- A DAG change broke the scheduler or created unexpected runs after merge.
- Onboarding a team to consistent DAG standards (naming, tags, ownership).
- Pre-deploy checklist for a high-risk DAG change.

## When not to use
- Designing the DAG from scratch — use airflow-dag-design, then validate with this skill.
- Triaging a live production failure — use airflow-failure-triage.
- Reviewing dbt model SQL inside the pipeline; that is dbt review scope.
- Load-testing the scheduler; validation is correctness, not capacity.

## Required inputs

| Input | Why it matters | Example |
|---|---|---|
| DAG file diff | Exactly what changes, including defaults and schedule | PR diff for dags/orders_hourly.py |
| Airflow and provider versions | API availability (schedule vs schedule_interval, datasets) | 2.8, providers pinned in image |
| Existing DAG inventory | Naming, tags, pools, and ownership conventions | team standards doc |
| Test environment | Where import/task tests run without prod connections | CI with dev connections mocked |
| Change risk class | Schedule/start_date changes are higher risk than task additions | schedule change = owner approval |
| Downstream consumers | Who is affected if intervals shift | finance dashboard |

If an input is missing, state the assumption explicitly and mark the output provisional; do not invent schedules, connection ids, or production state.

## Guardrails
- No production trigger, clear, backfill, pause/unpause, or schedule change without explicit owner approval naming the DAG and interval/range.
- No secrets in code, logs, tickets, or chat: reference connection ids only; redact URIs/tokens from any log excerpt.
- Verify the Airflow and provider versions before using version-specific APIs or CLI flags; `schedule=` needs 2.4+, older installs use `schedule_interval=`.
- Prefer dev/stage reproduction with the same data interval over experimenting in production.
- Never validate by triggering the production DAG; use import checks, unit tests, and dev task tests.
- Schedule, start_date, or catchup changes in a PR require explicit owner sign-off in the review, not just a green CI.
- Reject PRs containing secret values, however small; rotation is required if one was committed.

## Workflow

### 1. Run import validation in CI

DagBag import with no production connections must succeed and produce zero import errors. This catches syntax, missing providers, and top-level failures.

```python
python - <<'PY'
from airflow.models import DagBag
dagbag = DagBag(dag_folder='dags/', include_examples=False)
assert not dagbag.import_errors, dagbag.import_errors
print(f"{len(dagbag.dags)} DAGs imported cleanly")
PY
```

### 2. Assert structural invariants with unit tests

Encode team rules as tests: owner set, tags present, retries bounded, execution_timeout set, no naive start_date, catchup intentional.

```python
def test_dag_policy(dagbag):
    for dag in dagbag.dags.values():
        assert dag.default_args.get('owner')
        assert dag.catchup is False or dag.doc_md  # justify catchup
        for task in dag.tasks:
            assert task.execution_timeout is not None, task.task_id
```

### 3. Review parse-time code manually

Top-level code runs every scheduler parse loop. Reject DB/API/file I/O, heavy computation, and dynamic generation that depends on external state.

```python
# Reject at module level:
#   rows = query_database()        # I/O on every parse
#   for x in api.list_items(): ... # unbounded task generation
# Accept: imports, constants, DAG/task definitions.
# Dynamic mapping (.expand) defers expansion to runtime.
```

### 4. Check interval semantics and idempotency

Every date filter derives from the data interval; every write replaces or merges by interval/key. Wall-clock usage is a blocking finding.

```text
# Blocking findings:
#   datetime.now() / date.today() for data selection
#   if_exists='append' with no interval key
#   {{ ds }} used where interval end is meant (or vice versa)
```

### 5. Scrutinise schedule, start_date, and catchup diffs

These three fields decide run creation. Require the interval table in the PR description when any of them changes.

```text
# PR must state: old vs new schedule/timezone, first interval
# under the new schedule, catchup behaviour, and whether a
# backfill or gap results. Reviewer verifies against
# `airflow dags next-execution` in dev.
```

### 6. Check failure policy and resource claims

Retries match failure modes, timeouts exist, pools/priority are sane, sensors use reschedule/deferrable for long waits, XCom carries keys not dataframes.

```text
# Review points:
# - retries on non-idempotent tasks -> blocking
# - poke-mode sensor with long wait -> blocking
# - XCom pushing dataframes/large payloads -> blocking
# - pool that does not exist -> runtime failure
```

### 7. Run a dev task test for changed tasks

Execute changed tasks against dev connections for a fixed interval; confirm logs show the intended interval filters and outputs.

```bash
airflow tasks test orders_hourly transform 2026-12-27T00:00:00+00:00
# Dev connections only. Confirm interval in SQL/logs and
# output partition written in the dev sink.
```

## Decision table

| Signal | Choice | Why |
|---|---|---|
| Import error in CI | Block merge | Scheduler would drop the DAG silently in prod |
| Schedule/start_date/catchup diff | Owner sign-off + interval table | Run-creation semantics change; gaps/storms possible |
| Top-level I/O found | Block; move inside tasks | Parse-loop cost and failure risk |
| Wall-clock data selection | Block; use data interval | Backfills would process wrong data |
| Secret value in diff | Block + rotate credential | Committed secrets are compromised secrets |
| Cosmetic/doc-only change | Light review, CI still runs | Standards without ceremony |

## Verification and parity

- [ ] CI DagBag import passes with zero import errors on the PR branch.
- [ ] Policy unit tests pass (owner, tags, timeouts, catchup justification).
- [ ] Reviewer confirmed: no parse-time I/O, interval-based filters, idempotent writes.
- [ ] Schedule-affecting diffs include an interval table and owner sign-off.
- [ ] Changed tasks executed in dev for a fixed interval with correct logs/outputs.
- [ ] No secrets, no poke-mode long waits, no dataframe XCom in the diff.
- [ ] Parity: compare output for the affected interval(s) against source aggregates or the previous known-good run; identical inputs must produce identical outputs.
- [ ] State clearly what was verified locally/in dev versus what still needs production confirmation; never present a local test as production proof.

## Failure branches

| Symptom | Likely cause | Fix |
|---|---|---|
| DAG disappeared after merge | Import error only visible in scheduler, CI had no DagBag check | Add DagBag CI; check `airflow dags list-import-errors` post-deploy |
| Merge created a run storm | start_date moved back with catchup=True, unreviewed | Treat schedule fields as high-risk; require interval table |
| Scheduler slowed after adding a DAG | Top-level I/O in the new file | Profile parse time; move I/O into tasks |
| Backfill wrote wrong dates | Wall-clock filtering passed review | Blocking checklist item: interval-derived filters only |
| Task queued forever post-deploy | Referenced pool does not exist | Validate pool names against inventory in CI/review |

## Example: good vs bad

**Good** — PR with evidence attached:

```text
Change: hourly -> 30-min schedule, Asia/Kolkata timetable.
Interval table: first new interval [06:00,06:30) IST ...
catchup=False, no gap/backfill. CI: DagBag clean, policy tests
pass. Dev task test log shows interval filter. Owner approved.
```

**Bad** — PR description that hides the risk:

```text
Small schedule tweak and cleanup. (Diff also moves start_date
back 90 days, catchup defaults on, adds a top-level API call
to build tasks, and hardcodes a token for the new sensor.)
```

## Eval prompts

1. Review this DAG PR diff for blocking issues: schedule change, top-level API call, append load, poke sensor. Rank findings.
2. Write CI validation for a DAG repo: import checks plus five policy assertions with rationale.
3. A merged DAG vanished from the UI and another created 90 runs. Give the review-process fixes for both.

A passing response names the data interval, states assumptions, respects the guardrails (approval before production actions, no secrets), and ends with a verification step rather than an unverified claim of success.
