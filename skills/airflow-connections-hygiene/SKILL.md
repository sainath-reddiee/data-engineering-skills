---
name: airflow-connections-hygiene
description: "Manage Airflow connections, variables, and secrets safely: secret backends, environment-based connections, least-privilege roles, and rotation. Use when credentials live in the UI, code, or logs."
category: airflow
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: airflow-connection-uri-builder
related_tool_status: verified
related_guide: airflow-connections-and-secrets-management
related_guide_status: topic-unverified
---

# Airflow Connections and Secrets Hygiene

Connections are credentials with a friendly name. The hygiene bar: secrets live in a secret backend or environment injected by the platform, DAG code references connection ids only, and every connection maps to a least-privilege identity you can rotate without a code change.

## When to use
- Credentials are stored in the Airflow UI metadata DB, DAG code, or variables.
- Setting up connections for a new environment (dev/stage/prod parity).
- Rotating a compromised or expiring credential used by DAGs.
- Auditing which DAGs use which connections and with what privileges.
- Migrating from UI-managed connections to a secrets backend (Vault, AWS Secrets Manager, GCP Secret Manager).

## When not to use
- Warehouse RBAC design itself — use snowflake-rbac-least-privilege for that layer.
- Debugging a task failure that merely mentions a connection — triage first.
- Application secrets outside Airflow (dbt profiles have their own handling).
- Creating cloud IAM roles from scratch; coordinate with platform owners.

## Required inputs

| Input | Why it matters | Example |
|---|---|---|
| Connection inventory | Ids, types, hosts, owners — never secret values | warehouse, aws_default, sftp_partner |
| Current storage method | UI DB, env vars, or secret backend | UI-managed, unencrypted at rest concerns |
| Environments and parity needs | Same ids everywhere, different values | dev/stage/prod |
| Identity behind each connection | Role/user and its privileges | svc_orders_ro, read-only |
| Rotation constraints | Expiry, dual-credential support, downtime window | key expires in 30 days |
| Airflow version and backend config | Secrets backend support and config keys | 2.8, [secrets] backend configured |

If an input is missing, state the assumption explicitly and mark the output provisional; do not invent schedules, connection ids, or production state.

## Guardrails
- No production trigger, clear, backfill, pause/unpause, or schedule change without explicit owner approval naming the DAG and interval/range.
- No secrets in code, logs, tickets, or chat: reference connection ids only; redact URIs/tokens from any log excerpt.
- Verify the Airflow and provider versions before using version-specific APIs or CLI flags; `schedule=` needs 2.4+, older installs use `schedule_interval=`.
- Prefer dev/stage reproduction with the same data interval over experimenting in production.
- Never print, log, paste, or commit secret values — including connection URIs with passwords — in code, tickets, chat, or this skill's output.
- Do not test production connections by running production DAGs; use connection test tooling or dev equivalents.
- Rotation and backend migration in production need owner approval and a rollback path.

## Workflow

### 1. Inventory connections without exposing secrets

List ids, types, and hosts. The CLI can show URIs — treat that output as secret and do not share it.

```bash
airflow connections list
# Record: conn_id, conn_type, host, owner DAGs.
# Do NOT paste `airflow connections get` URI output anywhere;
# it may contain the password.
```

### 2. Reference ids in code, values in the platform

DAGs name conn_id only. Values come from environment variables (AIRFLOW_CONN_<ID>) injected by the platform, or a secrets backend — never literals in code.

```python
SQLExecuteQueryOperator(
    task_id='transform',
    conn_id='warehouse',   # id only; value injected by platform
    sql='sql/transform.sql',
)
# Platform sets AIRFLOW_CONN_WAREHOUSE from the secret store.
```

### 3. Prefer a secrets backend for production

Configure [secrets] backend (Vault / cloud secret manager) so Airflow fetches at runtime and rotation happens in one place. Keep UI DB connections as the exception, documented.

```ini
# airflow.cfg / env:
# [secrets]
# backend = airflow.providers.amazon.aws.secrets.secrets_manager.SecretsManagerBackend
# backend_kwargs = {"connections_prefix": "airflow/connections"}
# Verify exact class/config for your provider version.
```

### 4. Give every connection a least-privilege identity

One service identity per purpose, scoped to the schemas/buckets it needs. A shared admin connection across all DAGs makes every DAG a blast-radius multiplier.

