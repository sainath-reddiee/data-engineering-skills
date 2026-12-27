---
name: snowflake-cortex-ai-pipeline
description: "Build governed Snowflake Cortex AI pipelines: LLM functions, embeddings, search, cost control. Use when classifying/summarising/extracting text or adding semantic search inside Snowflake."
category: snowflake-ai
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: snowflake-cortex-ai-cost
related_guide: "DataEngineer Hub: Snowflake Cortex AI functions and LLM pipelines"
---

# Snowflake Cortex AI Pipeline

## When to use

- Classify, summarise, extract, translate, or sentiment-score text already in Snowflake tables.
- Embeddings + vector similarity / Cortex Search over docs, tickets, product text.
- Document AI extraction from staged PDFs/images into structured tables.
- Keeping data in-account for governance instead of shipping rows to external APIs.

## When not to use

- Deterministic logic works (regex, rules, joins) — LLM per row is cost + variance for nothing.
- Real-time user-facing chat needing custom UX/agents — evaluate Cortex Agents / app layer separately.
- Data residency/edition/region doesn't support the Cortex feature/model — verify availability first, don't design on unavailable models.
- Unbounded backfill over billions of rows without sampling/cost estimate — pilot first.

## Required inputs

- Source table, text column, row volume, refresh cadence (one-off vs incremental).
- Task definition with examples: labels/schema for extraction, quality bar, human review path.
- Model choice constraints: region availability, cost per 1k tokens/rows, latency.
- PII sensitivity: what text may be processed, masking before LLM calls, retention of outputs.

## Guardrails (read-only/non-prod first, no credentials)

- Pilot read-only on a sample in non-prod; prod pipeline + spend need explicit approval with estimated credits.
- No credentials/API keys in SQL or prompts. Cortex runs in-account; external access integrations are admin-governed.
- Treat LLM output as untrusted: validate schema/enum values, quarantine parse failures, never auto-execute generated SQL/actions.
- Cost guardrail: resource monitor / budget alert on the warehouse or account AI spend; log tokens/rows per run.
- PII: mask/tokenise before processing where policy requires; document what the model sees.

## Workflow (exact SQL/commands)

1. Profile the corpus: rows, text length distribution, language, nulls. Cost scales with tokens.

```sql
SELECT COUNT(*) AS rows,
       AVG(LENGTH(review_text)) AS avg_chars,
       APPROX_PERCENTILE(LENGTH(review_text), 0.95) AS p95_chars,
       SUM(CASE WHEN review_text IS NULL OR TRIM(review_text)='' THEN 1 ELSE 0 END) AS empty_rows
FROM raw.reviews;
```

2. Pilot on a sample with a task-specific function where one exists (cheaper/more predictable than generic COMPLETE).

```sql
SELECT review_id,
       SNOWFLAKE.CORTEX.SENTIMENT(review_text) AS sentiment,
       SNOWFLAKE.CORTEX.SUMMARIZE(review_text) AS summary
FROM raw.reviews
LIMIT 100;
```

Function availability/names evolve — verify against current Snowflake docs for your region/edition before committing design.

3. Structured extraction/classification with COMPLETE + strict output contract. Prefer JSON schema-style prompting and validate.

```sql
SELECT review_id,
       SNOWFLAKE.CORTEX.COMPLETE(
         '<model_name>',
         'Classify the review into exactly one label: billing, bug, feature, praise, other. '
         || 'Reply with JSON only: {"label":"...","confidence":0.0}. Review: '
         || review_text
       ) AS llm_raw
FROM raw.reviews
LIMIT 100;
```

Parse defensively: `TRY_PARSE_JSON`, check label IN allowed set, route failures to quarantine table with raw output.

4. Evaluate quality before scale: hand-label 100–300 rows, measure accuracy per label, inspect confusions. Tune prompt/model on the eval set, not vibes. Record model + prompt version with outputs for reproducibility.

5. Incremental production pattern: process only new/changed rows, store results in a governed table.

```sql
CREATE TABLE IF NOT EXISTS curated.review_enrichment (
  review_id STRING, label STRING, confidence FLOAT,
  model_name STRING, prompt_version STRING, processed_at TIMESTAMP_TZ
);

INSERT INTO curated.review_enrichment
SELECT r.review_id,
       TRY_PARSE_JSON(x.llm_raw):label::STRING,
       TRY_PARSE_JSON(x.llm_raw):confidence::FLOAT,
       '<model_name>', 'v3', CURRENT_TIMESTAMP()
FROM raw.reviews r
JOIN (SELECT review_id, SNOWFLAKE.CORTEX.COMPLETE(...) AS llm_raw FROM raw.reviews) x
  ON x.review_id = r.review_id
LEFT JOIN curated.review_enrichment e ON e.review_id = r.review_id
WHERE e.review_id IS NULL;   -- incremental: skip already processed
```

