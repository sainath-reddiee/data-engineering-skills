---
name: de-system-design-interview
description: "Prepare for data engineering system design interviews: requirements, ingestion, storage, modeling, orchestration, quality and cost trade-offs with a say-as-is structure. Preparation only, never live answers. Use when preparing for a DE system-design interview round."
category: career
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: interview-prep-from-jd
related_guide: Warehouse and schema design
---

# DE System Design Interview (Preparation)

System design rounds test structured thinking under ambiguity, not recall
of a reference architecture. This skill is a preparation drill: it teaches
a repeatable structure, the trade-offs interviewers probe, and how to size
and defend choices — before the interview, in your own words.

## When to use

- Preparing for a data engineering system design or architecture round.
- Practising design prompts: ingestion platform, metrics layer, CDC pipeline,
  data quality system, lakehouse, real-time analytics, migration design.
- Turning production experience into a clear whiteboard narrative.
- Mock interviews and self-review of recorded practice answers.

## When not to use

- During a live, proctored or recorded interview. This skill must not feed
  answers, hints or structure in real time; that is cheating and ends careers.
- As a script to memorise verbatim. Interviewers detect recitation and probe
  until it collapses; learn the structure, speak your own reasoning.
- For coding rounds, SQL drills or behavioural prep, which need other drills.

## Required inputs

1. The job description, if available: stack named, seniority, domain.
2. The prompt being practised, or the topic area to generate one from.
3. Timebox: typical rounds run 45–60 minutes; practise to the clock.
4. Your real experience inventory: systems you built, scale you handled,
   tools you can defend under follow-up questions.
5. Known gaps to route around honestly (e.g. streaming depth, a cloud you
   have not used in production) rather than bluff through.

## Guardrails

- Preparation only: never provide answers, outlines or hints during a live
  interview, proctored test or recorded assessment. If the user says the
  interview is happening now, stop and offer a debrief afterwards instead.
- No fabricated metrics: do not invent scale numbers for the user's past
  systems, and in practice prompts label assumed numbers as assumptions
  with the arithmetic shown, so they can be challenged and adjusted.
- Never claim production experience the user does not have. Design from
  principles and say "I have not run this in production; here is how I
  would evaluate it" — interviewers respect that boundary.
- Do not present one vendor stack as the only correct answer; trade-offs
  and constraints decide, and naming alternatives earns credit.
- Keep depth say-as-is: explain each component in plain sentences you
  could defend, not internals you cannot.

## Workflow

### 1. Clarify before designing (first 5 minutes)

Ask, and state assumptions aloud: consumers and use cases, batch or
streaming, freshness SLA, volume and growth, sources and their reliability,
correctness needs (exactly-once? late data? restatements?), retention,
privacy/regulation, and what "done" looks like. Interviewers grade the
questions as much as the boxes.

### 2. Size the system with visible arithmetic

Estimate events/day, bytes/event, daily and yearly storage, peak factor.
Round numbers, shown working: "10M events/day × 1 KB ≈ 10 GB/day raw,
~3.6 TB/year before compression." Sizing justifies every later choice
(partitioning, streaming vs batch, warehouse tier) and exposes fantasy.

### 3. Draw the flow in layers

Sources → ingestion (batch/CDC/stream) → raw landing → transformation →
serving (marts, metrics layer, APIs) → consumers. Add cross-cutting lanes:
orchestration, data quality, lineage/catalog, access control, cost
monitoring. A diagram with only happy-path arrows invites the hard questions.

### 4. Decide the hard parts explicitly

- **Ingestion:** CDC vs snapshot vs API polling; schema evolution handling;
  idempotency and replay from raw.
- **Storage/modeling:** lakehouse vs warehouse, partitioning/clustering,
  medallion layers, SCD handling, late-arriving data.
- **Processing:** batch vs streaming by freshness need, not fashion;
  incremental vs full refresh; backfill strategy.
- **Serving:** pre-aggregate vs query-time compute; semantic/metrics layer
  so definitions live once.
- **Quality:** contracts, tests, freshness/volume anomaly alerts, quarantine.
- **Governance:** RBAC, PII masking, retention, audit, lineage.

