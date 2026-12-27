---
name: streaming-watermarks-state
description: Use when designing or debugging streaming aggregation/state - event time vs processing time, watermark delay, allowed lateness, window types, state TTL/size, exactly-once claims, and late-data handling in Spark Structured Streaming, Flink, or Kafka Streams.
license: MIT
metadata:
  author: Stackpile
  version: "1.0"
  category: spark-kafka-aws
  related_tools: "stackpile.dev/tool/streaming-gen, stackpile.dev/tool/kafka-lag, stackpile.dev/tool/preset-apache-flink-stream-processing, stackpile.dev/tool/skill-streaming-and-messaging-systems"
---

# Streaming Watermarks and State

> Scope note: streaming engines are an adjacent, decision-level area for this skill's author, not a claimed production-ownership area. Watermark, state-store, and exactly-once semantics differ materially between Spark Structured Streaming, Flink, and Kafka Streams and change across versions — verify every semantic claim against the official documentation of your exact engine/version before designing around it.

## When to use
- Windowed aggregation over event time (counts/sums per minute/hour/day) from Kafka/Kinesis/files.
- Late/out-of-order events arriving after windows should close.
- State growing unbounded, checkpoint size/time exploding, streaming job falling behind.
- Choosing output mode / emit strategy: early, on-time, late, retractions.
- Reviewing an "exactly-once" claim end to end.

## When not to use
- Batch suffices: if latency SLA is hours, scheduled batch with lookback is simpler, cheaper, and easier to make correct. Streaming is a latency purchase — price it.
- Simple stateless transform/filter/route: no watermarks or state needed; don't invent them.
- Kafka consumer throughput/rebalance problems → `kafka-consumer-lag-triage`.
- Topic/partition design → `kafka-topic-design`.

## Required inputs
1. Event time source: which field, clock quality at producers, expected out-of-orderness distribution (measure it: event time vs arrival time percentiles).
2. Latency SLA: how fresh must results be, and how final? (provisional + corrected vs wait-for-complete)
3. Window definition: tumbling/sliding/session, size, slide, keys and key cardinality.
4. Late policy: allowed lateness, late data destination (update, side output/DLQ, drop), downstream tolerance for updates/retractions.
5. State: what's stored per key, TTL/eviction, state backend, checkpoint location/interval, recovery time objective.
6. Sink semantics: idempotent upsert vs append, transactional support, dedupe keys.

## Guardrails
- Verify watermark/state/output-mode semantics in your engine's official docs; the same words mean different things in Spark, Flink, and Kafka Streams.
- Watermark delay is a measured trade-off (completeness vs latency), not a default to copy. Derive from observed event-time lag distribution.
- Unbounded state is a outage on a timer: every stateful operation needs TTL/eviction reasoning and state-size monitoring.
- Exactly-once is an end-to-end property (source offsets + state/checkpoint + sink transactions/idempotency). A streaming engine alone does not grant it; name the sink mechanism.
- Processing-time windows hide late-data problems until they become correctness incidents; use event time when event time exists.
- Checkpoint/state storage on durable object storage with lifecycle protection; losing checkpoints = reprocessing or data loss depending on source retention.
- Schema/clock bugs at producers (event time in seconds vs millis, timezone-naive timestamps) must be validated at ingestion; watermarks amplify bad clocks into dropped data.

## Workflow
### 1. Measure out-of-orderness before setting anything
Compute arrival_time − event_time percentiles (p50/p95/p99/max) per source over representative days, including producer outage/replay periods. Watermark delay candidates come from this distribution plus the latency SLA: e.g. p99 lag 4 min + SLA tolerance → 5–10 min watermark delay, with allowed lateness beyond it handled explicitly.

### 2. Define time semantics in writing
```text
event_time      = producer timestamp field X (UTC, epoch millis)
watermark       = max event_time seen − delay D
window          = tumbling 5 min on event_time, keyed by account_id
allowed lateness= L beyond window end; later events -> side output
output          = upsert by (account_id, window_start); updates overwrite
```
Every stakeholder (producer, consumer, on-call) should be able to read this block and predict behaviour for a 1-hour-late event.

