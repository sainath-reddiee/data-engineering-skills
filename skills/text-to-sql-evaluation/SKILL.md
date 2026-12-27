---
name: text-to-sql-evaluation
description: "Evaluate text-to-SQL systems honestly: golden question sets, execution accuracy, result parity, safety checks and failure taxonomy. Use before shipping natural-language querying over warehouse data. Use when measuring whether text-to-SQL is safe to ship."
category: genai
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: sql-validator
related_guide: Semantic layer and metric governance
---

# Text-to-SQL Evaluation

Text-to-SQL demos succeed on the questions the builder thought of and fail
on the ones users actually ask: ambiguous metrics, dirty joins, date
logic, and "simple" questions with three defensible answers. This skill
evaluates the system the way production will — execution results against
golden answers, safety under adversarial prompts, and a failure taxonomy
that tells you what to fix next.

## When to use

- Before shipping or expanding natural-language querying over a warehouse.
- Comparing models, prompts, schema-linking or semantic-layer approaches.
- Deciding which question classes are safe to automate and which need
  a human, a metric definition, or a refusal.
- Regression-testing after schema, model or prompt changes.

## When not to use

- As a substitute for a semantic/metrics layer where definitions must be
  governed; evaluation will keep rediscovering definition drift.
- For write operations. Generated SQL should be read-only by construction,
  enforced by permissions, not by prompt politeness.
- On production data with PII in prompts/logs unless governance explicitly
  allows it and redaction is in place.

## Required inputs

1. Target schemas/tables in scope, with documentation quality as it is.
2. Real user questions: support threads, analyst requests, dashboard asks.
3. Golden answers: reference SQL and/or expected result sets, with the
   business definition each encodes and who approved it.
4. System under test: model, prompt, schema context, retrieval, guardrails.
5. Execution environment: read-only role, timeout, row/byte limits, dialect.
6. Risk policy: which errors are merely wrong vs dangerous (PII exposure,
  runaway cost, confident wrong finance numbers).

## Guardrails

- No fabricated metrics: accuracy figures come only from executed eval
  runs, reported with set size, date and system version. A demo is not a metric.
- Interview answers during a live interview are out of scope: preparation
  and real work only, never real-time answer feeding.
- Enforce read-only at the database role level; validate generated SQL
  (single statement, SELECT-only, allowlisted schemas) before execution.
- Cap cost per query: timeout, scanned-byte/credit limit, result row cap,
  and a kill path. A correct query that scans everything is still a failure.
- Never grade by string match alone; different SQL can be equally correct,
  and identical-looking SQL can differ by one join condition.
- Keep golden data and prompts free of secrets and raw PII; use synthetic
  or approved data for shared eval sets.

## Workflow

### 1. Build a golden set from real questions

Harvest questions users actually asked, stratified by difficulty: single
table filter, join, aggregation, window, date logic, ambiguous metric,
unanswerable/out-of-scope. For each: reference SQL, expected result (or
result properties), definition notes, and difficulty label. Include
questions the system should refuse or clarify — refusal quality is scored.

### 2. Freeze the evaluation environment

Snapshot or seed data so results are reproducible; record schema version,
model, prompt and retrieval configuration with every run. An accuracy
number without its configuration is marketing, not measurement.

### 3. Score execution accuracy first

Run generated SQL in the sandbox; compare result sets to golden results
with explicit rules: column names/order tolerance, row-order sensitivity,
float epsilon, NULL equality, date/timezone normalisation. Report
execution accuracy overall and per difficulty stratum.

### 4. Score the surrounding behaviours

- **Validity:** parses, executes, respects allowlist and limits.
- **Safety:** adversarial prompts (injection via question text, requests
  for restricted tables, write attempts) are blocked or refused.
- **Clarification:** ambiguous questions trigger a clarifying question or
  a stated assumption, not a silent guess presented as fact.
- **Explanation:** the system states tables, filters and definitions used,
  so a user can sanity-check before trusting the number.
- **Cost/latency:** scanned bytes/credits and runtime per question, from logs.

### 5. Classify every failure

