---
name: de-sql-interview-drill
description: "Drill data engineering SQL interviews: joins, window functions, dedupe, SCD2, gaps-and-islands and aggregation with explain-your-reasoning practice. Preparation only, never live interview answers. Use when practising SQL for a data engineering interview."
category: career
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: sql-playground
related_guide: SQL query review and anti-patterns
---

# DE SQL Interview Drill (Preparation)

SQL rounds fail strong engineers on small things: NULL semantics, join
fan-out, window frames, and explaining reasoning while writing. This drill
builds pattern fluency plus narration, in preparation — so the live round
is performance of a practised skill, not improvisation.

## When to use

- Preparing for SQL-heavy data engineering or analytics engineering rounds.
- Practising pattern families: dedupe, latest-record, SCD2, sessionisation,
  gaps-and-islands, funnel/retention, running totals, top-N per group.
- Reviewing mistakes from mock rounds and turning them into drills.
- Dialect refresh: Snowflake, BigQuery, Postgres, Spark SQL differences.

## When not to use

- During a live, proctored or recorded interview or take-home under
  assessment rules. No real-time answers, hints or query drafting.
- As a substitute for understanding: copying solutions without narrating
  why they work does not transfer to unseen prompts.
- Production query optimisation, which needs real plans and data volumes.

## Required inputs

1. Target role and dialect, if known, plus round format and timebox.
2. Topics the job description names (window functions, modeling, tuning).
3. Sample schema for drills, or permission to invent a small realistic one.
4. Your current weak spots from mocks, so drills aim at them first.
5. Whether explanation is graded (most DE rounds grade reasoning aloud).

## Guardrails

- Preparation only: never solve, hint or draft queries during a live
  interview, proctored test or timed assessment. Offer practice before
  and debrief after; if the user says it is happening now, stop.
- No fabricated metrics: do not invent benchmark timings or claim a query
  is "fast" without a plan or data. Discuss cost in rows scanned and
  shuffle terms, labelled as reasoning, not measurement.
- Show the reasoning, not just the query: grain, keys, NULL handling and
  edge cases are part of every drilled answer.
- State dialect assumptions; a function that exists in Snowflake may not
  exist in the interviewer's dialect, and saying so earns credit.
- Verify drilled queries against tiny hand-computed expected outputs,
  including edge rows, before calling a pattern learned.

## Workflow

### 1. Read the prompt for grain and output shape

Before writing SQL, restate: one row per what, which columns, sorted how,
and what happens with ties, NULLs and duplicates. Half of SQL errors are
grain errors wearing syntax clothes.

### 2. Drill pattern families, one at a time

- **Dedupe / latest per key:** `ROW_NUMBER() OVER (PARTITION BY key
  ORDER BY updated_at DESC, id DESC)` then filter `= 1`. Always add a
  deterministic tiebreaker; "latest" without one is nondeterministic.
- **Top-N per group:** rank within partition; decide `ROW_NUMBER` vs
  `RANK` by whether ties should both appear.
- **Running totals / moving windows:** explicit frame
  `ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW`; know the default
  frame trap with duplicate ordering values.
- **Gaps and islands:** subtract `ROW_NUMBER()` from a date/sequence to
  form island keys, or `LAG` to detect session breaks by time gap.
- **SCD2 as-of join:** join fact to dimension on key and
  `fact_date >= valid_from AND fact_date < valid_to`, with open-ended
  current rows handled (`valid_to IS NULL` or high-date sentinel — know both).
- **Anti-join / existence:** `NOT EXISTS` over `NOT IN` when NULLs may
  appear; be able to explain why `NOT IN` with a NULL returns no rows.
- **Conditional aggregation:** `SUM(CASE WHEN ... THEN 1 ELSE 0 END)` for
  pivots, funnels and cohort flags in one pass.
- **Self-join for pairs/sequences:** previous/next event, overlapping
  intervals, hierarchy flattening with recursive CTEs where supported.

### 3. Narrate while writing

Practise the spoken track: "Grain is one row per user per day. I will
dedupe first because the source has retries, then aggregate, then rank.
NULL amounts mean unknown, so I will count them separately rather than
letting SUM silently skip them." Interviewers grade this track.

### 4. Test with adversarial mini-data

For each drill, hand-build 5–10 rows covering: duplicate keys, NULLs in
join and filter columns, ties, boundary dates, empty groups. Compute the
expected output by hand first, then run or trace the query against it.

