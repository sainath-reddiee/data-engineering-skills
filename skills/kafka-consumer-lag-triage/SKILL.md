---
name: kafka-consumer-lag-triage
description: Use when a Kafka consumer group is lagging, falling behind, rebalancing repeatedly, or processing slower than producers, and you need to separate throughput, skew, rebalance, poison-message, and downstream causes with evidence.
license: MIT
metadata:
  author: Stackpile
  version: "1.0"
  category: spark-kafka-aws
  related_tools: "stackpile.dev/tool/kafka-lag, stackpile.dev/tool/kafka-partitions, stackpile.dev/tool/kafka-config, stackpile.dev/tool/log-triage-studio"
---

# Kafka Consumer Lag Triage

> Scope note: Kafka is an adjacent, decision-level area for this skill's author, not a claimed production-ownership area. Client configs, rebalance protocols (eager vs cooperative, KIP-848 consumer group protocol), and managed-service metrics differ by version/provider — verify against official Apache Kafka / provider docs before changing production consumer settings.

## When to use
- Consumer lag growing, or time-to-consume (lag in seconds) breaching SLA.
- Rebalance storms, members joining/leaving, processing stalls.
- One partition lagging while others are caught up.
- After a deploy, traffic spike, or downstream outage, consumers not recovering.

## When not to use
- Designing a new topic/partitions → `kafka-topic-design`.
- Messages failing schema validation → `schema-registry-avro-evolution` (but poison messages appear below as a lag cause).
- Producer-side throughput/latency problems with no consumer lag.
- Exactly-once/stream-processing state issues → `streaming-watermarks-state`.

## Required inputs
1. Lag per partition (not just total), lag trend over time, and produce rate vs consume rate.
2. Consumer group state: member count, assignments, rebalance frequency, session/heartbeat settings as configured.
3. Per-message processing time and where it goes (DB call, API call, CPU), error/retry rates.
4. Recent changes: deploys, config changes, traffic changes, downstream incidents, partition count changes.
5. Kafka/client versions and provider (MSK/Confluent/self-hosted) — metric names and protocol behaviour depend on it.

## Guardrails
- Verify config names/defaults and rebalance protocol behaviour in official docs for your client version; defaults for `max.poll.interval.ms`, session timeouts, and assignment strategies have changed across versions.
- Never "fix" lag by resetting offsets forward without an explicit data-loss decision from the data owner; skipping messages is data loss, not triage.
- Never increase `max.poll.records` / fetch sizes blindly to catch up: bigger batches worsen rebalance timeouts and downstream overload.
- Scaling consumers beyond partition count does nothing (extra members idle). Check partitions vs members first.
- Retries inside the consumer against a struggling downstream amplify the outage; bounded retries + backoff + DLQ, always.
- Record lag, rates, and the change made, with timestamps — lag incidents recur and trend evidence beats memory.

## Workflow
### 1. Quantify: how much lag, where, since when
```bash
kafka-consumer-groups.sh --bootstrap-server <brokers> \
  --describe --group orders-processor
# Columns: TOPIC PARTITION CURRENT-OFFSET LOG-END-OFFSET LAG CONSUMER-ID HOST
```
Interpretation:
- Lag on all partitions, growing → systemic: throughput, downstream, or rebalance.
- Lag on one/few partitions → skew (hot key), a stuck member, or poison message on that partition.
- Lag large but shrinking steadily → recovery in progress; compute time-to-catch-up = lag ÷ (consume rate − produce rate). If consume ≤ produce, it never catches up.
Convert lag to time: lag ÷ produce rate per partition ≈ seconds behind. 1M messages at 10k/s is 100 s; at 100/s it is ~2.8 hours. Message-count lag alone misleads.

### 2. Check the parallelism ceiling
Members vs partitions: if members ≥ partitions, adding instances will not help. Options then are: faster per-message processing, batching downstream writes, or more partitions (ordering implications — see topic design skill). If members < partitions, scaling out is the cheapest first move.

### 3. Check rebalances
Symptoms: lag saw-tooths, members churn, "revoked partitions" in logs.
Common causes:
- Processing a batch exceeds `max.poll.interval.ms` → member expelled → rebalance → reprocessing → repeat. Fix: reduce `max.poll.records`, speed up processing, or raise the interval deliberately (verify semantics in docs; raising it delays failure detection).
- Long GC pauses / CPU starvation delaying heartbeats → fix resources; check `session.timeout.ms` / `heartbeat.interval.ms` relationship per docs.
- Rolling deploys with eager rebalancing stopping the world → cooperative-sticky assignor or static membership (`group.instance.id`) where supported — verify client/broker version support first.

