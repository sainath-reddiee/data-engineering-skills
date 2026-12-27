---
name: data-quality-sodacl
description: "Write SodaCL checks for freshness, completeness, validity, and referential integrity that fail loudly and route to owners. Use when adding Soda scans to dbt/Airflow pipelines or replacing ad-hoc DQ SQL."
category: data-quality
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: soda-gen
related_guide: sodacl-data-quality-guide
---

# Data Quality Checks with SodaCL

Production-depth playbook for data quality checks with sodacl. Work from DDL, schema.yml, and sample aggregates — never raw PII rows — and prove every change with the verification queries before calling it done. Companion Stackpile tool: `soda-gen`. Related guide: `sodacl-data-quality-guide`.

## When to use

- A pipeline lands data with no automated quality gate and bad batches reach dashboards.
- You are adopting Soda Core / SodaCL alongside dbt tests and need the division of labour.
- Checks exist but are noisy, unowned, or never fail the pipeline when they should.
- Freshness, row-count, or schema checks must run against sources dbt does not model.

## When not to use

- Model-internal uniqueness/not-null already covered by dbt tests — do not duplicate without a reason.
- Contract negotiation with producers (schema, SLA, versioning) — use data-contracts-schema-evolution; Soda enforces, contracts agree.
- Anomaly thresholds on metrics over time — use anomaly-detection-data-quality for statistical detection.
- Root-cause debugging of a single bad batch with no check design involved.

## Required inputs

Ask for these before starting. If an input is missing, say exactly which one and what decision it blocks; do not guess silently.

| Input | What to request | Acceptable form |
|---|---|---|
| Table DDL / schema.yml | Columns, types, keys, and which columns are measures vs identifiers | DDL plus dbt schema.yml if present |
| Sample aggregates | Row counts per day, null rates, distinct counts, min/max of key measures | Aggregates only — never raw PII rows in check design |
| Freshness expectation | Expected arrival time, watermark column, allowed lag | SLA in writing, with time zone |
| Valid value sets | Status codes, currency codes, ranges with business meaning | Reference list owned by domain team |
| Failure routing | Who gets paged vs ticketed; warn vs fail per check | Owner per dataset |

Input hygiene:

- Prefer DDL and schema.yml over screenshots of table previews.
- Sample data means aggregates: counts, distinct keys, null rates, min/max, and distributions.
- Never request raw PII rows; hashed keys and pattern-match rates carry the same evidence.
- Record dialect/engine, time zone, and session settings with every artifact you receive.

## Guardrails

- A check without an owner and a routing rule is decoration; every check names who acts on failure.
- Do not set thresholds from one day's data; baseline at least 2–4 weeks including weekends/month-end.
- Freshness checks on a load timestamp prove the loader ran, not that source data is current — check the business timestamp too.
- Never embed raw PII values in valid-values lists or failed-row samples shared outside the warehouse.
- Warn vs fail is a product decision: fail blocks downstream, warn creates a ticket; do not make everything fail.
- Checks must be idempotent and read-only; a DQ scan never repairs data.
- State assumptions explicitly (grain, time zone, status inclusion) at the top of every deliverable.
- No production writes, deletes, or backfills without explicit approval naming the exact objects.
- Label every claim as verified (query output seen), inferred, or assumed.

## Workflow

### 1. Classify checks by dimension

Freshness, volume, completeness (nulls), validity (ranges/formats/sets), uniqueness, referential integrity, and custom SQL for business rules. Cover each dimension deliberately or record why not.

- Exit criterion: step 1 output is written down and checkable by a reviewer without re-running your reasoning.

### 2. Baseline before thresholding

Profile 2–4 weeks: daily counts, null rates, distinct keys. Set thresholds from observed variance plus business tolerance, not round numbers.

- Exit criterion: step 2 output is written down and checkable by a reviewer without re-running your reasoning.

### 3. Write freshness and volume first

These catch the most damaging failures (stale or partial loads) cheapest. Use business-date freshness plus row-count change bounds.

- Exit criterion: step 3 output is written down and checkable by a reviewer without re-running your reasoning.

### 4. Add validity and integrity

Valid value sets, numeric ranges, regex formats for codes, duplicate checks on the declared grain, and reference checks to dimension keys.

- Exit criterion: step 4 output is written down and checkable by a reviewer without re-running your reasoning.

### 5. Encode business rules as failed-rows SQL

Cross-column rules (ship_date >= order_date, amount sign by type) as `failed rows` checks with a threshold of 0 or a tolerated count.

- Exit criterion: step 5 output is written down and checkable by a reviewer without re-running your reasoning.

### 6. Set warn/fail and routing

Fail: pipeline stops, owner paged. Warn: ticket with trend. Record the decision per check in the YAML comments or catalog.

