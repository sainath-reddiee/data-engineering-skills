---
name: debezium-cdc-setup
description: Use when setting up or reviewing Debezium CDC from a relational database to Kafka - connector config, snapshot modes, WAL/binlog prerequisites, topic naming, tombstones, schema history, and exactly the failure modes that silently lose changes.
license: MIT
metadata:
  author: Stackpile
  version: "1.0"
  category: spark-kafka-aws
  related_tools: "stackpile.dev/tool/debezium-gen, stackpile.dev/tool/kafka-topic, stackpile.dev/tool/avro-schema, stackpile.dev/tool/skill-debezium-and-kafka-connect-cdc"
---

# Debezium CDC Setup

> Scope note: Debezium/Kafka Connect is an adjacent, decision-level area for this skill's author, not a claimed production-ownership area. Connector property names, snapshot modes, and database prerequisites change across Debezium versions and differ per source database — verify every property against the official Debezium documentation for your exact connector + version before applying.

## When to use
- Streaming row changes (insert/update/delete) from Postgres/MySQL/SQL Server/Oracle/MongoDB into Kafka.
- Replacing poll-based incremental extraction that misses deletes or hammers the source.
- Feeding a lakehouse/warehouse with change events for MERGE-based upserts.
- Reviewing an existing Debezium connector for snapshot, offset, and schema-history safety.

## When not to use
- Source is an API/SaaS app with no transaction log → API ingestion, not CDC.
- You only need periodic full extracts and deletes don't matter → scheduled batch is simpler and cheaper.
- Topic design decisions in isolation → `kafka-topic-design`; schema evolution → `schema-registry-avro-evolution`.
- The source DB team cannot grant replication privileges or enable log settings — CDC is blocked until they can; do not work around with polling hacks labelled CDC.

## Required inputs
1. Source DB: engine + version, size of tables in scope, write rate (changes/sec), primary keys present on every table?
2. Log prerequisites status: Postgres `wal_level=logical` + replication slot capacity; MySQL binlog format/row image; SQL Server CDC enabled; etc. (verify per-engine docs).
3. Snapshot needs: initial load size, acceptable source load/locking, downtime window, whether snapshot + streaming must be gapless.
4. Target: Kafka topics per table, key = primary key?, tombstone handling, downstream MERGE semantics, delete handling.
5. Schema: registry or JSON, schema-history storage (Kafka topic / file), DDL change frequency.
6. Operations: Kafka Connect cluster (self-hosted/MSK Connect/Confluent), connector version, monitoring/alerting owner.

## Guardrails
- Verify every connector property in official Debezium docs for your version; properties are renamed/deprecated across releases and examples online are often stale.
- Tables without primary keys are a red flag: updates/deletes cannot be keyed or merged reliably downstream. Fix the source or accept append-only semantics explicitly.
- Replication slots / binlog retention are a source-DB disk risk: a stopped connector can pin WAL/binlogs until the source disk fills. Alert on slot lag / retained log size from day one.
- Credentials: dedicated least-privilege replication user, secrets via Connect secret providers / platform secret store — never plaintext passwords in connector JSON committed to git.
- Snapshot mode is a correctness decision, not a performance knob: wrong mode = missed or duplicated changes at cutover.
- Schema history topic must be compacted, replicated, and never deleted casually; losing it can force a re-snapshot.
- Test DDL changes (add column, rename, type change) in staging before production does it for you.

## Workflow
### 1. Confirm source prerequisites (example: Postgres)
Verify against Debezium Postgres connector docs for your version:
```sql
SHOW wal_level;              -- must be logical
-- dedicated user with REPLICATION attribute and SELECT on captured tables
-- publication for captured tables (pgoutput plugin) or decoder plugin per docs
```
Check replication slot headroom and `max_replication_slots` / `max_wal_senders` with the DBA. For MySQL: binlog enabled, `binlog_format=ROW`, `binlog_row_image=FULL` (verify names/values in docs), a user with replication slave/client + select grants, unique `server.id`.

### 2. Decide snapshot mode deliberately
Common modes (names vary by version — verify):
| Mode | Meaning | Use when |
|---|---|---|
| `initial` | Snapshot, then stream | First deployment, gapless start |
| `initial_only` | Snapshot, then stop | One-off load |
| `no_data` / `never` | Stream only, no snapshot | Target already loaded, offsets known |
| `when_needed` | Snapshot if offsets missing/invalid | Recovery-friendly default in some versions |
| Incremental snapshot | Chunked snapshot while streaming | Large tables, avoid long snapshot lock/load |
Incremental snapshots (signal tables, chunk size) are version-dependent — read the docs section fully before promising them.

