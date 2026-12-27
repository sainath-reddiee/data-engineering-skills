---
name: dbt-debugging-errors
description: "Use when a dbt run, build, compile, test, or snapshot fails with compilation, database, Jinja, ref/source, adapter, or permission errors and the root cause is unclear."
category: dbt
version: 1.0.0
license: MIT
updated: 2026-12-27
related_guide: "dbt error triage: compile vs runtime vs data failures"
---

# dbt Debugging Errors

Debug in layers: is it a parse/compile error (Jinja, YAML, refs), a
database error (SQL the warehouse rejected), a data error (tests
failing on real rows), or an environment error (target, permissions,
packages)? Each layer has different evidence and a different fix.
Never edit model SQL at random until the layer is known.

## When to use

- `dbt run` / `dbt build` / `dbt compile` / `dbt test` / `dbt snapshot`
  exits non-zero and the message is not self-explanatory.
- CI fails but local passes, or the reverse.
- A model that built yesterday fails today with no code change
  (upstream schema drift, permission change, package update).
- Jinja errors: undefined variable, unexpected token, macro not found.
- `ref` / `source` resolution errors, duplicate model names, cycles.

## When not to use

- The build succeeds but numbers look wrong: that is data
  investigation and reconciliation, not error debugging. Start from
  grain, joins, and filters instead.
- Performance tuning a slow-but-successful model.
- Designing new models, tests, or incremental strategy from scratch.
- Warehouse outages or credential rotation owned by platform teams:
  identify that boundary quickly and hand over with evidence.
- Fixing a failing data test by changing the test before checking
  whether the data or the model is actually wrong.

## Required inputs

- The exact command that failed, including `--select`, `--target`,
  and flags, plus the full error output (not a screenshot summary).
- `target/manifest.json` and `logs/dbt.log` from the failing run.
- Compiled SQL for the failing node under `target/compiled/`.
- `dbt --version` output and adapter type/version.
- Profiles target name only (for example `dev` or `ci`), never
  credentials, passwords, or secret values from `profiles.yml`.
- What changed since the last green run: code diff, package update,
  upstream schema change, warehouse permission change.
- Whether the failure reproduces on a non-prod target.

## Guardrails

- Reproduce on a non-prod target first. Never debug by rerunning
  against production, and never `--full-refresh` prod to "see if it
  fixes itself".
- Read the first error, not the cascade. dbt skips downstream nodes
  after a failure; skipped nodes are victims, not causes.
- Change one thing at a time and rerun the smallest selection that
  reproduces the failure (`--select <one_model>`).
- Do not silence errors by removing tests, disabling models, or
  hard-coding relations unless that is the agreed, recorded fix.
- Never paste credentials or full `profiles.yml` contents into logs,
  tickets, or chat while debugging connection errors.
- Keep the failing compiled SQL: it is the ground truth of what the
  warehouse received, unlike the Jinja source you think you wrote.
- If the error is permissions on a prod object, stop and escalate
  with evidence instead of working around it in model code.

## Workflow

1. Capture the failure exactly. Rerun the smallest reproduction and
   save output:

   ```bash
   dbt build --select fct_orders --target dev 2>&1 | tee /tmp/dbt-fail.log
   dbt --version
   ```

2. Classify by the error header:

   - `Compilation Error` — Jinja/YAML/ref problem, warehouse never
     saw SQL. Go to step 3.
   - `Database Error` — compiled SQL reached the warehouse and was
     rejected. Go to step 4.
   - `Failure in test ...` — SQL ran, data violated an assertion.
     Go to step 5.
   - `Runtime Error` / connection errors — environment, target, or
     adapter. Go to step 6.

3. Compilation errors. Compile only the node and inspect output:

   ```bash
   dbt compile --select fct_orders --target dev
   cat target/compiled/<project>/models/marts/fct_orders.sql
   dbt parse --target dev
   ```

   Common causes: typo'd `ref()` name, model disabled or in a path
   not in `model-paths`, duplicate model name in two folders,
   undefined Jinja variable (check `vars:` in `dbt_project.yml` and
   `--vars` on the command), macro in a package that was not
   installed (`dbt deps`), YAML indentation breaking `schema.yml`.
   Verify names against the manifest instead of memory:

   ```bash
   dbt ls --select "fct_orders+" --target dev
   dbt ls --select "resource_type:source" --target dev
   ```

4. Database errors. Take the compiled SQL and run it directly in
   the warehouse against the dev schema. The warehouse error with
   line context beats dbt's wrapper:

   ```bash
   dbt show --select fct_orders --limit 5 --target dev
   ```

   Check in order: object exists in the target schema (did an
   upstream model build into a different schema?), column exists
   with that spelling/case, types support the operation (string
   divided by number), permissions on source vs target schema,
   warehouse suspended/statement timeout. For "invalid identifier",
   compare compiled SQL column names against a describe of the
   upstream relation — upstream renames are the usual culprit.

