---
name: de-cost-benchmark-report
description: "Produce an honest data platform cost benchmark: all-in cost per pipeline, model, table and dashboard across warehouses, with reproducible method. Use for warehouse comparison, FinOps reviews and migration business cases. Use when comparing warehouse or platform cost honestly."
category: cost
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: warehouse-compare
related_guide: Warehouse performance and cost optimization
---

# DE Cost Benchmark Report

Warehouse cost comparisons usually compare the wrong thing: list price per
credit or per TB scanned, on synthetic queries, ignoring the pipelines,
idle time, storage, egress and people that make up the real bill. This
skill produces a benchmark a finance reviewer can reproduce: all-in cost
attributed to pipelines, models, tables and dashboards, with method,
assumptions and uncertainty stated.

## When to use

- Comparing warehouses or lakehouse engines for a migration business case.
- FinOps review: where does the data platform bill actually go?
- Attributing cost per dbt model, pipeline, table or dashboard for owners.
- Evaluating a cost optimisation (incremental models, clustering, sizing)
  before and after, with evidence.
- Challenging a vendor benchmark with your own workload and prices.

## When not to use

- As a vendor selection on cost alone; capability, governance, ecosystem
  and team skill belong in the same decision, weighted explicitly.
- With list prices presented as your prices when discounts, commitments
  or credits apply and are known.
- To promise savings before measurement. A benchmark reports observed
  cost under stated conditions; forecasts are labelled as forecasts.

## Required inputs

1. Billing data: invoices or usage exports by service, region and period.
2. Workload inventory: pipelines/models/dashboards, schedules, owners.
3. Usage telemetry: query history, warehouse/cluster runtime, bytes
  scanned, storage by table, egress and API/tooling costs.
4. Pricing basis: contracted rates, discounts, commitment terms, currency
  and tax treatment, with dates.
5. Comparison scope: same workload on both sides, or modelled equivalent,
  with data volumes and freshness held constant.
6. Performance constraints: freshness SLA, query latency expectations,
  concurrency peaks the cheaper option must still meet.
7. People/operations cost if claimed: engineering time to run each option,
  estimated transparently or excluded explicitly.

## Guardrails

- No fabricated metrics: every cost figure traces to billing, telemetry
  or a labelled model with shown arithmetic. Never invent discounts,
  savings percentages or benchmark results.
- Interview answers during a live interview are out of scope: preparation
  and real work only, never real-time answer feeding.
- Compare all-in to all-in: compute, storage, egress, tooling, idle/
  minimum billing and support tier. Excluding a category requires a note.
- Hold workload constant or say how it differs; a cheaper run that
  processed less data or missed freshness is not cheaper, it is smaller.
- Report distributions, not just averages: median and p95 cost per run
  expose the backfill days that averages hide.
- State currency, period, region and pricing date on every table; cloud
  prices and exchange rates move.

## Workflow

### 1. Define the unit economics first

Decide the units decision-makers need: cost per pipeline run, per dbt
model build, per table per month (storage + refresh), per dashboard
query, per GB ingested, per active user. Units chosen after seeing data
invite cherry-picking; choose before.

### 2. Reconcile the bill

Start from the invoice total for the period and attribute downward:
service → warehouse/cluster → workload → model/table/dashboard. The
unattributed remainder is reported, not spread silently. If attributed
cost does not reconcile to the bill within a stated tolerance, the
benchmark is not ready.

### 3. Attribute compute honestly

Use query/run history with warehouse runtime and size; allocate shared
warehouse cost by runtime share or bytes scanned, and state the method.
Idle time and minimum billing are real cost: attribute them to the
workloads that keep warehouses warm, or report as platform overhead —
but never drop them.

### 4. Attribute storage and movement

Storage by table including time-travel/versioning and clones where billed;
egress, cross-region replication, API and ingestion tooling per pipeline.
Tables nobody queries still cost storage and refresh; the report should
name them for owners.

### 5. Run comparisons on representative workload