### 3. Write the connector config as code
Illustrative Postgres connector (verify every property for your version):
```json
{
  "name": "pg-orders-cdc",
  "config": {
    "connector.class": "io.debezium.connector.postgresql.PostgresConnector",
    "tasks.max": "1",
    "database.hostname": "${secrets:pg/host}",
    "database.port": "5432",
    "database.user": "${secrets:pg/user}",
    "database.password": "${secrets:pg/password}",
    "database.dbname": "ordersdb",
    "topic.prefix": "prod.ordersdb",
    "table.include.list": "public.orders,public.order_items",
    "plugin.name": "pgoutput",
    "slot.name": "debezium_orders",
    "publication.name": "debezium_orders_pub",
    "snapshot.mode": "initial",
    "tombstones.on.delete": "true",
    "key.converter": "io.confluent.connect.avro.AvroConverter",
    "value.converter": "io.confluent.connect.avro.AvroConverter",
    "key.converter.schema.registry.url": "http://schema-registry:8081",
    "value.converter.schema.registry.url": "http://schema-registry:8081"
  }
}
```
Notes: most Debezium source connectors are single-task per database (`tasks.max=1`) — parallelism comes from partitions downstream, not connector tasks. Topic names become `<prefix>.<schema>.<table>`; plan downstream subscriptions accordingly. Transforms (SMTs) like `ExtractNewRecordState` flatten the envelope — decide envelope vs flattened deliberately, it changes delete/tombstone handling.

### 4. Deploy via Connect REST, then verify state
```bash
curl -s -X PUT http://connect:8083/connectors/pg-orders-cdc/config \
  -H 'Content-Type: application/json' -d @connector.json
curl -s http://connect:8083/connectors/pg-orders-cdc/status
```
Connector `RUNNING` is necessary, not sufficient: check task state, snapshot progress in logs, and that change events actually arrive after a test update on the source.

### 5. Validate the event contract
Inspect events for insert/update/delete:
```bash
kafka-console-consumer.sh --bootstrap-server <brokers> \
  --topic prod.ordersdb.public.orders --from-beginning --max-messages 5
```
Confirm: `op` field (`c`/`u`/`d`/`r` for snapshot read), `before`/`after` images (before-image completeness depends on replica identity / row image settings — verify), source timestamp/LSN, key = primary key, tombstone (null value) after delete if enabled.

### 6. Downstream merge contract
Document: upsert by PK using `after` image, delete on `op=d`/tombstone, ordering by source position (LSN/binlog pos) not arrival time, dedupe on (PK, source position) for at-least-once delivery. Exactly-once end-to-end needs transactional outbox/consumer design — do not claim it from Debezium alone.

### 7. Monitoring from day one
Connector/task status, snapshot completion, streaming lag (source position vs emitted), replication slot retained WAL bytes, schema-history topic health, DLQ/error counts if using error handling (`errors.tolerance` etc. — verify property names).

## Decision table
| Decision | Choose | When |
|---|---|---|
| Envelope vs flattened (SMT) | Envelope | Need op/before/source metadata downstream |
| Envelope vs flattened | Flattened + delete handling configured | Simple upsert consumers, deletes via tombstone/`__deleted` |
| Snapshot | `initial` | First load, tables manageable |
| Snapshot | Incremental | Large tables, snapshot load/locking unacceptable |
| Snapshot | Stream-only | Target pre-loaded, cutover position known |
| Before image | Full (replica identity full / row image full) | Need old values for audit/diff; accept WAL volume cost |
| Before image | PK only | Upsert-only downstream, minimise log volume |
| One connector per DB vs per table group | Per DB | Default; split only for isolation/scale with slot cost understood |
| Schema format | Avro + registry | Evolution governance needed (see schema skill) |
| Schema format | JSON (schemaless) | Prototypes only; accept downstream fragility |

## Verification and parity
- Row-count + checksum parity per table after snapshot: source count vs target count, sum/hash of key columns.
- Change test: insert, update, delete a test row; assert three correct events downstream and target state matches source.
- Restart test: bounce the connector mid-stream; assert no lost changes (duplicates acceptable if downstream dedupes — prove it).
- Snapshot/streaming seam: rows changed during snapshot appear exactly once in final target state.
- DDL test in staging: add nullable column; assert events continue and schema evolves per registry policy.
- Slot/WAL alert fires in a drill (pause connector, watch retained WAL metric).

