---
name: dbt-lineage-impact
description: "Use when assessing blast radius of a dbt model, column, source, or macro change: downstream models, exposures, tests, and owners affected before merging or deprecating."
category: dbt
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: dbt-manifest-lineage
related_guide: "dbt lineage, exposures, and change impact analysis"
---

# dbt Lineage and Impact Analysis

Before changing a model, column, source, or macro, enumerate what
breaks: downstream models, tests, exposures (dashboards, ML, reverse
ETL), and the people who own them. Impact analysis turns "small
rename" surprises into a planned migration with a communication list.

## When to use

- Renaming, dropping, or retyping a column in a shared model.
- Changing grain, filters, or business logic in a staging/intermediate
  model with multiple downstream marts.
- Deprecating a model or source table and finding remaining consumers.
- A macro used across the project is changing behaviour.
- Estimating review/communication scope for a pull request.
- An upstream source schema change lands and you must find affected
  models before the next scheduled run.

## When not to use

- Creating a brand-new model with no downstream consumers yet.
- Purely additive change behind a contract that already guarantees
  stability — still glance at exposures, but full analysis is waste.
- Debugging a single failing node with no planned change.
- Column-level lineage inside one SQL file (which expression feeds
  which output) — that is SQL parsing, not DAG impact.
- Runtime performance questions: lineage shows dependency, not cost.

## Required inputs

- `target/manifest.json` from a recent `dbt parse`/`compile` on the
  current main branch — stale manifests understate impact.
- The exact change: model/column/macro/source, old vs new name,
  type, or semantics.
- `schema.yml` descriptions and `meta.owner` / tags if the project
  records ownership there.
- Exposures defined in YAML (`exposures:`) for dashboards and
  downstream systems; note if the project has none (a gap to flag).
- Profiles target name only (for example `dev`), never credentials
  or secret values from `profiles.yml`.
- Whether downstream consumers live outside dbt: BI semantic layer,
  notebooks, reverse ETL, other dbt projects.

## Guardrails

- Regenerate the manifest before trusting it: `dbt parse` on current
  code. Impact from a week-old manifest is fiction.
- Run selection/parse commands against a non-prod target; impact
  analysis never needs to build or write anything.
- Graph selectors show dbt-internal dependents only. Always ask
  "who reads this outside dbt?" — exposures, BI, and scheduled
  queries are invisible to the DAG.
- Column renames break compiled SQL downstream even when model-level
  lineage looks fine. Search downstream SQL/YAML for the column name.
- Do not deprecate by deleting. Mark deprecated, migrate consumers,
  watch usage, then remove in a separate change.
- Macro impact is project-wide by default: every model calling the
  macro is in scope until proven otherwise.
- Report impact with names and counts, not adjectives: "14 models,
  3 exposures, 2 owners" beats "some downstream impact".

## Workflow

1. Refresh artifacts and confirm the node exists as named:

   ```bash
   dbt parse --target dev
   dbt ls --select fct_orders --target dev
   ```

2. Enumerate downstream models, tests, and exposures with graph
   selectors:

   ```bash
   dbt ls --select "fct_orders+" --target dev
   dbt ls --select "fct_orders+" --resource-type model --target dev
   dbt ls --select "fct_orders+" --resource-type exposure --target dev
   dbt ls --select "fct_orders+" --resource-type test --target dev
   ```

   `model+` is all descendants; `model+1` limits depth when the full
   tree is huge and you need direct consumers first.

3. Enumerate upstream to understand what feeds the change point,
   especially for source changes:

   ```bash
   dbt ls --select "+fct_orders" --target dev
   dbt ls --select "source:raw_orders+" --target dev
   ```

4. For column-level impact, grep downstream model SQL and YAML for
   the column name, then confirm in compiled SQL:

   ```bash
   grep -rn "gross_total" models/ --include='*.sql' --include='*.yml'
   dbt compile --select "fct_orders+" --target dev
   grep -rln "gross_total" target/compiled/
   ```

   Compiled SQL catches macro-generated references that source grep
   misses; source grep catches YAML tests/docs compiled SQL misses.

5. Read the manifest programmatically for owners, tags, and
   exposure dependencies when the list is long:

   ```bash
   python3 - <<'PY'
   import json
   m = json.load(open('target/manifest.json'))
   target = 'model.<project>.fct_orders'
   children = m['child_map'].get(target, [])
   for uid in children:
       node = m['nodes'].get(uid) or m['exposures'].get(uid, {})
       print(uid, node.get('meta', {}).get('owner', 'owner-unknown'))
   PY
   ```

   Replace `<project>` with the real project name from the manifest;
   never guess unique IDs.

