---
name: snowflake-rbac-least-privilege
description: "Design and audit Snowflake RBAC with least privilege: roles, grants, future grants, masking. Use when access is too broad, PUBLIC has grants, or a new team/service needs scoped access."
category: snowflake-governance
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: snowflake-rbac
related_guide: "DataEngineer Hub: Snowflake RBAC, roles and least-privilege access control"
---

# Snowflake RBAC Least Privilege

## When to use

- Everyone effectively has ACCOUNTADMIN/SYSADMIN, or PUBLIC can read production tables.
- New team, service account, dbt/Airflow runner, or BI tool needs scoped access.
- Audit/compliance asks who can read PII tables and how they got that access.
- Ownership is tangled: objects owned by personal users, grants done ad-hoc.

## When not to use

- Row-level security / masking policy design in depth — this skill flags where policies attach; policy logic needs its own review.
- Identity provider setup (SSO/SCIM) — RBAC assumes users exist; provisioning is separate.
- Emergency access during an incident: use break-glass procedure, then come back and clean up grants.

## Required inputs

- Object inventory: databases/schemas, PII/sensitive tables, warehouses.
- Human teams + service accounts and what each actually does (read, write, deploy, admin).
- Current grants export (below) and role hierarchy.
- Compliance constraints: who must never see raw PII, segregation of duties.

## Guardrails (read-only/non-prod first, no credentials)

- Audit read-only first. Grant/revoke changes in prod need explicit owner approval, a rollback script, and a comms note — revoking breaks pipelines loudly.
- Never create users with shared passwords or paste credentials; service accounts use key-pair/OAuth per org policy, secrets in a vault.
- ACCOUNTADMIN only for account-level tasks; daily work in SYSADMIN/custom roles. Never grant ACCOUNTADMIN to tools.
- Test new roles in dev with a test user before prod cutover; keep old grants until parity proven, then revoke.

## Workflow (exact SQL/commands)

1. Inventory current state.

```sql
SHOW ROLES;
SHOW GRANTS TO ROLE PUBLIC;              -- red flag if prod objects appear
SELECT grantee_name, privilege, granted_on, name, granted_by
FROM SNOWFLAKE.ACCOUNT_USAGE.GRANTS_TO_ROLES
WHERE deleted_on IS NULL
ORDER BY grantee_name, granted_on, name;
```

```sql
-- Who holds powerful roles?
SELECT grantee_name, role, granted_by
FROM SNOWFLAKE.ACCOUNT_USAGE.GRANTS_TO_USERS
WHERE role IN ('ACCOUNTADMIN','SECURITYADMIN','SYSADMIN','USERADMIN')
  AND deleted_on IS NULL;
```

2. Design functional vs access roles (the pattern that scales):
   - Access roles: `AR_<DB>_<SCHEMA>_R` / `_RW` — hold object privileges only, never granted to users directly.
   - Functional roles: `FR_ANALYST`, `FR_DE_DEPLOY`, `FR_BI_READER` — granted to users/service accounts, inherit access roles.
   - Hierarchy rolls up to SYSADMIN so admins can manage objects without ACCOUNTADMIN.

```sql
-- PROPOSAL — approval required before running:
-- CREATE ROLE AR_ANALYTICS_MARTS_R;
-- CREATE ROLE FR_ANALYST;
-- GRANT ROLE AR_ANALYTICS_MARTS_R TO ROLE FR_ANALYST;
-- GRANT ROLE FR_ANALYST TO ROLE SYSADMIN;
```

3. Grant minimal object privileges. Read path needs USAGE on warehouse + database + schema, then SELECT.

```sql
-- PROPOSAL — approval required:
-- GRANT USAGE ON WAREHOUSE BI_WH TO ROLE FR_ANALYST;
-- GRANT USAGE ON DATABASE ANALYTICS TO ROLE AR_ANALYTICS_MARTS_R;
-- GRANT USAGE ON SCHEMA ANALYTICS.MARTS TO ROLE AR_ANALYTICS_MARTS_R;
-- GRANT SELECT ON ALL TABLES IN SCHEMA ANALYTICS.MARTS TO ROLE AR_ANALYTICS_MARTS_R;
-- GRANT SELECT ON FUTURE TABLES IN SCHEMA ANALYTICS.MARTS TO ROLE AR_ANALYTICS_MARTS_R;
-- GRANT SELECT ON ALL VIEWS IN SCHEMA ANALYTICS.MARTS TO ROLE AR_ANALYTICS_MARTS_R;
-- GRANT SELECT ON FUTURE VIEWS IN SCHEMA ANALYTICS.MARTS TO ROLE AR_ANALYTICS_MARTS_R;
```

Future grants are the step everyone forgets — without them, next week's dbt model is invisible to BI.

4. Write/deploy roles get CREATE + ownership discipline: objects owned by deploy role, not a person.

```sql
-- PROPOSAL — approval required:
-- GRANT USAGE, CREATE TABLE, CREATE VIEW ON SCHEMA ANALYTICS.STAGING TO ROLE AR_ANALYTICS_STAGING_RW;
-- GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON FUTURE TABLES IN SCHEMA ANALYTICS.STAGING
--   TO ROLE AR_ANALYTICS_STAGING_RW;
```

