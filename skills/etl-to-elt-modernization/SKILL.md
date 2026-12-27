---
name: etl-to-elt-modernization
description: "Modernize legacy ETL to ELT: inventory jobs, land raw data first, rebuild transforms in SQL/dbt, and prove parity before retiring Informatica, Talend or SSIS flows. Use for ETL migration and ELT redesign. Use when moving legacy ETL jobs into the warehouse."
category: migration
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: sql-dialect
related_guide: ETL, ELT and modernization strategy
---

# ETL to ELT Modernization

Modernization fails when teams translate every legacy mapping literally,
box for box, into a new tool and keep every accidental behaviour of the
old system — including its bugs, its 2 a.m. batch window and its mystery
lookups. This skill moves the transform into the warehouse deliberately:
land raw first, transform in versioned SQL, and retire legacy jobs only
after parity is proven.

## When to use

- Moving Informatica, Talend, SSIS, DataStage or hand-rolled scripts to
  warehouse-native ELT (dbt/SQL) on Snowflake, BigQuery, Databricks or similar.
- A legacy ETL server is being decommissioned, unlicensed or unmaintainable.
- Transforms are opaque: nobody can say what a mapping does without opening it.
- The business wants fresher data than the nightly ETL window allows.
- Cost review: paying for ETL compute and warehouse compute for the same rows.

## When not to use

- Data must be masked or filtered before it may land anywhere (regulated
  payloads, secrets in source columns). That pre-processing stays upstream.
- Streaming/low-latency paths where batch ELT semantics do not apply.
- Tiny, stable pipelines with no pain; rewriting working code is risk, not progress.
- A pure lift-and-shift with a hard deadline and no parity window — say so,
  and do not dress it up as modernization.

## Required inputs

1. Job inventory: name, schedule, owner, sources, targets, consumers.
2. Source systems and extraction method available (CDC, snapshot, files, API).
3. Current volumes, growth, batch window and freshness actually achieved.
4. Business rules hidden in mappings: lookups, slowly changing dimensions,
   reject handling, default values, hardcoded filters and dates.
5. Target warehouse, transformation tool (dbt or plain SQL), orchestrator.
6. Data classification: what may land raw, what must be masked on entry.
7. Cutover constraints: freeze windows, parallel-run budget, rollback needs.
8. Which consumers read which targets, and who can sign off differences.

If the inventory does not exist, building it is step one, not an optional
preamble. Unknown jobs become production incidents after decommissioning.

## Guardrails

- No fabricated metrics: do not invent job counts, savings percentages,
  runtime improvements or licence costs. Use figures the user supplies or
  measurements from a pilot, labelled as such.
- Interview answers during a live interview are out of scope: preparation
  and real work only, never real-time answer feeding.
- Raw landing does not mean raw exposure: land in a restricted schema,
  mask or tokenise sensitive columns before broad access is granted.
- Never retire a legacy job on "the new one ran successfully". Retirement
  requires parity evidence and consumer sign-off.
- Preserve reject/error behaviour explicitly. Legacy jobs silently dropping
  bad rows is a behaviour consumers may unknowingly depend on.
- Do not promise freshness the source cannot support; ELT cannot make a
  nightly source extract hourly.

## Workflow

### 1. Inventory and triage

Classify every job: migrate as-is logic, redesign, merge with a sibling,
or retire (no consumers). Expect a meaningful retire pile; migrating dead
jobs is the most expensive form of tidiness. Record the evidence for
"no consumers" — query history beats asking around.

### 2. Map the logic, not the boxes

For each job, write the transformation in plain language and SQL-shaped
steps: filters, joins, dedupe keys, SCD behaviour, aggregations, defaults.
Flag rules nobody can explain; those need a business owner decision, not
a faithful port of a mystery.

### 3. Design the landing layer

Land source data as-is, append-only where feasible, with load metadata:
`_loaded_at`, `_source_file`/`_batch_id`, and a hash of the payload.
Raw history is what makes reprocessing, backfill and parity debugging
possible later. Decide retention and masking at landing, not after.

### 4. Rebuild transforms in layers

Staging (rename, cast, dedupe) → intermediate (joins, business logic) →
marts (consumer-shaped). Keep one model per business concept, tests on
keys and relationships, and documentation next to the model. Translate
dialect carefully: date arithmetic, string functions, NULL ordering and
integer division differ across engines and silently change results.

### 5. Handle the hard patterns explicitly

