---
name: reconciliation-source-target
description: "Reconcile source and target counts, sums, and hashes to prove a load or migration is complete and correct. Use after migrations, backfills, and pipeline changes, or when finance totals disagree."
category: data-quality
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: parity-runner
related_guide: data-reconciliation-guide
---

# Source-to-Target Reconciliation

Production-depth playbook for source-to-target reconciliation. Work from DDL, schema.yml, and sample aggregates — never raw PII rows — and prove every change with the verification queries before calling it done. Companion Stackpile tool: `parity-runner`. Related guide: `data-reconciliation-guide`.

## When to use

- A migration, backfill, or pipeline rewrite must prove nothing was lost or duplicated.
- Finance/source totals disagree with warehouse totals for a period.
- Dual-run comparison between old and new pipelines needs a verdict with explained deltas.
- A load partially failed and completeness must be established before publishing.

## When not to use

- Ongoing per-batch quality checks — use data-quality-sodacl for the standing gate.
- Debugging one query's logic with no source-of-truth comparison.
- Contract/SLA negotiation; reconciliation produces evidence, contracts set obligations.
- Real-time streaming exactly-once verification (different mechanics).

## Required inputs

Ask for these before starting. If an input is missing, say exactly which one and what decision it blocks; do not guess silently.

| Input | What to request | Acceptable form |
|---|---|---|
| Source and target definitions | Tables, grain, keys, measure columns, date/watermark fields | DDL / schema.yml both sides |
| Comparison window | Frozen period or snapshot timestamps both sides | Explicit start/end with time zone |
| Sample aggregates | Counts, distinct keys, sums per day/status from source | Aggregates only; key-level diffs use hashed keys |
| Known legitimate deltas | Filters, late arrivals, deleted rows, rounding, currency conversion | Written list agreed before comparing |
| Tolerance | Exact match required, or numeric tolerance with reason | Signed off by data owner/finance |

Input hygiene:

- Prefer DDL and schema.yml over screenshots of table previews.
- Sample data means aggregates: counts, distinct keys, null rates, min/max, and distributions.
- Never request raw PII rows; hashed keys and pattern-match rates carry the same evidence.
- Record dialect/engine, time zone, and session settings with every artifact you receive.

## Guardrails

- Compare like with like: same window, same filters, same time zone, same status inclusion — most 'mismatches' are definition drift.
- Freeze the window; reconciling against a moving source manufactures deltas.
- Row-count match with sum mismatch (or vice versa) is a fail, not a pass — reconcile counts, keys, and measures.
- Key-level diff output must use hashed keys when keys are personal identifiers.
- Unexplained delta is a blocker for cutover, however small; 'immaterial' needs owner sign-off in writing.
- Reconciliation queries are read-only; never 'fix' target data inside the reconciliation step.
- State assumptions explicitly (grain, time zone, status inclusion) at the top of every deliverable.
- No production writes, deletes, or backfills without explicit approval naming the exact objects.
- Label every claim as verified (query output seen), inferred, or assumed.

## Workflow

### 1. Freeze scope and definitions

Window, filters, grain, keys, measures, tolerance, and legitimate-delta list agreed and written down before running anything.

- Exit criterion: step 1 output is written down and checkable by a reviewer without re-running your reasoning.

### 2. Compare control totals

Row count, distinct keys, sum per measure, min/max dates — overall and sliced by day and status to localize deltas.

- Exit criterion: step 2 output is written down and checkable by a reviewer without re-running your reasoning.

### 3. Compare key sets

Keys in source not target (missing), target not source (extra), using hashed keys where needed. Quantify by slice.

- Exit criterion: step 3 output is written down and checkable by a reviewer without re-running your reasoning.

### 4. Compare row-level values

For matched keys, compare measure values; classify differences: rounding, late update, transformation bug, source correction.

- Exit criterion: step 4 output is written down and checkable by a reviewer without re-running your reasoning.

### 5. Explain every delta bucket

Each bucket gets a cause and a disposition: expected (documented), fix load, fix transform, or accept with sign-off.

- Exit criterion: step 5 output is written down and checkable by a reviewer without re-running your reasoning.

### 6. Re-run after fixes

Full reconciliation again on the frozen window; partial re-checks hide regressions.

- Exit criterion: step 6 output is written down and checkable by a reviewer without re-running your reasoning.