### 3. Implement (Spark Structured Streaming illustration — verify per version)
```python
from pyspark.sql import functions as F

events = (spark.readStream.format("kafka")
          .option("kafka.bootstrap.servers", brokers)
          .option("subscribe", "orders.v1")
          .option("startingOffsets", "latest")
          .load())

parsed = events.select(F.from_json(F.col("value").cast("string"), schema).alias("e")).select("e.*")

windowed = (parsed
    .withWatermark("event_ts", "10 minutes")          # verify semantics in docs
    .groupBy(F.window("event_ts", "5 minutes"), F.col("account_id"))
    .agg(F.count("*").alias("n"), F.sum("amount").alias("total")))

query = (windowed.writeStream
    .outputMode("append")                              # append vs update vs complete: verify
    .format("parquet")                                 # or foreachBatch upsert to table
    .option("checkpointLocation", "s3://bucket/checkpoints/orders-agg/")
    .option("path", "s3://bucket/silver/orders_agg/")
    .trigger(processingTime="1 minute")
    .start())
```
Key checks in docs: in append mode with watermark, rows emit only after watermark passes window end (latency = window + delay); update mode emits changes and needs an upsert-capable sink; state cleanup timing follows watermark + allowed lateness (Spark: watermark is the lateness bound for aggregation state — verify exact behaviour for your operation/version).

### 4. Flink / Kafka Streams equivalents (concept map, verify names)
- Flink: `WatermarkStrategy.forBoundedOutOfOrderness(Duration)`, `allowedLateness`, side outputs for late data, state TTL via `StateTtlConfig`, checkpointing + savepoints.
- Kafka Streams: window grace period, `suppress` for final results, state stores with retention, exactly-once processing guarantee config (`processing.guarantee`) — scope is Kafka-to-Kafka.
Do not port configs between engines by analogy; port the semantics block from step 2 and re-derive settings from that engine's docs.

### 5. State sizing and TTL
Estimate: keys × state-per-key × window retention. Example: 2M accounts × ~200 B aggregate state × windows retained (delay+lateness) — compute and compare with state backend limits. Set TTL where the engine supports it; monitor state size, checkpoint duration, and restore time. Key cardinality surprises (session ids instead of account ids) are the usual state explosion.

### 6. Late-data path
Decide and implement one: (a) allowed lateness updates the window (sink must upsert), (b) side output to late-events topic/table for batch correction, (c) drop with metrics. Silent dropping is not a policy. Emit late-event count/age metrics either way.

### 7. Recovery and replay
Test: kill the job, restart from checkpoint; assert no lost windows and duplicates only where sink idempotency absorbs them. Document replay procedure: reset offsets + clear state/checkpoint is a data-correctness operation requiring downstream coordination, not a restart flag.

## Decision table
| Decision | Choose | When |
|---|---|---|
| Engine model | Batch + lookback | Latency SLA in hours; correctness > freshness |
| Engine model | Streaming | Freshness SLA minutes/seconds justifies ops cost |
| Watermark delay | From measured p95–p99 lag | Always; revisit when producer behaviour changes |
| Output mode | Append (final only) | Consumers need final windows, can wait delay+lateness |
| Output mode | Update/upsert | Provisional results wanted, sink supports upsert |
| Late policy | Allowed lateness + upsert | Late corrections must land in main table |
| Late policy | Side output + batch fix | Main path stays clean, corrections audited |
| State | TTL bounded | Key space large/churning |
| State | Window-bounded only | Aggregation state cleaned by watermark (verify) |
| Exactly-once | Transactional/idempotent sink + checkpointed offsets | Claim only with all three legs proven |

## Verification and parity
- Synthetic stream test: on-time, out-of-order-within-delay, late-within-lateness, too-late events; assert window results and side-output contents exactly.
- Batch parity: recompute a day's windows in batch from raw events; streaming output matches within documented late-data tolerance.
- Restart test from checkpoint mid-window; results unchanged.
- State metrics dashboard: state size, checkpoint duration/failures, watermark lag (now − watermark), late-event rate.
- Producer clock validation: reject/quarantine events with event_time implausibly future/past; alert on rate.

## Failure branches
- **Windows never emit**: watermark not advancing (idle partition/source, event-time field null/wrong unit) → check watermark lag metric, idleness handling in docs, timestamp parsing.
- **Data dropped as late**: watermark delay < real out-of-orderness, or one fast producer advancing watermark for all → per-source measurement, delay increase vs latency trade-off, consider per-partition watermark/idleness settings (engine-specific, verify).
- **State/checkpoint growth**: key cardinality or TTL missing, allowed lateness huge → state audit by key, TTL, shorten lateness with late side-output.
- **Duplicates downstream after restart**: sink not idempotent/transactional → upsert keys, transactional sink, dedupe; stop claiming exactly-once until proven.
- **Job falling behind (processing time > trigger interval)**: per-batch cost, state size, sink throughput → profile like any Spark/Flink job; watermark delay is not the fix for throughput.
- **Clock skew event poison**: future-dated events yank watermark forward, everything else becomes late → future-event guard/quarantine at ingestion.

