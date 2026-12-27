---
name: anomaly-detection-data-quality
description: "Detect volume, freshness, and metric anomalies with statistical baselines that respect seasonality. Use when fixed thresholds flap, silent partial loads occur, or metric shifts need early warning."
category: data-quality
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: anomaly-threshold-calculator
related_guide: anomaly-detection-data-quality-guide
---

# Anomaly Detection for Data Quality

Production-depth playbook for anomaly detection for data quality. Work from DDL, schema.yml, and sample aggregates — never raw PII rows — and prove every change with the verification queries before calling it done. Companion Stackpile tool: `anomaly-threshold-calculator`. Related guide: `anomaly-detection-data-quality-guide`.

## When to use

- Fixed row-count thresholds false-alarm on weekends/month-end or miss real partial loads.
- A metric (revenue, signups, null rate) shifted and nobody noticed for days.
- Freshness/volume monitoring needs seasonality-aware baselines per table or segment.
- Existing Soda/dbt checks pass while distributions quietly drift.

## When not to use

- Deterministic validity rules (valid statuses, ranges) — use data-quality-sodacl.
- Business forecasting or capacity planning; this detects data incidents, not market moves.
- Root-cause analysis after detection — pair with lineage-blast-radius.
- Real-time fraud/ML anomaly systems with labelled outcomes.

## Required inputs

Ask for these before starting. If an input is missing, say exactly which one and what decision it blocks; do not guess silently.

| Input | What to request | Acceptable form |
|---|---|---|
| Metric history | Daily/hourly aggregates for 4–12 weeks: counts, sums, null rates, distinct keys | Aggregates only, no raw rows |
| Seasonality knowledge | Weekday/weekend, month-end, festivals, campaigns, release calendar | Annotated calendar of known effects |
| Incident history | Past bad loads and their metric signatures, if any | Dates and magnitude of known incidents |
| Alert routing | Owner, severity tiers, response expectation | Who acts, within what time |
| Segmentation | Whether anomalies matter per region/category/status slice | Slice list with volume per slice |

Input hygiene:

- Prefer DDL and schema.yml over screenshots of table previews.
- Sample data means aggregates: counts, distinct keys, null rates, min/max, and distributions.
- Never request raw PII rows; hashed keys and pattern-match rates carry the same evidence.
- Record dialect/engine, time zone, and session settings with every artifact you receive.

## Guardrails

- An anomaly detector without an owner and response playbook is a noise generator; route or remove.
- Never train baselines on a window containing unlabelled incidents; known bad days are excluded or labelled.
- Small-volume slices produce statistical noise; set minimum-volume floors before alerting per segment.
- Alert on data incidents, not business events: a campaign spike is not a pipeline failure — annotate known events.
- Thresholds tuned to never fire are worse than none; backtest against known incidents.
- Do not expose raw PII in anomaly samples; aggregates and hashed keys only.
- State assumptions explicitly (grain, time zone, status inclusion) at the top of every deliverable.
- No production writes, deletes, or backfills without explicit approval naming the exact objects.
- Label every claim as verified (query output seen), inferred, or assumed.

## Workflow

### 1. Pick signals that indicate data incidents

Volume, freshness lag, null rate, distinct-key ratio, measure sum, status mix. Each signal maps to a failure mode it catches.

- Exit criterion: step 1 output is written down and checkable by a reviewer without re-running your reasoning.

### 2. Baseline with seasonality

Same-weekday comparison, rolling median/MAD, or STL-style decomposition. Start simple: median and MAD of trailing 28 days, weekday-adjusted.

- Exit criterion: step 2 output is written down and checkable by a reviewer without re-running your reasoning.

### 3. Choose detection rule per signal

Robust z-score (median/MAD), percentage change vs expected, or prediction interval. Document why; avoid mean/std on skewed, spiky series.

- Exit criterion: step 3 output is written down and checkable by a reviewer without re-running your reasoning.

### 4. Backtest on history

Replay the detector over past weeks including known incidents; measure detection rate and false alarms per week. Tune before alerting humans.

- Exit criterion: step 4 output is written down and checkable by a reviewer without re-running your reasoning.

### 5. Tier severity and routing

Page: freshness/volume collapse. Ticket: distribution drift. Digest: minor deviations. Each tier names an owner.

- Exit criterion: step 5 output is written down and checkable by a reviewer without re-running your reasoning.

### 6. Add context to every alert

Observed vs expected, slice, last good value, link to lineage/runbook. An alert without context gets ignored.

- Exit criterion: step 6 output is written down and checkable by a reviewer without re-running your reasoning.

### 7. Handle known events

Campaigns, migrations, and backfills annotate or suppress windows explicitly, with expiry — never permanent mute.

