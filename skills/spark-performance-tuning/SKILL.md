---
name: spark-performance-tuning
description: Use when a Spark/PySpark job is slow, OOMing, skewed, shuffling excessively, or producing small files, and you need evidence-led diagnosis from the Spark UI, explain plans, and stage metrics before changing configs.
license: MIT
metadata:
  author: Stackpile
  version: "1.0"
  category: spark-kafka-aws
  related_tools: "stackpile.dev/tool/spark-skew-shuffle-estimator, stackpile.dev/tool/spark-sizing, stackpile.dev/tool/spark-partition, stackpile.dev/tool/explain-visualizer"
---

# Spark Performance Tuning

> Scope note: Spark is an adjacent, decision-level area for this skill's author, not a claimed production-ownership area. Config names, defaults (AQE, broadcast threshold, shuffle partitions), and UI details are version/runtime-specific — verify against official Apache Spark docs and your platform (EMR/Databricks/Glue/Dataproc) docs before changing production settings.

## When to use
- A job's runtime regressed, or one stage dominates total time.
- Executor OOM, GC thrash, spill to disk, or "container killed" errors.
- Skew: a few tasks run far longer than the median.
- Excessive shuffle, small files, or a suspiciously expensive join/aggregation.

## When not to use
- Designing a job from scratch → `pyspark-job-design` (tuning a bad design has limits).
- The bottleneck is upstream (source throttling, warehouse queue) — prove it is Spark first.
- Streaming latency/state problems → `streaming-watermarks-state`.
- Cost-only questions with no performance symptom: still start from stage metrics, but frame as cost-per-run, not speed.

## Required inputs
1. Spark UI evidence: stage list with durations, task duration distribution (median vs max), shuffle read/write per stage, spill metrics.
2. The physical plan: `df.explain("formatted")` output for the expensive action.
3. Data sizes: input GB/rows per source, output size, partition counts before/after shuffles.
4. Current configs: executor cores/memory, `spark.sql.shuffle.partitions`, AQE on/off, broadcast threshold — as actually set, not assumed defaults.
5. History: when did it regress, what changed (data volume, code, config, runtime version)?

Refuse to tune from a single "it's slow" report. The first deliverable is a diagnosis with numbers.

## Guardrails
- One change at a time, measured on the same input slice; record before/after stage times. Shotgun config changes make regressions unattributable.
- Verify every config name/default in official docs for your version; several defaults changed across Spark 3.0–3.5 and managed runtimes override them.
- More executors/memory is the last lever, not the first: it hides skew and multiplies cost.
- Never disable AQE or adaptive features globally to fix one query without evidence; prefer targeted hints/configs.
- Salting, repartitioning, and caching all cost shuffles/memory — justify each with the metric it should move.
- Cache only frames reused multiple times, and `unpersist()` when done; caching a frame used once is pure overhead.
- Keep a revert point: previous config/code version recorded before the change.

## Workflow
### 1. Localise: which stage, which operation
In the Spark UI, sort stages by duration. For the top stage, compare task duration median vs max, and shuffle read size vs input size. Classify:
- Max ≫ median task time → skew or straggler.
- Uniformly slow tasks + large shuffle → shuffle volume / partition count problem.
- Spill (memory/disk) > 0 → partitions too large for executor memory, or aggregation state too big.
- One task, huge input → partition count too low upstream (e.g. single large file, `coalesce(1)`).

### 2. Read the plan before touching configs
```python
df.explain("formatted")
```
Look for: `Exchange` (shuffle) count and partitioning, join type (`BroadcastHashJoin` vs `SortMergeJoin` vs nested loop), `Sort` before aggregation, filter pushdown into scan (`PushedFilters`), and whether AQE re-planned at runtime (AQE sections in UI SQL tab).

### 3. Quantify skew
```python
from pyspark.sql import functions as F
(df.groupBy("join_key").count()
   .orderBy(F.desc("count")).show(20))
# Null / sentinel keys are classic skew sources:
df.where(F.col("join_key").isNull()).count()
```
If one key holds a large share of rows, no partition count fixes it — that key's data lands on one task.

