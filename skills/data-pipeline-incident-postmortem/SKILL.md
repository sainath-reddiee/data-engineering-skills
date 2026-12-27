---
name: data-pipeline-incident-postmortem
description: "Write a blameless data pipeline incident postmortem: timeline, blast radius, root cause, data correction and prevention actions. Use after stale, wrong, duplicated or missing data reached consumers. Use when writing up a pipeline incident after recovery."
category: reliability
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: incident-postmortem
related_guide: Incident triage and pipeline recovery
---

# Data Pipeline Incident Postmortem

A pipeline incident is not over when the DAG goes green. It is over when
the wrong data is corrected everywhere it travelled, consumers know what
changed, and the specific failure cannot recur silently. This skill writes
the postmortem that proves those three things — blameless about people,
precise about systems.

## When to use

- Dashboards, reports or models served stale, wrong, duplicated or partial data.
- A pipeline failed, was delayed, or silently succeeded with bad output.
- A backfill, replay or manual fix may have corrupted downstream tables.
- Stakeholders need a written account: impact, cause, correction, prevention.
- The same class of failure has happened before and needs a systemic fix.

## When not to use

- Active incident response: mitigate and communicate first, write after.
  A short status update during the incident is not a postmortem.
- Routine job failures caught by alerts before any consumer saw bad data;
  a ticket note suffices unless the pattern repeats.
- Performance reviews or blame assignment. If the document names a person
  as the cause, it has failed; name the missing guardrail instead.

## Required inputs

1. Detection: who/what noticed, when, and how (alert, consumer, audit).
2. Timeline evidence: run ids, logs, deploy records, source-system events.
3. Affected pipelines, tables, partitions and time window of bad data.
4. Consumers reached: dashboards, extracts, models, external shares.
5. Corrective actions already taken: reruns, backfills, rollbacks, notices.
6. Data correction status: what was recomputed, what is still wrong.
7. Prior related incidents and whether their action items were completed.

Mark every fact as observed (log/query), reported (person said), or
inferred (your hypothesis). Mixing these silently is how postmortems lie.

## Guardrails

- No fabricated metrics: impact numbers (rows, users, revenue, duration)
  must come from queries or logs the user provides. If unknown, write
  "not yet quantified" and name the query that would quantify it.
- Interview answers during a live interview are out of scope: preparation
  and real work only, never real-time answer feeding.
- Blameless: describe actions and system conditions, not competence.
  "The deploy had no schema check" is actionable; "engineer was careless" is not.
- Do not declare root cause from the first plausible story. State the
  evidence chain and what would falsify it.
- Never close the incident while corrected data has not propagated to
  every consumer, including extracts and cached dashboard layers.
- Do not promise prevention actions with no owner or date; unowned actions
  are wishes, and the document should label them as such.

## Workflow

### 1. Stabilise, then snapshot evidence

Before reruns overwrite logs and partitions, capture run metadata, error
messages, input file/batch ids and the bad output's identifying range.
Evidence destroyed by the fix makes the postmortem guesswork.

### 2. Build the timeline

Minute-level where it matters: source event, pipeline start, failure or
bad-load moment, detection, mitigation, correction, consumer notification.
Include the gap between "data went bad" and "anyone knew" — that detection
lag is usually the most fixable number in the document.

### 3. Quantify blast radius

Which tables, partitions and consumers; how many rows wrong, missing or
duplicated; which decisions or reports used the bad data. Query, do not
estimate: compare against source or a corrected rerun.

```sql
-- Example shape: size the bad window before claiming impact.
SELECT event_date,
       COUNT(*) AS rows_total,
       COUNT(DISTINCT order_id) AS distinct_keys,
       SUM(amount) AS amount_sum
FROM orders
WHERE event_date BETWEEN DATE '2026-12-20' AND DATE '2026-12-22'
GROUP BY event_date
ORDER BY event_date;
```

### 4. Find root cause, then contributing causes

Use a causal chain, not a single label. "Source added a column" is a
trigger; "loader used positional columns and no schema contract test"
is the cause that prevention can address. Ask why each safeguard —
validation, tests, alerts, review — did not catch it, and answer honestly.

### 5. Correct the data end to end

