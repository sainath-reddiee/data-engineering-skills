---
name: data-modeling-star-schema
description: "Design star schemas with explicit grain, conformed dimensions, and additive measures. Use when building a fact table, splitting a wide table, or deciding fact vs dimension vs bridge for a new mart."
category: data-modeling
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: star-schema
related_guide: star-schema-design-guide
---

# Star Schema Data Modeling

Production-depth playbook for star schema data modeling. Work from DDL, schema.yml, and sample aggregates — never raw PII rows — and prove every change with the verification queries before calling it done. Companion Stackpile tool: `star-schema`. Related guide: `star-schema-design-guide`.

## When to use

- A new mart or subject area needs fact/dimension design before any SQL is written.
- A wide denormalized table has become unmaintainable and needs decomposition.
- Two teams' reports disagree because dimensions are not conformed.
- You must choose grain, handle many-to-many relationships, or model accumulating snapshots and factless facts.

## When not to use

- The need is historical attribute tracking mechanics — use scd2-dimensional-modeling.
- Source is a transactional OLTP schema needing normalization for writes; star schema is for analytics reads.
- A single flat extract for one consumer with no reuse; do not over-model.
- Streaming state or CDC plumbing — model after landing, with the streaming skill.

## Required inputs

Ask for these before starting. If an input is missing, say exactly which one and what decision it blocks; do not guess silently.

| Input | What to request | Acceptable form |
|---|---|---|
| Business process | The event or state being measured, in one sentence | e.g. order line placed, claim adjudicated |
| Grain candidates | Lowest level available and lowest level consumers query | Row counts per candidate grain (aggregates) |
| Source DDL / schema.yml | Keys, timestamps, statuses, measure columns with types | DDL for each source table |
| Sample aggregates | Cardinality per dimension attribute, measure distributions, null rates | Aggregates only, no raw rows |
| Consumer questions | Top 10 questions the mart must answer | Written questions with filters and groupings |
| Existing dimensions | Conformed dims already published and their owners | dim list with grain and refresh cadence |

Input hygiene:

- Prefer DDL and schema.yml over screenshots of table previews.
- Sample data means aggregates: counts, distinct keys, null rates, min/max, and distributions.
- Never request raw PII rows; hashed keys and pattern-match rates carry the same evidence.
- Record dialect/engine, time zone, and session settings with every artifact you receive.

## Guardrails

- Declare the grain in the table comment and schema.yml; a fact without a stated grain will be mis-aggregated within a month.
- Never store a non-additive ratio as a fact measure without its numerator and denominator.
- Do not put a high-cardinality free-text attribute in a dimension and call it conformed.
- Degenerate dimensions (order number on the fact) are fine; degenerate measures hidden in dimensions are not.
- Unknown/inferred members get explicit surrogate keys (-1 unknown, -2 not applicable), never NULL foreign keys in facts.
- No raw PII in dimension design examples; classify attributes before modelling them (see pii-masking-governance).
- State assumptions explicitly (grain, time zone, status inclusion) at the top of every deliverable.
- No production writes, deletes, or backfills without explicit approval naming the exact objects.
- Label every claim as verified (query output seen), inferred, or assumed.

## Workflow

### 1. Name the process and grain

One fact = one business process at one grain: 'one row per order line per order' beats 'orders data'. Grain drives every later decision.

- Exit criterion: step 1 output is written down and checkable by a reviewer without re-running your reasoning.

### 2. Identify dimensions and conformance

List the who/what/where/when of each event. Reuse conformed dimensions across facts; a second dim_customer with different segment logic is a governance failure.

- Exit criterion: step 2 output is written down and checkable by a reviewer without re-running your reasoning.

### 3. Classify measures by additivity

Fully additive (amount), semi-additive (balance — sum across accounts, not time), non-additive (ratio, unit price). Store components for the last two.

- Exit criterion: step 3 output is written down and checkable by a reviewer without re-running your reasoning.

### 4. Choose fact type

Transaction, periodic snapshot, accumulating snapshot, or factless (coverage/eligibility). Accumulating snapshots need milestone dates and lag measures designed up front.

- Exit criterion: step 4 output is written down and checkable by a reviewer without re-running your reasoning.

### 5. Resolve many-to-many

Bridge table with weighting factors when allocation is required; document whether weights sum to 1 and who owns the allocation rule.

- Exit criterion: step 5 output is written down and checkable by a reviewer without re-running your reasoning.

### 6. Design keys and dates

Surrogate keys in dimensions, date dimension with fiscal calendar, role-playing dates (order/ship/delivery) as separate FKs to one conformed dim_date.

- Exit criterion: step 6 output is written down and checkable by a reviewer without re-running your reasoning.

### 7. Plan late-arriving data

Inferred dimension members so facts load on time; dimension updates fill attributes later without restating facts.

- Exit criterion: step 7 output is written down and checkable by a reviewer without re-running your reasoning.

### 8. Write the model contract

