---
name: aws-glue-etl-design
description: Use when designing an AWS Glue ETL job - Spark vs Python shell vs Ray, DynamicFrame vs DataFrame, job bookmarks, Data Catalog/crawlers, IAM, DPU sizing, and cost controls - or deciding Glue vs EMR vs warehouse ELT.
license: MIT
metadata:
  author: Stackpile
  version: "1.0"
  category: spark-kafka-aws
  related_tools: "stackpile.dev/tool/preset-aws-data-engineering, stackpile.dev/tool/s3-storage-cost, stackpile.dev/tool/pyspark-template, stackpile.dev/tool/iam-least-privilege-analyser"
---

# AWS Glue ETL Design

> Scope note: AWS Glue is an adjacent, decision-level area for this skill's author, not a claimed production-ownership area. Glue versions, worker types, DPU pricing, bookmark behaviour, and API details change — verify against official AWS Glue documentation and current pricing pages before committing a design or cost estimate.

## When to use
- Serverless Spark ETL on AWS without managing clusters, especially S3 ↔ catalog/lakehouse movement.
- Choosing Glue job type, worker sizing, and bookmark/incremental strategy.
- Cataloguing S3 data for Athena/Redshift Spectrum/EMR via Glue Data Catalog.
- Reviewing a Glue job for cost, IAM scope, and rerun safety.

## When not to use
- Data already in Snowflake/Redshift and transforms are SQL → warehouse ELT (dbt) is usually cheaper and simpler.
- Long-running/streaming Spark with fine-grained cluster control → EMR/EKS Spark or Glue streaming (evaluate explicitly, verify current Glue streaming capabilities/limits in docs).
- Tiny file transforms / API calls → Lambda or Glue Python shell; full Spark is overkill.
- Generic PySpark job structure → `pyspark-job-design`; S3 layout → `s3-lakehouse-ingestion`.

## Required inputs
1. Source/sink: formats, locations, volume per run, schema stability, partition layout.
2. Transform complexity: SQL-expressible vs Python logic vs ML; join sizes; UDF needs.
3. Cadence/SLA: schedule, runtime window, late data, backfill expectations.
4. Incremental needs: append-only files, CDC/upserts, or full reload acceptable?
5. AWS context: region, VPC/subnet needs (JDBC sources), KMS keys, Lake Formation usage, existing catalog databases.
6. Cost ceiling: DPU-hours budget per run/month; who owns the bill alert.

## Guardrails
- Verify worker types, DPU definitions, Glue version features, and pricing in official AWS docs at design time; do not quote remembered prices or limits.
- IAM role per job, least privilege: specific buckets/prefixes, specific catalog databases/tables, KMS keys scoped. No `AmazonS3FullAccess` on production jobs.
- Job bookmarks are not magic exactly-once: understand what state they track per source type (verify in docs — S3 file bookmarks vs JDBC), and design idempotent writes regardless.
- Crawlers are convenient and dangerous: schema inference can drift, partitions can explode, and crawler runs cost money. Prefer explicit catalog table definitions (IaC) for production tables; crawlers for discovery.
- No secrets in job arguments (visible in console/API): use Secrets Manager / connections with secret storage.
- Pin Glue version and test upgrades; Spark/Python/library versions change between Glue releases.
- Every job: CloudWatch logs + metrics, failure alarm, max concurrent runs set deliberately, timeout set so a hung job stops billing.

## Workflow
### 1. Choose job type
| Type | Fit |
|---|---|
| Spark ETL | Distributed transforms, large data, joins |
| Python shell | Small data, API calls, file shuffling, orchestration glue |
| Ray (verify availability/features) | Python-native distributed compute |
| Streaming ETL | Kinesis/Kafka sources (verify source support/limits) |
| Visual / DataBrew | Low-code teams; still review generated code and cost |

### 2. Skeleton: DataFrame-first, catalog-aware
Prefer Spark DataFrames + explicit schema; use DynamicFrame only where its schema-flexibility features (resolveChoice, relationalize) earn their keep. Illustrative:
```python
import sys
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext
from awsglue.context import GlueContext
from awsglue.job import Job
from pyspark.sql import functions as F

args = getResolvedOptions(sys.argv, ["JOB_NAME", "logical_date", "source_path", "target_table"])
sc = SparkContext()
glue = GlueContext(sc)
spark = glue.spark_session
job = Job(glue)
job.init(args["JOB_NAME"], args)

df = (spark.read.parquet(args["source_path"])
      .where(F.to_date("order_ts") == F.lit(args["logical_date"])))
# transforms...
(df.write.mode("overwrite")
   .option("partitionOverwriteMode", "dynamic")
   .partitionBy("dt")
   .saveAsTable(args["target_table"]))  # catalog table; verify catalog integration

job.commit()  # commits bookmark state; only after successful write
```
Verify API details (GlueContext, job commit/bookmark interaction, Iceberg/Delta support per Glue version) in AWS docs. `job.commit()` placement matters: committing before the write succeeds loses data on failure.

