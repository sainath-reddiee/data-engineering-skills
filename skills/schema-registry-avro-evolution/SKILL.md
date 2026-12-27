---
name: schema-registry-avro-evolution
description: Use when evolving Avro schemas in a schema registry - compatibility modes (backward/forward/full), adding/removing/renaming fields, defaults, enums, type changes, subject naming, and consumer/producer rollout order without breaking deserialization.
license: MIT
metadata:
  author: Stackpile
  version: "1.0"
  category: spark-kafka-aws
  related_tools: "stackpile.dev/tool/avro-schema, stackpile.dev/tool/avro-jsonschema, stackpile.dev/tool/schema-diff, stackpile.dev/tool/kafka-topic"
---

# Schema Registry and Avro Evolution

> Scope note: schema-registry/Avro governance is an adjacent, decision-level area for this skill's author, not a claimed production-ownership area. Compatibility semantics, subject strategies, and API details differ between Confluent Schema Registry, AWS Glue Schema Registry, Apicurio, and Karapace, and across versions — verify against official documentation for your registry and Avro library version before changing compatibility settings or schemas.

## When to use
- Adding/removing/renaming fields, changing types, or adding enum symbols to an Avro schema with live producers/consumers.
- Choosing compatibility mode and subject naming strategy for a new topic.
- A producer deploy failed schema registration, or consumers broke after a schema change.
- Planning rollout order for a breaking change (new topic/version vs compatible evolution).

## When not to use
- Topic partitioning/retention design → `kafka-topic-design`.
- CDC connector setup → `debezium-cdc-setup` (schema history there interacts, but connector config is that skill).
- JSON Schema / Protobuf specifics: principles rhyme, compatibility rules differ — use the relevant format's docs, not Avro rules by analogy.
- Warehouse table schema evolution (Iceberg/dbt contracts): related governance, different mechanics.

## Required inputs
1. Registry product + version, compatibility mode currently set (global and per-subject), subject naming strategy (topic-name, record-name, topic-record-name — verify supported strategies).
2. Current schema + proposed schema, field by field.
3. Producer/consumer inventory: who writes, who reads, deploy cadence, can consumers upgrade before producers?
4. Replay needs: must new consumers read old data (retention window), must old consumers read new data during rollout?
5. Nullability/default conventions already in use; enum usage; logical types (timestamps, decimals) and their encodings.

## Guardrails
- Verify compatibility-mode semantics in your registry's official docs; "backward" is defined relative to reader/writer versions and is routinely stated backwards from memory.
- Never change a field's type in place expecting compatibility (e.g. string→int, int→string); Avro resolution rules allow only specific promotions (verify the promotion table in Avro spec/docs).
- Renaming a field is remove+add unless aliases are used deliberately; old data under the old name needs the alias/default path tested.
- Defaults are mandatory thinking for added fields under backward compatibility, and the default must match the field type (null default requires union with null first — verify Avro rules).
- Do not weaken compatibility mode or delete schema versions to force a registration through production without an explicit breaking-change plan; that converts a deploy error into consumer outages.
- Test with real serialized bytes from the old schema read by the new schema (and vice versa per mode), not just registry compatibility check green.
- Schema changes are API changes: version, changelog, consumer notification, and rollout order are part of the change.

## Workflow
### 1. State the compatibility requirement from rollout reality
Definitions to verify in registry docs, commonly:
- **Backward**: new schema can read data written with old schema → upgrade consumers first, then producers. (Consumers on new code read old data during transition.)
- **Forward**: old schema can read data written with new schema → upgrade producers first.
- **Full**: both directions → safest, most restrictive.
- **Transitive** variants check against all previous versions, not just the last — needed when consumers may read long-retention data written by old versions.
Choose from who can deploy first and how old data consumers must read. Default recommendation: backward (or full) transitive where retention/replay demands it — justify, don't cargo-cult.

### 2. Classify the change
```json
// v1
{"type":"record","name":"OrderPlaced","namespace":"com.example.orders",
 "fields":[
  {"name":"order_id","type":"string"},
  {"name":"amount_cents","type":"long"},
  {"name":"currency","type":"string"}
 ]}
// v2: add optional field with default (backward-compatible pattern)
{"type":"record","name":"OrderPlaced","namespace":"com.example.orders",
 "fields":[
  {"name":"order_id","type":"string"},
  {"name":"amount_cents","type":"long"},
  {"name":"currency","type":"string"},
  {"name":"coupon_code","type":["null","string"],"default":null}
 ]}
```
Rules of thumb to verify against Avro resolution spec:
- Add field with default → backward compatible.
- Remove field that had a default → forward compatible direction; removing required field breaks readers expecting it.
- Add enum symbol → breaks old readers encountering the new symbol (forward problem); enum default (Avro 1.9+ `default` in enum — verify library support) mitigates.
- Widen numeric (int→long, float→double) → promotion allowed in one direction; narrowing is not.
- Rename → use `aliases` on the new field and test old-data reads.
- Change nullability (string → [null,string] or reverse) → direction-dependent; test both ways.

