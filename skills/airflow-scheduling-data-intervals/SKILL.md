---
name: airflow-scheduling-data-intervals
description: "Get Airflow schedules right: cron vs timetable, data intervals, logical date, catchup, timezones, and DST. Use when runs fire at unexpected times or process the wrong window of data."
category: airflow
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: airflow-data-interval-calculator
related_tool_status: verified
related_guide: airflow-data-intervals-and-logical-date
related_guide_status: topic-unverified
---

# Airflow Scheduling and Data Intervals

Airflow schedules intervals, not moments. A run for the interval [00:00, 01:00) is created after 01:00, and its logical date is 00:00. Most scheduling bugs come from expecting the run to fire at the start of the window it processes.

## When to use
- Runs fire an hour or a day later than the team expected.
- A DAG processes yesterday's data, double-counts a boundary, or skips a window.
- Choosing cron, a preset (@daily), a timedelta, or a custom timetable (business days, market hours).
- Setting start_date, catchup, and timezone for a new or migrated DAG.
- Explaining logical_date vs data_interval_start/end vs execution_date in legacy code.

## When not to use
- Backfilling history after the schedule is understood — use airflow-backfill-replay.
- Waiting for an external file or partition — use airflow-sensors-dependencies.
- Designing the whole DAG structure — use airflow-dag-design.
- Sub-minute or event-driven processing; Airflow timetables are not a streaming engine.

## Required inputs

| Input | Why it matters | Example |
|---|---|---|
| DAG file with schedule/start_date/timezone | The actual configuration, not the intended one | schedule='0 6 * * *', tz Asia/Kolkata |
| Expected vs observed run times | Quantifies the offset to explain | expected 06:00 IST, fired 06:00 UTC |
| Data window definition | Half-open interval and boundary ownership | event_time in [start, end) |
| Freshness target | How soon after interval end data must land | by 07:00 IST for 00:00-06:00 data |
| Calendar rules | Weekends, holidays, DST behaviour required | business days only, skip holidays |
| Airflow version | schedule vs schedule_interval and timetable availability | 2.8 / 3.x |

If an input is missing, state the assumption explicitly and mark the output provisional; do not invent schedules, connection ids, or production state.

## Guardrails
- No production trigger, clear, backfill, pause/unpause, or schedule change without explicit owner approval naming the DAG and interval/range.
- No secrets in code, logs, tickets, or chat: reference connection ids only; redact URIs/tokens from any log excerpt.
- Verify the Airflow and provider versions before using version-specific APIs or CLI flags; `schedule=` needs 2.4+, older installs use `schedule_interval=`.
- Prefer dev/stage reproduction with the same data interval over experimenting in production.
- Never 'fix' an offset by shifting the cron blindly; first write the interval table for three consecutive runs and check which window each owns.
- Do not use naive start_date datetimes; always attach a timezone (pendulum) so DST and UTC conversion are explicit.
- Changing schedule or start_date on a live DAG changes future run creation; get owner approval and note the cutover interval.

## Workflow

### 1. Build the interval table on paper

For the next three runs, list data_interval_start, data_interval_end, logical_date, and earliest creation time. If the table surprises you, the schedule is wrong, not Airflow.

```text
# schedule='0 * * * *' (hourly, UTC)
# interval [00:00,01:00) logical_date=00:00 created >=01:00
# interval [01:00,02:00) logical_date=01:00 created >=02:00
# The run never exists during the window it processes.
```

### 2. Pick the schedule type deliberately

Cron for wall-clock patterns, timedelta for fixed spacing from start_date, timetable for business calendars. Presets like @daily are cron in disguise (midnight UTC unless timezone set).

```python
from airflow.timetables.interval import CronDataIntervalTimetable
# Cron with explicit timezone:
schedule = CronDataIntervalTimetable(
    expression='0 6 * * 1-5', timezone='Asia/Kolkata')
# Airflow 2.4+: schedule= ; older: schedule_interval=
```

### 3. Anchor start_date and catchup together

start_date is the start of the first interval. With catchup=True, deploying today with last month's start_date creates a month of runs immediately.

```python
@dag(
    schedule='0 6 * * *',
    start_date=pendulum.datetime(2026, 12, 27, tz='Asia/Kolkata'),
    catchup=False,  # deliberate history loads use backfill
    max_active_runs=1,
)
```

### 4. Filter data by interval bounds, half-open

Every query uses >= data_interval_start and < data_interval_end. Inclusive end bounds double-count the boundary row in two runs.

```sql
WHERE event_time >= '{{ data_interval_start }}'
  AND event_time <  '{{ data_interval_end }}'
-- In Python: context['data_interval_start'] / ['data_interval_end']
-- logical_date == data_interval_start for standard timetables.
```

### 5. Handle timezone and DST explicitly