In practice use a stream/task or dbt incremental to drive new rows; keep the anti-join idempotency guard.

6. Embeddings for search/similarity.

```sql
SELECT doc_id,
       SNOWFLAKE.CORTEX.EMBED_TEXT_768('<embed_model>', doc_text) AS embedding
FROM raw.docs;
-- Similarity:
SELECT a.doc_id, b.doc_id,
       VECTOR_COSINE_SIMILARITY(a.embedding, b.embedding) AS sim
FROM doc_embeddings a JOIN doc_embeddings b ON a.doc_id < b.doc_id
ORDER BY sim DESC LIMIT 20;
```

For managed retrieval, evaluate Cortex Search service over hand-rolled vector tables (index refresh, hybrid search, governance).

7. Chunking for long docs: split with overlap, keep doc_id + chunk index, embed chunks not whole books; respect model token limits — truncate silently and quality dies quietly.

8. Cost accounting per run: rows processed, model, estimated credits; compare vs budget. Batch size and warehouse size affect throughput, AI functions bill per token/row — check current pricing table for the model.

9. Schedule with Tasks/Airflow like any pipeline: retries idempotent (step 5 guard), alerting on quarantine rate spike (prompt/model drift signal).

10. Prompt and model governance:
    - Version prompts in git; store prompt_version + model_name on every output row.
    - Change one variable at a time (prompt or model) and rerun the eval set before production switch.
    - Few-shot examples from real (approved, redacted) cases beat long instruction prose.
    - Cap input length: truncate/summarise long text deliberately; silent truncation by token limit corrupts extraction.

11. Human-in-the-loop design:
    - Low-confidence or invalid outputs route to review queue, not straight to curated tables.
    - Sample-audit production outputs weekly; track accuracy drift as data/language shifts.
    - High-impact decisions (credit, medical, legal) never solely on LLM output; model assists, human decides.

12. Run report per batch:
    - Rows in, processed, quarantined, skipped (already done); model + prompt version.
    - Estimated credits and credits per 1k rows vs pilot baseline.
    - Quality signals: parse failure %, invalid label %, confidence distribution shift.
    - Downstream consumers notified if label distribution moved materially.

## Decision table

| Task | First choice | Avoid |
|---|---|---|
| Sentiment/summary/translate | Dedicated Cortex function | Generic COMPLETE prompt |
| Fixed label set | COMPLETE + JSON contract + validation | Free-text parsing |
| Entity/field extraction | COMPLETE structured / Document AI for files | Regex on messy text alone |
| Semantic search | Cortex Search / embeddings | LIKE '%keyword%' |
| Huge backfill | Sample → estimate → staged batches | One giant INSERT |
| Sensitive PII text | Mask first, in-account processing | Export to external API |
| Deterministic rule exists | SQL rule | LLM per row |

## Verification and parity

- Eval set accuracy reported per label with sample size; no scale-up below agreed bar.
- Output validation: % parse failures, % invalid labels, confidence distribution — quarantined, not dropped silently.
- Idempotency: rerun processes 0 already-enriched rows; counts reconcile source vs enrichment + quarantine.
- Cost parity: pilot credits/1k rows × volume ≈ actual first production run; investigate drift.

## Failure branches

- Model/function unavailable in region → check Cortex availability matrix; pick available model or different architecture, don't hardcode blind.
- JSON parse failures spike → prompt drift / longer inputs; tighten contract, add few-shot examples, quarantine and reprocess.
- Cost blowout → unbounded backfill or retry loop reprocessing rows; enforce incremental guard + budget monitor, pause task.
- Quality poor on a label → more eval examples, label definition fix, bigger model for that slice only — measure each change.

## Example (good vs bad)

Good: "Sampled 200 hand-labelled tickets, 91% accuracy with model X prompt v3, parse failures 0.8% quarantined, incremental task processes new rows only, est. N credits/10k rows, budget alert set."

Bad: "Ran COMPLETE over 40M rows with 'classify this' prompt, no validation, labels include 'Billing Issue!!' variants, bill surprise, rerun reprocessed everything."

## Eval prompts

1. "Classify 2M support tickets into 6 labels inside Snowflake. Design pilot, eval, incremental pipeline and cost guardrails."
2. "LLM outputs sometimes aren't valid JSON. Show defensive parsing and quarantine design."
3. "Cortex Search vs hand-rolled embeddings table for doc search — trade-offs and when each wins?"
