---
name: iceberg-table-maintenance
description: Use when maintaining Apache Iceberg tables - snapshot expiry, small-file compaction, manifest/metadata cleanup, orphan file removal, partition evolution, and MERGE/upsert patterns - without breaking time travel or concurrent readers/writers.
license: MIT
metadata:
  author: Stackpile
  version: "1.0"
  category: spark-kafka-aws
  related_tools: "stackpile.dev/tool/iceberg-maint, stackpile.dev/tool/iceberg-table, stackpile.dev/tool/parquet-designer, stackpile.dev/tool/preset-apache-iceberg-lakehouse"
---

# Iceberg Table Maintenance

> Scope note: Iceberg is an adjacent, decision-level area for this skill's author (managed-Iceberg exposure via warehouse contexts does not equal owning open-source Iceberg operations). Procedure names, table properties, and syntax differ by engine (Spark, Trino, Snowflake, Athena, Glue) and Iceberg version — verify against official Apache Iceberg docs and your engine's docs before running maintenance on production tables.

## When to use
- Small files accumulating from streaming/micro-batch writes; query planning slowing.
- Snapshot/metadata growth inflating storage and commit latency.
- Setting retention: how long time travel / rollback must remain possible.
- Partition spec evolution, sort order, or write-distribution changes.
- Orphan files after failed jobs; manifest bloat.

## When not to use
- Designing the ingestion job itself → `pyspark-job-design` / `s3-lakehouse-ingestion`.
- Delta/Hudi tables: concepts rhyme, procedures and properties do not transfer verbatim.
- Warehouse-native tables with no Iceberg layer: use that warehouse's clustering/retention features instead.
- Emergency data recovery first: if you need rollback/time travel, do that before any expiry/compaction destroys the snapshots you need.