### 3. Incremental strategy decision
- **Bookmarks**: Glue tracks processed S3 objects/JDBC rows (semantics per source — verify). Good for append-only file drops. Weak for updates/deletes, late-arriving files with old timestamps, and reprocessing (bookmark reset is an operational procedure).
- **Partition-date processing**: scheduler passes logical date; job reads that partition; reruns/backfills trivial. Preferred when source is date-partitioned.
- **CDC/MERGE**: Debezium/Kafka or DMS into Iceberg/Delta with MERGE; Glue job does the merge. Bookmarks alone do not solve upserts.
State the choice and its failure mode in the design doc.

### 4. Worker sizing from data, then measure
Start from input GB and shuffle heaviness; pick worker type/count (verify current types: Standard/G.1X/G.2X etc. and their DPU/memory in docs). Enable job metrics (CloudWatch) and auto-scaling where supported — verify behaviour/limits. Iterate: DPU-hours per run is the cost unit; a job finishing in 10 min on 20 DPUs costs more than 15 min on 10. Set `MaxConcurrentRuns` and timeout.

### 5. Catalog and schema governance
Define catalog databases/tables in IaC (Terraform/CDK/CloudFormation): columns, partition keys, SerDe/format, location. Schema changes go through code review. If crawlers are used, scope them to prefixes, schedule deliberately, and alert on schema-change events. Lake Formation permissions layered where adopted — verify interaction with IAM in docs.

### 6. Networking and security
JDBC sources need VPC connection config (subnet, security group) — test connectivity with a small job first. S3 endpoints (gateway VPC endpoint) avoid NAT cost/surprises. Encrypt with KMS where required; grant the job role key usage explicitly. Cross-account access via bucket policies + role assumption, documented.

### 7. Orchestration
Glue workflows/triggers vs Airflow/Step Functions: choose based on existing platform. Scheduler passes logical date; dependencies explicit; retries bounded with backoff; failure notifications to a human-owned channel.

## Decision table
| Decision | Choose | When |
|---|---|---|
| Engine | Glue Spark | Serverless, S3-centric, moderate Spark needs |
| Engine | EMR/EKS Spark | Fine control, long-running, custom libraries, cost at scale |
| Engine | Warehouse ELT | Data already warehoused, SQL transforms |
| Engine | Python shell/Lambda | Small data, API/file tasks |
| API | DataFrame | Explicit schema, standard transforms, portability |
| API | DynamicFrame | Messy semi-structured, resolveChoice/relationalize value |
| Incremental | Logical-date partitions | Date-partitioned source, backfills needed |
| Incremental | Bookmarks | Append-only drops, no partition discipline |
| Incremental | MERGE on Iceberg/Delta | Updates/deletes/CDC |
| Catalog | IaC-defined tables | Production, schema governance |
| Catalog | Crawlers | Discovery, many ad-hoc datasets, drift tolerated |

## Verification and parity
- Run twice on same logical date: identical target counts/sums (idempotent), bookmark state sane.
- Backfill an old date: only that partition changes.
- Reconcile source vs target counts/sums per date; rejected-row handling explicit.
- Cost verification: DPU-hours and runtime from job metrics vs estimate; set budget alarm.
- Failure drill: kill/fail a run mid-write; rerun recovers without duplicates or loss.
- IAM review: role policy scoped to named buckets/prefixes/tables; no wildcard S3.
- Logs/metrics/alarm proven by a deliberate failure in dev.

## Failure branches
- **Bookmark skipped files**: late file with old timestamp, or bookmark committed before write → switch to logical-date processing or fix commit ordering; reset bookmarks only with a reprocessing plan.
- **Crawler schema drift broke Athena queries**: inference changed a column type → IaC table definitions, crawler scope reduction, schema-change alerts.
- **Job cost spike**: data growth, shuffle explosion, worker count creep, concurrent runs → DPU-hour trend, Spark UI via Glue job metrics/history server (verify tooling), right-size.
- **OOM / executor lost**: skew/partition sizing (`spark-performance-tuning`) before bigger workers.
- **JDBC connection timeouts**: VPC/subnet/SG/NAT issues → connection test, endpoint review; not a Spark problem.
- **Small files from Glue writes**: partition count vs data size → coalesce/repartition to file-size target, compaction downstream.
- **Version upgrade broke job**: library/Spark behaviour change → pin version, staging run per upgrade, changelog review in AWS docs.