### 7. Publish the verdict

One-page result: scope, totals table, delta buckets with causes, tolerance verdict, sign-off names and dates.

- Exit criterion: step 7 output is written down and checkable by a reviewer without re-running your reasoning.

### 8. Automate the standing version

Convert the reconciliation into a scheduled check (Soda/dbt) so the next drift is caught without a project.

- Exit criterion: step 8 output is written down and checkable by a reviewer without re-running your reasoning.

Reference implementation (adapt names, types, and dialect; keep the semantics):

```sql
-- Control totals by day (run identically on source and target)
SELECT order_date,
       COUNT(*)                    AS row_count,
       COUNT(DISTINCT order_id)    AS distinct_orders,
       SUM(net_amount)             AS total_net,
       SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled
FROM orders
WHERE order_date >= DATE '2026-11-01' AND order_date < DATE '2026-12-01'
GROUP BY order_date
ORDER BY order_date;

-- Key-set difference (hashed keys; counts by day to localize)
SELECT s.order_date, COUNT(*) AS missing_in_target
FROM (SELECT order_date, SHA2(order_id, 256) AS k FROM src_orders) s
LEFT JOIN (SELECT SHA2(order_id, 256) AS k FROM tgt_orders) t ON t.k = s.k
WHERE t.k IS NULL
GROUP BY s.order_date
ORDER BY s.order_date;
```

## Decision table

| Situation | Likely cause / reading | Action |
|---|---|---|
| Counts match, sums differ | Value transformation/rounding | Row-level value compare on matched keys |
| Missing keys cluster on one day | Partial load / watermark gap | Reload that slice; check scheduler history |
| Extra keys in target | Deletes not propagated or duplicates | Delete policy + grain duplicate probe |
| Delta only in cancelled status | Filter definition drift | Align status inclusion; document |
| Small uniform % delta | Currency/unit conversion | Check rate source and rounding points |
| Deltas grow toward window end | Late-arriving source updates | Freeze later or compare by updated_at cutoff |

## Verification and parity

Run these and attach output (aggregates only) to the change. A change without verification output is a hypothesis.

- Totals table source vs target per slice with delta column; zero unexplained deltas within tolerance.
- Key-set diff counts both directions, bucketed by day/status.
- Value-diff classification counts sum to total differing rows.
- Verdict signed by data owner (and finance where money is involved).
- Standing automated check created from the reconciliation queries.
- Re-run verification after any fix; partial re-checks hide regressions.
- Compare before/after on the same frozen window with the same filters and time zone.

## Failure branches

- **Window keeps moving.** Source updates during comparison; snapshot or cutoff by updated_at both sides.
- **Hash collisions suspected.** Use stronger hash or composite key compare; quantify before dismissing.
- **Source itself is wrong.** Reconciliation proves fidelity, not truth; escalate source defect separately with evidence.
- **Tolerance abused to pass.** Require bucket-level explanation regardless of tolerance; tolerance covers rounding only.
- **Backfill fixed counts, broke sums.** Re-run full reconciliation, not just the failing slice.
- **Evidence contradicts the plan.** Stop, report the contradiction with numbers, and re-plan; do not force the original approach.

## Example: good vs bad

Good:

```sql
Verdict: Nov 2026 orders, source vs warehouse
rows 1,204,551 vs 1,204,551 (Δ0) | net ₹84.21cr vs ₹84.21cr (Δ₹312 rounding, 41 rows)
missing keys 0 | extra keys 0 | unexplained Δ: none. Signed: data owner, 2026-12-27.
```

Bad:

```sql
Counts look close (within 0.1%), probably fine to cut over.
(No sums, no key diff, moving window, no sign-off.)
```

Why it matters: the good version states grain/semantics explicitly, fails loudly on bad input, and can be verified with aggregates. The bad version hides assumptions, passes silently on broken data, or changes meaning without a trace.

## Eval prompts

A correct response to each prompt names assumptions, uses only aggregates (no raw PII), gives exact SQL/SodaCL, and ends with verification steps.

1. Reconcile a migrated orders table: given source/target daily aggregates, localize the delta and write the key-diff and value-diff queries.
2. Finance says warehouse revenue is 0.4% low for November. Build the reconciliation plan with delta buckets and likely causes ranked.
3. Design a standing daily reconciliation check between source and warehouse with tolerances and alert routing.