## Example: good vs bad
Bad: `withWatermark("ts", "0 seconds")` copied from a tutorial, append mode, consumers complain results are missing late orders, state grows forever, "exactly-once" claimed because Kafka is involved.
Good: measured p99 lag 6 min → watermark delay 10 min, allowed lateness handled via upsert sink + late side-output table, state TTL set, watermark-lag and late-rate alerts, batch-parity check nightly, exactly-once claim scoped to checkpointed offsets + idempotent MERGE sink.

## Deep-dive: joins, deduplication, and operational tuning
### Stream-stream and stream-table joins
- Stream-stream joins need time bounds (window/interval conditions) or state grows forever; the join condition must bound how long each side waits for matches - verify how your engine expresses and enforces this.
- Stream-static/table joins: dimension freshness vs lookup cost; broadcast small dimensions, cache with TTL, and decide behaviour when the dimension row is missing/late.
- Temporal joins (Flink) / lookup joins have engine-specific semantics for late dimension updates; read those docs sections before promising correctness.
### Deduplication state
```text
Dedupe key: event_id (producer-generated, stable across retries)
State: seen ids retained for dedupe horizon H (e.g. 24h) with TTL
Trade-off: longer H catches later duplicates, costs state size
Duplicates after H: absorbed downstream by idempotent upsert, or accepted
```
Without stable event ids, dedupe is guesswork; push id generation to producers as a contract.
### Checkpointing and recovery objectives
- Checkpoint interval trades overhead vs replay amount on failure; measure checkpoint duration and align trigger/interval settings per engine docs.
- State backend choice (heap vs RocksDB in Flink; state store configs in Spark/Kafka Streams) affects state size limits, checkpoint speed, and restore time - verify current options/limits.
- Savepoints/manual snapshots before upgrades or logic changes (Flink) / checkpoint compatibility across code changes (Spark) are version-sensitive; test upgrade + restore in staging with production-like state.
- Recovery time = state restore + source replay to catch up; measure it in a drill, compare with SLA, and size parallelism/headroom accordingly.
### Parallelism and key skew in streaming
- Parallelism bounded by source partitions (Kafka) and key distribution; a hot key serialises its stateful operator regardless of parallelism.
- Rescaling stateful jobs redistributes state; some engines/operations restrict rescaling - verify before planning capacity changes.
- Backpressure signals (Flink) / batch duration vs trigger interval (Spark) / consumer lag (Kafka Streams) are the saturation metrics; dashboard them per operator where supported.
### Testing streaming logic
- Deterministic unit tests with synthetic event sequences and controlled watermarks (engine test harnesses - verify availability per engine).
- Replay a recorded production slice through staging; compare outputs with batch recomputation.
- Chaos drills: kill task/job, pause source, inject late/duplicate/clock-skewed events; assert documented behaviour each time.
### When streaming is the wrong answer (say so)
If consumers check results hourly, if late data dominates, or if the team cannot staff streaming on-call, batch with lookback plus a freshness SLA is the honest architecture. Recommending against streaming when it does not pay is part of this skill.

### Freshness vs completeness contract with consumers
Publish the contract consumers actually experience: provisional results within X, final results by Y (window + watermark delay + allowed lateness), late corrections via Z path, and how consumers distinguish provisional from final. Most streaming disputes are unspoken contract mismatches, not engine bugs.
### Operational dashboard minimum
Watermark lag, input rate vs processing rate, state size, checkpoint duration/failures, late-event rate, DLQ/side-output rate, sink error rate, consumer lag of the source. Alert on watermark stall and checkpoint failure first; they precede data loss.
### Upgrade and change management
- Logic changes to stateful jobs are state-compatibility changes; test restore-from-checkpoint/savepoint with new code in staging.
- Watermark/lateness changes alter emitted results for in-flight windows; deploy with consumer communication and a parity check window.
- Keep the previous job version deployable until the new version proves parity on live traffic.

### Final gate
Ship only when the semantics block (event time, watermark delay, lateness, output mode, late path, state TTL, sink idempotency) is written, synthetic late/duplicate tests pass, restart-from-checkpoint is proven, and watermark/state alerts exist. Streaming correctness is designed, not tuned into existence.

Revisit watermark delay and lateness quarterly against measured producer lag; producer behaviour drifts, and yesterday's correct delay quietly becomes today's dropped data.

## Eval prompts
1. "Aggregate orders per 5 minutes; events arrive up to 15 minutes late; dashboard needs results within 2 minutes." — Expect: provisional update/upsert vs final append trade-off, watermark from measured lag, allowed lateness, sink requirements, honest latency math.
2. "Streaming job state is 800 GB and checkpoints take 20 minutes." — Expect: key cardinality/TTL/lateness audit, state-per-key math, backend/checkpoint options with verify-in-docs caveat.
3. "Is our pipeline exactly-once?" — Expect: end-to-end legs (source, state/checkpoint, sink), duplicate-on-restart test, no claim from engine alone.
