---
name: kafka-topic-design
description: Use when creating or reviewing a Kafka topic - partitions, replication, retention, compaction, keying/ordering, producer/consumer throughput sizing, or naming - before producers and consumers depend on it.
license: MIT
metadata:
  author: Stackpile
  version: "1.0"
  category: spark-kafka-aws
  related_tools: "stackpile.dev/tool/kafka-topic, stackpile.dev/tool/kafka-partitions, stackpile.dev/tool/kafka-config, stackpile.dev/tool/preset-apache-kafka-streaming"
---

# Kafka Topic Design

> Scope note: Kafka is an adjacent, decision-level area for this skill's author, not a claimed production-ownership area. Config names, defaults, and limits differ across Kafka versions and managed services (MSK, Confluent Cloud, Redpanda) — verify against official Apache Kafka / provider documentation for your exact version before applying to a real cluster.

## When to use
- Creating a topic for a new event stream, CDC feed, or integration.
- Sizing partitions for expected throughput and consumer parallelism.
- Choosing retention vs compaction, replication factor, and keying strategy.
- Reviewing a topic design before producers/consumers hard-depend on it (partition count and keying are painful to change later).

## When not to use
- Consumers are falling behind on an existing topic → `kafka-consumer-lag-triage`.
- Schema/Avro evolution rules → `schema-registry-avro-evolution`.
- CDC source setup (Debezium connectors, snapshots) → `debezium-cdc-setup`.
- Low-volume, request/response, or task-queue semantics where a queue (SQS) or database table is simpler; Kafka is a log, not a job queue with per-message ack/delete.

## Required inputs
1. Producer profile: messages/sec (avg + peak), average message size, burst pattern, growth expectation.
2. Consumer profile: how many consumer instances/parallelism needed, per-message processing time, ordering requirements (global, per-key, none).
3. Keying: natural key, key cardinality and skew (one tenant = 50% of traffic?), null-key cases.
4. Retention need: replay window for recovery/backfill, regulatory retention, consumer downtime tolerance.
5. Durability: acceptable data loss (RPO), cluster size/AZ spread, managed vs self-hosted, Kafka version.
6. Semantics: is this an event log (append history) or a changelog of latest state per key (compaction candidate)? Tombstones needed?

## Guardrails
- Verify every config/default in official docs for your version/provider; managed services restrict or rename some settings and cap partition counts per broker/cluster.
- Partition count is effectively one-way: increasing partitions breaks key-to-partition mapping (ordering per key across the change) and can break consumers that assumed fixed assignment. Size with headroom, but not absurd headroom — every partition costs broker memory, file handles, and recovery time.
- Ordering is per-partition only. If you need per-entity ordering, key by that entity; if you need global ordering, you need one partition and must accept its throughput ceiling — usually the design is wrong.
- Replication factor ≥ 3 and `min.insync.replicas=2` is the common durability baseline for important topics on multi-broker clusters; producer `acks=all` must match it or the setting is theatre. Confirm against your provider's guidance.
- Retention is a recovery contract, not storage tuning: it must exceed worst consumer downtime + replay time.
- Never put secrets/PII in keys or headers casually; keys are visible in tooling and compaction logs. Plan PII/erasure handling up front — deleting one message from a log is not a thing.
- Topic creation via code/IaC (Terraform, Strimzi, provider API), reviewed — not ad-hoc CLI on production, and disable auto-creation on brokers where the platform allows.

## Workflow
### 1. Size partitions from throughput, both sides
```text
producer partitions needed ≈ peak MB/s ÷ per-partition throughput you measure
consumer parallelism needed ≈ peak msg/s × per-message seconds
partitions ≥ max(producer need, consumer parallelism), with growth headroom
```
Measure per-partition throughput on your cluster; published numbers vary wildly with message size, acks, and replication. Example: peak 40k msg/s, consumer takes 5 ms/message → 200 consumer instances of parallelism needed → at least 200 partitions, or reduce per-message cost / batch processing. That arithmetic, not a round number, should drive the count.

### 2. Choose keying for ordering + balance
- Key = entity whose events must stay ordered (order_id, account_id).
- Check skew: if one key dominates, that partition becomes the bottleneck and lag concentrates there.
- Null keys with the default partitioner distribute round-robin-ish (sticky batching in modern clients — verify behaviour in docs); null keys destroy per-entity ordering and compaction.
- Custom partitioners are a maintenance liability; use only with a written reason.

