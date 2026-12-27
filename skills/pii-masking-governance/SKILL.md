---
name: pii-masking-governance
description: "Classify PII, apply masking/tokenization and access controls, and govern retention and erasure in analytics warehouses. Use when personal data enters a pipeline or lower environments need safe data."
category: governance
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: pii-scan-mask
related_guide: pii-masking-governance-guide
---

# PII Masking and Data Governance

Production-depth playbook for pii masking and data governance. Work from DDL, schema.yml, and sample aggregates — never raw PII rows — and prove every change with the verification queries before calling it done. Companion Stackpile tool: `pii-scan-mask`. Related guide: `pii-masking-governance-guide`.

## When to use

- A new source contains names, emails, phone numbers, IDs, or free text that may contain them.
- Lower environments or analysts need production-like data without production PII.
- Masking policies, row-access policies, or tokenization must be designed per column and role.
- Retention, erasure (right-to-delete), or purpose-limitation requirements hit the warehouse.

## When not to use

- Legal advice on GDPR/DPDP applicability — this skill implements technical controls once obligations are known.
- Application-layer encryption design or secrets management.
- Synthetic data generation mechanics beyond choosing masking vs synthesis.
- Incident response for an active breach; follow your security runbook first.

## Required inputs

Ask for these before starting. If an input is missing, say exactly which one and what decision it blocks; do not guess silently.

| Input | What to request | Acceptable form |
|---|---|---|
| Schema inventory | DDL / schema.yml for tables in scope with column descriptions | Full column list; flag free-text columns explicitly |
| Classification evidence | Sample aggregates: pattern-match rates for email/phone/ID formats, distinct counts | Aggregates and match rates only — never paste raw PII values |
| Access matrix | Roles, who needs which columns for what purpose | Role list with business justification |
| Retention rules | How long each category is kept; erasure process and SLA | Policy document reference |
| Environment needs | Dev/test data volume and fidelity requirements | Which joins/patterns must still work |

Input hygiene:

- Prefer DDL and schema.yml over screenshots of table previews.
- Sample data means aggregates: counts, distinct keys, null rates, min/max, and distributions.
- Never request raw PII rows; hashed keys and pattern-match rates carry the same evidence.
- Record dialect/engine, time zone, and session settings with every artifact you receive.

## Guardrails

- Never paste raw PII into tickets, prompts, examples, or test fixtures — pattern-match rates and synthetic values prove the same points.
- Hashing an email with plain SHA-256 is pseudonymization, not anonymization; low-entropy identifiers are dictionary-attackable. Use keyed HMAC or tokenization.
- Masking in a view while the base table is broadly readable is theatre; enforce at the object/role level.
- Free-text fields (notes, comments, addresses) must be assumed to contain PII until proven otherwise.
- Consistent tokenization preserves joins; random masking per table breaks referential integrity in test data — choose deliberately.
- Erasure must reach backups, extracts, and derived tables on a defined schedule, or the promise is false.
- State assumptions explicitly (grain, time zone, status inclusion) at the top of every deliverable.
- No production writes, deletes, or backfills without explicit approval naming the exact objects.
- Label every claim as verified (query output seen), inferred, or assumed.

## Workflow

### 1. Classify every column

Direct identifiers, quasi-identifiers, sensitive attributes, non-personal. Record classification in schema.yml/catalog tags, not a spreadsheet that rots.

- Exit criterion: step 1 output is written down and checkable by a reviewer without re-running your reasoning.

### 2. Minimize first

Drop or never-land columns with no analytical purpose; aggregate or generalize quasi-identifiers (exact DOB to age band, pincode to region) where possible.

- Exit criterion: step 2 output is written down and checkable by a reviewer without re-running your reasoning.

### 3. Choose protection per column

Mask (partial display), tokenize (join-preserving), hash with key (matching), encrypt (reversible, restricted), or drop. Decision table below.

- Exit criterion: step 3 output is written down and checkable by a reviewer without re-running your reasoning.

### 4. Enforce with platform controls

Masking policies / dynamic data masking by role, row-access policies for tenant/region scoping, and least-privilege grants on base tables.

- Exit criterion: step 4 output is written down and checkable by a reviewer without re-running your reasoning.

### 5. Fix lower environments

Tokenized or synthetic copies with referential consistency; production PII in dev is a finding, not a convenience.

- Exit criterion: step 5 output is written down and checkable by a reviewer without re-running your reasoning.

### 6. Wire retention and erasure

TTL/partition expiry per category; erasure workflow that propagates to derived tables, extracts, and feature stores with an audit log.

- Exit criterion: step 6 output is written down and checkable by a reviewer without re-running your reasoning.