Grain, keys, measure definitions, refresh cadence, and known exclusions in schema.yml descriptions before building.

- Exit criterion: step 8 output is written down and checkable by a reviewer without re-running your reasoning.

Reference implementation (adapt names, types, and dialect; keep the semantics):

```sql
-- Fact DDL skeleton: grain stated, FKs NOT NULL, components stored
CREATE TABLE analytics.fact_order_lines (
    order_line_sk     NUMBER        NOT NULL,  -- grain key
    order_id          VARCHAR       NOT NULL,  -- degenerate dimension
    customer_sk       NUMBER        NOT NULL,  -- -> dim_customer (-1 unknown)
    product_sk        NUMBER        NOT NULL,  -- -> dim_product
    order_date_sk     NUMBER        NOT NULL,  -- -> dim_date (role: ordered)
    ship_date_sk      NUMBER        NOT NULL,  -- -> dim_date (role: shipped, -2 n/a)
    quantity          NUMBER(12,2)  NOT NULL,
    gross_amount      NUMBER(14,2)  NOT NULL,  -- additive
    discount_amount   NUMBER(14,2)  NOT NULL,  -- additive
    net_amount        NUMBER(14,2)  NOT NULL   -- additive; ratio derived at query
    -- deliberately absent: margin_pct (non-additive; store margin_amount)
);
COMMENT ON TABLE analytics.fact_order_lines IS
  'Grain: one row per order line. Measures additive across all dims.';
```

## Decision table

| Situation | Likely cause / reading | Action |
|---|---|---|
| Balance at month end | Semi-additive | Periodic snapshot; sum across accounts, last value across time |
| Order lifecycle milestones | Multiple dates per row | Accumulating snapshot with lag measures |
| Eligibility with no measure | Coverage question | Factless fact with dimension FKs only |
| Customer belongs to many segments | Many-to-many | Bridge with weights; document allocation owner |
| Attribute changes over time | History needed | SCD2 dimension (separate skill) |
| One-off extract, one consumer | No reuse | Flat table with documented grain; skip star ceremony |

## Verification and parity

Run these and attach output (aggregates only) to the change. A change without verification output is a hypothesis.

- Grain uniqueness test on the fact key passes (dbt unique + not_null, or SQL probe).
- Referential integrity: every FK resolves to a dimension row including unknown members; orphan rate reported.
- Measure reconciliation: fact totals vs source totals by day within agreed tolerance (see reconciliation-source-target).
- Additivity spot-check: sum by two different dimension paths returns the same grand total.
- Consumer questions: each of the top 10 answered by a query against the model without joins to raw sources.
- Cardinality sanity: dimension row counts vs source distinct keys explained.
- Re-run verification after any fix; partial re-checks hide regressions.
- Compare before/after on the same frozen window with the same filters and time zone.

## Failure branches

- **Totals differ by grouping path.** Fan trap or bridge weights not summing to 1; check bridge allocation and join grain.
- **Fact rows with NULL FKs.** Late-arriving dimension not handled; add inferred members and backfill attributes.
- **Dimension exploding.** High-cardinality attribute or Type 2 on volatile field; move to fact degenerate or restrict tracked attributes.
- **Ratio measure averaged wrongly.** Stored percentage summed/averaged; replace with numerator/denominator components.
- **Two teams, two dim_customer.** Conformance failure; merge definitions under one owner or rename to domain-specific dims honestly.
- **Evidence contradicts the plan.** Stop, report the contradiction with numbers, and re-plan; do not force the original approach.

## Example: good vs bad

Good:

```sql
-- Additive components; ratio computed at query time:
SELECT d.fiscal_month,
       SUM(f.margin_amount) / NULLIF(SUM(f.net_amount), 0) AS margin_pct
FROM fact_order_lines f
JOIN dim_date d ON d.date_sk = f.order_date_sk
GROUP BY d.fiscal_month;
```

Bad:

```sql
-- Averaging stored percentages weights a 1-line order
-- the same as a 10,000-line order:
SELECT d.fiscal_month, AVG(f.margin_pct) AS margin_pct
FROM fact_order_lines f
JOIN dim_date d ON d.date_sk = f.order_date_sk
GROUP BY d.fiscal_month;
```

Why it matters: the good version states grain/semantics explicitly, fails loudly on bad input, and can be verified with aggregates. The bad version hides assumptions, passes silently on broken data, or changes meaning without a trace.

## Eval prompts

A correct response to each prompt names assumptions, uses only aggregates (no raw PII), gives exact SQL/SodaCL, and ends with verification steps.

1. Design a star schema for subscription billing: plans change mid-cycle, refunds occur, finance needs MRR by segment. State grain, facts, dims, and measure additivity.
2. Our wide orders table has 180 columns and three teams filter status differently. Propose a decomposition with conformed dimensions and a migration order.
3. Model hospital bed occupancy: daily census, admissions, discharges. Which fact types, and how do you avoid double-counting transfers?