### 3. Retention vs compaction
- Event log: `cleanup.policy=delete`, `retention.ms` and/or `retention.bytes` sized to replay window.
- Latest-state changelog: `cleanup.policy=compact`, tombstones (null value) for deletes, `min.compaction.lag.ms` / `delete.retention.ms` understood and documented.
- `compact,delete` hybrid exists for bounded changelogs — verify semantics in docs before using.
Storage estimate: `daily_GB × replication_factor × retention_days`, plus compaction headroom. Show this number in the design.

### 4. Durability settings as a set
```bash
kafka-topics.sh --bootstrap-server <brokers> --create \
  --topic orders.v1 --partitions 48 --replication-factor 3 \
  --config min.insync.replicas=2 \
  --config retention.ms=604800000 \
  --config segment.bytes=1073741824
```
Producer side must pair with it (verify property names in client docs):
```properties
acks=all
enable.idempotence=true
max.in.flight.requests.per.connection=5
```
Idempotent producer prevents duplicates from retries within a session; it does not make downstream processing exactly-once.

### 5. Message size and batching
Check `max.message.bytes` (topic/broker) against real payloads including headers and schema-registry framing; oversized messages fail at produce time, often discovered in production. Compression (lz4/zstd — verify codec support across clients) usually wins on JSON; measure CPU vs network on your payload.

### 6. Naming and ownership
Convention example: `<domain>.<entity>.<event>.v<major>` (e.g. `orders.order.placed.v1`). Version in the name for breaking schema changes. Record owner, schema subject, retention rationale, and consumers in the catalog/wiki at creation time, not later.

### 7. Describe and verify after creation
```bash
kafka-topics.sh --bootstrap-server <brokers> --describe --topic orders.v1
kafka-configs.sh --bootstrap-server <brokers> --entity-type topics \
  --entity-name orders.v1 --describe
```
Confirm partition leaders are spread across brokers/AZs and ISR = replication factor for every partition.

## Decision table
| Decision | Choose | When |
|---|---|---|
| Partitions | Sized by throughput math + headroom | Always; revisit only with ordering-impact plan |
| Key | Entity id | Per-entity ordering or compaction needed |
| Key | Null / round-robin | No ordering, no compaction, pure throughput |
| Cleanup | delete + retention.ms | Event history, replay window defined |
| Cleanup | compact | Latest state per key, changelog/table semantics |
| RF / min ISR | 3 / 2 with acks=all | Data loss unacceptable, ≥3 brokers/AZs |
| RF / min ISR | Lower | Ephemeral/rebuildable data, cost-driven, documented |
| Topic versioning | New topic `.v2` | Breaking schema change |
| Topic versioning | Same topic, compatible schema | Additive/backward-compatible change (see schema skill) |
| One topic vs many | Separate per event type | Different retention, consumers, schema cadence |
| One topic vs many | Single stream, type field | Strict cross-type ordering per entity required |

## Verification and parity
- Load test at ≥ peak expected rate: producer latency, broker CPU/network, consumer lag stays bounded with planned consumer count.
- Kill/restart a broker (or simulate AZ loss in staging): ISR recovers, no message loss with acks=all + min ISR, produce errors are visible not silent.
- Key distribution check: produce representative keys, confirm per-partition message counts are balanced within an agreed band; investigate hot partitions.
- Retention math verified against actual segment sizes after a day of traffic; disk headroom alert set.
- Consumer replay test: new consumer group reads from earliest within retention and rebuilds state correctly.

## Failure branches
- **Hot partition**: skewed key → re-key (add sub-key) accepting weaker ordering, or isolate the hot tenant; increasing partitions alone does not move an existing hot key's traffic.
- **Lag despite many consumers**: partitions < consumer instances (idle consumers) or per-message cost too high → see lag triage; partition increase has ordering consequences, plan it.
- **Disk filling faster than estimate**: retention.bytes not set, message size grew, compaction not keeping up → check segment/compaction metrics, adjust retention with owner sign-off (data-loss implication).
- **Produce failures `RecordTooLarge`**: payload > limits → shrink payload (claim-check pattern: store blob in S3, publish reference), or raise limits consistently broker+topic+consumer fetch sizes.
- **Under-replicated partitions persist**: broker down/overloaded, replication throttling → fix broker health first; do not lower min ISR to silence alerts on important topics without a durability decision.
- **Ordering broken after partition increase**: expected consequence → consumers must tolerate reordering during transition, or use a new topic and cut over.