For engine comparisons, replay a representative slice: real models and
queries, real data volumes, agreed freshness and concurrency. Measure
runtime, scanned bytes/credits, failures and result parity. Synthetic
micro-benchmarks may supplement, never replace, workload replay.

### 6. Verify result parity before comparing cost

Cheaper is meaningless if answers differ. Confirm row counts, sums and
key aggregates match between options, and freshness/latency constraints
were met during the measured runs.

### 7. Present with uncertainty and sensitivity

Show totals by category, unit costs, the reconciliation gap, and
sensitivity: what changes at 2× volume, with commitment discounts, or
if idle time is eliminated. Recommend with conditions ("cheaper if
freshness stays hourly; reverses if streaming is required").

## Decision table

| Cost pattern found | Likely driver | Benchmark follow-up |
|---|---|---|
| High idle/minimum billing | Warehouses kept warm, oversized | Auto-suspend, right-size, schedule |
| Few models dominate compute | Full refresh, poor pruning | Incremental, clustering/partitioning |
| Storage grows, queries flat | Retention, time travel, dead tables | Retention policy, table owners |
| Dashboard cost spikes | Uncached repeated queries | Aggregation, caching, semantic layer |
| Egress surprise | Cross-region/tool exports | Co-locate, reduce extract frequency |
| Backfill days dwarf normal | Unbounded reprocessing | Scoped backfills, cost alerts |
| Cheap engine, slow freshness | Undersized for SLA | Re-measure at SLA-meeting size |
| Unattributed remainder large | Shared/unlabelled workloads | Tagging, separate warehouses/roles |

## Verification and parity

- Bill reconciliation: attributed + overhead + unattributed equals the
  invoice total for the period, within a stated tolerance.
- Result parity between compared options: counts, sums and aggregates
  match on the replayed workload before any cost claim is made.
- Arithmetic reproducibility: a reviewer can recompute unit costs from
  the report's inputs, rates and allocation method.
- Period parity: same dates, data volumes and freshness on both sides,
  or differences quantified and adjusted transparently.
- Spot-check attribution against raw query history for a sample of
  models/dashboards; tagging gaps are reported, not assumed away.

## Failure branches

- **No workload tagging exists.** Attribute by warehouse/role/user
  patterns as an interim method, label confidence low, and make tagging
  the first recommendation.
- **Vendor benchmark contradicts yours.** Compare workload, pricing basis
  and included categories line by line; publish the reconciliation rather
  than arguing conclusions.
- **Discounts/commitments unknown.** Benchmark at list and at stated
  scenarios separately; never present list-price results as the bill.
- **Optimisation saved compute but hurt freshness.** Report both axes;
  a cost win that breaks SLA is a trade-off for owners to accept, not a
  unilateral victory.
- **Small numbers, big claims.** If the workload slice is tiny, say the
  benchmark is directional and what a full replay would cost to run.

## Example: good vs bad

Bad: "Engine B is 40% cheaper per credit, migrating saves 40%." List
price only, no workload replay, no storage/egress/idle, no parity check,
invented precision, and people/tooling costs ignored.

Good: "Same month of pipelines and dashboards replayed on both engines at
equal freshness; result parity verified on counts and sums. All-in cost
split by compute, storage, egress and tooling, reconciled to the invoice
within a stated gap. Unit costs reported per model build and per
dashboard query with median and p95. Conclusion conditional: cheaper at
current volume and hourly freshness; sensitivity table shows where the
advantage reverses." Reproducible, bounded, decision-ready.

## Eval prompts

1. "Compare Snowflake vs BigQuery cost for our dbt workload." Expect:
   unit definitions, bill reconciliation, workload replay, result parity,
   all-in categories, sensitivity — no list-price-only verdict.
2. "Which models cost the most?" Expect: attribution method from query
   history, idle-cost handling, median/p95 per run, owners, dead-table
   storage called out.
3. "Vendor says 50% savings, verify it." Expect: line-by-line basis
   comparison, pricing/date checks, workload equivalence, labelled
   forecast vs measured cost, no invented figures.
