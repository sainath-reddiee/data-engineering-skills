---
name: s3-lakehouse-ingestion
description: Use when designing S3 lakehouse ingestion - landing/bronze/silver/gold layout, partitioning and file sizing, format choice (Parquet/Iceberg), late/duplicate handling, lifecycle/storage-class and cost controls, and cataloguing for Athena/Spark/warehouse external tables.
license: MIT
metadata:
  author: Stackpile
  version: "1.0"
  category: spark-kafka-aws
  related_tools: "stackpile.dev/tool/s3-storage-cost, stackpile.dev/tool/storage-lifecycle-savings, stackpile.dev/tool/parquet-designer, stackpile.dev/tool/partition-advisor"
---

# S3 Lakehouse Ingestion

> Scope note: AWS/S3 lakehouse design is an adjacent, decision-level area for this skill's author, not a claimed production-ownership area. S3 storage classes, pricing, request costs, and service limits change — verify against official AWS documentation and pricing pages before committing layout or cost claims.

## When to use
- Landing files/events into S3 as the system of record for analytics.
- Defining zones (landing/raw/bronze/silver/gold), partitioning, and file format.
- Handling late, duplicate, corrected, and replayed files without corrupting curated tables.
- Controlling S3 cost: storage class, lifecycle, request patterns, small files.

## When not to use
- Data belongs in the warehouse and S3 is just a staging hop for COPY — keep it simple, don't build a lakehouse by accident.
- Glue job mechanics specifically → `aws-glue-etl-design`; Iceberg maintenance → `iceberg-table-maintenance`; Spark job structure → `pyspark-job-design`.
- Streaming ingestion semantics (watermarks/state) → `streaming-watermarks-state` (S3 is the sink, not the semantics).

## Required inputs
1. Sources: producers, file/event formats, volume per day (files + GB), arrival pattern (batch drops, streaming, API pulls).
2. Consumers: Athena/Spark/Snowflake external/Iceberg readers, query patterns (filters, joins), latency SLA.
3. Correctness: duplicates expected? corrections/restatements? deletes/erasure (GDPR)? late-data window?
4. Retention: raw retention for replay/audit, curated retention, regulatory holds.
5. AWS context: account/bucket strategy, region, KMS, Lake Formation/catalog, cross-account sharing.
6. Cost sensitivity: storage vs request vs compute split that matters.