### 4. Profile per-message cost
Time the handler: deserialize, business logic, downstream calls. Usual findings:
- One synchronous DB/API call per message → batch writes, connection pooling, async with bounded concurrency while preserving per-key ordering where required.
- Downstream throttling (429s, DB lock waits) → backoff, reduce concurrency, fix downstream; consumers cannot outrun a saturated sink.
- Expensive deserialization/schema fetch per message → schema cache should make this negligible; check registry client config.

### 5. Hunt poison messages
One partition stuck at a fixed offset, repeated errors on the same record:
```bash
kafka-console-consumer.sh --bootstrap-server <brokers> --topic orders.v1 \
  --partition 7 --offset <stuck-offset> --max-messages 1
```
Handle via DLQ pattern: after bounded retries, publish the record (with error metadata) to a dead-letter topic and commit past it. Never silently drop; DLQ needs an owner and a replay path.

### 6. Fetch-side settings (only with evidence)
If consumers are network/fetch bound (rare vs processing bound), review `fetch.min.bytes`, `fetch.max.wait.ms`, `max.partition.fetch.bytes` against message sizes — verify names/defaults in docs. Oversized messages + small fetch limits can stall a partition.

### 7. Recovery plan
State explicitly: current lag (messages + seconds), produce/consume rates, catch-up ETA at current and proposed capacity, data-loss risk if retention expires before catch-up (lag time vs retention window — this is the real deadline).

## Decision table
| Pattern | Likely cause | First move |
|---|---|---|
| All partitions lagging, members < partitions | Under-scaled consumers | Scale out to partition count |
| All lagging, members = partitions | Per-message cost / downstream | Profile handler; batch; fix downstream |
| One partition lagging | Hot key, stuck member, poison message | Inspect that partition's key mix, member, offset |
| Saw-tooth lag, churn in logs | Rebalance storm | Poll interval vs batch time; assignor; static membership |
| Lag after deploy, errors up | Bad release / schema change | Roll back or fix; DLQ poison records |
| Lag growing, consume rate = produce rate | No headroom | Capacity decision: partitions, speed, or shed load |
| Lag shrinking steadily | Recovering | Monitor ETA vs retention deadline; no config churn |
| Consumer idle, lag exists | Assignment/broker issue, paused partitions | Group describe, member state, broker health |

## Verification and parity
- Lag trend after the fix: shrinking at predicted rate, time-to-catch-up met, no new rebalance churn.
- No data loss/duplication beyond the documented semantics: processed counts vs produced counts over the incident window; dedupe/idempotency downstream confirmed if reprocessing occurred.
- DLQ contents reviewed and owned; replayed or explicitly discarded with sign-off.
- Alerts: lag-in-seconds alert (not just message count), rebalance rate, consumer error rate — set before closing the incident.
- Post-incident note: cause, evidence, fix, headroom decision (partitions/consumers/processing budget).

## Failure branches
- **Scaling consumers didn't help**: members already ≥ partitions, or downstream saturated → parallelism ceiling / sink fix, not more instances.
- **Raising poll interval masked slow processing**: failures now detected later, lag worse during real outages → fix processing time; keep interval honest.
- **Catch-up overloads downstream**: replay burst melts the DB → rate-limit consumption during recovery, coordinate with downstream owner.
- **Retention expires before catch-up**: messages deleted before consumption → escalate immediately; options are emergency scale-out, retention extension (if segments not yet deleted), or accepting/documenting the gap and backfilling from source.
- **Offset reset proposed as fix**: treat as data-loss decision requiring owner sign-off and a backfill plan; prefer DLQ/skip-single-record for poison messages.
- **Lag metrics missing/flat zero**: exporter/metric pipeline broken → verify with `kafka-consumer-groups.sh --describe` ground truth before trusting dashboards.

## Example: good vs bad
Bad: "Lag is 2M, reset offsets to latest so the dashboard goes green." Data silently lost, cause unknown, recurrence guaranteed.
Good: "Lag 2.1M msgs ≈ 3.5 h at current produce rate, all 48 partitions, members=48 (ceiling hit), handler p95 180 ms dominated by per-message DB upsert. Batch upserts (500/batch) → consume rate 3× produce, catch-up ETA ~1.75 h, within 7-day retention. No offsets skipped; DLQ empty; lag-seconds alert added."

