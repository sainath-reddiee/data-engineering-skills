# Data Engineering Skills

60 free, MIT-licensed agent skills for data engineering — Snowflake, dbt, Airflow, SQL, Spark, Kafka, AWS and data quality — each written for one concrete production job, with guardrails, a decision table, verification steps and eval prompts.

Catalog: [stackpile.dev/skills](https://stackpile.dev/skills) · Companion free on-device DE tools: [stackpile.dev/data-engineering](https://stackpile.dev/data-engineering) · Guides and articles: [dataengineerhub.blog](https://dataengineerhub.blog)

[![Data Engineering Skills](https://img.shields.io/badge/DE%20Agent%20Skills-60%20free%20skills-fb8b24)](https://stackpile.dev/skills)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

## Install

### Primary: Muse (copy-paste)

This is the path these skills are written and checked for. Copy a skill folder into your project (or your personal skills directory), then invoke it by name in Muse:

```bash
# one skill, project-level
mkdir -p .claude/skills
cp -r skills/snowflake-cost-audit .claude/skills/

# or all 60
cp -r skills/* .claude/skills/
```

Each skill is a single `skills/<name>/SKILL.md` file — no dependencies, no scripts to run, nothing phones home. Read it before you use it; that is the point of the format.

### Also format-compatible: `npx skills add` (untested until tested)

The layout (`skills/<name>/SKILL.md`, `name` + `description` frontmatter) follows the Agent Skills format, so the skills.sh CLI should be able to install from this repo:

```bash
npx skills add sainath-reddiee/data-engineering-skills --skill <name>
# example:
npx skills add sainath-reddiee/data-engineering-skills --skill snowflake-cost-audit
```

Honest label: this install path is **format-compatible but untested until it has been tested** against the published repo. If it fails for you, use the copy-paste path above and please open an issue with the error. No install counts, stars or usage numbers are claimed anywhere in this README — the only number here is the 60 skills in the repo, which you can count.

## Catalog — 60 skills in 12 categories

Each skill name links to its catalog page on Stackpile, where you can read the full skill before installing anything.

### Snowflake Cost & Performance

| Skill | What it does |
|---|---|
| [`snowflake-cost-audit`](https://stackpile.dev/skills/snowflake-cost-audit) | Audit Snowflake spend by warehouse, user, query and service. |
| [`snowflake-query-optimization`](https://stackpile.dev/skills/snowflake-query-optimization) | Speed up and cheapen a slow Snowflake query using Query Profile, pruning and spill signals. |
| [`snowflake-warehouse-sizing`](https://stackpile.dev/skills/snowflake-warehouse-sizing) | Right-size a Snowflake warehouse and set auto-suspend, multi-cluster and monitors. |
| [`snowflake-account-usage-report`](https://stackpile.dev/skills/snowflake-account-usage-report) | Build recurring Snowflake ACCOUNT_USAGE reports: credits, queries, storage, users, monitors. |
| [`de-cost-benchmark-report`](https://stackpile.dev/skills/de-cost-benchmark-report) | Produce an honest data platform cost benchmark: all-in cost per pipeline, model, table and dashboard across warehouses, with reproducible method. |

### Snowflake Ingestion, CDC & Recovery

| Skill | What it does |
|---|---|
| [`snowflake-copy-into-ingestion`](https://stackpile.dev/skills/snowflake-copy-into-ingestion) | Load files into Snowflake with COPY INTO safely: stages, file formats, errors, idempotency. |
| [`snowflake-merge-upsert`](https://stackpile.dev/skills/snowflake-merge-upsert) | Write correct Snowflake MERGE upserts and SCD handling without duplicates. |
| [`snowflake-time-travel-recovery`](https://stackpile.dev/skills/snowflake-time-travel-recovery) | Recover Snowflake data with Time Travel, UNDROP and cloning after bad loads or deletes. |
| [`snowflake-streams-tasks-cdc`](https://stackpile.dev/skills/snowflake-streams-tasks-cdc) | Build Snowflake CDC with Streams and Tasks: change capture, scheduling, DAGs, staleness. |
| [`debezium-cdc-setup`](https://stackpile.dev/skills/debezium-cdc-setup) | Use when setting up or reviewing Debezium CDC from a relational database to Kafka - connector config, snapshot modes, WAL/binlog prerequisites, topic naming, tombstones, schema history, and exactly the failure modes that silently lose changes. |

### Security, Governance & Privacy

| Skill | What it does |
|---|---|
| [`snowflake-rbac-least-privilege`](https://stackpile.dev/skills/snowflake-rbac-least-privilege) | Design and audit Snowflake RBAC with least privilege: roles, grants, future grants, masking. |
| [`pii-masking-governance`](https://stackpile.dev/skills/pii-masking-governance) | Classify PII, apply masking/tokenization and access controls, and govern retention and erasure in analytics warehouses. |
| [`data-contracts-schema-evolution`](https://stackpile.dev/skills/data-contracts-schema-evolution) | Define producer-consumer data contracts and evolve schemas without breaking downstream models. |
| [`lineage-blast-radius`](https://stackpile.dev/skills/lineage-blast-radius) | Trace upstream and downstream lineage to size the blast radius of a change, incident, or deprecation. |
| [`airflow-connections-hygiene`](https://stackpile.dev/skills/airflow-connections-hygiene) | Manage Airflow connections, variables, and secrets safely: secret backends, environment-based connections, least-privilege roles, and rotation. |

### dbt Modelling

| Skill | What it does |
|---|---|
| [`dbt-model-creation`](https://stackpile.dev/skills/dbt-model-creation) | Use when creating a new dbt model, staging/intermediate/mart layer, ref/source wiring, materialization choice, or schema.yml for a model that does not exist yet. |
| [`dbt-incremental-models`](https://stackpile.dev/skills/dbt-incremental-models) | Use when converting a dbt model to incremental, choosing merge/delete+insert/append strategy, unique_key, late-arriving data handling, or fixing duplicate incremental rows. |
| [`dbt-snapshots-scd2`](https://stackpile.dev/skills/dbt-snapshots-scd2) | Use when creating dbt snapshots for SCD Type 2 history: timestamp vs check strategy, unique_key, hard deletes, invalidate_hard_deletes, or querying current/historical rows. |
| [`dbt-macros-jinja`](https://stackpile.dev/skills/dbt-macros-jinja) | Use when writing or refactoring dbt macros and Jinja: reusable SQL fragments, adapter dispatch, vars, generate_schema_name, or fixing macro compile errors. |
| [`dbt-migration-legacy-sql`](https://stackpile.dev/skills/dbt-migration-legacy-sql) | Use when migrating legacy SQL, stored procedures, or ETL jobs into dbt models with parity checks, dialect translation, dependency untangling, and cutover planning. |

### dbt Quality, Lineage & CI

| Skill | What it does |
|---|---|
| [`dbt-tests-and-contracts`](https://stackpile.dev/skills/dbt-tests-and-contracts) | Use when adding dbt generic/singular tests, model contracts, accepted values, relationships, freshness checks, or deciding which columns deserve enforced data contracts. |
| [`dbt-debugging-errors`](https://stackpile.dev/skills/dbt-debugging-errors) | Use when a dbt run, build, compile, test, or snapshot fails with compilation, database, Jinja, ref/source, adapter, or permission errors and the root cause is unclear. |
| [`dbt-lineage-impact`](https://stackpile.dev/skills/dbt-lineage-impact) | Use when assessing blast radius of a dbt model, column, source, or macro change: downstream models, exposures, tests, and owners affected before merging or deprecating. |
| [`dbt-slim-ci`](https://stackpile.dev/skills/dbt-slim-ci) | Use when setting up or fixing dbt Slim CI: state:modified selection, defer to production, CI schema isolation, artifacts storage, or slow/full-refresh pull request builds. |
| [`dbt-sources-freshness`](https://stackpile.dev/skills/dbt-sources-freshness) | Use when declaring dbt sources, setting freshness warn/error thresholds, loaded_at_field, source tests, or diagnosing stale-source and freshness check failures. |

### Airflow Design & Scheduling

| Skill | What it does |
|---|---|
| [`airflow-dag-design`](https://stackpile.dev/skills/airflow-dag-design) | Design a production Airflow DAG from a pipeline brief: task boundaries, idempotency, schedule, retries, pools, and TaskFlow structure. |
| [`airflow-scheduling-data-intervals`](https://stackpile.dev/skills/airflow-scheduling-data-intervals) | Get Airflow schedules right: cron vs timetable, data intervals, logical date, catchup, timezones, and DST. |
| [`airflow-sensors-dependencies`](https://stackpile.dev/skills/airflow-sensors-dependencies) | Wait for files, partitions, and upstream DAGs without burning worker slots: poke vs reschedule vs deferrable sensors, ExternalTaskSensor pitfalls, and dataset scheduling. |
| [`airflow-dbt-orchestration`](https://stackpile.dev/skills/airflow-dbt-orchestration) | Orchestrate dbt from Airflow properly: Cosmos vs BashOperator, manifest-based task graphs, selection syntax, freshness, and failure handling. |
| [`pipeline-orchestrator-selection`](https://stackpile.dev/skills/pipeline-orchestrator-selection) | Choose between Airflow, Dagster, Prefect, dbt Cloud, Step Functions, and warehouse-native scheduling from workload, team, and operational constraints. |

### Airflow Operations & Reliability

| Skill | What it does |
|---|---|
| [`airflow-failure-triage`](https://stackpile.dev/skills/airflow-failure-triage) | Triage a failed or stuck Airflow DAG run from task logs, states, and scheduler evidence: classify the failure, find the first real error, and choose retry, clear, or fix. |
| [`airflow-retries-sla`](https://stackpile.dev/skills/airflow-retries-sla) | Set Airflow retries, retry delay/backoff, execution timeouts, and SLA/freshness alerting from failure modes, not defaults. |
| [`airflow-backfill-replay`](https://stackpile.dev/skills/airflow-backfill-replay) | Plan and run a safe Airflow backfill: scope intervals, prove idempotency, control concurrency, dry-run, and verify parity. |
| [`airflow-dag-validation-review`](https://stackpile.dev/skills/airflow-dag-validation-review) | Validate and review Airflow DAGs before merge: import errors, parse-time rules, idempotency, schedule sanity, and CI checks. |
| [`data-pipeline-incident-postmortem`](https://stackpile.dev/skills/data-pipeline-incident-postmortem) | Write a blameless data pipeline incident postmortem: timeline, blast radius, root cause, data correction and prevention actions. |

### SQL & Dimensional Modelling

| Skill | What it does |
|---|---|
| [`sql-query-review`](https://stackpile.dev/skills/sql-query-review) | Review SQL for correctness, grain, joins, NULL handling, and cost before merge. |
| [`scd2-dimensional-modeling`](https://stackpile.dev/skills/scd2-dimensional-modeling) | Design and implement Slowly Changing Dimension Type 2 history with effective dating, surrogate keys, and idempotent merges. |
| [`data-modeling-star-schema`](https://stackpile.dev/skills/data-modeling-star-schema) | Design star schemas with explicit grain, conformed dimensions, and additive measures. |
| [`sql-dialect-migration`](https://stackpile.dev/skills/sql-dialect-migration) | Translate SQL between dialects (Snowflake, BigQuery, Postgres, Spark, SQL Server) preserving semantics, not just syntax. |
| [`text-to-sql-evaluation`](https://stackpile.dev/skills/text-to-sql-evaluation) | Evaluate text-to-SQL systems honestly: golden question sets, execution accuracy, result parity, safety checks and failure taxonomy. |

### Data Quality, Migration & Parity

| Skill | What it does |
|---|---|
| [`data-quality-sodacl`](https://stackpile.dev/skills/data-quality-sodacl) | Write SodaCL checks for freshness, completeness, validity, and referential integrity that fail loudly and route to owners. |
| [`reconciliation-source-target`](https://stackpile.dev/skills/reconciliation-source-target) | Reconcile source and target counts, sums, and hashes to prove a load or migration is complete and correct. |
| [`anomaly-detection-data-quality`](https://stackpile.dev/skills/anomaly-detection-data-quality) | Detect volume, freshness, and metric anomalies with statistical baselines that respect seasonality. |
| [`warehouse-migration-parity`](https://stackpile.dev/skills/warehouse-migration-parity) | Prove source and target warehouses match after migration: row counts, checksums, aggregates, nulls, duplicates and cutover gates. |
| [`etl-to-elt-modernization`](https://stackpile.dev/skills/etl-to-elt-modernization) | Modernize legacy ETL to ELT: inventory jobs, land raw data first, rebuild transforms in SQL/dbt, and prove parity before retiring Informatica, Talend or SSIS flows. |

### Spark & Lakehouse

| Skill | What it does |
|---|---|
| [`pyspark-job-design`](https://stackpile.dev/skills/pyspark-job-design) | Use when designing a new PySpark batch job, choosing partitioning, joins, file format, idempotent writes, or reviewing a Spark job structure before implementation. |
| [`spark-performance-tuning`](https://stackpile.dev/skills/spark-performance-tuning) | Use when a Spark/PySpark job is slow, OOMing, skewed, shuffling excessively, or producing small files, and you need evidence-led diagnosis from the Spark UI, explain plans, and stage metrics before changing configs. |
| [`iceberg-table-maintenance`](https://stackpile.dev/skills/iceberg-table-maintenance) | Use when maintaining Apache Iceberg tables - snapshot expiry, small-file compaction, manifest/metadata cleanup, orphan file removal, partition evolution, and MERGE/upsert patterns - without breaking time travel or concurrent readers/writers. |
| [`aws-glue-etl-design`](https://stackpile.dev/skills/aws-glue-etl-design) | Use when designing an AWS Glue ETL job - Spark vs Python shell vs Ray, DynamicFrame vs DataFrame, job bookmarks, Data Catalog/crawlers, IAM, DPU sizing, and cost controls - or deciding Glue vs EMR vs warehouse ELT. |
| [`s3-lakehouse-ingestion`](https://stackpile.dev/skills/s3-lakehouse-ingestion) | Use when designing S3 lakehouse ingestion - landing/bronze/silver/gold layout, partitioning and file sizing, format choice (Parquet/Iceberg), late/duplicate handling, lifecycle/storage-class and cost controls, and cataloguing for Athena/Spark/warehouse external tables. |

### Streaming & AI Pipelines

| Skill | What it does |
|---|---|
| [`kafka-topic-design`](https://stackpile.dev/skills/kafka-topic-design) | Use when creating or reviewing a Kafka topic - partitions, replication, retention, compaction, keying/ordering, producer/consumer throughput sizing, or naming - before producers and consumers depend on it. |
| [`kafka-consumer-lag-triage`](https://stackpile.dev/skills/kafka-consumer-lag-triage) | Use when a Kafka consumer group is lagging, falling behind, rebalancing repeatedly, or processing slower than producers, and you need to separate throughput, skew, rebalance, poison-message, and downstream causes with evidence. |
| [`streaming-watermarks-state`](https://stackpile.dev/skills/streaming-watermarks-state) | Use when designing or debugging streaming aggregation/state - event time vs processing time, watermark delay, allowed lateness, window types, state TTL/size, exactly-once claims, and late-data handling in Spark Structured Streaming, Flink, or Kafka Streams. |
| [`schema-registry-avro-evolution`](https://stackpile.dev/skills/schema-registry-avro-evolution) | Use when evolving Avro schemas in a schema registry - compatibility modes (backward/forward/full), adding/removing/renaming fields, defaults, enums, type changes, subject naming, and consumer/producer rollout order without breaking deserialization. |
| [`snowflake-cortex-ai-pipeline`](https://stackpile.dev/skills/snowflake-cortex-ai-pipeline) | Build governed Snowflake Cortex AI pipelines: LLM functions, embeddings, search, cost control. |

### Career, GenAI & Site Growth

| Skill | What it does |
|---|---|
| [`de-system-design-interview`](https://stackpile.dev/skills/de-system-design-interview) | Prepare for data engineering system design interviews: requirements, ingestion, storage, modeling, orchestration, quality and cost trade-offs with a say-as-is structure. |
| [`de-sql-interview-drill`](https://stackpile.dev/skills/de-sql-interview-drill) | Drill data engineering SQL interviews: joins, window functions, dedupe, SCD2, gaps-and-islands and aggregation with explain-your-reasoning practice. |
| [`de-resume-project-story`](https://stackpile.dev/skills/de-resume-project-story) | Turn data engineering projects into honest resume bullets and interview stories: scope, architecture, your contribution, measured impact and trade-offs. |
| [`rag-for-data-docs`](https://stackpile.dev/skills/rag-for-data-docs) | Build retrieval-augmented generation over data documentation: schema, dbt docs, runbooks and metric definitions with chunking, citations, access control and evals. |
| [`gsc-indexing-audit-de-site`](https://stackpile.dev/skills/gsc-indexing-audit-de-site) | Audit Google Search Console indexing for a data engineering content site: sitemaps, coverage states, canonicals, noindex, internal linking and crawl waste. |

## Why these exist

Generic agent advice on warehouses is often plausible and wrong: optimising a Snowflake query without checking warehouse sizing or credits, writing a dbt incremental model without merge-key discipline, backfilling Airflow without proving idempotency. Each skill here is narrow on purpose — one job, explicit required inputs, guardrails (including confirmation before destructive operations), a workflow, a decision table, verification/parity checks, failure branches, a worked example and eval prompts.

## Honest limits

- **AI-assisted drafting.** These skills were drafted with AI assistance from production data-engineering practice (Snowflake, dbt, Airflow, SQL). They are **not** claimed to be fully human-reviewed or certified; treat every skill as a draft you review before trusting it in production, the same as any code you copy in.
- **No credentials, ever.** Skills never ask for API keys, passwords or tokens. If a copy of a skill asks for one, it is not from here — see [SECURITY.md](SECURITY.md).
- **Your warehouse, your call.** Destructive or costly operations (drops, deletes, large backfills, warehouse resizes) require explicit confirmation in-skill, but the final decision — and the bill — is yours.
- **Versions move.** Snowflake, dbt, Airflow, Spark and Kafka change; a skill can go stale. Check behaviour against current vendor docs for anything irreversible, and open an issue when you find drift.
- **Frontmatter license field:** the repo is MIT (see [LICENSE](LICENSE)); every `SKILL.md` carries `license: MIT` in its frontmatter, matching the LICENSE file.

## Validate

```bash
python3 scripts/validate.py --root .
python3 scripts/build_index.py --root .   # regenerates skills.json
```

The validator checks frontmatter, name/folder match, description length and trigger phrasing, required sections, eval prompts, placeholder leftovers and a safety scan (pipe-to-shell, credential paths, exfiltration endpoints, unguarded destructive commands). Note: without a `plans/verified-tool-slugs.txt` file it warns that `related_tool` values are unchecked rather than failing.

## Cite / badge

If a skill helped, a link back to the catalog is appreciated (never owed):

```markdown
[![Data Engineering Skills](https://img.shields.io/badge/DE%20Agent%20Skills-60%20free%20skills-fb8b24)](https://stackpile.dev/skills)
```

```html
<a href="https://stackpile.dev/skills">60 free data-engineering agent skills — Snowflake, dbt, Airflow (Stackpile)</a>
```

Per-skill citation: `Source: https://stackpile.dev/skills/<name> · Install: npx skills add sainath-reddiee/data-engineering-skills --skill <name>`

## Companion resources

- Skill catalog: [stackpile.dev/skills](https://stackpile.dev/skills)
- Free on-device data-engineering tools: [stackpile.dev/data-engineering](https://stackpile.dev/data-engineering)
- Data-engineering guides and articles: [dataengineerhub.blog](https://dataengineerhub.blog)

## Contributing & security

See [CONTRIBUTING.md](CONTRIBUTING.md) for the skill quality bar and [SECURITY.md](SECURITY.md) for reporting unsafe skill content. One skill per pull request, please.

## Maintainer

Maintained by Sainath Reddy, data engineer.

## License

[MIT](LICENSE) — free to use, copy, modify and distribute, with the copyright notice kept.