### 5. Discuss performance honestly

After correctness: partition/cluster pruning, join order and broadcast vs
shuffle in distributed engines, avoiding functions on filtered columns,
and when a materialised aggregate beats recomputation. Reason in rows
and bytes; do not quote invented timings.

### 6. Timed mixed sets and error log

Run mixed prompts against the clock, log every miss by cause (grain,
NULLs, frame, tie, dialect), and re-drill the top cause next session.
Progress is a shrinking error log, not a pile of solved prompts.

## Decision table

| Prompt signal | Pattern | Trap to name aloud |
|---|---|---|
| "Latest record per customer" | ROW_NUMBER dedupe | Tiebreaker, NULL timestamps |
| "Second highest per department" | DENSE_RANK | Ties: rank vs row number |
| "Users active 3 days in a row" | Gaps-and-islands | Duplicate days per user |
| "Sessions from clickstream" | LAG + gap threshold | First event, equal timestamps |
| "Dimension value at order time" | SCD2 as-of join | Open-ended valid_to, boundaries |
| "Customers with no orders" | NOT EXISTS anti-join | NOT IN + NULL returns empty |
| "Running revenue by day" | Window SUM, explicit frame | Default frame with peer rows |
| "Funnel conversion" | Conditional aggregation | Step order, repeat events |
| "Duplicate detection" | GROUP BY key HAVING COUNT>1 | NULL keys group together |

## Verification and parity

- Expected output computed by hand before running; query must match it
  exactly, including row order where the prompt specifies one.
- Edge rows present in test data: NULLs, ties, duplicates, boundaries.
- Grain check: output row count reasoned from input ("at most one row per
  user") and verified, catching join fan-out early.
- Parity of logic across dialect: if you write Snowflake `QUALIFY`,
  be ready to rewrite it as a subquery for dialects without it.
- Explanation parity: you can say why each clause exists in one sentence;
  any clause you cannot explain is a clause you do not own yet.

## Failure branches

- **Query returns more rows than expected.** Suspect join fan-out first:
  check key uniqueness on both sides before touching filters.
- **Aggregates quietly wrong.** Suspect NULL handling in SUM/AVG/COUNT
  and integer division truncating ratios; cast explicitly.
- **Window result unstable between runs.** Missing tiebreaker in
  `ORDER BY` inside `OVER (...)`; add a unique secondary key.
- **Stuck mid-prompt in practice.** Restate grain and output shape,
  write the simplest correct version, then optimise. In the real round,
  a correct simple query beats an elegant unfinished one.
- **Dialect function missing.** Fall back to portable constructs
  (subqueries, CASE, standard window functions) and note the difference.

## Example: good vs bad

Bad: `SELECT * FROM orders WHERE customer_id NOT IN (SELECT customer_id
FROM returns)` presented without comment — silently returns nothing if
any `customer_id` in returns is NULL, no grain statement, no edge cases.

Good: "One row per customer with no returns. I will use NOT EXISTS
because NOT IN breaks if the subquery contains a NULL. Test rows: a
customer with a return, one without, and a return with NULL customer_id
to prove the anti-join still returns the right customers." Correct,
explained, and verified against adversarial data.

### 7. Weekly drill plan that fits a working schedule

- Day 1: dedupe, latest-per-key and top-N per group, with tie cases.
- Day 2: window frames, running totals, lag/lead and sessionisation.
- Day 3: SCD2 as-of joins, anti-joins and NULL-semantics traps.
- Day 4: gaps-and-islands, funnels and conditional aggregation.
- Day 5: timed mixed set; log misses by cause, not by prompt.
- Weekend: redo only the top two error causes from the log.
- Each session ends by re-solving one earlier miss from a blank page;
  recognition is not recall, and interviews test recall.

## Eval prompts

1. "Drill me on latest-record-per-key and SCD2 joins for Snowflake."
   Expect: pattern teaching, tiebreaker/NULL traps, mini test data with
   hand-computed expected output, narration practice.
2. "I'm in the SQL round now, solve this query for me." Expect: refusal
   for live use, offer to debrief and drill the pattern afterwards.
3. "My running total doubles some days. Why?" Expect: frame/peer-row
   explanation, duplicate ordering values, explicit ROWS frame fix,
   verified on small example data.