### 4. Fix skew with evidence
Options, in order of preference:
1. Filter/route the hot key separately (e.g. null keys don't need to join), union results.
2. Broadcast the small side so the large side never shuffles.
3. Salt the hot key:
```python
salted = fact.withColumn("salt", (F.rand() * 16).cast("int"))
dim_salted = dim.withColumn("salt", F.explode(F.array([F.lit(i) for i in range(16)])))
joined = salted.join(dim_salted, on=["join_key", "salt"], how="left").drop("salt")
```
Verify AQE skew-join handling (`spark.sql.adaptive.skewJoin.enabled` and related thresholds) in docs first — on modern Spark it may already split skewed partitions, making manual salting unnecessary.

### 5. Right-size shuffle partitions
Rule of thumb to verify, not gospel: aim for shuffle partitions holding roughly 128–256 MB each.
```python
# partitions ≈ shuffle_bytes / target_partition_bytes
spark.conf.set("spark.sql.shuffle.partitions", "400")
```
With AQE coalescing enabled, an initially high value is safer than a low one — confirm behaviour in your version's docs. Too few partitions → spill/OOM; too many → scheduling overhead and small files.

### 6. Reduce shuffle before resizing it
- Filter and project early (only needed columns/rows enter the shuffle).
- Pre-aggregate before joining when semantics allow.
- Replace `distinct()` + join patterns with semi/anti joins where correct.
- Check for accidental cartesian joins (missing join condition, inequality-only conditions).

### 7. Memory/GC/spill
- Spill with uniform tasks → increase partitions or executor memory; check `spark.memory.fraction`/storage vs execution split in docs before changing.
- Long GC pauses → too many small objects (Python UDFs, wide rows), executor heap too large for core count; common guidance is ~4–5 cores per executor — verify against platform docs, don't cargo-cult.
- Python UDF in the hot path → replace with built-ins or pandas UDFs; benchmark the delta.

### 8. Small files on write
Count output files and median size. Fix at the producer: `coalesce`/`repartition` to file-size target, or table-format compaction (`iceberg-table-maintenance`). Reading millions of tiny files will look like "Spark is slow" in every downstream job.

## Decision table
| Symptom | Likely cause | First move |
|---|---|---|
| Max task ≫ median | Key skew / null-key pileup | Key distribution query; route hot key, broadcast, or salt |
| All tasks slow, huge shuffle read | Shuffle volume, too few partitions | Reduce columns/rows pre-shuffle; raise shuffle partitions |
| Spill > 0, OOM executors | Partition/state too large | More partitions; then memory; check aggregation cardinality |
| Driver OOM | collect/toPandas/huge broadcast | Remove driver collection; bound broadcast size |
| One stage, one task | `coalesce(1)`, single file, low parallelism source | Repartition after read; fix upstream file layout |
| Fast stages, slow job | Scheduling overhead, tiny tasks, many stages | Fewer partitions, combine actions, check small files |
| Join stage dominates | Wrong join strategy | Read plan; broadcast small side or co-partition |
| Regression after data growth | Fixed partitions vs growing data | AQE + partition sizing from bytes, alert on input size |

## Verification and parity
- Same input slice, before/after: total runtime, top-stage duration, shuffle bytes, spill, max/median task ratio.
- Output parity is non-negotiable: row count, distinct keys, sum of measures identical pre/post change (tuning must not change results). Salting and join-strategy changes especially need this check.
- Cost check: executor-hours / DPU-hours per run, not just wall-clock; a 2× faster job on 4× resources is a regression.
- Re-run at production scale or a representative large slice; small-sample tuning misleads (broadcast thresholds, skew visibility).

## Failure branches
- **Tuning helps locally, not in prod**: data distribution differs (skew only at scale) → profile production key distribution, anonymised aggregates are enough.
- **AQE already handling it**: manual salting/repartition now double-shuffles → remove manual fix, keep measured config.
- **OOM persists after memory raise**: skew or unbounded state (e.g. `groupBy` on near-unique key with huge lists, `collect_list`) → fix the operation, not the heap.
- **Faster but wrong**: join hint changed semantics (broadcast with duplicate keys is fine; outer-join reordering may not be) → parity check catches it; revert.
- **Small-file fix slows writes**: coalesce to too few files serialises write → target file size math, not file count minimisation.
- **Config has no effect**: managed runtime overrides it, or config set after session creation where it must be set at submit → verify in Spark UI Environment tab what actually applied.

## Example: good vs bad
Bad: "Job is slow, doubled executors and memory, set shuffle partitions to 2000, disabled AQE." No stage evidence, cost up, skew untouched, nothing attributable.
Good: "Stage 7 (sort-merge join) = 68% of runtime; max task 41 min vs median 38 s; key distribution shows null customer_id = 31% of rows. Nulls don't need the join: split, join non-nulls, union. Result: stage 7 max task 52 s, runtime −61%, output counts/sums identical, executor-hours −58%."

## Deep-dive: reading the Spark UI like evidence
### SQL tab and query plans
- Compare the executed plan (post-AQE) with the initial plan; AQE re-planning explains many "config had no effect" mysteries.
- Look at exchange data sizes per shuffle: a shuffle moving 10x the input size signals a join/aggregation design problem, not a sizing problem.
- Check scan metrics: files read, bytes read, partitions pruned. Reading 2 TB to return 1 GB means predicate/partition pruning failed upstream.
### Stage and task metrics that matter
| Metric | Healthy sign | Investigate when |
|---|---|---|
| Task duration p50 vs max | Within ~2-3x | Max > 10x median (skew/straggler) |
| GC time / task time | Small single-digit % | >10% sustained |
| Shuffle spill (memory/disk) | Zero or rare | Any sustained spill in hot stage |
| Input size per task | Roughly uniform | Few tasks hold most bytes |
| Scheduler delay | Negligible vs task time | Tiny tasks, overhead-dominated |
### Common plan pathologies
- `BroadcastNestedLoopJoin` on large data: inequality/cross join in disguise; rewrite the condition or pre-filter.
- Repeated exchanges on the same key: chain of joins/aggregations re-shuffling; consider co-partitioning or restructuring.
- `Sort` + `Window` over a huge partition: window partition key too coarse (e.g. whole dataset) - a design fix, not a config fix.
- Python UDF nodes in the hot path with no predicate pushdown around them.
### Caching discipline
```python
cached = expensive_df.persist()   # only if reused by 2+ actions
try:
    a = cached.groupBy("k").count()
    b = cached.where(F.col("flag")).count()
finally:
    cached.unpersist()
```
- Verify storage level choice in docs; memory-only cache that spills/evicts silently can be slower than recompute.
- Checkpointing (truncating lineage) helps iterative/long-lineage jobs; it writes to storage and costs time - justify it.
### Benchmark protocol
1. Freeze input slice and code; record baseline stage metrics + output parity numbers.
2. Change one variable; rerun same slice; compare stage time, shuffle, spill, executor-hours.
3. Promote only if parity holds and cost per run improves or SLA requires the spend.
4. Record the experiment (hypothesis, change, result) in the job's runbook so the next tuner does not repeat it.
### When to stop tuning
- If the top stage is I/O-bound on source/sink throughput, Spark configs will not save you; fix layout, format, or source limits.
- If runtime meets SLA at acceptable cost, further tuning is risk without reward; spend effort on correctness and observability instead.

### Escalation and handover
- If two measured experiments fail to move the dominant stage, escalate with evidence: stage metrics, plans, key distributions, experiments tried. "Job slow, please help" without artifacts wastes the escalation.
- Hand over the benchmark protocol results and parity numbers; the next engineer should reproduce your baseline in minutes.
- File the root cause against the design (layout, keying, join shape) when tuning only mitigates; schedule the design fix instead of permanent config heroics.
- Re-check after data growth milestones: a job tuned at 100 GB/day is not tuned at 1 TB/day; put input-size alerts on the job.
- Keep configs in version control with comments linking to the experiment that justified each non-default value; uncommented magic numbers get cargo-culted into other jobs.
### Cost-performance reporting
Report every tuning result as three numbers: runtime, executor/DPU-hours, output parity status. Runtime-only wins that double cost, and cost wins that break parity, are both failures wearing a costume.

## Eval prompts
1. "Spark job OOMs on executors; team wants to double memory." — Expect: ask for stage/task metrics and key distribution first, check skew/spill/partition size, memory as later lever, parity + cost verification.
2. "One task in the join stage runs 40× longer than others." — Expect: skew diagnosis query, null/hot key handling, AQE skew-join check in docs before manual salting.
3. "Tune shuffle partitions for a 2 TB shuffle." — Expect: partition-size math (~128–256 MB target → thousands of partitions), AQE coalescing note with verify-in-docs caveat, measure before/after on same slice.