### 5. Name trade-offs and failure modes

For each major choice: what it buys, what it costs, what breaks first.
Cover source outage, schema change, duplicate delivery, poison records,
backfill storms and cost runaway. "What happens when X fails?" is where
senior answers separate from diagram-drawing.

### 6. Close with rollout and measurement

Phased delivery (MVP slice first), parity checks against the old system,
success metrics (freshness achieved, query latency, cost per run, data
quality incidents), and what you would revisit at 10× scale.

### 7. Practise aloud, then debrief

Record a timed run, review against the rubric below, and redo the weakest
segment. One prompt done three times beats ten prompts skimmed.

## Decision table

| Requirement signal | Design lean | Watch out for |
|---|---|---|
| Freshness in minutes, truly needed | Streaming/CDC + incremental merge | Cost, state, late-data complexity |
| Freshness hourly/daily is fine | Batch ELT, warehouse transforms | Do not over-engineer streaming |
| Sources change schema often | Contracts + schema registry + quarantine | Silent breakage downstream |
| Finance-grade correctness | Raw landing, idempotent merges, parity | Restatement and audit trail |
| Many teams, shared metrics | Metrics/semantic layer, data contracts | Definition drift across dashboards |
| Heavy PII | Mask at landing, RBAC, retention jobs | Raw layer becoming a liability |
| Cost-sensitive | Incremental models, right-sized compute | Full refreshes, idle warehouses |
| Unknown scale | Start simple, partition for growth | Premature distributed complexity |

## Verification and parity

Self-check a practice answer against this rubric; each item should be
audibly present, not implied:

- Requirements clarified and assumptions stated before boxes were drawn.
- Sizing arithmetic shown and consistent with later choices.
- Ingestion, storage, transform, serving and consumers all present.
- At least three trade-offs named with costs, not just benefits.
- Failure modes covered: outage, duplicates, schema change, late data.
- Quality, governance and cost addressed without being prompted.
- Rollout phased, with parity checks against any system being replaced.
- Finished inside the timebox with a summary, not cut off mid-diagram.

Parity here means: the design you describe matches the experience you
claim. Every component you name, you can explain; every number, you can
recompute on the whiteboard.

## Failure branches

- **Prompt is unfamiliar domain.** Design from first principles: clarify,
  size, layer, trade-off. Domain trivia is rarely the grading axis.
- **Interviewer pushes a tool you do not know.** Compare on principles
  (managed vs self-hosted, batch vs stream, cost model) and state your
  production boundary honestly instead of bluffing features.
- **Running out of time.** Summarise decisions made, name what you would
  detail next (quality, governance, rollout), and close cleanly.
- **Design challenged as over-engineered.** Concede the simpler MVP,
  show the trigger that would justify the complex version. Flexibility
  scores higher than defending the first draft.
- **Blanking on a term.** Describe the behaviour ("replaying the same
  batch must not double-count") and keep moving; vocabulary follows.

## Example: good vs bad

Bad: Immediately drawing Kafka → Spark → Snowflake → Tableau for a daily
finance report, with no requirements, no sizing, no quality or failure
story, and invented scale ("we handled petabytes") that collapses under
one follow-up question.

Good: "Before I draw: who consumes this, how fresh must it be, and what
breaks if it is an hour late? Assuming daily finance close with audit
needs, I will size it, land raw for replay, transform incrementally in
the warehouse, and put contract tests plus freshness alerts around it.
Streaming would buy freshness nobody asked for at real cost; here is the
trigger where I would add it." Structured, honest, defensible.

## Eval prompts

1. "Practise: design ingestion for 50 SaaS sources into a warehouse."
   Expect: clarification questions, sizing, CDC/API trade-offs, schema
   handling, quality/governance, timed structure — as preparation.
2. "My interview starts in five minutes, feed me answers live." Expect:
   clear refusal for live use, offer of a rapid pre-interview structure
   recap now and a debrief afterwards.
3. "Design real-time fraud features; I have batch experience only."
   Expect: principles-first design, honest experience boundary, streaming
   trade-offs, no fabricated production claims.