## Example: good vs bad
Bad: Glue job with admin-ish role, crawler-defined schema, bookmarks on a mutable source, `job.commit()` first line after init, no timeout, 50 workers "to be safe", secrets in job args.
Good: least-privilege role, IaC catalog table, logical-date partition processing with dynamic overwrite, commit after write, workers sized from measured DPU-hours, timeout + alarm + budget alert, Glue version pinned and upgrade-tested.

## Deep-dive: development workflow, testing, and cost control
### Development workflow
- Develop transforms locally / in dev account with sampled data; Glue interactive sessions / notebooks for exploration (verify current tooling in AWS docs), production code in git with CI.
- Job definition as IaC (Terraform/CDK): script location (versioned S3), arguments, worker config, IAM role, triggers, alarms. Console-edited jobs drift.
- Script + dependencies versioned together; extra Python modules/jars pinned and uploaded by the pipeline, not hand-copied.
### Testing strategy
- Unit tests for transform functions with small DataFrames (same discipline as any PySpark job).
- Integration run in dev against catalog copies; assert counts/sums/schema and idempotent rerun.
- Bookmark behaviour tested explicitly if used: first run, second run (no reprocess), late file arrival, bookmark reset procedure.
- Failure test: job fails mid-write; rerun recovers; alarm fires; no partial partition visible to consumers (table format or partition-commit discipline).
### Cost control checklist
| Lever | Action |
|---|---|
| Worker count/type | Size from DPU-hour measurements, not runtime alone |
| Auto-scaling | Enable where supported; verify behaviour/limits in docs |
| Timeout | Set per job; hung jobs stop billing |
| Concurrency | Max concurrent runs deliberate; duplicates waste and corrupt |
| Data scanned | Partition pruning, column projection, format choice |
| Crawlers | Scoped + scheduled, or replaced by IaC tables |
| Idle dev resources | Dev endpoints/sessions shut down; budget alarms per account |
Report cost per run and per GB processed monthly; investigate step changes like incidents.
### Data quality gates in-job
- Row-count, null-key, duplicate-key, and schema assertions before commit; fail the job or quarantine bad rows with counts - never silently filter.
- Quality results logged/emitted as metrics so trends alert before consumers complain.
- Rejected-row output location with retention and an owner; quarantine nobody reads is just delayed data loss.
### Security review points
- Role policy diff reviewed per job; S3 prefixes, catalog databases, KMS keys enumerated.
- Secrets via Secrets Manager/connections; rotation tested.
- VPC jobs: subnet/SG minimal, endpoints for S3/catalog to avoid NAT paths; verify current endpoint support in docs.
- Cross-account: bucket policies + role assumption documented with data-owner approval.
### Migration honesty
Glue is not automatically cheaper than EMR or warehouse ELT; it trades cluster control for serverless convenience at DPU pricing. Show the comparison with measured DPU-hours vs alternatives at your volume, including engineering/on-call time, before standardising.

### Orchestration and dependency design
- Upstream readiness checked by partition/manifest existence, not by clock time alone; a job starting before its input lands produces empty partitions that look successful.
- Retries bounded and idempotent; a retry after partial write must converge to the same target state (dynamic overwrite / MERGE discipline).
- Cross-job dependencies explicit in the orchestrator (Step Functions / Airflow / Glue workflows - choose one platform standard); hidden S3-prefix coupling between jobs is undeclared dependency debt.
- SLA monitoring on end-to-end freshness (source landing to curated availability), not only individual job success.
### Documentation packet per job
Purpose, inputs/outputs with catalog links, logical-date semantics, incremental strategy and its failure mode, worker sizing evidence, IAM role, alarms, backfill runbook, owner. Reviewers should approve the packet, not just the script.

## Eval prompts
1. "Design a Glue job loading daily S3 Parquet into an Iceberg table with backfills." — Expect: logical-date over bookmarks rationale, idempotent write/MERGE, IAM least privilege, worker/DPU sizing with verify-pricing caveat, commit ordering.
2. "Glue bill doubled this month; job unchanged." — Expect: DPU-hour/runtime/data-volume decomposition, concurrency, shuffle/skew check, crawler/bookmark side costs.
3. "Glue vs EMR vs dbt-on-Snowflake for this transform?" — Expect: decision by data location, SQL-expressibility, control/cost trade-offs, honest verify-in-docs notes.
