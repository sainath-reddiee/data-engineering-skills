---
name: dbt-sources-freshness
description: "Use when declaring dbt sources, setting freshness warn/error thresholds, loaded_at_field, source tests, or diagnosing stale-source and freshness check failures."
category: dbt
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: freshness-sla
related_guide: "dbt source declarations and freshness SLAs"
---

# dbt Sources and Freshness

Sources are dbt's contract with data it does not build: where raw
tables live, what they mean, and how stale they may get before
someone is paged. Freshness thresholds are an SLA with the upstream
owner — set from measured load cadence, not copied from a tutorial.

## When to use

- Declaring a new raw table as a dbt `source()` for staging models.
- Setting or tuning `freshness` warn/error thresholds and
  `loaded_at_field`.
- `dbt source freshness` fails or warns and the cause is unclear.
- Adding source-level tests and column documentation.
- Deciding whether a stale source should block downstream builds.
- Auditing sources with no freshness config, no owner, or no tests.

## When not to use

- The table is built by dbt itself: it is a model, use `ref()`.
- Ingestion itself is broken (loader, API, file landing): dbt
  freshness detects staleness, it does not fix pipelines upstream.
- Row-level quality rules on transformed data: model tests, not
  source freshness.
- Real-time streaming SLAs in seconds: dbt freshness is a batch
  check run on a schedule, not a streaming monitor.
- Choosing warehouse retention or raw-zone layout: platform design,
  upstream of dbt source declaration.

## Required inputs

- Raw database/schema/table names exactly as landed, confirmed in
  the warehouse, not from a ticket description.
- Loader behaviour: cadence, timezone of load timestamps, whether
  loads append or overwrite, late/backfill patterns.
- Candidate `loaded_at_field`: a timestamp set at load time, present
  on every row, never null, monotonic enough to max() over.
- Existing source YAML conventions in the project: file location,
  naming, `meta.owner`, tags.
- `target/manifest.json` to see sources already declared and which
  models consume them.
- Profiles target name only (for example `dev`), never credentials
  or secret values from `profiles.yml`.
- Upstream owner and escalation path when freshness errors fire.

## Guardrails

- Verify declarations against a non-prod target first. A wrong
  database/schema in source YAML points every staging model at the
  wrong place in every environment that inherits it.
- Never hard-code production database names in a way that breaks
  dev/CI. Use the project's existing pattern (env var, target-aware
  config) exactly as sibling sources do.
- `loaded_at_field` must be load time, not business event time.
  Freshness on `ordered_at` pages you every quiet weekend.
- Thresholds come from measured cadence plus agreed slack. Copying
  `warn_after: 12h / error_after: 24h` onto an hourly source hides
  a full day of breakage; onto a weekly source it pages constantly.
- Do not set freshness on sources nobody monitors. An error nobody
  receives is worse than none: it trains people to ignore red.
- Source tests assert landing integrity (key unique/not null); do
  not duplicate every downstream business test at the source.
- Changing a source's database/schema is a breaking change for all
  downstream models: treat it with lineage/impact analysis.

## Workflow

1. Confirm the raw relation and its load timestamp in the warehouse
   (dev mirror or read-only prod describe, per project rules):

   ```sql
   select max(_loaded_at) as latest_load,
          count(*) filter (where _loaded_at is null) as null_loaded,
          count(*) as rows_total
   from <raw_db>.<raw_schema>.orders;
   ```

   Check the last several load times to learn real cadence and
   jitter, including weekends and holidays.

2. Declare the source beside its staging models, following project
   file conventions:

   ```yaml
   version: 2
   sources:
     - name: raw_orders
       description: "Orders landed from the OLTP export, append per load."
       database: raw
       schema: orders
       meta:
         owner: data-platform
       freshness:
         warn_after: {count: 6, period: hour}
         error_after: {count: 12, period: hour}
       loaded_at_field: _loaded_at
       tables:
         - name: orders
           description: "One row per order per load; dedupe in staging."
           columns:
             - name: id
               description: "Order id from source system."
               tests: [not_null]
             - name: _loaded_at
               description: "Loader timestamp, UTC."
               tests: [not_null]
   ```

   Only include `database:`/`schema:` values the project actually
   uses; if siblings omit them and rely on target defaults, match.

3. Override freshness per table when cadences differ within one
   source system. Table-level config wins over source-level:

   ```yaml
       tables:
         - name: orders
           freshness:
             warn_after: {count: 2, period: hour}
             error_after: {count: 4, period: hour}
         - name: order_archive
           freshness: null   # static archive, explicitly not monitored
   ```

   Explicit `null` documents "deliberately unmonitored" versus
   "forgotten".

4. Reference the source only from staging models:

   ```sql
   -- models/staging/orders/stg_orders.sql
   select * from {{ source('raw_orders', 'orders') }}
   ```

   Marts and intermediate models use `ref()` to staging, never
   `source()` directly, so lineage and renaming stay in one layer.