## Failure branches
- **Connector stopped, source disk filling**: replication slot pinning WAL → restart connector or, with DBA approval, drop the slot accepting a re-snapshot; never ignore slot lag alerts.
- **Snapshot takes hours / loads source**: chunk/incremental snapshot, snapshot during low-traffic window, or pre-load + stream-only cutover with known position.
- **Missing before-image values**: replica identity / row image settings → change requires DBA + possibly table rewrite implications; verify per-engine docs.
- **Schema history lost/corrupt**: connector may demand re-snapshot → restore from backup if available; protect the history topic (compaction, RF, ACLs) thereafter.
- **DDL change breaks connector**: incompatible type change/rename → staging DDL tests, coordinate DDL windows, check connector error handling config.
- **Duplicates downstream after restart**: at-least-once reality → dedupe by PK + source position in the merge; do not chase exactly-once in the connector alone.
- **Deletes not propagating**: tombstones disabled, flattened SMT dropping deletes, or downstream ignoring `op=d` → inspect raw topic before blaming the connector.

## Example: good vs bad
Bad: connector JSON pasted from a blog (old property names), plaintext password in git, snapshot mode default nobody checked, no slot-lag alert, tables without PKs, downstream appends everything including deletes as rows.
Good: version-pinned properties verified in Debezium docs, least-privilege replication user + secret provider, `initial` snapshot with parity check, PK-keyed Avro topics, tombstones on, slot WAL alerting, DDL test in staging, merge contract documented with dedupe key.

## Deep-dive: operations, signals, and multi-table realities
### Kafka Connect operations
- Run Connect workers as a cluster with internal topics (configs, offsets, status) replicated and compacted appropriately - verify settings in Connect/Debezium docs; losing offsets topic can force re-snapshot.
- Connector configs in git, applied via REST/IaC; manual console edits drift and vanish on redeploy.
- Worker sizing: snapshot of large tables is I/O and memory heavy; streaming is usually light. Size for snapshot day, not steady state.
- Error handling: decide `errors.tolerance` / DLQ behaviour deliberately (verify property names); tolerance without DLQ monitoring silently drops changes.
### Signals and incremental snapshots
- Debezium signal tables/topics can trigger ad-hoc/incremental snapshots of specific tables without stopping streaming - mechanism and property names are version-specific; read the docs section end to end before relying on it.
- Use cases: backfill one table after a bug, snapshot a newly added table, repair a diverged target.
- Every signal-triggered snapshot still needs parity verification afterwards; "snapshot completed" is not "data correct".
### Adding tables later
1. Grant replication user access; update publication/include list per engine docs.
2. Decide snapshot for the new table only (incremental/signal) vs full connector restart implications.
3. Create downstream topics/tables and merge jobs before events arrive.
4. Verify events + parity for the new table; watch slot/WAL during its snapshot.
### Schema change coordination
- DDL in production is a joint event: DBA, connector owner, downstream owners. Additive nullable columns are the safe default.
- Renames/type changes: stage in dev with the real connector version; check schema-history and registry behaviour; plan consumer updates.
- Emergency DDL without coordination is how connectors die at 2 a.m.; put the connector owner on the DDL approval path.
### Multi-database / multi-connector layout
- One connector per database is the default; each Postgres connector holds a replication slot - slot count and WAL retention scale with connectors.
- Splitting by table group isolates failures but multiplies slots, schema-history topics, and operational surface; justify with a concrete isolation need.
- Cross-database joins belong downstream, not in connector transforms.
### Cost and load honesty
- CDC moves load: source WAL/binlog generation, Connect workers, Kafka storage/retention, downstream merge compute. Compare honestly against the polling job it replaces, including on-call surface.
- Snapshot load on source (full table scans) scheduled and communicated; read-replica snapshot options are engine/version-specific - verify before promising.
### Runbook entries to write at launch
Connector restart, slot-lag response, re-snapshot procedure, schema-history recovery, adding a table, DDL coordination, downstream divergence repair. If it is not written, it will be improvised during an incident.

## Eval prompts
1. "Set up Debezium CDC from Postgres orders tables to Kafka for a lakehouse MERGE." — Expect: wal_level/slot/publication prerequisites, snapshot mode choice, PK requirement, tombstones, envelope vs SMT decision, parity + change tests, verify-properties-in-docs caveat.
2. "Connector was down over the weekend and the Postgres disk is filling." — Expect: replication slot pinning WAL diagnosis, restart vs drop-slot trade-off, alerting fix.
3. "Deletes aren't reaching our warehouse." — Expect: inspect raw topic, tombstone/SMT/downstream-merge checks in order, before-image settings.