Cron in a DST zone fires at local wall-clock times; intervals spanning the spring-forward gap are shorter. Decide whether the business wants local-day or UTC-day windows and encode that choice.

```text
# Daily 06:00 Asia/Kolkata (no DST): interval is previous
# 06:00 IST to 06:00 IST. For America/New_York, the interval
# over spring-forward is 23 hours; partition keys must follow
# the interval, not a fixed 24-hour assumption.
```

### 6. Verify with the CLI before deploying

List upcoming runs and inspect a test run's interval values in the log. Confirm the first created run owns the window you expect.

```bash
airflow dags next-execution orders_daily
# In a dev test run, log data_interval_start/end and
# logical_date, then compare against your interval table.
```

### Worked check: daily 06:00 Asia/Kolkata

- Interval: [2026-12-26 06:00 IST, 2026-12-27 06:00 IST).
- logical_date: 2026-12-26 06:00 IST; run created at/after 2026-12-27 06:00 IST.
- A record at exactly 2026-12-27 06:00 IST belongs to the next interval.
- If stakeholders say "27 Dec data by 07:00", confirm whether they mean the
  calendar day 27 Dec (not yet complete at 07:00) or the interval ending
  06:00 on 27 Dec; that single clarification prevents most schedule disputes.

## Decision table

| Signal | Choice | Why |
|---|---|---|
| Data must land by 07:00 for the previous calendar day | Daily cron after midnight in business timezone | Interval ends at midnight; run created then, SLA from interval end |
| Fixed spacing regardless of wall clock | timedelta schedule | Intervals anchor to start_date, drifting from clock times |
| Business days / holiday calendar | Custom timetable | Cron cannot express holiday skipping |
| Source lands at unpredictable times | Schedule + sensor, or dataset scheduling | Cron alone either waits idle or runs too early |
| Legacy code uses execution_date | Migrate to data_interval_start | execution_date equals logical_date; naming misleads everyone |
| Deploying with historical start_date | catchup=False + planned backfill | Prevents an accidental run storm on deploy |

## Verification and parity

- [ ] Interval table for three runs matches observed logical dates in the UI Grid view.
- [ ] `airflow dags next-execution <dag_id>` shows the expected next interval end/creation time.
- [ ] Test run logs show data_interval_start/end exactly matching the intended half-open window.
- [ ] Boundary row test: a record timestamped exactly at interval end lands in the next run only.
- [ ] Timezone is explicit in code (pendulum with tz) and the cron expression's zone is documented in doc_md.
- [ ] catchup and max_active_runs values are intentional and commented.
- [ ] Parity: compare output for the affected interval(s) against source aggregates or the previous known-good run; identical inputs must produce identical outputs.
- [ ] State clearly what was verified locally/in dev versus what still needs production confirmation; never present a local test as production proof.

## Failure branches

| Symptom | Likely cause | Fix |
|---|---|---|
| Daily DAG fires at 05:30 IST instead of midnight | @daily is midnight UTC; 05:30 IST is midnight UTC | Set an explicit timezone timetable or accept UTC days deliberately |
| Run appears a day late | Interval semantics: run created at interval end, logical date is interval start | Rebuild the interval table; adjust expectations or schedule, not data filters |
| Boundary rows counted twice | Inclusive <= end filter in both adjacent runs | Switch to half-open [start, end) everywhere |
| Deploy created 90 runs instantly | catchup=True with old start_date | Pause DAG, delete unwanted runs with approval, set catchup=False |
| Weekend runs process empty data and fail validation | Cron runs daily but source is business-day only | Weekday cron or business-day timetable; make empty-interval handling explicit |

## Example: good vs bad

**Good** — Explicit timetable, half-open filter, documented window:

```text
schedule = CronDataIntervalTimetable('0 6 * * 1-5',
                                     timezone='Asia/Kolkata')
# Run created 06:00 IST Tue owns Mon 06:00 -> Tue 06:00 IST.
WHERE event_time >= data_interval_start
  AND event_time <  data_interval_end
```

**Bad** — Naive dates and wall-clock filtering:

```text
schedule_interval='@daily'
start_date=datetime(2026, 1, 1)  # naive, catchup defaults on
# inside task:
yesterday = datetime.now() - timedelta(days=1)  # wrong on backfill
```

## Eval prompts

1. Our daily DAG with schedule='0 6 * * *' in UTC was expected to process IST calendar days. Explain the mismatch and fix the schedule.
2. Write the interval table for an hourly DAG across the America/New_York spring-forward transition and state partition-key implications.
3. A deploy created 60 runs at once. Diagnose from start_date/catchup and give the safe remediation sequence.

A passing response names the data interval, states assumptions, respects the guardrails (approval before production actions, no secrets), and ends with a verification step rather than an unverified claim of success.