## Required inputs
1. Engine + Iceberg version, catalog type (REST, Glue, Hive, Nessie, JDBC), object storage.
2. Table profile: size, file count + median file size, snapshot count, write cadence (streaming vs daily), partition spec, sort order.
3. Retention contract: time-travel/rollback window required by consumers, audit, or regulation.
4. Concurrency: concurrent writers/readers, long-running queries that pin snapshots.
5. Current table properties: format version, write target file size, snapshot retention settings (as actually set — read table metadata, don't assume defaults).

## Guardrails
- Verify procedure names/arguments in official Iceberg + engine docs; e.g. Spark exposes `CALL catalog.system.expire_snapshots(...)`, other engines differ or lack procedures entirely.
- Snapshot expiry is irreversible: expired snapshots' files become deletable and time travel to them ends. Retention window is a business/audit decision, not a storage tweak.
- Orphan-file cleanup can delete files belonging to in-progress writes if the grace period is too short. Use a conservative `older_than` window (days, not minutes) — verify semantics in docs.
- Compaction rewrites data files: it costs compute and temporarily doubles storage for rewritten partitions. Schedule and scope it (partition filter) rather than rewriting whole tables reflexively.
- Never delete files directly from object storage to "clean up" an Iceberg table; use table procedures so metadata stays consistent.
- Test maintenance on a clone/copy of the table first when the procedure or retention change is new to you.
- One maintenance job per table at a time; coordinate with writers to avoid commit conflicts.

## Workflow
### 1. Inspect before maintaining (Spark SQL examples — verify per engine)
```sql
SELECT * FROM catalog.db.orders.snapshots ORDER BY committed_at DESC LIMIT 20;
SELECT * FROM catalog.db.orders.files;        -- file sizes, partition values
SELECT * FROM catalog.db.orders.manifests;
SELECT * FROM catalog.db.orders.history;
```
Summarise: snapshot count/age spread, file count, median/p10 file size, files per partition. Maintenance without these numbers is guessing.

### 2. Set retention as table properties (deliberately)
```sql
ALTER TABLE catalog.db.orders SET TBLPROPERTIES (
  'history.expire.max-snapshot-age-ms' = '604800000',   -- 7 days, example only
  'history.expire.min-snapshots-to-keep' = '10',
  'write.target-file-size-bytes' = '536870912'          -- 512 MB, example only
);
```
Verify property names/meanings in Iceberg docs for your version. `min-snapshots-to-keep` protects against expiring everything during a write burst; age alone can strand rollback.

### 3. Expire snapshots
```sql
CALL catalog.system.expire_snapshots(
  table => 'db.orders',
  older_than => TIMESTAMP '2026-12-20 00:00:00',
  retain_last => 10
);
```
Confirm argument names/types in docs. Note: expiry removes snapshot metadata and deletes files no longer referenced; long-running readers on old snapshots must be finished first.

### 4. Compact small files (rewrite data files)
```sql
CALL catalog.system.rewrite_data_files(
  table => 'db.orders',
  options => map('target-file-size-bytes','536870912',
                 'min-input-files','5')
);
```
Scope with a partition filter where supported (syntax varies — verify). Prefer bin-packing for pure small-file consolidation; sort-based rewrite (`strategy => 'sort'`, sort order) when query patterns benefit from clustering, accepting higher cost. Streaming tables: compact recent partitions frequently, old partitions rarely.

### 5. Rewrite manifests when planning is slow
```sql
CALL catalog.system.rewrite_manifests('db.orders');
```
Useful after many small commits/fragmented manifests; measure query planning time before/after rather than running on a schedule blindly.

### 6. Remove orphan files (carefully)
```sql
CALL catalog.system.remove_orphan_files(
  table => 'db.orders',
  older_than => TIMESTAMP '2026-12-24 00:00:00'   -- conservative grace period
);
```
Dry-run option exists in some versions — verify and use it first. Orphans come from failed writes; a sudden orphan surge means a writer is failing, fix that too.

### 7. Partition evolution (when access patterns change)
```sql
ALTER TABLE catalog.db.orders ADD PARTITION FIELD days(order_ts);
ALTER TABLE catalog.db.orders DROP PARTITION FIELD region;
```
Iceberg allows spec evolution without rewriting old data (verify hidden-partitioning semantics in docs). Old partitions remain readable; new writes use the new spec. Plan compaction of old layout only if query benefit justifies rewrite cost.

### 8. MERGE/upsert hygiene
```sql
MERGE INTO catalog.db.orders t
USING staging_orders s ON t.order_id = s.order_id
WHEN MATCHED AND s.op = 'D' THEN DELETE
WHEN MATCHED THEN UPDATE SET *
WHEN NOT MATCHED AND s.op <> 'D' THEN INSERT *;
```
Verify MERGE support/requirements (format version, delete mode copy-on-write vs merge-on-read) in engine docs. MoR tables accumulate delete files — schedule periodic compaction to apply deletes, or reads slow down.

## Decision table
| Symptom | Action | Caution |
|---|---|---|
| Thousands of tiny files, slow scans | rewrite_data_files scoped by partition | Compute + temp storage cost |
| Snapshot count huge, storage growing | expire_snapshots with retain_last | Ends time travel beyond window |
| Slow query planning, fine data files | rewrite_manifests | Measure planning time first |
| Storage > table size, failed jobs in history | remove_orphan_files, conservative age | Grace period vs in-flight writes |
| MoR delete files accumulating | Compaction to apply deletes | Read amplification until done |
| Partition column no longer filtered | Partition evolution | Old data not rewritten automatically |
| Frequent MERGE conflicts | Coordinate writers, smaller commits | Optimistic concurrency retries have limits |
| Rollback needed now | Rollback to snapshot first | Stop maintenance until recovered |

## Verification and parity
- Before/after: file count, median file size, snapshot count, table size on storage, representative query runtime + planning time.
- Row-count and measure-sum parity pre/post compaction (compaction must not change logical data).
- Time-travel check: query `FOR TIMESTAMP AS OF` / snapshot-id at the retention boundary still works after expiry; beyond-boundary failure is expected and documented.
- Concurrent reader test during compaction on a copy: reads succeed, no missing-file errors.
- Maintenance job itself monitored: duration, files rewritten, bytes freed, failures alerted — silent maintenance failure becomes next quarter's incident.

## Failure branches
- **Expired a snapshot someone needed**: no undo once files deleted → prevention via retention contract + retain_last; recovery only from backups/replication if they exist. Say this plainly in the design.
- **Orphan cleanup deleted live files**: grace period too short or clock skew → restore from snapshot/backup, lengthen window, investigate writer commit behaviour.
- **Compaction conflicts with writers**: commit failures/retries → schedule in low-write windows, scope partitions, check engine conflict-resolution settings in docs.
- **Storage not shrinking after expiry**: files still referenced by retained snapshots, or orphan cleanup not run, or storage versioning retaining deletes → inspect snapshot references before forcing anything.
- **Queries still slow after compaction**: problem is partitioning/sort order/predicate pushdown, not file size → revisit layout with real query patterns.
- **Metadata commits slow**: manifest/snapshot bloat or catalog bottleneck → rewrite_manifests, expiry, catalog health; verify catalog-specific guidance.

## Example: good vs bad
Bad: cron job nightly runs expire_snapshots(older_than = now − 1 day), remove_orphan_files(older_than = now − 1 hour), full-table compaction — no retention contract, rollback window destroyed, orphan grace shorter than the longest write.
Good: retention contract 14 days time travel agreed with consumers; properties set accordingly; compaction scoped to last 2 days' partitions targeting ~512 MB files; orphan cleanup weekly with 3-day grace, dry-run reviewed; before/after file counts and query times recorded.

## Deep-dive: write patterns, delete modes, and catalog realities
### Copy-on-write vs merge-on-read
| Mode | Write cost | Read cost | Maintenance need |
|---|---|---|---|
| Copy-on-write | Rewrites files on update/delete | Fast, no delete files | Compaction mainly for small files |
| Merge-on-read | Cheap writes, delete files accumulate | Applies deletes at read | Periodic compaction to materialise deletes |
Property names and engine support vary - verify in Iceberg + engine docs. Streaming upsert workloads often start MoR and discover read amplification later; plan compaction cadence with the choice, not after complaints.
### Write distribution and clustering
- `write.distribution-mode` (none/hash/range - verify names) controls how writers shuffle data into partitions/files; wrong mode = many small files or writer skew.
- Sort order (e.g. by event time + key) improves range-query pruning via file-level stats; sorting costs write time. Choose from real query predicates.
- Target file size interacts with partition granularity: fine partitions + large target files cannot both win at low volume.
### Snapshot and branch/tag features
- Tags/branches (where engine supports) can pin snapshots for audit or WAP (write-audit-publish) patterns; expiry must respect pinned references - verify semantics before expiring around them.
- Rollback to a snapshot is metadata surgery with consumer impact; announce and verify downstream state after.
### Catalog considerations
- REST catalog vs Glue vs Hive metastore: commit concurrency, credential vending, and multi-engine access differ; verify your catalog's guarantees in its docs.
- Multiple engines writing one table (Spark + Trino + Snowflake) demands format-version and feature compatibility checks per engine; test MERGE/delete interop on a copy first.
- Metadata file location and table UUID are identity; copying files to a new prefix is not copying a table.
### Maintenance scheduling pattern
```text
Hourly/daily (streaming tables): compact recent partitions only
Daily: expire snapshots beyond retention contract
Weekly: orphan cleanup with conservative grace, dry-run reviewed
Monthly: manifest rewrite if planning time degraded; layout review
Always: maintenance metrics + failure alerts; one job per table at a time
```
Tune cadence from measured file/snapshot growth, not from this template.
### Metrics to dashboard
File count + median size per table, snapshot count + oldest retained, delete-file count (MoR), metadata size, maintenance job duration/failures, representative query planning + execution time. Maintenance without these is ritual, not engineering.
### Cost accounting
Compaction compute + temporary storage, snapshot retention storage, orphan cleanup savings. Report net effect; if compaction costs more than the query savings, change cadence/scope or fix the writer.

## Eval prompts
1. "Iceberg table from streaming writes has 400k small files and queries are slow." — Expect: inspect files/snapshots first, scoped rewrite_data_files, target file size, write-side fix (batching/target size), parity checks.
2. "Set snapshot retention for audit needing 30-day rollback." — Expect: properties + expire procedure with retain_last, irreversibility warning, verify names in docs, boundary time-travel test.
3. "Storage bill for the table is 3× its logical size." — Expect: snapshot retention, orphan files, MoR deletes, storage versioning checks in order; no direct file deletion.