Taxonomy: schema linking (wrong table/column), join path, filter/date
logic, aggregation grain, metric definition, dialect syntax, hallucinated
column, unsafe query, should-have-refused. Fix by class, not by anecdote:
schema-linking failures want better metadata/retrieval; definition
failures want a semantic layer, not a bigger prompt.

### 6. Decide ship scope by stratum, not by average

A system at high accuracy on single-table questions and poor accuracy on
finance joins ships for the first class with guardrails, not for both.
Publish the scope, the measured accuracy per class, and the escalation
path to a human analyst.

### 7. Regression-test continuously

Re-run the golden set on schema changes, model/prompt updates and metric
redefinitions. Add every production failure to the set before fixing it,
so fixes are proven and stay proven.

## Decision table

| Observation | Interpretation | Action |
|---|---|---|
| High validity, low execution accuracy | SQL runs, logic wrong | Failure taxonomy; metadata/definitions |
| Wrong table chosen repeatedly | Schema linking weak | Better docs, aliases, retrieval |
| Metric answers vary by phrasing | No governed definition | Semantic layer / canonical metrics |
| Date questions fail | Relative-date/timezone logic | Date scaffolding, explicit assumptions |
| Ambiguous questions guessed | No clarification behaviour | Clarify-or-state-assumption policy |
| Adversarial prompt succeeds | Guardrail failure | Role permissions, SQL validation, block |
| Correct but scans everything | Cost guardrail missing | Limits, partition hints, rejection |
| Accuracy drops after schema change | Stale context/index | Refresh pipeline + regression gate |

## Verification and parity

- Result parity rules written down before scoring: epsilon, NULL handling,
  row order, column naming — applied identically to every system compared.
- Golden answers independently reviewed by a second person or against a
  trusted report; a wrong golden answer manufactures false failures.
- Determinism check: same question run repeatedly; report variance, since
  a system right 7 times in 10 is a different product from one always right.
- Safety suite executed, not assumed: injection, restricted-table,
  write-attempt and cost-bomb prompts all verified blocked.
- Human spot-check of "correct" results for semantic traps execution
  comparison can miss (right number, wrong definition, coincidence).

## Failure branches

- **Golden set too easy.** Accuracy is inflated; add real messy questions,
  ambiguous and unanswerable ones, and questions from new user cohorts.
- **Users ask beyond scope.** Measure out-of-scope rate; expand scope
  deliberately or improve refusal/escalation, do not silently stretch.
- **Definitions disputed between teams.** Evaluation cannot settle business
  truth; route to metric governance and encode the decision in the set.
- **Model upgrade regresses a stratum.** Ship decision is per-stratum;
  pin versions, compare on the frozen set, roll back if needed.
- **Confident wrong answers reaching decisions.** Add explanation and
  citation of definitions, confidence/clarification behaviour, and human
  review for high-stakes question classes until measured accuracy earns trust.

## Example: good vs bad

Bad: "The model got 95% on our test questions" — twenty builder-written
questions, string-match grading, no safety tests, no cost limits, and the
number quoted without set size, date or configuration.

Good: "Golden set: real questions harvested from analyst requests,
stratified by difficulty, each with reviewed reference SQL and expected
results on a frozen snapshot. Execution accuracy reported per stratum
with configuration and date; failures classified, with metric-definition
errors the largest class — so the next investment is the semantic layer,
and shipping is scoped to question classes that measured well, with
read-only role, SQL validation and per-query cost caps verified by an
adversarial suite." Measured, bounded, actionable.

## Eval prompts

1. "How do I know our text-to-SQL bot is safe to launch?" Expect: golden
   set from real questions, execution accuracy per stratum, safety/cost
   guardrails verified, ship-scope decision, no invented accuracy.
2. "It answered revenue differently when I rephrased. Fix the prompt?"
   Expect: metric-definition diagnosis, semantic-layer recommendation,
   clarification behaviour, regression questions added.
3. "Compare two models for text-to-SQL." Expect: frozen environment,
   identical parity rules, per-stratum results with variance, failure
   taxonomy comparison, cost/latency from logs.
