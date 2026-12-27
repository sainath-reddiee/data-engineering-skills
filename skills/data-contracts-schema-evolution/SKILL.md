---
name: data-contracts-schema-evolution
description: "Define producer-consumer data contracts and evolve schemas without breaking downstream models. Use when a source schema changes, a new feed is onboarded, or breaking changes keep reaching production."
category: data-quality
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: data-contract
related_guide: data-contracts-guide
---

# Data Contracts and Schema Evolution

Production-depth playbook for data contracts and schema evolution. Work from DDL, schema.yml, and sample aggregates — never raw PII rows — and prove every change with the verification queries before calling it done. Companion Stackpile tool: `data-contract`. Related guide: `data-contracts-guide`.

## When to use

- A producer wants to rename, drop, retype, or repurpose a column consumers depend on.
- Onboarding a new source feed and agreeing schema, semantics, SLA, and ownership up front.
- dbt model contracts or ODCS-style contract files need design or review.
- Additive vs breaking change classification is disputed between teams.

## When not to use

- Enforcing checks on data you already receive — use data-quality-sodacl or dbt tests.
- Internal refactor with a single consumer you also own; a contract ceremony adds no value.
- Streaming schema registry mechanics (Avro/Protobuf compatibility modes) — related but a separate skill.
- Legal/privacy review of data sharing; contracts here are technical agreements.

## Required inputs

Ask for these before starting. If an input is missing, say exactly which one and what decision it blocks; do not guess silently.

| Input | What to request | Acceptable form |
|---|---|---|
| Current schema | DDL / schema.yml / JSON Schema / Avro with types and nullability | Versioned artifact in git, not a wiki screenshot |
| Consumer inventory | Models, dashboards, extracts reading each column | Lineage export or grep evidence, not memory |
| Sample aggregates | Null rates, distinct values for coded fields, volume per day | Aggregates only; no raw PII in contract examples |
| Change proposal | Exact diff: add/drop/rename/retype/semantic change | Diff against current contract version |
| SLA expectations | Freshness, completeness, support window, deprecation notice period | Agreed numbers with owners |

Input hygiene:

- Prefer DDL and schema.yml over screenshots of table previews.
- Sample data means aggregates: counts, distinct keys, null rates, min/max, and distributions.
- Never request raw PII rows; hashed keys and pattern-match rates carry the same evidence.
- Record dialect/engine, time zone, and session settings with every artifact you receive.

## Guardrails

- A rename is a drop plus an add; calling it a rename does not make it non-breaking.
- Semantic changes (same column, new meaning) are breaking changes with no schema diff — version them explicitly.
- Never widen a type silently in a contract (INT to VARCHAR) and call it compatible; consumers' casts break.
- Contracts without automated enforcement (CI schema diff, contract tests) decay into documentation.
- Deprecation needs a date and a migration path; 'deprecated' forever is a lie consumers pay for.
- Examples in contracts use synthetic values; real customer identifiers never appear in contract files.
- State assumptions explicitly (grain, time zone, status inclusion) at the top of every deliverable.
- No production writes, deletes, or backfills without explicit approval naming the exact objects.
- Label every claim as verified (query output seen), inferred, or assumed.

## Workflow

### 1. Inventory consumers before judging impact

Lineage plus code search for every column in the diff. Unknown consumers are assumed to exist for published datasets.

- Exit criterion: step 1 output is written down and checkable by a reviewer without re-running your reasoning.

### 2. Classify the change

Additive (new nullable column), compatible (widening with care), breaking (drop/rename/retype/narrowing/semantic). Classification decides version bump and notice period.

- Exit criterion: step 2 output is written down and checkable by a reviewer without re-running your reasoning.

### 3. Write the contract artifact

Schema, semantics per column, grain, freshness/completeness SLA, owner, version, and changelog — in git beside the producer code (ODCS YAML or dbt contract).

- Exit criterion: step 3 output is written down and checkable by a reviewer without re-running your reasoning.

### 4. Enforce in CI

Schema-diff check fails the producer build on unversioned breaking changes; contract tests run against a sample or shadow table.

- Exit criterion: step 4 output is written down and checkable by a reviewer without re-running your reasoning.

### 5. Plan the migration window

Dual-publish or expand-contract: add new, migrate consumers, then remove old after the notice period with usage telemetry proving zero reads.

- Exit criterion: step 5 output is written down and checkable by a reviewer without re-running your reasoning.

### 6. Communicate with dates

Announce change, version, effective date, and migration guide to named consumer owners — not a broadcast nobody reads.