```text
# warehouse_orders_rw: write analytics.orders_* only
# warehouse_reporting_ro: read-only for reporting DAGs
# Never: ACCOUNTADMIN / root-equivalent shared connection.
```

### 5. Keep variables non-secret

Airflow Variables are config, not a vault. Thresholds and paths belong there; passwords and tokens do not, even 'temporarily'.

```text
# OK in Variables:  freshness_threshold_hours = 3
# NOT OK:           api_token, warehouse_password
# Secrets belong in the backend/env injection path.
```

### 6. Rotate with overlap, verify, then revoke

Create the new credential, update the secret store, verify with a connection test in dev/stage then a scheduled run, and only then revoke the old credential.

```bash
airflow connections test warehouse
# Run in each environment after updating the secret store.
# Watch the next scheduled runs before revoking the old key.
# Rollback = restore previous secret version.
```

### 7. Audit usage and remove orphans

Map conn_ids referenced in DAG code against defined connections. Orphaned connections with live credentials are pure risk; delete after owner confirmation.

```bash
grep -RhoE "conn_id=['\"][^'\"]+" dags/ | sort -u
# Compare with `airflow connections list` ids.
# Investigate: referenced-but-undefined (will fail at runtime)
# and defined-but-unreferenced (candidate for removal).
```

## Decision table

| Signal | Choice | Why |
|---|---|---|
| Production, multiple environments | Secrets backend + same conn_ids everywhere | Rotation and parity without code changes |
| Small single-environment deployment | Env-var connections injected by platform | No secrets in metadata DB or repo |
| UI-managed connection already exists | Migrate to backend/env, then delete UI entry | UI DB storage is the weakest option |
| Shared admin connection across DAGs | Split per purpose, least privilege | Contains blast radius of any one DAG |
| Credential expiring soon | Rotate with overlap, verify, revoke | Zero-downtime rotation |
| Secret found in code/logs/history | Rotate first, then scrub | Scrubbing without rotation leaves a live secret exposed |

## Verification and parity

- [ ] Inventory exists: conn_id, type, host, owner, identity, storage method — with no secret values recorded.
- [ ] DAG code contains conn_ids only; grep for password/token literals returns nothing.
- [ ] Connection test passes in dev/stage (and prod via approved method) after any change.
- [ ] Each connection's identity is least-privilege and documented; no shared admin connection remains without exception note.
- [ ] Variables contain config only; secret-like keys moved to the backend.
- [ ] Orphaned connections removed or explicitly justified; rotation date recorded per connection.
- [ ] Parity: compare output for the affected interval(s) against source aggregates or the previous known-good run; identical inputs must produce identical outputs.
- [ ] State clearly what was verified locally/in dev versus what still needs production confirmation; never present a local test as production proof.

## Failure branches

| Symptom | Likely cause | Fix |
|---|---|---|
| Connection works locally, fails in Airflow | Env/backend value absent or different in worker environment | Compare injection path per environment; test from the worker context |
| Secret leaked in task log via URI echo | Operator or code logs the full connection URI | Rotate the credential, fix logging, scrub log access |
| Rotation broke scheduled runs | Old credential revoked before new one verified everywhere | Rotate with overlap; verify scheduled runs before revoking |
| DAG fails with 'connection not found' after migration | conn_id renamed or backend prefix mismatch | Keep ids stable; check backend prefix/config; test before deleting old entry |
| Everyone shares one powerful connection | Convenience over least privilege | Split identities per purpose; audit grants with warehouse owners |

## Example: good vs bad

**Good** — Id-only code, backend-managed secret, scoped identity:

```text
conn_id='warehouse_orders_rw'  # value from Secrets Manager
# identity: svc_orders, write only analytics.orders_*
# rotation: secret store version bump, verified, old revoked
```

**Bad** — Secret in code and a shared admin connection:

```text
conn = 'snowflake://admin:P@ssw0rd@acct/db'  # committed to git
# All DAGs share ACCOUNTADMIN; rotation means editing every DAG
# and the password is in history forever.
```

## Eval prompts

1. Audit this setup: connections in the UI, one shared admin warehouse connection, a token in Variables. Give the remediation order.
2. Plan zero-downtime rotation for a warehouse connection used by 12 DAGs across dev/stage/prod.
3. Migrate UI-managed connections to AWS Secrets Manager backend; list config, verification, and rollback.

A passing response names the data interval, states assumptions, respects the guardrails (approval before production actions, no secrets), and ends with a verification step rather than an unverified claim of success.