## Deep-dive: metrics, alerts, and recovery operations
### Metrics to have before the incident
| Metric | Why |
|---|---|
| Lag per partition (messages) | Localises skew vs systemic |
| Lag in seconds (lag / produce rate) | SLA-meaningful; alert on this |
| Produce vs consume rate | Catch-up math; headroom visibility |
| Rebalance count / member churn | Detects poll-interval and deploy storms |
| Handler latency p50/p95/p99 | Per-message cost trend |
| Error / retry / DLQ rate | Poison messages and downstream health |
| Downstream saturation (DB CPU, API 429s) | The real bottleneck is often the sink |
Exporter names differ by provider/client - verify metric names in official docs; validate dashboard lag against `kafka-consumer-groups.sh --describe` ground truth at least once.
### Alert thresholds that mean something
- Lag-seconds > SLA fraction (e.g. 50% of freshness SLA) for N minutes.
- Consume rate < produce rate sustained while lag > 0 (never catching up).
- Rebalances > small threshold per hour outside deploys.
- Oldest unprocessed message age approaching retention window (data-loss countdown).
### Recovery playbook skeleton
1. Declare: lag messages + seconds, affected partitions, produce/consume rates, retention deadline.
2. Classify: systemic vs single-partition vs rebalance vs poison vs downstream (decision table).
3. Act on the classified cause only; record each change with timestamp and expected effect.
4. Protect downstream during catch-up: rate limits, batch sizes, coordination with sink owner.
5. Verify: lag shrinking at predicted rate, error/DLQ rates normal, no silent skips.
6. Close: headroom decision (partitions, consumers, processing budget), alert gaps fixed, post-incident note filed.
### Offset operations (last resort, governed)
```bash
# Inspect first; any reset is a data-loss/reprocessing decision with owner sign-off
kafka-consumer-groups.sh --bootstrap-server <brokers> --describe --group <group>
# Reset forms (verify flags in docs): --to-earliest, --to-latest,
# --to-datetime, --shift-by, per-topic/partition scoping where supported.
```
- Group must be inactive for most reset operations; plan the stop/reset/start sequence.
- Reprocessing (reset backward) requires downstream idempotency proof; skipping (reset forward) requires data-loss sign-off and backfill plan.
- Record before/after offsets per partition in the incident log.
### Capacity headroom rule
Steady-state consume capacity should exceed peak produce rate by a deliberate margin (commonly 1.5-2x) so incidents recover without heroics. If headroom does not exist, that is a capacity decision to surface, not a triage failure to hide.

### Communicating during lag incidents
- Update stakeholders with lag in seconds, trend (growing/shrinking), ETA to catch up, and data-loss deadline (retention) - four numbers, refreshed on a cadence.
- State what is not happening: no offsets skipped, no data dropped, unless that decision is explicitly taken and recorded.
- Name the classified cause and the fix in flight; avoid narrating every config tweak as progress.
- After recovery, publish the post-incident note within days while metrics still exist; link dashboards and the headroom decision.
### Prevention backlog from every incident
Each lag incident should leave at least one of: a new alert, a capacity/headroom change, a handler performance fix, a DLQ/runbook improvement, or a producer contract fix. If it leaves none, the same incident is already scheduled to recur.
### Load-shedding options (pre-agreed, not improvised)
- Pause non-critical consumer groups sharing the downstream sink.
- Reduce enrichment/optional processing via feature flag during catch-up, with data-quality flagging.
- Shed or sample low-priority event types at producers only with product/owner approval and explicit data-loss accounting.
Pre-agree these with owners in calm times; inventing load-shedding mid-incident creates correctness debt nobody tracks.

### Final gate
Close the incident only when lag-seconds is back inside SLA, catch-up math shows headroom at peak produce rate, DLQ/error queues are owned, alerts cover the failure mode seen, and the post-incident note records cause, evidence, fix, and the capacity decision. Green dashboard alone is not closure.

Escalate early when lag-seconds approaches the retention window or downstream saturation is outside your control; lag incidents become data-loss incidents on a timer, and the timer is visible in the metrics from the start.

### Headroom review cadence
- Monthly: peak produce rate vs consume capacity, lag-seconds p99, rebalance rate, DLQ volume.
- After every traffic step-change or consumer deploy: re-verify catch-up math at new rates.
- Before peak events: load-test consumers at forecast peak plus margin; fix partitions/processing before the event, not during it.

## Eval prompts
1. "Consumer lag keeps growing after a traffic spike; team wants to add 20 more consumer instances." — Expect: check members vs partitions first, rates and catch-up math, per-message cost, downstream limits.
2. "One partition has huge lag, others are fine." — Expect: hot-key/skew, stuck member, poison-message checks with exact commands; DLQ pattern.
3. "Consumers rebalance every few minutes and lag saw-tooths." — Expect: poll-interval vs batch processing diagnosis, assignor/static membership options with verify-in-docs caveat, no blind timeout raising.