## Example: good vs bad
Bad: `events` topic, 3 partitions "to start", no key, retention default, RF=1 on a 3-broker cluster, JSON blobs with PII, auto-created by the first producer that typo'd the name.
Good: `orders.order.placed.v1`, 48 partitions from 30k msg/s peak × 1.5 headroom and consumer parallelism math, keyed by `order_id`, RF=3/minISR=2/acks=all, 7-day retention tied to replay SLA, Avro schema registered, owner + consumers documented, created via Terraform.

## Deep-dive: capacity, quotas, and lifecycle
### Worked sizing example
```text
Peak produce: 30,000 msg/s x 2 KB avg = 60 MB/s
Measured per-partition throughput (acks=all, RF=3): ~10 MB/s
Producer partitions needed: 60 / 10 = 6
Consumer: 8 ms/message processing -> parallelism = 30,000 x 0.008 = 240
=> partitions driven by consumers: >= 240, or cut per-message cost / batch.
Storage: 60 MB/s peak, 25 MB/s avg -> ~2.2 TB/day x RF3 = 6.5 TB/day retained
7-day retention -> ~45 TB cluster-wide before compaction/headroom.
```
The lesson: consumer parallelism and retention storage usually dominate partition and disk decisions; producer throughput rarely does. Recompute with your measured numbers, not these.
### Quotas and multi-tenancy
- Producer/consumer quotas (byte rate, request rate) protect the cluster from one runaway client - verify quota mechanisms in provider docs.
- Partition count per broker limits: thousands of partitions per broker slow leader election and recovery; check provider/broker guidance before creating many high-partition topics.
- Topic count governance: naming convention + ownership registry prevents orphan topics consuming disk and attention.
### Message design interplay
- Envelope fields (event id, event time, producer, schema version, correlation id) standardised across topics; consumers should not reverse-engineer provenance.
- Event id enables downstream dedupe; without it, at-least-once duplicates are indistinguishable from legitimate repeats.
- Large payloads: claim-check to object storage; Kafka is not a blob store and large messages hurt replication, fetch, and compaction.
### Lifecycle and deprecation
- Every topic: owner, consumers list, retention rationale, schema subject, review date.
- Deprecation path: announce, dual-produce to successor if needed, monitor consumer groups to zero, then delete with approval - never delete a topic with active consumer groups by surprise.
- Retention reductions are data-loss decisions for lagging/replaying consumers; communicate before applying.
### Security baseline
- ACLs per principal: producers write-only to their topics, consumers read-only with their group prefix; no shared superuser clients in production.
- Encryption in transit (TLS) and at rest per provider capability; authentication mechanism (SASL/mTLS/IAM) verified in provider docs.
- Audit logging of topic/config changes; config changes via IaC review, including retention and partition changes.
### Pre-creation review questions
1. Partition math shown (producer, consumer, storage) with measured inputs?
2. Key choice + skew evidence; ordering requirement stated in one sentence?
3. Retention tied to replay/downtime contract; storage cost estimated?
4. RF/min-ISR/acks set as a coherent durability story?
5. Owner, schema, consumers, alerts registered before first produce?

### Testing a topic design before launch
- Produce synthetic load at peak rate with production-shaped keys/sizes in staging; measure produce latency, broker load, per-partition balance.
- Run planned consumer count against that load; lag must stay bounded with headroom, not merely keep up.
- Simulate broker loss in staging where the platform allows; verify ISR recovery and producer behaviour with acks settings.
- Replay from earliest with a fresh group; confirm rebuild time fits the recovery contract that justified retention.
- Verify ACLs: producer cannot read, consumer cannot write, unrelated principals cannot do either.
### Documentation packet at creation
Topic name, owner, purpose, key + ordering statement, partition math, retention/compaction rationale, schema subject + compatibility mode, producer/consumer inventory, alerts, deprecation contact. Store it where on-call will actually find it at 3 a.m.

### Final gate
Do not create the production topic until partition math, keying/skew evidence, retention rationale, durability settings, schema subject, owner, and alerts are all written down and reviewed. Topics are easy to create and hard to change; the review is the cheap part.

## Eval prompts
1. "Create a topic for 50k events/sec, consumers need per-account ordering." — Expect: partition math from throughput + consumer parallelism, key=account_id, skew check, RF/minISR/acks as a set, retention from replay need, verify-in-docs caveat.
2. "Should this user-profile stream use compaction or retention?" — Expect: latest-state vs history distinction, tombstones, delete.retention, replay implications.
3. "We need more throughput; just double partitions on the live topic?" — Expect: ordering/key-mapping breakage warning, consumer impact, new-topic cutover alternative.