- **SCD Type 2:** decide snapshot vs merge, effective-dating source, and
  late-arriving dimension behaviour before writing code.
- **Lookups:** become joins; state what happens on no-match (legacy tools
  often default silently — replicate or fix, but choose on record).
- **Rejects:** quarantine table with reason codes, not silent drops.
- **Incremental loads:** watermark column, late-data lookback window,
  idempotent merge key. Test replaying the same batch twice.

### 6. Orchestrate and observe

Schedule extraction and transformation as one observable pipeline with
freshness checks, row-count anomaly alerts and failure notifications to
an owner who exists. A modern stack with no alerting is just faster silence.

### 7. Parallel run and parity

Dual-run old and new for an agreed window covering month-end if finance
consumes the output. Compare keys, sums, nulls and consumer queries;
explain every difference as bug, intentional change, or timing.

### 8. Cut over in slices and retire

Cut over consumer by consumer or domain by domain, keep the legacy job
runnable during the rollback window, then decommission with a written
record: what replaced it, parity evidence, sign-off, archive location.

## Decision table

| Situation | Choose | Why |
|---|---|---|
| Source supports CDC | Land change stream, merge in warehouse | Fresher, replayable, auditable |
| Source only nightly files | Land files raw, transform on arrival | Freshness capped by source; say so |
| Mapping logic is understood | Rebuild in SQL/dbt layers | Testable, versioned, reviewable |
| Mapping logic is a mystery | Characterise with tests first | Porting blind preserves bugs |
| Sensitive columns in source | Mask/tokenise at landing | Raw ≠ broadly readable |
| Job has no consumers | Retire, do not migrate | Cheapest migration is deletion |
| Finance month-end consumer | Parallel run across month-end | Daily parity misses close logic |
| Huge historical reload needed | Backfill from raw landing | Why raw history was kept |

## Verification and parity

- Parity per table: row counts, distinct keys, sums, null counts and
  per-partition counts on closed periods, plus consumer-query diffs.
- Idempotency test: run the same batch twice; row counts must not move.
- Late-data test: inject a record older than the watermark inside the
  lookback window and confirm it lands correctly.
- Reject test: feed a malformed record and confirm it quarantines with a
  reason instead of vanishing or crashing the load.
- Freshness check: measure source-to-mart latency in the pilot and report
  the measured number, not the design target.
- Rollback rehearsal: point one consumer back to legacy output and confirm
  it still works before the real cutover depends on it.

## Failure branches

- **Parity differs and nobody knows why.** Bisect by layer: raw vs source,
  staging vs raw, mart vs legacy target. The first differing layer owns the bug.
- **Legacy job cannot be read** (lost repository, departed author). Treat
  its output as the specification: profile inputs/outputs, write
  characterisation tests, and get business sign-off on inferred rules.
- **Warehouse cost spikes after ELT move.** Check full-refresh models that
  should be incremental, clustering/partitioning, and warehouse sizing
  before blaming ELT itself; report measured credits, not vibes.
- **Parallel run keeps slipping.** Shrink the slice: one domain, one
  consumer, one month-end. A small proven cutover beats a grand plan.
- **Source extraction becomes the bottleneck.** ELT moved the transform,
  not the extract; revisit CDC or incremental extraction separately.

## Example: good vs bad

Bad: "We'll rebuild all 300 Informatica mappings in dbt in six weeks and
save 40%." Invented count and savings, no inventory, no parity window, no
retire pile, no owner for unexplained rules.

Good: "Inventory found the jobs split across three domains; the pilot
domain dual-ran for one month-end. Two jobs had no consumers in query
history and were retired instead of migrated. Parity: keys and sums match
on closed partitions; one intentional difference — legacy silently dropped
orders with missing customer, new pipeline quarantines them — signed off
by the reporting owner. Remaining domains cut over in the same pattern,
each gated on its own parity report." Bounded, evidenced, reversible.

## Eval prompts

1. "We have Talend jobs feeding Snowflake and want dbt instead. Where do
   we start?" Expect: inventory/triage first, raw landing design, pilot
   slice, parity gate, no invented timelines or savings.
2. "Can we just convert every SSIS package automatically?" Expect: honest
   limits of auto-conversion, logic-mapping step, mystery-rule handling,
   and why literal translation preserves accidental behaviour.
3. "New ELT pipeline numbers differ from legacy at month-end only."
   Expect: close-period logic suspects, snapshot timing, SCD effective
   dating, and a layer-bisect debugging path.