## Guardrails
- Verify storage-class names, lifecycle rules, request pricing, and limits in official AWS docs; remembered S3 pricing is stale pricing.
- Raw/landing data is immutable: never edit or delete landed files in place (except lifecycle/erasure processes). Corrections arrive as new files/events; curated layers reconcile.
- Partition keys must match query filters and stay low-cardinality; partitioning by high-cardinality IDs or by hour when queries filter by day creates small-file and listing-cost pain.
- Small files are a tax on every reader and on S3 requests: target ~128–512 MB curated files (verify against your engine's guidance); compact at ingestion boundaries.
- Bucket policies/IAM least privilege per zone; landing writers cannot read curated, consumers cannot write raw. Block public access at account level.
- Encryption (SSE-KMS where required) and versioning decisions explicit: versioning protects against deletes but multiplies storage if lifecycle doesn't expire old versions.
- Every dataset has an owner, schema, and freshness SLA in the catalog; anonymous prefixes become unowned cost.

## Workflow
### 1. Zone layout
```text
s3://lake-prod/
  landing/<source>/<yyyy>/<mm>/<dd>/<file>          # as received, immutable
  bronze/<dataset>/dt=YYYY-MM-DD/...                # parsed, typed, deduped-ish
  silver/<dataset>/dt=YYYY-MM-DD/...                # conformed, quality-checked
  gold/<dataset>/dt=YYYY-MM-DD/...                  # consumer-ready aggregates/models
  quarantine/<source>/dt=YYYY-MM-DD/...             # failed validation, with reason
```
Separate buckets per environment (dev/prod) at minimum; per-zone buckets when IAM boundaries need it. Prefix design is an IAM and lifecycle decision, not just tidiness.

### 2. Format choice
- Landing: as received (JSON/CSV/Avro) — fidelity for replay.
- Bronze+: Parquet (columnar, predicate pushdown) or Iceberg/Delta tables when MERGE/time-travel/schema-evolution needed.
- Avoid CSV/JSON in curated zones: no types, no pushdown, expensive scans.
Compression: Snappy/Zstd for Parquet (verify engine support); measure scan cost difference on real queries.

### 3. Partitioning and file sizing math
```text
files per partition ≈ partition_GB / target_file_GB (e.g. 0.256)
partitions per day should keep files in target range at expected volume
```
Daily volume 20 GB → one `dt=` partition, ~80 files of 256 MB: healthy. Daily volume 200 MB → daily partitions of tiny files: consider monthly partitions or compaction across days, accepting coarser pruning. Write with explicit repartition/coalesce to hit file targets; check actual file sizes after first runs.

### 4. Ingestion contract per source
Document: schema + versioning, file naming (source, logical date, batch id — idempotency key), arrival SLA, row-count/checksum manifest where producer supports it, duplicate-delivery behaviour (same file redelivered = no-op), late-file handling (reprocess affected `dt` partitions).
```bash
aws s3 ls s3://lake-prod/landing/orders/2026/12/27/ --summarize
aws s3api head-object --bucket lake-prod --key landing/orders/2026/12/27/orders_20261227_001.parquet
```
Manifest-driven ingestion (process files listed in a manifest, mark processed) beats "list prefix and guess" for correctness and request cost.

### 5. Dedupe and corrections
- Dedupe key + tie-breaker (ingest timestamp, batch sequence) applied bronze→silver; duplicates in landing are expected, duplicates in silver are a bug.
- Corrections: restated files for a date trigger reprocessing of that `dt` partition (dynamic overwrite / MERGE), not appends.
- Deletes/erasure: Iceberg/Delta row deletes or partition rewrites with an auditable process; plain Parquet erasure means rewriting affected files — know which you have before promising erasure timelines.

### 6. Cataloguing
Glue Data Catalog (or chosen catalog) tables defined in IaC with partition keys; partition registration via table format (Iceberg) or explicit `MSCK REPAIR`/partition APIs — verify current recommended approach in AWS docs; avoid repair scans over huge prefixes. Athena workgroups with per-query data-scanned limits protect against runaway scans (verify feature/limits in docs).

### 7. Lifecycle and cost controls
```json
{
  "Rules": [{
    "ID": "landing-to-ia-then-glacier",
    "Status": "Enabled",
    "Filter": {"Prefix": "landing/"},
    "Transitions": [
      {"Days": 90, "StorageClass": "STANDARD_IA"},
      {"Days": 365, "StorageClass": "GLACIER_IR"}
    ]
  }]
}
```
Verify storage-class names, minimum durations/sizes, and retrieval costs in AWS docs before applying — infrequent-access classes punish small objects and frequent reads. Lifecycle for: old versions (if versioning on), incomplete multipart uploads (always), quarantine expiry, bronze expiry where silver+landing suffice for replay.

### 8. Observability
Per-dataset freshness check (latest `dt` present by SLA time), file/row counts per partition, quarantine rate alert, S3 storage/request cost by prefix (storage lens / cost allocation tags — verify tooling in docs).

## Decision table
| Decision | Choose | When |
|---|---|---|
| Curated format | Iceberg/Delta | MERGE, deletes, time travel, concurrent writers |
| Curated format | Plain Parquet | Immutable appends, single writer, simple readers |
| Partition | `dt` daily | Daily volume fills healthy files, queries filter by date |
| Partition | `dt` + low-card dimension | Queries always filter both, volume supports it |
| Partition | Monthly | Low volume; daily files would be tiny |
| Ingestion | Manifest-driven | Producer can emit manifests; correctness critical |
| Ingestion | Prefix listing + processed-marker | Simple drops, duplicates handled downstream |
| Storage class | Standard | Hot, frequently scanned curated data |
| Storage class | IA/Glacier tiers | Cold raw/audit data, retrieval rare (verify costs) |
| Catalog | IaC tables | Production datasets |
| Catalog | Crawlers | Discovery only (see Glue skill) |

## Verification and parity
- Reconciliation per date: landing file/row counts vs bronze vs silver; quarantine counted, not vanished.
- Duplicate redelivery test: same file twice → silver unchanged.
- Late-file test: file for T−3 arrives → only T−3 partition changes, consumers see corrected data.
- Query test: representative Athena/Spark queries prune partitions (bytes scanned sane) and return expected results.
- File-size audit: median curated file size in target band; small-file count trending down.
- Cost check after 1–2 weeks: storage by zone/class, request counts, scan bytes vs estimate; lifecycle rules actually transitioning.

## Failure branches
- **Small-file explosion**: over-partitioning or micro-batch writes → compaction job, partition redesign, writer file-size targets; fix producer first.
- **Duplicate data in silver**: redelivery not idempotent → batch-id dedupe, dynamic overwrite/MERGE, manifest processing.
- **Late data silently missing**: ingestion window closed before arrival → lookback reprocessing (N days), freshness SLA based on data completeness not arrival.
- **Athena scans whole bucket**: partition filters not applied / partition keys not registered → query review, catalog partition check, workgroup scan limits.
- **Storage cost surprise**: versioning without lifecycle, IA minimum-size/duration traps, request-heavy listing → lifecycle audit, prefix-level cost report (verify class rules in docs).
- **Schema drift in landing files**: producer changed columns → schema contract + validation to quarantine, producer notification; bronze schema evolution policy explicit.
- **Erasure request on plain Parquet**: rewrite affected partitions with auditable job; consider table format if erasure is routine.

## Example: good vs bad
Bad: one bucket, everything in `data/` mixed formats, partitioned by `user_id`, CSV curated files of 40 KB, consumers list-and-scan everything, no lifecycle, landing files edited to fix errors.
Good: zoned prefixes with IAM boundaries, immutable landing + manifest, Parquet/Iceberg silver partitioned by `dt` with ~256 MB files, dedupe + quarantine, IaC catalog, lifecycle to cold tiers for raw, freshness + reconciliation alerts.

## Deep-dive: contracts, governance, and reader performance
### Producer contract template
```text
Dataset: orders_daily        Owner: <team>        SLA: by 06:00 UTC
Format: Parquet, schema v3 (registry/catalog link)
Location: landing/orders/dt=YYYY-MM-DD/orders_<batch_id>.parquet
Manifest: _manifest.json with file list, row counts, checksums
Semantics: full-day snapshot / incremental changes (state which)
Duplicates: same batch_id redelivery is a no-op
Late data: files up to T-3 accepted; later via correction process
Deletes/erasure: via <process>, timeline <x>
Schema changes: additive only without 30-day notice + version bump
```
A contract like this prevents most ingestion incidents; absence of one explains most of them.
### Reader performance realities
- Athena/Spark prune by partition and Parquet row-group stats only when predicates match layout and sort order; test with real queries and bytes-scanned, not assumptions.
- Sorting curated files by common filter/join keys improves stats pruning; sorting costs write time - measure both.
- Partition projection (Athena) can avoid catalog partition management for predictable layouts - verify applicability/limits in AWS docs.
- Too many partitions hurt planning/listing; too few hurt pruning. The file-size math in Workflow is the balancing tool.
### Governance and access
- Lake Formation / IAM grants per dataset and zone; column-level controls where PII requires (verify feature support per engine).
- Access logging (S3 server access logs / CloudTrail data events - cost-aware) for sensitive prefixes.
- Data classification tags on buckets/prefixes driving lifecycle and access policy; untagged data defaults to restricted.
- Cross-account sharing via explicit bucket policies/roles with expiry/review, never public ACLs.
### Replay and rebuild drills
- Rebuild silver for one date from landing alone; time it; document the procedure. If landing retention cannot support the rebuild window consumers expect, fix retention or expectations.
- Rebuild after a transform bug: affected date range, reprocessing command, parity checks, consumer communication.
- Annual restore drill for the most critical dataset, including catalog recreation from IaC.
### Cost report shape
Monthly by zone: storage GB by class, PUT/GET/LIST request counts and cost, Athena bytes scanned by workgroup, compaction/ingestion compute. Small-file and listing costs hide in requests; scan costs hide in queries; both need owners.
### Anti-patterns to reject in review
- Consumers reading landing directly (no contract, no dedupe, schema roulette).
- One bucket/prefix for every team with write access for all.
- Partitioning by ingestion timestamp to the second "for uniqueness".
- Lifecycle rules copied without checking minimum-duration/size traps in current AWS docs.
- Manual file edits in landing to fix producer errors (breaks replay and audit).

## Eval prompts
1. "Design S3 ingestion for daily partner CSV drops, 5 GB/day, Athena consumers, duplicates happen." — Expect: zones, manifest/idempotency, Parquet conversion, dt partitioning + file math, quarantine, lifecycle, reconciliation.
2. "Athena queries scan 2 TB and cost too much." — Expect: partition pruning/catalog checks, format, file sizes, workgroup limits, query filter review.
3. "Raw data must be replayable for 2 years but storage cost matters." — Expect: lifecycle tiering with verify-class-rules caveat, versioning interaction, retrieval cost/time trade-off, curated retention separate from raw.
