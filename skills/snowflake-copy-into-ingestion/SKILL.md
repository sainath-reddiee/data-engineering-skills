---
name: snowflake-copy-into-ingestion
description: "Load files into Snowflake with COPY INTO safely: stages, file formats, errors, idempotency. Use when ingesting CSV/JSON/Parquet from S3/GCS/Azure or debugging a failed COPY load."
category: snowflake-ingestion
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: copy-into
related_guide: "DataEngineer Hub: Snowflake COPY INTO, stages and file formats"
---

# Snowflake COPY INTO Ingestion

## When to use

- Batch-loading CSV/JSON/Parquet/Avro/ORC from cloud storage or internal stage into a table.
- A COPY failed, partially loaded, or loaded duplicates and you must diagnose from load history.
- Designing file layout (size, partitioning by date) for reliable, cheap loads.
- Choosing COPY vs Snowpipe vs Snowpipe Streaming for a new source.

## When not to use

- Continuous low-latency streaming — evaluate Snowpipe Streaming / Kafka connector; COPY micro-batches have floor latency and per-file overhead.
- Transforming already-loaded tables — that's ELT/dbt, not ingestion.
- One-off tiny file by hand — Snowsight load wizard is fine; still record format settings.

## Required inputs

- Source: bucket/path pattern, file format, compression, file sizes and count per batch.
- Target table DDL, column mapping, types (especially dates, decimals, nested JSON).
- Load semantics: append vs truncate-reload, dedupe key, late/duplicate file policy.
- Error tolerance: fail whole batch vs skip bad rows with quarantine.

## Guardrails (read-only/non-prod first, no credentials)

- Never embed cloud keys in SQL, prompts, or repos. Use storage integration + IAM role / managed identity; credentials stay in the cloud provider.
- Load to a staging/raw table first in non-prod; validate counts and rejects before merging to curated tables.
- `FORCE = TRUE` reloads already-loaded files and creates duplicates — only with explicit approval and a dedupe plan.
- `PURGE = TRUE` deletes source files after load — destructive; approval gate and confirm retention policy first.

## Workflow (exact SQL/commands)

1. Storage integration + external stage (admin setup, approval required; shown as proposal).

```sql
-- PROPOSAL — approval required, run by account admin:
-- CREATE STORAGE INTEGRATION s3_int TYPE = EXTERNAL_STAGE STORAGE_PROVIDER = 'S3'
--   ENABLED = TRUE STORAGE_AWS_ROLE_ARN = 'arn:aws:iam::<acct>:role/<role>'
--   STORAGE_ALLOWED_LOCATIONS = ('s3://<bucket>/<prefix>/');
-- CREATE STAGE raw_stage URL = 's3://<bucket>/<prefix>/'
--   STORAGE_INTEGRATION = s3_int
--   FILE_FORMAT = (TYPE = PARQUET);
```

2. Inspect before loading: list files, peek at structure.

```sql
LIST @raw_stage/2026/12/27/;
SELECT $1 FROM @raw_stage/2026/12/27/ (FILE_FORMAT => 'my_csv_fmt') LIMIT 10;
```

3. Define explicit file format; never rely on defaults for CSV (headers, nulls, dates bite later).

```sql
CREATE OR REPLACE FILE FORMAT my_csv_fmt
  TYPE = CSV
  FIELD_DELIMITER = ','
  SKIP_HEADER = 1
  FIELD_OPTIONALLY_ENCLOSED_BY = '"'
  NULL_IF = ('NULL', 'null', '')
  EMPTY_FIELD_AS_NULL = TRUE
  DATE_FORMAT = 'YYYY-MM-DD'
  TIMESTAMP_FORMAT = 'YYYY-MM-DD HH24:MI:SS'
  ERROR_ON_COLUMN_COUNT_MISMATCH = TRUE;
```

4. Validate with dry run / validation mode before committing rows.

```sql
COPY INTO raw.orders FROM @raw_stage/2026/12/27/
  FILE_FORMAT = (FORMAT_NAME = my_csv_fmt)
  VALIDATION_MODE = RETURN_ERRORS;
```

5. Load with explicit error policy and column mapping. Prefer named columns over positional.

```sql
COPY INTO raw.orders (order_id, customer_id, order_ts, amount, _file_name, _loaded_at)
FROM (
  SELECT $1, $2, $3, $4, METADATA$FILENAME, CURRENT_TIMESTAMP()
  FROM @raw_stage/2026/12/27/
)
FILE_FORMAT = (FORMAT_NAME = my_csv_fmt)
ON_ERROR = 'ABORT_STATEMENT'      -- or CONTINUE only with reject quarantine below
MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE;  -- Parquet/JSON/Avro named matching
```

For Parquet with schema evolution, check `INFER_SCHEMA` / `MATCH_BY_COLUMN_NAME` behaviour on new columns and decide: ignore, fail, or evolve table — explicitly, not by surprise.