- Exit criterion: step 6 output is written down and checkable by a reviewer without re-running your reasoning.

### 7. Verify consumer migration

Query logs / lineage show zero reads of the old column before removal; absence of complaints is not evidence.

- Exit criterion: step 7 output is written down and checkable by a reviewer without re-running your reasoning.

### 8. Close the loop

Remove, bump major version, update changelog, and delete the compatibility shim.

- Exit criterion: step 8 output is written down and checkable by a reviewer without re-running your reasoning.

Reference implementation (adapt names, types, and dialect; keep the semantics):

```yaml
# contract: orders_feed (ODCS-flavoured YAML, abbreviated)
apiVersion: v3.0.0
kind: DataContract
id: orders_feed
version: 2.1.0          # breaking change => major bump + notice period
status: active
owner: checkout-team
schema:
  - name: orders
    grain: one row per order_id
    properties:
      - name: order_id
        logicalType: string
        required: true
        unique: true
      - name: order_status
        logicalType: string
        required: true
        description: >
          Lifecycle state. v2.0.0 added 'partially_refunded';
          consumers must handle unknown values by bucketing, not failing.
      - name: gross_amount_inr
        logicalType: number
        required: true
        description: Gross amount in INR, tax included. Semantics frozen since v1.
sla:
  freshness: max 2h after hour close (Asia/Kolkata)
  completeness: >= 99.9% of source orders per day
deprecation:
  noticePeriodDays: 30
  policy: expand-contract; removal only after zero-read telemetry
```

## Decision table

| Situation | Likely cause / reading | Action |
|---|---|---|
| New nullable column | Additive | Minor bump; consumers opt in |
| Column renamed | Breaking (drop+add) | Major bump; dual-publish during window |
| INT widened to BIGINT | Usually compatible | Verify consumer casts; minor bump with note |
| Status enum gains a value | Semantically breaking for exhaustive CASE | Minor bump + consumer handling requirement |
| Unit changes INR to paise | Breaking, invisible in schema | Major bump; new column name preferred |
| Column dropped, zero reads proven | Safe removal | Remove after notice; major bump |

## Verification and parity

Run these and attach output (aggregates only) to the change. A change without verification output is a hypothesis.

- CI schema-diff rejects an unversioned breaking change (test with a deliberate bad diff).
- Contract tests pass against producer output in staging before release.
- Consumer inventory re-checked at removal time; zero-read telemetry attached to the change.
- Changelog entry states what changed, why, effective date, and migration steps.
- SLA monitors (freshness/completeness) alert the producer owner, not consumers.
- Re-run verification after any fix; partial re-checks hide regressions.
- Compare before/after on the same frozen window with the same filters and time zone.

## Failure branches

- **Producer shipped breaking change anyway.** No CI gate; add schema-diff enforcement and a rollback/dual-publish recovery.
- **Unknown consumer broke.** Published dataset lacked registry; add usage telemetry and require registration for new consumers.
- **Enum value crashed consumers.** Exhaustive CASE without ELSE; contract now requires unknown-value bucketing.
- **Deprecation window ignored.** No dates/owners; re-issue with named owners and removal date.
- **Contract drifted from reality.** Enforcement missing; generate contract from DDL in CI and diff.
- **Evidence contradicts the plan.** Stop, report the contradiction with numbers, and re-plan; do not force the original approach.

## Example: good vs bad

Good:

```sql
-- Expand-contract: add new column, dual-write, migrate, then drop.
ALTER TABLE orders ADD COLUMN gross_amount_inr NUMBER(14,2);
-- backfill + dual-write in producer; consumers migrate;
-- after 30 days and zero-read proof on gross_amount:
ALTER TABLE orders DROP COLUMN gross_amount;
```

Bad:

```sql
-- Friday rename + silent unit change, announced in a chat thread:
ALTER TABLE orders RENAME COLUMN gross_amount TO amount;
-- amount is now in paise. Every dashboard is 100x wrong on Monday.
```

Why it matters: the good version states grain/semantics explicitly, fails loudly on bad input, and can be verified with aggregates. The bad version hides assumptions, passes silently on broken data, or changes meaning without a trace.

## Eval prompts

A correct response to each prompt names assumptions, uses only aggregates (no raw PII), gives exact SQL/SodaCL, and ends with verification steps.

1. A producer wants to rename customer_segment to segment and change its values. Classify the change, write the contract diff, and plan the migration window.
2. Draft a data contract for a new payments feed: schema, grain, SLA, ownership, deprecation policy, and CI enforcement.
3. Consumers broke when a status enum gained a value. Write the contract clause and consumer pattern that prevents recurrence.