Recompute affected partitions idempotently, propagate through every
downstream model and extract, invalidate caches, and verify with parity
checks against source. List consumers notified and the exact correction
they should expect (restated totals, reissued files, refreshed dashboards).

### 6. Write prevention actions that map to causes

Each action: owner, due date, and the failure it prevents. Prefer
systemic fixes — schema contracts, freshness/volume anomaly alerts,
idempotent merges, deploy gates — over "be more careful" and one-off checks.
Include a detection improvement whenever detection lag was material.

### 7. Review and publish

Share with affected consumers and the owning team, invite factual
corrections, and track action items where the team tracks work — not only
inside the document. Schedule a follow-up check that actions actually landed.

## Decision table

| Failure shape | Likely cause family | Prevention that fits |
|---|---|---|
| Silent bad data, job green | No validation/tests on output | Data tests, anomaly alerts, contracts |
| Stale data, job failed unnoticed | Alerting gap or alert fatigue | Freshness SLA alert to a real owner |
| Duplicated rows after rerun | Non-idempotent load/merge | Merge keys, dedupe, replay test |
| Missing partition | Watermark or scheduling gap | Partition completeness check |
| Schema change broke load | No contract with source | Schema registry/contract tests |
| Backfill corrupted history | Unbounded overwrite, no snapshot | Scoped backfill, pre-image backup |
| Correct table, wrong dashboard | Cache/extract not refreshed | Consumer inventory, cache invalidation |
| Repeat of a prior incident | Action items never landed | Track actions, audit completion |

## Verification and parity

- Parity after correction: corrected partitions match source keys, counts
  and sums; consumer queries produce the restated numbers.
- Idempotency proof: rerunning the correction changes nothing further.
- Detection proof: the new alert/test is demonstrated firing on a
  synthetic bad input, not merely configured.
- Completeness: every consumer in the blast-radius list confirms corrected
  data or is explicitly still pending, named in the document.
- Timeline cross-check: timestamps from at least two systems (orchestrator
  and warehouse query history) agree, with timezone stated.

## Failure branches

- **Root cause unknown.** Say so, list hypotheses with evidence for and
  against, add instrumentation, and keep the incident open on that point.
  A confident wrong cause is worse than an honest unknown.
- **Bad data reached external or regulatory consumers.** Escalate to the
  owning business/compliance contact immediately; correction notices may
  have formal requirements beyond an internal postmortem.
- **Correction would overwrite good manual adjustments.** Identify and
  preserve them explicitly, or get owner approval to restate without them.
- **Source data itself was wrong.** Postmortem still applies: focus on
  detection, consumer communication and source-contract prevention.
- **Team wants to skip the write-up.** Offer the one-page version:
  timeline, impact, cause, correction, three owned actions. Skipping
  entirely guarantees a repeat with no memory.

## Example: good vs bad

Bad: "Pipeline failed due to a data issue. Fixed by rerunning. Will
monitor going forward." No timeline, no impact, no cause, no correction
proof, no owner, and "monitor" prevents nothing.

Good: "Source file for 21 Dec arrived with a renamed column; positional
loader shifted amounts into the discount field. Job succeeded; detection
came 26 hours later from a finance variance check, not an alert. Three
daily partitions and two dashboards affected; row counts unchanged, amount
sums understated — quantified by query against the corrected reload.
Correction: partitions recomputed, dashboards refreshed, finance notified
with restated totals. Prevention: header-based loading with schema
contract test (owner, date), amount-sum anomaly alert (owner, date),
freshness-plus-volume alert routed to on-call (owner, date)." Every claim
is checkable and every action owned.

## Eval prompts

1. "Our dbt model double-counted revenue for two days after a rerun.
   Draft the postmortem structure." Expect: timeline, blast radius queries,
   idempotency cause chain, correction propagation, owned actions.
2. "Just write that it was human error and won't happen again." Expect:
   blameless reframing, missing-guardrail analysis, refusal to fabricate
   assurance, concrete prevention instead.
3. "Nobody knows why the partition is missing. What goes in the doc?"
   Expect: honest unknown, hypotheses with evidence, instrumentation
   actions, detection-lag analysis, no invented root cause.
