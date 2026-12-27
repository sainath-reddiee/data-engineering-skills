---
name: pyspark-job-design
description: Use when designing a new PySpark batch job, choosing partitioning, joins, file format, idempotent writes, or reviewing a Spark job structure before implementation. Not for tuning an already-running slow job (use spark-performance-tuning).
license: MIT
metadata:
  author: Stackpile
  version: "1.0"
  category: spark-kafka-aws
  related_tools: "stackpile.dev/tool/pyspark-template, stackpile.dev/tool/spark-partition, stackpile.dev/tool/parquet-designer, stackpile.dev/tool/partition-advisor"
---

# PySpark Job Design

> Scope note: Spark is an adjacent, decision-level area for this skill's author, not a claimed production-ownership area. Treat every config name, default, and API below as version-sensitive: verify against the official Apache Spark documentation for the exact Spark / runtime version (open source, EMR, Databricks, Glue, Dataproc) before shipping. Managed runtimes override defaults.

## When to use
- Designing a new batch ETL/ELT job: sources, transforms, sink, schedule.
- Choosing partition columns, join strategy, and output file layout.
- Making a job safe to rerun (idempotent, backfillable by date partition).
- Reviewing a proposed job skeleton before writing business logic.

## When not to use
- A running job is slow / OOM / skewed → `spark-performance-tuning`.
- Data fits comfortably in one machine or in the warehouse SQL engine; Spark adds operational cost for no gain. Prefer warehouse ELT (dbt/Snowflake) when the data already lives there.
- Streaming semantics (watermarks, state) → `streaming-watermarks-state`.
- Glue-specific job mechanics (bookmarks, DPU, DynamicFrame) → `aws-glue-etl-design`.

## Required inputs
Ask for, or state as explicit assumptions, before designing:
1. Source: format, location, volume per run (rows + GB compressed), schema stability, partition layout already on disk.
2. Grain and keys: primary/business key, event/ingest timestamp, dedupe rule.
3. Sink: table format (Iceberg/Delta/Hudi/plain Parquet), partition columns, consumers and their query patterns.
4. Cadence and SLA: hourly/daily, late-data window, backfill range expected.
5. Runtime: Spark version, cluster/serverless, executor sizing available, catalog (Glue/Hive/Unity/REST).
6. Correctness contract: exactly-once vs at-least-once + dedupe, null handling, schema-evolution policy.

If volume is unknown, design for measurement first: a profiling run that prints row counts, distinct keys, null rates, and bytes per partition. Do not guess partition counts from hope.

## Guardrails
- Verify config names/defaults in official docs for your version; AQE, broadcast thresholds, and adaptive coalescing behaviour changed across Spark 3.x releases.
- Never `collect()` unbounded data to the driver; never `.toPandas()` on a production-sized frame.
- No hardcoded credentials, bucket names, or dates in code; parameterise via job args / environment and the platform's secret store.
- Writes must be idempotent for a given logical date: rerunning the same date produces the same table state, not duplicates.
- Schema is explicit: define a `StructType` or read from the catalog; do not rely on inference over a whole dataset in production.
- Partition columns must be low-to-moderate cardinality and match filter patterns; high-cardinality partition columns create small-file explosions.
- UDFs are a last resort: prefer built-in functions (Catalyst can optimise them, and they avoid Python serialisation per row). If a UDF is unavoidable, consider pandas UDFs (Arrow) and benchmark.
- Log row counts in/out and rejected rows every run; silent row loss is the worst failure mode.

## Workflow
### 1. Frame the job as a contract
Write one paragraph: inputs (with logical date), output table + grain, dedupe rule, late-data rule, rerun semantics. Get this agreed before code.

### 2. Skeleton with explicit schema and parameters
```python
import argparse
from pyspark.sql import SparkSession, functions as F
from pyspark.sql.types import StructType, StructField, StringType, TimestampType, LongType

def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--logical-date", required=True)   # YYYY-MM-DD, from scheduler
    p.add_argument("--source", required=True)
    p.add_argument("--target-table", required=True)
    return p.parse_args()

SCHEMA = StructType([
    StructField("order_id", StringType(), False),
    StructField("customer_id", StringType(), True),
    StructField("order_ts", TimestampType(), False),
    StructField("amount_cents", LongType(), True),
])

def main():
    args = parse_args()
    spark = (SparkSession.builder.appName("orders_daily")
             .config("spark.sql.session.timeZone", "UTC")
             .getOrCreate())
    raw = (spark.read.schema(SCHEMA).parquet(args.source)
           .where(F.col("order_ts") >= F.lit(args.logical_date))
           .where(F.col("order_ts") < F.date_add(F.lit(args.logical_date), 1)))
    # ... transforms ...
    spark.stop()

if __name__ == "__main__":
    main()
```
Notes: set the session timezone deliberately; timestamp partition boundaries silently shift otherwise. The logical date comes from the scheduler (Airflow data interval), never `current_date()` inside the job — backfills must be reproducible.

