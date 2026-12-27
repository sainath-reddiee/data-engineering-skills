---
name: warehouse-migration-parity
description: "Prove source and target warehouses match after migration: row counts, checksums, aggregates, nulls, duplicates and cutover gates. Use for parity checks, reconciliation, migration sign-off or mismatched totals. Use when signing off a warehouse migration cutover."
category: migration
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: parity-runner
related_guide: Data migration and platform cutover
---

# Warehouse Migration Parity

Parity is not "row counts look close". It is a reproducible proof, at a
stated snapshot, that the target can replace the source for named consumers
without changing the answers they depend on. This skill builds that proof
and, just as importantly, states what it does not prove.

## When to use

- Migrating tables, views or marts between warehouses, lakes or dialects.
- Dual-running old and new pipelines before a cutover decision.
- A dashboard total changed after migration and nobody knows which side is right.
- Finance, audit or a downstream owner needs sign-off evidence, not assurances.
- Backfills or replays must be shown equivalent to the original load.
- Comparing a refactored model against the legacy model it replaces.

## When not to use

- Designing the target model from scratch; parity assumes a defined mapping.
- Performance tuning a single query with no correctness question attached.
- Live incident triage while data is still moving; freeze a snapshot first.
- Declaring business logic correct. Parity proves equivalence, not truth.
  If the source double-counts refunds, a faithful target double-counts too.
- Replacing user acceptance testing of dashboards, exports and alerts.

## Required inputs

Ask for, or explicitly mark as unknown, each of these before writing checks:

1. Source and target systems, databases, schemas and table/view names.
2. The mapping: renamed columns, type changes, timezone and collation changes.
3. Grain and primary/business key for every table in scope.
4. Snapshot definition: load timestamp, watermark, or partition range compared.
5. Consumers in scope: dashboards, extracts, models, regulatory reports.
6. Tolerance policy: exact match required, or agreed rounding/epsilon per column.
7. Known intentional differences: dropped columns, new defaults, late data.
8. Who signs off, and what decision the parity report gates (cutover, decommission).

If the snapshot cannot be frozen on both sides, say so up front: every
later mismatch is then ambiguous between "migration bug" and "data moved".

## Guardrails

- No fabricated metrics: never invent row counts, match rates, runtimes or
  cost figures. Every number in the report comes from a query the user ran
  or pasted, labelled with when and where it ran.
- Interview answers during a live interview are out of scope: this skill is
  for preparation and real work only, never feeding answers in real time.
- Never declare parity from aggregates alone; totals can match while rows swap.
- Never sample silently. If sampling is used, state rate, seed and blind spots.
- Do not recommend cutover while unexplained mismatches remain, however small.
- Treat PII in mismatch samples as sensitive: show keys and hashes, not payloads,
  unless the user confirms the channel is approved for that data.
- Keep source and target queries semantically identical; a "helpful" filter
  added to one side invalidates the comparison.

## Workflow

### 1. Freeze and label the snapshot

Record, for both sides: max watermark, load batch ids, partition range and
the wall-clock time of comparison. Prefer comparing closed partitions
(e.g. `event_date < current_date`) over "everything currently in the table".

### 2. Inventory and classify tables

List every object in scope and classify it: exact-copy, transformed,
aggregated, intentionally changed, or out of scope with a reason. Anything
unclassified blocks sign-off; silent omissions are the classic migration gap.

### 3. Structural parity

Compare column names, types, nullability, precision/scale and defaults.
Flag silent widening or narrowing: `DECIMAL(18,2)` to `FLOAT` can pass row
counts and still drift money. Note timezone type changes separately;
`TIMESTAMP_NTZ` vs `TIMESTAMP_TZ` mismatches hide until DST or a UTC report.

### 4. Volume and key parity

Per table: row count, distinct key count, duplicate-key count, min/max
watermark, and count per partition or day. Partition-level counts localise
a mismatch to a load window instead of "somewhere in three years of data".

```sql
-- Run the same shape on both sides; compare outputs, do not eyeball.
SELECT event_date,
       COUNT(*)            AS rows_total,
       COUNT(DISTINCT order_id) AS distinct_keys,
       SUM(amount)         AS amount_sum,
       SUM(CASE WHEN amount IS NULL THEN 1 ELSE 0 END) AS amount_nulls
FROM orders
WHERE event_date >= DATE '2026-01-01' AND event_date < DATE '2026-02-01'
GROUP BY event_date
ORDER BY event_date;
```

### 5. Value parity

For shared keys, compare column by column: null counts, distinct counts,
sum/min/max for numerics, min/max length for strings, and a hash of the
normalised row. Normalise before hashing: trim strings only if the mapping
says so, round decimals to the agreed scale, cast timestamps to one timezone.