6. Classify each downstream consumer by breakage type:
   hard break (compile error: renamed/dropped column, removed model),
   semantic break (compiles but numbers change: filter/grain/logic),
   contract break (type change against enforced contract), or
   no-break (additive, unused column). Semantic breaks are the
   dangerous ones — nothing turns red.

7. Plan the migration per breakage type: additive-first for renames
   (add new column, migrate consumers, drop old later), versioned
   model (`fct_orders_v2`) for grain changes, deprecation window
   with owner sign-off for removals.

8. Produce the impact report: change summary, downstream counts by
   type, exposure list, owners to notify, migration steps, and the
   verification selection to run after the change:

   ```bash
   dbt build --select "state:modified+" --state <prod_artifacts> --target dev
   ```

## Decision table

| Change | Typical breakage | Safe path |
|---|---|---|
| Add new column | None (unless contract/`select *` downstream) | Ship; check `select *` consumers |
| Rename column | Hard break downstream SQL/YAML | Add new, dual-write, migrate, drop old |
| Drop column | Hard break if referenced | Prove zero references via grep + compiled SQL first |
| Change column type | Contract/semantic break | Check contracts, casts downstream, BI types |
| Change filter/logic, same schema | Semantic break | Notify owners, reconcile totals before/after |
| Change grain | Semantic + test break | New versioned model, migrate consumers explicitly |
| Rename/remove model | Hard break + exposure break | Deprecate, migrate refs/exposures, then delete |
| Change shared macro | Project-wide semantic | Compile-diff a sample, build `state:modified+` |
| Source table schema change | Staging hard break | Fix staging rename layer, then assess marts |

## Verification and parity

- Downstream enumeration is reproducible: the exact `dbt ls`
  commands and counts are in the report, run against a fresh parse.
- After the change, `dbt build --select "state:modified+"` on dev
  passes for the full affected subtree, tests included.
- Semantic changes: before/after reconciliation on key aggregates
  (row count, sum of measures) with differences explained by the
  intended logic change, quantified.
- Column removal: zero hits for the column name in downstream
  source and compiled SQL before the drop merges.
- Exposures updated or confirmed unaffected, owner by owner.
- No consumer discovered after merge that the analysis missed; if
  one appears, record why (missing exposure, stale manifest) and
  fix that gap.

## Failure branches

- Manifest missing or stale — `dbt parse` fails or artifacts predate
  recent merges. Fix parse errors first; do not analyse from memory.
- `dbt ls` selection returns nothing — wrong model name, disabled
  node, or selector syntax. List all models and match exact names.
- Downstream list is enormous (100+ models) — tier by depth:
  direct consumers (`+1`) get detailed review, deeper descendants
  get build verification and owner notification.
- No exposures defined but dashboards clearly exist — flag the gap,
  find consumers via BI tool lineage or query history manually,
  and recommend adding exposures as follow-up.
- Column name is generic (`id`, `status`) — grep noise explodes.
  Restrict to downstream files from step 2 and compiled SQL.
- Cross-project consumers (another dbt project refs this model) —
  coordinate via contract/versioning; your DAG cannot see them.
- Owner unknown for critical downstream — escalate to project
  maintainers before merging a breaking change, not after.

## Example (good vs bad)

Good: rename planned from evidence, additive-first, owners named.

```text
Change: fct_orders.gross_total -> gross_amount
Downstream: 14 models (4 direct), 3 exposures (finance_dashboard,
  partner_api, churn_model), owners: finance-eng, data-platform
Breakage: hard (SQL refs in 6 models), contract (partner_api)
Plan: add gross_amount, dual-write 1 release, migrate refs,
  drop gross_total after exposure owners confirm.
Verify: dbt build --select "fct_orders+" --target dev
```

Bad: rename merged because "it's just a column name", discovered
when the finance dashboard and partner API break in production.

```sql
-- fct_orders.sql, merged with no downstream check
select order_id, sum(line_total) as gross_amount  -- was gross_total
from {{ ref('int_order_lines') }} group by 1
```

## Eval prompts

1. "We want to drop `dim_customers.legacy_segment`. Produce the
   impact analysis: commands, what you grep, and the go/no-go
   criteria for the drop."
2. "A staging filter change will exclude test accounts from
   `stg_orders`. Schema is unchanged. Why is this still high-risk,
   and how do you quantify and communicate it?"
3. "The manifest is two weeks old and there are no exposures
   defined. How do you still produce a trustworthy blast-radius
   report for renaming `fct_payments.amount`?"