5. Test failures. Inspect the failing rows, not just the count:

   ```bash
   dbt test --select fct_orders --store-failures --target dev
   ```

   Then query the stored failures table (schema per project config)
   or rerun the test SQL from `target/compiled/.../tests/`.
   Decide which is wrong: data, model logic, or the test itself.
   A `unique` failure means grain/dedupe; `relationships` means
   orphan keys; `accepted_values` means a new domain value. Fix at
   the layer that is actually wrong.

6. Environment/connection errors. Verify without exposing secrets:

   ```bash
   dbt debug --target dev
   ```

   `dbt debug` reports connection test results and profile shape.
   Check: correct target name, adapter installed in this environment
   (CI image vs local), `packages.yml` installed (`dbt deps`),
   dbt version drift between local and CI, expired SSO/key-pair auth
   (escalate, do not paste keys anywhere).

7. "Worked yesterday" failures with no code change. Diff the world,
   not the code: upstream source schema (new/renamed/dropped column),
   source freshness/load failure leaving empty tables, warehouse
   role/grant changes, package or dbt version bump in CI. The
   manifest from the last green run vs now shows node/config drift:

   ```bash
   dbt ls --select "state:modified+" --state <last_green_artifacts> --target dev
   ```

8. Fix minimally, rerun the single node, then widen:

   ```bash
   dbt build --select fct_orders --target dev
   dbt build --select fct_orders+ --target dev
   ```

## Decision table

| Error signature | Layer | First check |
|---|---|---|
| `Compilation Error: 'x' is not a valid ref` | Compile | `dbt ls` for exact model name; disabled? wrong folder? |
| `dbt found two models with the name` | Compile | Duplicate file in another path; rename one |
| `Undefined variable` / Jinja syntax | Compile | `vars:` config, macro import, `{% %}` balance |
| `Database Error: invalid identifier` | Database | Compiled SQL vs upstream describe; renamed column |
| `Database Error: object does not exist` | Database | Upstream built? target schema correct? grants? |
| `Failure in test unique_...` | Data | Stored failures; grain/dedupe upstream |
| `Failure in test relationships_...` | Data | Orphan keys; missing dimension rows |
| Connection / auth / timeout | Environment | `dbt debug`; adapter/version; escalate auth |
| Passes local, fails CI | Environment | dbt/adapter version, `dbt deps`, target config, state artifacts |
| Fails today, no code change | Upstream | Source schema drift, empty load, grant change |

## Verification and parity

- The original failing command now passes on the non-prod target,
  with the same selection and flags.
- Widened selection (`<model>+`) passes, proving downstream nodes
  that were skipped now build and test green.
- The fix is explained in one sentence naming the layer and cause;
  "reran and it worked" is not a verification.
- If compiled SQL changed, the diff in `target/compiled/` matches
  the intended fix and nothing else.
- Row counts/key aggregates of the rebuilt model match the last
  known-good values within explained tolerance.
- No test was deleted, no model disabled, no relation hard-coded
  as a side effect — or if one was, it is called out explicitly
  with an owner and follow-up.

## Failure branches

- Error message truncated in CI logs — rerun locally or in CI with
  full output captured; check `logs/dbt.log` artifact if uploaded.
  Never debug from a one-line summary.
- Compile passes, run fails only in prod target — schema/grants/
  data-volume difference. Reproduce with prod-like schema on dev;
  escalate grant issues with the exact object and role names
  (names only, no secrets).
- Intermittent failures — suspect upstream load timing (model reads
  a half-loaded source), warehouse timeouts under load, or tests
  sensitive to `current_date`. Add source freshness checks and
  check run timestamps before changing model logic.
- Macro error deep inside a package — pin down inputs: print the
  macro arguments via a temporary `{{ log(...) }}` on dev, check
  package version compatibility with your dbt version.
- Snapshot/merge "multiple matches" — duplicate keys in source
  batch. Dedupe upstream; the error is protecting history integrity.
- Everything fails after `dbt deps` — package version conflict.
  Check `package-lock.yml` diff; revert the bump separately from
  model changes so the cause stays isolated.

## Example (good vs bad)

Good: classify, compile one node, read compiled SQL, find upstream
rename, fix staging once.

```bash
dbt compile --select fct_orders --target dev
grep -n "customer_id" target/compiled/*/models/marts/fct_orders.sql
# upstream stg_orders now exposes cust_id -> fix rename in staging,
# rerun: dbt build --select stg_orders+ --target dev
```

Bad: rerun the whole project against prod with `--full-refresh`,
delete the failing test, and hard-code the relation to bypass the
ref error — three state-destroying moves before reading the error.

```bash
dbt build --full-refresh --target prod   # never as a debugging step
# then: remove unique test, replace ref('stg_orders') with prod.raw.orders
```

## Eval prompts

1. "`dbt build` fails with `Compilation Error: 'stg_payments' is not
   a valid ref` in CI but passes locally. Give your ordered checks."
2. "A `unique` test on `fct_events.event_id` started failing after
   an upstream loader change. Show how you inspect failing rows and
   decide where the fix belongs."
3. "Model fails with `Database Error: invalid identifier
   ORDER_TOTAL` only on the prod target. What do you compare, in
   what order, without running anything against prod?"