5. PII: separate raw schema, grant only to named functional role, mask for everyone else.

```sql
-- PROPOSAL — approval required; masking policy design reviewed separately:
-- GRANT USAGE ON SCHEMA RAW_PII.CUSTOMERS TO ROLE AR_RAW_PII_CUSTOMERS_R;  -- tiny membership
-- ALTER TABLE ANALYTICS.MARTS.DIM_CUSTOMER
--   MODIFY COLUMN email SET MASKING POLICY GOVERNANCE.POLICIES.MASK_EMAIL;
```

6. Service accounts: one per tool/pipeline, default role + warehouse set, no ACCOUNTADMIN, network policy where supported.

```sql
-- PROPOSAL — approval required; credentials via vault/key-pair, never in SQL shared in chat:
-- CREATE USER SVC_DBT DEFAULT_ROLE = FR_DE_DEPLOY DEFAULT_WAREHOUSE = ELT_WH;
-- GRANT ROLE FR_DE_DEPLOY TO USER SVC_DBT;
```

7. Revoke path: script revokes, run in dev, then prod window. Keep a grant snapshot before revoking.

```sql
-- Snapshot first (read-only):
SELECT * FROM SNOWFLAKE.ACCOUNT_USAGE.GRANTS_TO_ROLES WHERE deleted_on IS NULL;
-- PROPOSAL — approval required:
-- REVOKE SELECT ON ALL TABLES IN SCHEMA ANALYTICS.MARTS FROM ROLE PUBLIC;
```

8. Document: role catalogue (role → purpose → members → owner) in repo/docs; review quarterly.

9. Ownership and managed access schemas:
   - Prefer MANAGED ACCESS schemas for sensitive data: only schema owner (or SECURITYADMIN) can grant, object owners cannot hand out access ad-hoc.
   - Object owner role should be the deploy functional role; personal ownership blocks revocation when people leave.
   - Audit owners quarterly alongside grants.

```sql
-- Read-only owner audit:
SELECT table_catalog, table_schema, table_name, table_owner
FROM INFORMATION_SCHEMA.TABLES
WHERE table_owner NOT LIKE 'FR_%' AND table_schema NOT IN ('INFORMATION_SCHEMA')
ORDER BY 1,2,3 LIMIT 100;
```

10. Break-glass and exceptions process:
    - Emergency elevation: named approver, time-boxed grant, ticket reference, automatic revoke task/reminder.
    - Every exception in the role catalogue with expiry date; expired exceptions revoked, not renewed by silence.
    - ACCOUNTADMIN use logged and reviewed; daily work never in ACCOUNTADMIN.

11. Migration sequence that does not break prod:
    - Build new roles/grants alongside old; assign test users; run BI/dbt parity in dev.
    - Move service accounts one at a time in change windows; watch QUERY_HISTORY for access errors.
    - Revoke PUBLIC/over-broad grants last, with snapshot + rollback grant script ready.
    - Communicate: who loses what, when, and the request path for legitimate access.

## Decision table

| Need | Grant | Never grant |
|---|---|---|
| Analyst reads marts | FR_ANALYST → AR_*_R, BI warehouse USAGE | SYSADMIN, raw PII schema |
| dbt deploy | FR_DE_DEPLOY, RW on staging/marts, ELT_WH | ACCOUNTADMIN, other teams' schemas |
| BI tool service user | Read-only FR, statement timeout | Write privileges "just in case" |
| Data engineer debug prod | Time-boxed read role, logged | Standing ACCOUNTADMIN |
| External share consumer | Share-specific role, secure views | Direct table grants on raw |
| New table next week | FUTURE grants on schema | Manual per-table grants forever |

## Verification and parity

- Test as the role: `USE ROLE FR_ANALYST;` then attempt allowed SELECT (works) and forbidden raw SELECT (fails). Record both.
- Parity: BI dashboards/dbt runs succeed under new roles in dev before prod revoke.
- Re-run grants export; PUBLIC and ACCOUNTADMIN membership match the approved list exactly.
- Check ownership: `SHOW TABLES` owner column is a role, not a person, for prod objects.

## Failure branches

- "Insufficient privileges" after cutover → missing USAGE on db/schema/warehouse or future grant; fix the access role, don't re-grant PUBLIC.
- Pipeline owned objects by ex-employee user → transfer ownership to deploy role with approval (`GRANT OWNERSHIP ... COPY CURRENT GRANTS`), test immediately.
- Masking breaks a join/report → policy logic issue; do not solve by granting raw access broadly.
- Role explosion (hundreds of AR roles) → consolidate by schema sensitivity tier, not per table, unless PII.

## Example (good vs bad)

Good: "FR_ANALYST inherits AR_MARTS_R (USAGE+SELECT+future) on BI_WH; raw PII schema only AR_RAW_PII_R with 3 members; PUBLIC has zero prod grants; verified deny on raw table."

Bad: "Gave the BI tool SYSADMIN so it stops erroring." — one leaked credential now owns the account.

## Eval prompts

1. "PUBLIC can read our prod marts and analysts use ACCOUNTADMIN. Design the role hierarchy and migration steps."
2. "dbt creates new tables weekly and BI can't see them. Which grants are missing?"
3. "A service account for Airflow needs to load staging and read marts. Specify exact privileges and what you refuse."