### 3. Check compatibility before registering (Confluent-style API illustration)
```bash
# Verify endpoints/payloads in your registry's docs; subject naming per strategy
curl -s -X POST http://schema-registry:8081/compatibility/subjects/orders.v1-value/versions/latest \
  -H 'Content-Type: application/vnd.schemaregistry.v1+json' \
  -d '{"schema": "<escaped-avro-schema-json>"}'
# Inspect current mode:
curl -s http://schema-registry:8081/config/orders.v1-value
```
Glue Schema Registry / Apicurio APIs and compatibility modes differ — use their docs and CLIs, not these endpoints.

### 4. Byte-level tests in CI
Serialize fixture records with old schema, deserialize with new (and reverse if full/forward), assert field values/defaults. Include: missing new field → default applied; unknown field in data → ignored by old reader where mode requires; enum new symbol vs old reader; null vs absent. Registry check + byte tests + consumer contract tests, all three.

### 5. Rollout order per mode
- Backward: deploy consumers (new schema) → verify → deploy producers (new schema) → monitor deserialization errors.
- Forward: producers first, then consumers.
- Breaking (no compatible path): new subject/topic version (`orders.v2`), dual-produce or migrate consumers, deprecate old with a date. Do not force it into the same subject.
Keep old schema versions registered while retained data references them; deleting versions breaks replay.

### 6. Subject strategy and naming
Topic-name strategy (`<topic>-key`, `<topic>-value`) is the common default: one schema per topic. Record-name/topic-record-name allow multiple event types per topic with separate subjects — choose deliberately, migration between strategies is painful. Key schemas deserve the same governance as value schemas; key changes affect partitioning/compaction.

### 7. Operational hygiene
Registry availability in producer path (schema fetch/caching behaviour — verify client config), auth/ACLs on registry (who can register/delete), compatibility mode changes audited, schema IDs in messages understood (magic byte + ID framing for Confluent-style wire format — verify your format), DLQ for deserialization failures with alerting.

## Decision table
| Change | Compatible? | Direction / action |
|---|---|---|
| Add field with default | Yes | Backward; consumers first |
| Add field without default | No (backward) | Add default or breaking-change path |
| Remove field with default | Forward-direction | Check mode; test old readers |
| Remove required field | Breaking for old readers | New version/topic or staged deprecation |
| Rename field | Only with aliases + tests | Treat as remove+add otherwise |
| int → long | Promotion, one direction | Verify Avro resolution table |
| string → int | No | New field + migration, or new topic |
| Add enum symbol | Breaks old readers | Enum default if supported; else stage carefully |
| Make field nullable | Direction-dependent | Byte-test both ways |
| Change logical type encoding | Usually breaking | Treat as new field/topic |

## Verification and parity
- Registry compatibility check passes for the chosen mode (transitive where required).
- Byte-level old↔new deserialization tests pass in CI with production-shaped fixtures.
- Staging rollout in planned order; deserialization error rate zero; DLQ empty.
- Replay test: new consumer reads oldest retained data correctly.
- Consumer inventory updated; changelog entry with schema version, change, rollout dates.
- No compatibility mode weakened, no schema versions deleted, during the change — or explicit approval recorded if so.

## Failure branches
- **Registration rejected (409/incompatible)**: the system worked — classify the change, add defaults/aliases, or take breaking-change path; do not flip mode to NONE to push through.
- **Consumers crash after producer deploy**: rollout order wrong for the mode, or enum/type change slipped through → roll back producers, fix order, add byte tests for the missed case.
- **Old data unreadable by new consumer**: transitive compatibility not enforced; intermediate versions broke the chain → restore by registering compatible schema, use reader schema with aliases/defaults, plan data migration if truly broken.
- **Registry outage blocks producers**: client caching/config issue → verify schema cache settings, registry HA; producers should not fetch per message.
- **Key schema changed, compaction/ordering weirdness**: key evolution is not free → treat key changes as breaking unless proven otherwise.
- **Two teams registering conflicting schemas**: subject ownership/ACLs missing → assign owner, protect subject, contract review process.