### 7. Audit access

Query-history review for PII columns: who accessed, how often, bulk exports. Alert on anomalous extraction.

- Exit criterion: step 7 output is written down and checkable by a reviewer without re-running your reasoning.

### 8. Document purpose and owners

Per dataset: purpose, lawful basis reference, owner, classification summary, retention — discoverable by consumers before they request access.

- Exit criterion: step 8 output is written down and checkable by a reviewer without re-running your reasoning.

Reference implementation (adapt names, types, and dialect; keep the semantics):

```sql
-- Snowflake-style dynamic masking: role-based partial reveal
CREATE MASKING POLICY mask_email AS (val STRING) RETURNS STRING ->
  CASE
    WHEN CURRENT_ROLE() IN ('PII_ADMIN', 'SUPPORT_LEAD') THEN val
    WHEN CURRENT_ROLE() = 'ANALYST'
      THEN REGEXP_REPLACE(val, '^[^@]+', '***')        -- ***@example.com
    ELSE '***MASKED***'
  END;
ALTER TABLE analytics.dim_customer
  MODIFY COLUMN email SET MASKING POLICY mask_email;

-- Join-preserving pseudonym for analytics (keyed, not plain SHA2):
-- token = HMAC_SHA256(lower(trim(email)), secret_key_from_kms)
-- Store token + domain separately; never store the key beside the data.
```

## Decision table

| Situation | Likely cause / reading | Action |
|---|---|---|
| Analysts need join keys, not identity | Tokenize / keyed HMAC | Consistent tokens across tables |
| Support needs partial display | Dynamic masking by role | Reveal last 4 / domain only |
| Dev/test needs realistic data | Synthetic or tokenized copy | Referential consistency preserved |
| Regulated identifier (PAN/Aadhaar class) | Encrypt + strict role + audit | Never in analytics marts by default |
| Free-text notes | Assume PII; restrict or redact | NER/redaction pipeline with sampling QA |
| Erasure request | Propagate delete + tombstone | Derived tables and extracts included |

## Verification and parity

Run these and attach output (aggregates only) to the change. A change without verification output is a hypothesis.

- Role test matrix executed: each role sees exactly its intended form (full/partial/token/masked) — evidence attached.
- Base-table grants audited: no broad SELECT bypassing masking views/policies.
- Token consistency check: join rates between tokenized tables match pre-tokenization aggregates.
- Erasure drill on a synthetic subject: deletion propagates within SLA and audit log records it.
- Classification coverage: 100% of columns in scope tagged; new columns default to restricted until classified.
- Access audit query runs and alerts on bulk PII extraction.
- Re-run verification after any fix; partial re-checks hide regressions.
- Compare before/after on the same frozen window with the same filters and time zone.

## Failure branches

- **Masked view, open base table.** Revoke base grants; enforce policy on the table itself.
- **Hashed emails reversed.** Plain hash of low-entropy value; rotate to keyed HMAC and re-tokenize.
- **Dev copy contains real PII.** Replace with tokenized/synthetic refresh; treat exposure per security policy.
- **Erasure missed derived table.** Lineage-driven erasure checklist; add derived stores to propagation list.
- **Free text leaked identifiers.** Restrict column, add redaction, sample-audit redaction quality with aggregates.
- **Evidence contradicts the plan.** Stop, report the contradiction with numbers, and re-plan; do not force the original approach.

## Example: good vs bad

Good:

```sql
-- Analysts join on token, never see the identifier:
SELECT c.customer_token, SUM(o.net_amount) AS revenue
FROM fact_orders o
JOIN dim_customer_masked c ON c.customer_token = o.customer_token
GROUP BY c.customer_token;
```

Bad:

```sql
-- 'Masked' by hashing in one mart while the raw table
-- is readable by every analyst role:
SELECT SHA2(email) AS email_hash, SUM(net_amount)
FROM raw_customers  -- full PII, broad grants
GROUP BY SHA2(email);
```

Why it matters: the good version states grain/semantics explicitly, fails loudly on bad input, and can be verified with aggregates. The bad version hides assumptions, passes silently on broken data, or changes meaning without a trace.

## Eval prompts

A correct response to each prompt names assumptions, uses only aggregates (no raw PII), gives exact SQL/SodaCL, and ends with verification steps.

1. Classify these 40 columns from DDL and pattern-match aggregates, then assign masking/tokenization/drop per column with role matrix.
2. Dev environment has a full production copy including emails and phone numbers. Design the safe replacement preserving join behaviour.
3. Implement erasure propagation for a customer across warehouse, marts, and extracts, with verification queries.