- Exit criterion: step 6 output is written down and checkable by a reviewer without re-running your reasoning.

### 7. Wire into orchestration

Run scans after load, before downstream publish; store scan results historically so threshold tuning uses evidence.

- Exit criterion: step 7 output is written down and checkable by a reviewer without re-running your reasoning.

### 8. Review noise monthly

Checks that warn weekly without action get fixed, re-thresholded, or deleted — alert fatigue kills the whole suite.

- Exit criterion: step 8 output is written down and checkable by a reviewer without re-running your reasoning.

Reference implementation (adapt names, types, and dialect; keep the semantics):

```yaml
# checks/orders.yml — SodaCL (Soda Core v3 style)
checks for dim_orders_daily:
  - freshness(order_date) < 1d:
      name: Orders are fresh within one day
      warn: when > 12h
      fail: when > 1d
  - row_count between 1000 and 500000:
      name: Daily volume within baseline bounds
  - duplicate_count(order_id) = 0:
      name: Grain is one row per order
  - missing_count(customer_id) = 0
  - invalid_count(status) = 0:
      valid values: [placed, paid, shipped, delivered, cancelled, refunded]
  - invalid_count(currency) = 0:
      valid values: [INR, USD, EUR]
  - failed rows:
      name: Ship date never precedes order date
      fail condition: when > 0
      query: |
        SELECT order_id, order_date, ship_date
        FROM dim_orders_daily
        WHERE ship_date < order_date
  - reference:
      name: Every order resolves to a customer
      from: [customer_id]
      to: dim_customer [customer_id]
```

## Decision table

| Situation | Likely cause / reading | Action |
|---|---|---|
| Check fails every Monday | Weekend volume pattern ignored | Day-of-week aware bounds or change-based check |
| Freshness green, data stale | Checked load time, not business time | Add freshness on max(business_date) |
| Valid values churn monthly | Reference data owned elsewhere | Reference check to lookup table instead of inline list |
| Duplicate check too strict | Grain includes a version column | Fix grain declaration; check composite key |
| Everything set to fail | No warn tier | Demote informational checks; page only on publish-blockers |
| dbt tests duplicate Soda | Double maintenance | dbt for model-internal, Soda for source/cross-system |

## Verification and parity

Run these and attach output (aggregates only) to the change. A change without verification output is a hypothesis.

- Seeded-fault test: inject a duplicate, a stale batch, and an invalid status into a dev copy; each check fails with the right name.
- Baseline evidence attached: threshold derivation from historical aggregates, not assertion.
- Scan runtime measured; checks on huge tables use partition/date filters where supported.
- Routing test: a forced failure reaches the named owner channel.
- History retained: scan results queryable for trend and threshold review.
- Re-run verification after any fix; partial re-checks hide regressions.
- Compare before/after on the same frozen window with the same filters and time zone.

## Failure branches

- **Scan passes but dashboard wrong.** Checks cover shape, not business rule; add failed-rows SQL for the rule that broke.
- **Thresholds flapping.** Variance underestimated; widen with evidence or switch to change-rate checks.
- **Reference check slow.** Full-table anti-join daily; restrict to recent partitions or incremental keys.
- **Failed-rows sample leaks PII.** Select keys and codes only in failed-row queries; mask identifiers in reports.
- **Nobody owns failures.** Assign owner per dataset before adding more checks; unowned checks get deleted.
- **Evidence contradicts the plan.** Stop, report the contradiction with numbers, and re-plan; do not force the original approach.

## Example: good vs bad

Good:

```yaml
checks for fact_payments:
  - freshness(payment_date) < 6h:
      fail: when > 6h   # blocks publish; owner: payments-data
  - sum(amount) > 0
  - failed rows:
      name: Refunds never exceed original payment
      fail condition: when > 0
      query: |
        SELECT payment_id FROM fact_payments
        WHERE refund_amount > amount
```

Bad:

```yaml
checks for fact_payments:
  - row_count > 0          # passes on a 99%-missing load
  - missing_count(amount) < 100000  # threshold from nowhere
  # no freshness, no owner, no routing, never blocks anything
```

Why it matters: the good version states grain/semantics explicitly, fails loudly on bad input, and can be verified with aggregates. The bad version hides assumptions, passes silently on broken data, or changes meaning without a trace.

## Eval prompts

A correct response to each prompt names assumptions, uses only aggregates (no raw PII), gives exact SQL/SodaCL, and ends with verification steps.

1. Write SodaCL for a daily orders table: freshness 1d, grain order_id, valid statuses, ship>=order rule, customer reference. Include warn/fail and owners.
2. Our Soda checks warn 40 times a week and everyone ignores them. Audit this YAML and re-tier warn vs fail with reasoning.
3. Design DQ checks for a source table dbt does not model, baselined from these 4 weeks of daily aggregates.