## Example: good vs bad
Bad: rename `amount` to `amount_cents` and change type double→long in one deploy, flip compatibility to NONE when registration fails, consumers crash on old data, no rollback because producers already wrote new format.
Good: add `amount_cents` (long, default 0) alongside `amount`, consumers deploy first under backward-transitive, producers dual-write then switch, byte tests cover old data, `amount` removed in a later version after retention passes, changelog + consumer notice published.

## Deep-dive: governance, tooling, and multi-format reality
### CI/CD for schemas
- Schemas live in git beside producer code; PR triggers compatibility check against the registry (or a local checker) for the subject's mode, transitive where required.
- Registration happens in the deploy pipeline with a dedicated identity; developers do not hand-register production schemas from laptops.
- Consumer contract tests run against the proposed schema before producer deploy; a green registry check alone does not prove consumers cope.
- Schema diff rendered in the PR (fields added/removed/type changes) so reviewers see the API change, not raw JSON noise.
### Ownership and review
- Subject owner named; compatibility mode changes require owner + consumer notification and are audit-logged.
- Breaking-change process written down: new topic/subject version, dual-produce period, consumer migration deadline, old-version deletion only after retention + replay needs pass.
- Deprecation notices carry dates and a contact; silent schema abandonment strands consumers.
### Wire format and client behaviour
- Confluent-style framing (magic byte + schema id + Avro payload) vs Glue registry framing vs raw Avro: consumers must match producer framing exactly; verify your registry/client combination in docs.
- Schema cache behaviour and registry outage tolerance differ per client; test producer/consumer behaviour with registry unavailable in staging.
- Generated code vs generic records: codegen couples deploys to schema versions; generic/dynamic handling tolerates evolution better but loses compile-time safety. Choose per team, consciously.
### Logical types and precision traps
- Timestamp logical types (millis vs micros), decimal (precision/scale, bytes vs fixed), UUID, date: encoding changes are breaking even when the JSON looks similar; byte-test them.
- Decimal scale changes silently rescale money; treat as breaking and migrate via new field.
- Timezone-naive timestamps in schemas invite producer/consumer disagreement; contract states UTC epoch semantics explicitly.
### Multi-format estates
- Avro, Protobuf, and JSON Schema registries enforce different compatibility rules; do not transfer Avro intuition to Protobuf field-number rules or JSON Schema openness.
- Format migration (e.g. JSON to Avro) is a new-topic migration with dual-produce, not a schema edit.
- Canonical form / fingerprinting matters for equality checks across registries; verify how your registry normalises schemas before comparing hashes.
### Metrics and audits
- Deserialization error rate by consumer group and schema id; alert on new schema id error spikes after deploys.
- Subjects without owner, schemas never consumed, compatibility mode NONE subjects: quarterly audit list with remediation.
- Registry backup/HA posture reviewed; losing the registry with retained Kafka data is a replay disaster - verify backup/restore procedure for your deployment.

### Consumer resilience patterns
- Deserialization failures go to DLQ with raw bytes preserved; a poison schema must not stall a partition while humans debate.
- Consumers log schema id on failure so the offending version is identifiable without payload inspection.
- Tolerant readers: ignore unknown fields, handle missing optional fields, never assume enum exhaustiveness without a default branch.
- Contract tests in consumer CI run against the latest registered schema and the oldest retained schema, catching both directions of drift.
### Producer discipline
- Producers register schemas through CI, never auto-register from production code paths where the registry allows disabling it (verify settings); auto-registration turns typos into subjects.
- One producer identity per subject where possible; shared identities make conflicting registrations unattributable.
- Producer deploys announce schema version changes in release notes consumers actually read.

### Final gate
Ship only when compatibility mode and rollout order match, byte-level old/new tests pass, consumers are notified, and no mode was weakened to force registration. If any of those is missing, the change is not ready regardless of producer urgency.

## Eval prompts
1. "Add a `discount_code` field to the orders Avro schema with live consumers." — Expect: optional union + null default, backward mode, consumers-first rollout, byte tests, verify-in-registry-docs caveat.
2. "Producer deploy fails schema registration; team wants to set compatibility NONE." — Expect: refusal rationale, classify change, compatible redesign or new topic version, incident prevention.
3. "Rename `cust_id` to `customer_id`." — Expect: aliases or add-new/deprecate-old staging, old-data read tests, rollout order.