6. File sizing: aim ~100–250 MB compressed per file for parallel load; thousands of tiny files = slow, cloud-services heavy. Consolidate upstream or use Snowpipe auto-ingest deliberately.

7. Idempotency: COPY tracks loaded files per table (64-day load metadata) and skips repeats by default. Protect it:
   - Don't rename/re-upload same data under new names expecting dedupe.
   - Land files in date partitions and load by partition path, not whole bucket.
   - Keep `_file_name` + row hash in raw for dedupe/reconciliation.

8. Check load result and history.

```sql
SELECT * FROM TABLE(INFORMATION_SCHEMA.COPY_HISTORY(
  TABLE_NAME => 'RAW.ORDERS',
  START_TIME => DATEADD(hour, -24, CURRENT_TIMESTAMP())));
```

```sql
-- Reject inspection when ON_ERROR = CONTINUE was approved:
SELECT * FROM TABLE(VALIDATE(raw.orders, JOB_ID => '<query_id>'));
```

9. Reconcile: file count, rows loaded, rows rejected, sum(amount) vs source manifest; then merge raw → curated (see snowflake-merge-upsert).

10. JSON / semi-structured specifics:
    - Land raw JSON in VARIANT column first (`$1` whole document), shred in ELT where logic is testable.
    - `STRIP_OUTER_ARRAY = TRUE` when files contain a top-level array of records; forgetting it loads one giant row per file.
    - Infer schema on samples, but pin production file format explicitly; inference drift is not a contract.

```sql
CREATE OR REPLACE FILE FORMAT my_json_fmt
  TYPE = JSON
  STRIP_OUTER_ARRAY = TRUE
  NULL_IF = ('NULL', '');
```

11. Partition/path discipline:
    - Path by source/date/hour (`s3://bucket/source/dt=2026-12-27/`) so COPY targets one partition and backfills are surgical.
    - Never COPY the whole bucket prefix in a scheduled job; a stray old file becomes a surprise reload candidate.
    - Manifest/control file or row-count metadata from producer enables reconciliation; ask for it early.

12. Load report per batch:
    - Files seen/loaded/skipped, rows loaded/rejected, bytes, duration, warehouse, query ID.
    - Reconciliation vs manifest: counts and control sums, variance explained.
    - Reject quarantine location and owner for fixing upstream data.
    - Next step: merge/dbt run reference so raw-to-curated lineage is traceable.

## Decision table

| Situation | Choice | Why |
|---|---|---|
| Hourly batch files, known schedule | COPY INTO by partition | Simple, controllable, cheap |
| Files arrive unpredictably, minutes matter | Snowpipe auto-ingest | Event-driven, serverless billing |
| Sub-minute streaming rows | Snowpipe Streaming / Kafka | COPY overhead too high |
| Bad rows must not block load | ON_ERROR=CONTINUE + VALIDATE quarantine | Load good, inspect rejects |
| Financial/regulatory exactness | ON_ERROR=ABORT_STATEMENT | Partial load is worse than none |
| Schema changes often | Parquet + MATCH_BY_COLUMN_NAME + contract tests | Named mapping survives reorder |
| Reload same files after fix | FORCE only + dedupe/merge | Default skip would hide the fix |

## Verification and parity

- Row counts: staged files vs loaded vs rejected; manifest totals match.
- Spot-check types: dates not shifted, decimals not rounded, NULLs where expected, unicode intact.
- Re-run same COPY: second run loads 0 files (idempotent) — prove it in dev.
- Parity vs source: `COUNT`, `SUM(amount)`, distinct keys raw vs source extract.

## Failure branches

- "File already loaded" but data missing → table was truncated/recreated after load; load metadata mismatch — use FORCE with approval + dedupe, or load to new raw table.
- Column count mismatch → delimiter/quote issue or schema drift; inspect raw line, fix format, don't pad silently.
- Dates parse wrong/null → explicit DATE_FORMAT/TIMESTAMP_FORMAT; test with VALIDATION_MODE.
- Slow load, many small files → consolidate files, parallel warehouse size helps only if files can split across threads.
- Access denied to bucket → storage integration trust policy / allowed locations; fix IAM, never paste keys as workaround.

## Example (good vs bad)

Good: "Loaded 48 Parquet files from @raw_stage/2026/12/27, MATCH_BY_COLUMN_NAME, 1.2M rows, 0 rejects, rerun loaded 0, sums match manifest."

Bad: "COPY INTO prod.orders FROM @stage ON_ERROR=CONTINUE FORCE=TRUE PURGE=TRUE" — duplicates, silent rejects, source deleted, no audit trail.

## Eval prompts

1. "COPY loaded duplicates after a rerun. Explain load metadata, FORCE, and how you'd make it idempotent."
2. "CSV dates arrive as DD/MM/YYYY and amounts have commas. Write the file format and validation steps."
3. "10,000 tiny JSON files land hourly. COPY, Snowpipe, or consolidate? Justify with cost/latency."