- Exit criterion: step 7 output is written down and checkable by a reviewer without re-running your reasoning.

### 8. Review monthly

False-alarm rate, missed incidents, threshold drift as volume grows; retrain baselines on clean windows.

- Exit criterion: step 8 output is written down and checkable by a reviewer without re-running your reasoning.

Reference implementation (adapt names, types, and dialect; keep the semantics):

```sql
-- Robust volume anomaly check (weekday-aware median/MAD baseline)
WITH daily AS (
    SELECT order_date, COUNT(*) AS row_count
    FROM analytics.orders
    WHERE order_date >= CURRENT_DATE() - 56
    GROUP BY order_date
),
medians AS (
    SELECT DAYOFWEEK(order_date) AS dow, MEDIAN(row_count) AS med
    FROM daily
    WHERE order_date < CURRENT_DATE() - 1   -- exclude today + yesterday buffer
    GROUP BY DAYOFWEEK(order_date)
),
baseline AS (
    SELECT m.dow, m.med,
           MEDIAN(ABS(d.row_count - m.med)) AS mad
    FROM daily d
    JOIN medians m ON m.dow = DAYOFWEEK(d.order_date)
    WHERE d.order_date < CURRENT_DATE() - 1
    GROUP BY m.dow, m.med
)
SELECT d.order_date, d.row_count, b.med AS expected_median,
       (d.row_count - b.med) / NULLIF(1.4826 * b.mad, 0) AS robust_z
FROM daily d
JOIN baseline b ON b.dow = DAYOFWEEK(d.order_date)
WHERE d.order_date = CURRENT_DATE() - 1
  AND ABS((d.row_count - b.med) / NULLIF(1.4826 * b.mad, 0)) > 3.5;
-- Tune 3.5 by backtest; add a minimum-volume floor for small tables.
```

## Decision table

| Situation | Likely cause / reading | Action |
|---|---|---|
| Weekend false alarms | No weekday seasonality | Weekday-adjusted baseline or same-weekday compare |
| Slow drift never alerts | Baseline absorbs drift | Fixed reference window + drift signal on null rate/mix |
| Campaign spike pages on-call | Business event, not incident | Annotate/suppress window with expiry |
| Partial load missed | Volume within wide bounds | Add distinct-key ratio and status-mix signals |
| Tiny segment flaps | Low volume noise | Minimum-volume floor; aggregate small slices |
| Month-end always anomalous | Calendar effect | Month-end indicator in baseline or wider bounds |

## Verification and parity

Run these and attach output (aggregates only) to the change. A change without verification output is a hypothesis.

- Backtest report: known incidents detected, false alarms per week quantified before go-live.
- Seeded-fault test: simulate 50% volume drop and null-rate spike in dev; alerts fire with context.
- Routing test per severity tier reaches the named owner.
- Suppression windows expire automatically; audit list reviewed monthly.
- Detector history stored so threshold changes are evidence-based.
- Re-run verification after any fix; partial re-checks hide regressions.
- Compare before/after on the same frozen window with the same filters and time zone.

## Failure branches

- **Baseline contaminated by incident.** Exclude labelled bad days; use median/MAD robustness and clean-window retraining.
- **Alert fatigue.** Too many signals/tiers; cut to incident-indicating signals, demote drift to digest.
- **Growth makes bounds obsolete.** Rolling baseline with trend term; monthly review cadence.
- **Anomaly in mix, not volume.** Add status/category share signals; volume alone misses composition breaks.
- **Nobody responds.** Owner/playbook missing; fix routing before adding detectors.
- **Evidence contradicts the plan.** Stop, report the contradiction with numbers, and re-plan; do not force the original approach.

## Example: good vs bad

Good:

```sql
Alert: orders volume 2026-12-26 = 41,203 vs weekday median 118,540
(robust z = -6.2). Status mix normal, freshness OK.
Likely partial load. Runbook: check ingestion task + source file count.
```

Bad:

```sql
Alert: row_count changed.
(No expected value, no slice, no owner, fires every Sunday.)
```

Why it matters: the good version states grain/semantics explicitly, fails loudly on bad input, and can be verified with aggregates. The bad version hides assumptions, passes silently on broken data, or changes meaning without a trace.

## Eval prompts

A correct response to each prompt names assumptions, uses only aggregates (no raw PII), gives exact SQL/SodaCL, and ends with verification steps.

1. Design volume anomaly detection for a daily orders table with weekend dips and month-end spikes, using these 8 weeks of aggregates. Backtest plan included.
2. Fixed thresholds flap weekly and missed a 40% partial load. Replace with seasonality-aware detection and severity tiers.
3. Which signals beyond row count would catch a status-mapping bug that keeps volume constant? Design checks and thresholds.