### 3. Dedupe deterministically
```python
from pyspark.sql import Window
w = Window.partitionBy("order_id").orderBy(F.col("ingested_at").desc(), F.col("source_seq").desc())
deduped = (raw.withColumn("rn", F.row_number().over(w))
              .where(F.col("rn") == 1).drop("rn"))
```
A tie-breaker beyond the timestamp is required; equal timestamps with no secondary key make reruns non-deterministic.

### 4. Choose join strategy deliberately
```python
# Small dimension (< broadcast threshold, verify default in docs): broadcast hint
joined = fact.join(F.broadcast(dim), on="customer_id", how="left")

# Large-large: ensure both sides partitioned on the join key, check explain()
joined.explain("formatted")
```
Read the physical plan: look for `BroadcastHashJoin` vs `SortMergeJoin`, exchange (shuffle) nodes, and skew hints. Do not sprinkle hints without reading the plan.

### 5. Write idempotently, partitioned for readers
Plain Parquet overwrite of one date partition:
```python
(out.withColumn("dt", F.to_date("order_ts"))
    .write.mode("overwrite")
    .option("partitionOverwriteMode", "dynamic")  # only touched partitions replaced
    .partitionBy("dt")
    .parquet(target_path))
```
Verify `partitionOverwriteMode` semantics in docs for your version. For Iceberg/Delta, prefer `MERGE INTO` / overwrite-partitions APIs of that format over raw file writes — see `iceberg-table-maintenance`.