5. Validate declaration and freshness on dev:

   ```bash
   dbt ls --select "source:raw_orders" --target dev
   dbt source freshness --select "source:raw_orders" --target dev
   dbt test --select "source:raw_orders" --target dev
   ```

   Read `target/sources.json` for the computed `max_loaded_at` and
   age per table; confirm ages match warehouse reality and timezone
   assumptions.

6. Wire freshness into scheduling deliberately. Options: run
   `dbt source freshness` before the build and fail the job on
   error, or run it as a separate monitored job that alerts without
   blocking. Decide per source criticality with the owner; document
   the choice where the schedule is defined.

7. Tune after two weeks of real data: compare warn/error firings
   against actual incidents. Thresholds that fire without incidents
   get loosened with owner agreement; incidents without firings get
   tightened. Record the reasoning in the YAML description.

## Decision table

| Load pattern | loaded_at_field | Threshold guidance |
|---|---|---|
| Hourly loader, low jitter | `_loaded_at` | warn 2–3h, error 4–6h |
| Daily batch, known window | `_loaded_at` | warn just past window end, error +12h |
| Business-hours only feed | `_loaded_at` | Wider thresholds or weekday-aware alerting; expect weekend age |
| Append with late backfills | `_loaded_at` (max still advances) | Freshness proves loader ran, not completeness; pair with row-count checks |
| Overwrite/full snapshot load | Load timestamp column if present | If none exists, add one in loader; do not fake with event time |
| Static/reference table | none | `freshness: null` with description why |
| No load timestamp available | none yet | Declare source without freshness, file loader fix; never use business time |

## Verification and parity

- `dbt source freshness --select "source:<name>"` result matches a
  manual `max(loaded_at_field)` query and computed age.
- Staging model builds on dev from the declared source; compiled
  SQL shows the expected raw relation for the dev target.
- Source tests pass on current data and were verified against real
  rows (key nullability checked before asserting `not_null`).
- Thresholds justified in writing: cadence measured over at least
  one full business cycle, slack agreed with upstream owner.
- Alert path proven: a forced stale check (tight temporary
  threshold on dev, or test alert) reaches the owner channel.
- Every table in the source either has freshness or explicit
  `freshness: null`; none is silently unconfigured.

## Failure branches

- Freshness errors but loader ran — `loaded_at_field` is event
  time, timezone-shifted, or null on latest rows. Inspect
  `max(loaded_at_field)` vs loader logs; fix field choice.
- Freshness passes but data is incomplete — max load time advances
  on partial loads. Add row-count/volume checks downstream;
  freshness alone never proves completeness.
- `Compilation Error: source not found` — name/table mismatch
  between YAML and `source()` call, or YAML file outside model
  paths. Compare exact strings via `dbt ls`.
- Source resolves to wrong database in dev — database/schema config
  not target-aware. Align with sibling sources' env-var pattern;
  never "fix" by pointing dev at prod raw.
- Warn fires every Monday morning — weekend-quiet feed with
  weekday thresholds. Widen thresholds or make alerting
  calendar-aware with owner agreement.
- Freshness check itself is slow/expensive — `max()` over a huge
  unpartitioned table each run. Use a partitioned/clustered load
  column or the adapter's metadata-based option if available.
- Upstream owner unknown when error fires — that is the incident.
  Add `meta.owner` and escalation path before tightening thresholds.

## Example (good vs bad)

Good: measured cadence, load-time field, per-table override,
explicit unmonitored archive, owner recorded.

```yaml
sources:
  - name: raw_payments
    meta: {owner: payments-platform}
    loaded_at_field: _loaded_at
    freshness:
      warn_after: {count: 3, period: hour}    # hourly loader, measured
      error_after: {count: 6, period: hour}
    tables:
      - name: payments
      - name: payments_archive
        freshness: null  # static, loaded once in 2024
```

Bad: business timestamp as freshness field, tutorial thresholds on
a weekly feed, no owner — pages every weekend, ignored within a
month, real outage missed.

```yaml
sources:
  - name: raw_payments
    loaded_at_field: paid_at                  # business time, quiet weekends
    freshness:
      warn_after: {count: 12, period: hour}   # copied, feed is weekly
      error_after: {count: 24, period: hour}
    tables:
      - name: payments
```

## Eval prompts

1. "Declare a source for hourly-loaded `raw_events.events` with
   `_ingested_at`, set thresholds, and show the dev validation
   commands and expected output checks."
2. "Freshness errors every Monday but data is fine. Diagnose the
   likely causes in order and propose threshold/alerting changes."
3. "Freshness is green but yesterday's orders are missing. Explain
   why, and design the complementary check that would have caught it."