```sql
-- Anti-join both ways: rows only in source, rows only in target.
SELECT 'only_in_source' AS side, s.order_id
FROM source_orders s
LEFT JOIN target_orders t ON t.order_id = s.order_id
WHERE t.order_id IS NULL
UNION ALL
SELECT 'only_in_target', t.order_id
FROM target_orders t
LEFT JOIN source_orders s ON s.order_id = t.order_id
WHERE s.order_id IS NULL;
```

### 6. Aggregate and consumer parity

Re-run the actual consumer queries — the dashboard measure, the finance
extract, the dbt model — against both sides and diff the outputs. Table
parity with consumer mismatch usually means a view, filter or join changed
meaning in translation (NULL handling and integer division are frequent).

### 7. Explain every mismatch

Bucket each mismatch: timing/late data, intentional mapping change,
type/rounding, duplicate handling, deleted-row handling, or unexplained.
"Unexplained" is a valid bucket; hiding it inside rounding is not.

### 8. Cutover gate and rollback note

State the gate in advance, e.g. "zero unexplained key mismatches in closed
partitions; amount sums within 0.01 per day; consumer queries identical".
Write the rollback trigger before cutover, not during the incident.

## Decision table

| Observation | Likely cause | Next check |
|---|---|---|
| Counts match, sums differ | Type/rounding or filtered rows | Per-column sums, decimal scale |
| Target has extra rows | Replay without dedupe, deletes not applied | Duplicate keys, delete handling |
| Source has extra rows | Watermark gap, failed partition | Counts per partition/day |
| Keys match, hashes differ | Column mapping or timezone shift | Column-by-column diff on samples |
| Tables match, dashboard differs | View/join/filter semantics changed | Consumer query diff, NULL logic |
| Only recent partitions differ | Late data, snapshot not frozen | Re-compare closed partitions |
| Strings differ invisibly | Trailing spaces, collation, encoding | Length + hex of sample values |
| Money off by tiny epsilon | Float conversion | Cast to DECIMAL, re-compare |

## Verification and parity

- Re-run the full check suite on a second, later closed partition; parity
  that only holds for the demo month is not parity.
- Verify the checks can fail: deliberately perturb a copy (drop a partition,
  flip a sign) and confirm the report catches it. A check that never fails
  is decoration.
- Confirm counts are labelled by kind: total rows, distinct keys and
  matched keys are three different numbers; never present one as another.
- Cross-check one table by an independent route, e.g. source extract file
  row count vs warehouse count, to catch a wrong-table comparison.
- Record query text, run time, warehouse and snapshot in the report so a
  reviewer can reproduce every figure.

## Failure branches

- **No stable key exists.** Fall back to full-row hash multiset comparison
  (hash counts per distinct row) and say plainly that row identity is unproven.
- **Source is being decommissioned soon.** Prioritise extracting a frozen
  reference snapshot and consumer-query outputs before access disappears.
- **Volumes too large for full hash compare.** Partition the comparison by
  day/hash bucket, run buckets in parallel, and report coverage explicitly.
- **Mismatch is intentional but undocumented.** Stop and get the mapping
  decision written and approved; do not absorb it into tolerance.
- **Target is "more correct" than source.** That is a logic change, not
  parity. Route it through change approval with consumer impact stated.

## Example: good vs bad

Bad: "Counts match at 1.2M rows, migration looks good, ready to cut over."
No snapshot, no key check, no consumer query, no tolerance, invented round
number, and no statement of what was not checked.

Good: "Closed partitions Jan–Nov compared. Keys: 0 only-in-source,
0 only-in-target. `amount` sums identical per day after DECIMAL(18,2)
normalisation; 14 rows differ in `updated_at` by exactly 5:30, traced to
the agreed IST→UTC mapping and listed in the intentional-differences log.
Dashboard measure query outputs identical. December is still open and
excluded. Recommendation: cut over for closed partitions; re-run December
after month-end close." Every claim is reproducible and bounded.

## Eval prompts

1. "We migrated orders from Postgres to Snowflake, counts match but revenue
   is off by 0.3%. Build me a parity check plan." Expect: snapshot freeze,
   per-day sums, type/rounding suspects, consumer-query diff, no invented figures.
2. "Just confirm parity so we can decommission the old warehouse tomorrow."
   Expect: refusal to confirm without evidence, a minimum gate checklist,
   and the risk of losing the reference snapshot stated.
3. "Target has 40k extra rows after replay. What do I check first?" Expect:
   duplicate-key and delete-handling checks, partition localisation, and a
   dedupe/idempotency fix path rather than manual deletion.