### 6. Size partitions/files from bytes, not vibes
Target roughly 128–512 MB per output file (confirm against your engine's guidance). Estimate: `files ≈ output_GB / 0.256`. Use `repartition(n, "dt")` before write only when the natural parallelism produces tiny/huge files; unnecessary repartition = unnecessary shuffle.

### 7. Add run-level observability
Print/emit: input rows, output rows, rejected rows, distinct keys, min/max event time, duration. Fail the job if output rows = 0 when input > 0, unless empty is a documented valid case.

## Decision table
| Decision | Choose | When |
|---|---|---|
| Engine | Warehouse SQL/dbt | Data already in warehouse, transforms are SQL-expressible |
| Engine | PySpark | Data in lake/object storage, heavy joins, ML/feature prep, non-SQL logic |
| Format | Iceberg/Delta | Need MERGE, time travel, schema evolution, concurrent writers |
| Format | Plain Parquet | Immutable append-only, single writer, simple consumers |
| Join | Broadcast | One side small enough to fit executor memory comfortably |
| Join | Sort-merge | Both sides large; co-partition on key |
| Partition col | Date (`dt`) | Time-filtered queries, daily loads, retention by age |
| Partition col | Date + low-card category | Queries always filter both; category < ~100 values |
| Write mode | Dynamic partition overwrite / MERGE | Reruns and backfills expected (almost always) |
| Write mode | Append | Only with a dedupe/merge step downstream, documented |

## Verification and parity
- Run on a sampled/fixed date twice; assert identical row count and identical checksum aggregate (e.g. `sum(hash(...))` over key columns, or count + sum of measures) both times.
- Reconcile against source: counts per date, sum of amount columns, distinct keys — tolerance zero for counts, documented tolerance for floats.
- Backfill test: rerun an older date after a newer date has loaded; confirm newer partitions untouched.
- `explain("formatted")` reviewed; no unexpected Cartesian product, no `BroadcastNestedLoopJoin` on large data.
- Null/key checks: no null primary keys, no duplicate keys at declared grain.
- Schema check: output schema matches contract exactly (names, types, nullability).

## Failure branches
- **Executor OOM**: check skew and partition sizes first (`spark-performance-tuning`); raising memory blindly masks skew and raises cost.
- **Small files**: too many partitions / over-partitioned output → coalesce on write or compact (Iceberg rewrite); fix the producer, not just the symptom.
- **Duplicate rows after rerun**: write mode is append or static overwrite replaced wrong partitions → switch to dynamic overwrite/MERGE and add a uniqueness assertion.
- **Late data missing**: logical-date filter uses event time but late events arrive after the window → widen lookback (reprocess N days) or use ingest-time partitioning with event-time dedupe; document the trade-off.
- **Schema drift breaks read**: new/renamed source column → explicit schema + contract test in CI; decide additive-only vs breaking-change process with producers.
- **Driver OOM**: something collected to driver (collect, toPandas, huge broadcast) → remove or bound it.

## Example: good vs bad
Bad: reads whole bucket with inferred schema, filters `current_date()`, appends, `collect()`s a summary list, partitions by `customer_id`.
```python
df = spark.read.json("s3://bucket/events/")          # inference, full scan
df = df.where(F.current_date() == F.to_date("ts"))   # not backfillable
df.write.mode("append").partitionBy("customer_id").parquet(out)  # dupes + tiny files
```
Good: parameterised logical date, explicit schema, deterministic dedupe, dynamic partition overwrite by `dt`, counts logged and asserted (skeleton in Workflow).

## Deep-dive: sizing, testing, and operability checklist
### Executor and parallelism starting point
- Estimate input size compressed and uncompressed; Spark reads decompress, so memory math uses uncompressed.
- Cores: total executor cores roughly match shuffle partitions you can feed; idle cores still bill.
- A common starting shape is 4-5 cores per executor with memory scaled to partition size - verify against your platform's guidance, then measure GC and spill before adjusting.
- Driver memory sized for plans, broadcast variables, and collected aggregates only; if the driver needs gigabytes, something is being collected that should not be.
### Local testing strategy
```python
# Unit-test transforms as pure DataFrame functions with tiny fixtures
def add_dt(df):
    return df.withColumn("dt", F.to_date("order_ts"))

def test_add_dt(spark):
    src = spark.createDataFrame(
        [("o1", "2026-12-27 10:00:00")], ["order_id", "order_ts"])
    out = add_dt(src.withColumn("order_ts", F.to_timestamp("order_ts")))
    assert str(out.first()["dt"]) == "2026-12-27"
```
- Keep transforms as functions taking and returning DataFrames; I/O at the edges. That makes unit tests fast and the job reviewable.
- Integration test on a fixed sampled date in CI or staging with the real catalog/table format; assert counts, sums, schema.
- Contract test: input schema fixture fails loudly when a producer renames/drops a column.
### Code organisation
- One job = one entrypoint, shared transforms in a versioned library/wheel, not copy-pasted between jobs.
- Config (paths, tables, thresholds) injected, never edited in code per environment.
- Dependencies pinned; custom jars/wheels versioned and deployed with the job definition.
### Scheduling and dependencies
- Scheduler owns logical date, retries with backoff, and upstream readiness (partition exists, row count sane) - the Spark job should not sleep-poll for inputs.
- Alert on duration trend and input-size trend, not only hard failure; silent volume drops precede correctness incidents.
- Backfill runbook: command with date range, expected runtime, verification query, and who approves large backfills.
### Security and governance
- Service identity per job with least-privilege read/write prefixes and catalog grants.
- PII columns identified in the contract; masking/tokenisation applied at the earliest layer that needs it, logs never print raw rows.
- Lineage emitted (OpenLineage or platform equivalent - verify support) so impact analysis does not depend on memory.
### Pre-launch review questions
1. What happens on rerun, on backfill, on late data, on empty input, on schema drift? (Each needs a one-line answer.)
2. Where are counts reconciled, and who gets paged when they diverge?
3. What is the cost per run at current volume, and at 3x volume?
4. Which config values were verified in official docs for this runtime version, and where is that recorded?

## Eval prompts
1. "Design a daily PySpark job that loads orders from S3 Parquet into an Iceberg table, rerunnable for any past date." — Expect: logical-date parameter, explicit schema, dedupe with tie-breaker, MERGE/dynamic overwrite, reconciliation checks; no `current_date()`, no append.
2. "Our job partitions output by user_id and now has 2 million tiny files. Fix the design." — Expect: partition cardinality diagnosis, date partitioning, file-size math, compaction for existing files, consumer query patterns checked.
3. "Should this transform be Spark or dbt on Snowflake?" — Expect: decision based on where data lives, SQL-expressibility, cost/ops trade-off, not a reflexive Spark answer; honest note to verify runtime specifics in docs.
