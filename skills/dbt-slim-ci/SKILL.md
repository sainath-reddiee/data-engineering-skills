---
name: dbt-slim-ci
description: "Use when setting up or fixing dbt Slim CI: state:modified selection, defer to production, CI schema isolation, artifacts storage, or slow/full-refresh pull request builds."
category: dbt
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: dbt-ci
related_guide: "dbt Slim CI with state selection and defer"
---

# dbt Slim CI

Slim CI builds and tests only what a pull request changed — modified
nodes plus their downstream — deferring everything else to production
relations. Done well, PR feedback drops from an hour to minutes.
Done badly, it silently tests against stale prod tables, collides
schemas between PRs, or passes because nothing was selected.

## When to use

- PR builds run the full project and are too slow or too expensive.
- Setting up `state:modified+` selection with production artifacts.
- Adding `--defer` so unmodified upstream models resolve to prod.
- CI schemas collide between concurrent PRs or leak dev objects.
- Slim CI passes but selects zero nodes, or selects everything.
- Choosing where production `manifest.json` artifacts live and how
  fresh they must be.

## When not to use

- The project is tiny and full builds take two minutes: Slim CI
  complexity is not worth it yet.
- No production artifacts exist and prod has never run dbt: there
  is nothing to defer to. Establish prod runs first.
- The change is a macro/package/config change whose blast radius is
  genuinely project-wide: slim selection will select most of the DAG
  anyway; schedule it as a full build deliberately.
- Debugging a single model failure locally — reproduce with a plain
  `--select`, not CI machinery.
- Replacing data tests with CI speed: slim selection must still run
  tests for modified nodes and downstream.

## Required inputs

- CI system (GitHub Actions, GitLab, etc.) and current dbt command
  in the pipeline.
- Production artifacts location: where the prod job uploads
  `target/manifest.json` (and ideally `run_results.json`).
- `target/manifest.json` from current main for local comparison.
- Profiles target names only (for example `ci`, `prod`), never
  credentials or secret values; CI injects secrets via its own store.
- Schema naming convention: how CI derives a per-PR schema, and
  whether a `generate_schema_name` macro exists.
- dbt version in CI vs production (state comparison is version
  sensitive).
- Which nodes are expensive: incremental models, snapshots, seeds.

## Guardrails

- CI must never write to production schemas. Per-PR schema isolation
  (for example `ci_pr_<number>`) with cleanup is mandatory.
- `--defer` reads prod relations for unmodified nodes; CI role needs
  read on prod, write only on CI schemas. Enforce with warehouse
  grants, not convention.
- A zero-node selection must fail loudly or be explicitly allowed
  for docs-only PRs. Silent green with nothing built is the classic
  Slim CI failure.
- Production artifacts must be fresh: stale manifest means modified
  detection compares against old code and misses changes.
- Keep dbt/adapter versions identical between prod artifact
  generation and CI, or state comparison produces phantom diffs.
- Never use `--full-refresh` in PR CI by default; incremental models
  should build incrementally or be excluded with a stated reason.
- Secrets come from CI secret storage into environment variables;
  never commit `profiles.yml` with credentials for CI convenience.

## Workflow

1. Make production publish artifacts after every successful prod
   run. The manifest is the comparison baseline:

   ```bash
   # in the production job, after dbt build succeeds
   aws s3 cp target/manifest.json s3://<artifacts-bucket>/dbt/prod/manifest.json
   # or the equivalent for your storage; path is project-specific
   ```

   Use your project's real bucket/path from its config; never invent
   one in documentation or code.

2. In CI, fetch prod artifacts into a state directory and parse the
   PR code:

   ```bash
   mkdir -p prod-artifacts
   aws s3 cp s3://<artifacts-bucket>/dbt/prod/manifest.json prod-artifacts/manifest.json
   dbt deps
   dbt parse --target ci
   ```

3. Preview the selection before building. This is the sanity check
   that catches zero-node and everything-node failures:

   ```bash
   dbt ls --select "state:modified+" --state prod-artifacts --target ci
   ```

   Expected: changed models, their downstream, and related tests.
   If a one-model PR selects 200 nodes, check for macro/config
   changes or version drift. If it selects 0, check artifact
   freshness and that the PR actually changed dbt files.

4. Build with defer. Unmodified upstream refs resolve to prod
   relations; modified nodes build into the CI schema:

   ```bash
   dbt build \
     --select "state:modified+" \
     --state prod-artifacts \
     --defer \
     --target ci
   ```

   Add `--favor-state` when a node exists in both and you want the
   prod relation preferred for unmodified nodes in ambiguous cases,
   per your dbt version's behaviour — verify against your version's
   docs before copying flags.

5. Isolate CI schemas per PR. Typical pattern via environment
   variable consumed by `profiles.yml` (target name and schema only;
   credentials stay in CI secrets):

   ```yaml
   # profiles.yml (structure only, no secret values)
   ci:
     type: snowflake
     schema: "ci_pr_{{ env_var('PR_NUMBER') }}"
     threads: 4
   ```

   If the project uses a custom `generate_schema_name` macro, make
   sure CI schemas still land under the PR prefix and nowhere else.

6. Handle special node types explicitly:
   - Seeds changed in PR: `state:modified+` includes them; ensure
     seed data is small enough for CI.
   - Snapshots: building snapshots in CI against prod-deferred
     sources can be slow; select them only when modified.
   - Sources: source definition changes count as modified; freshness
     checks usually belong in scheduled jobs, not PR CI.

7. Clean up CI schemas after merge/close, via a scheduled job or
   CI post-step that drops `ci_pr_*` schemas older than a threshold.
   Orphaned CI schemas become a cost and confusion problem fast.

8. Guard the zero-selection case in the pipeline script:

   ```bash
   COUNT=$(dbt ls --select "state:modified+" --state prod-artifacts \
     --target ci --quiet | wc -l)
   if [ "$COUNT" -eq 0 ]; then
     echo "No dbt nodes modified; skipping build (docs-only PR?)"
     exit 0
   fi
   ```

   Whether zero is pass or fail is a project decision — make it
   explicit, log it, never silent.

## Decision table

| Situation | Selection | Notes |
|---|---|---|
| Normal model PR | `state:modified+` + `--defer` | Changed + downstream, rest from prod |
| Macro change | `state:modified+` (expect wide) | Macro diff marks callers modified in recent dbt versions; verify count |
| `dbt_project.yml` config change | Often near-full selection | Schedule deliberately; warn reviewers |
| Docs-only PR | Zero nodes | Explicit skip path with log line |
| New model, no prod counterpart | Included as modified; upstream deferred | Builds fresh in CI schema |
| Upstream source schema changed | Staging modified, downstream follows | Confirm source YAML change is in PR |
| dbt version upgrade PR | Full build | State comparison across versions is unreliable |
| Flaky/expensive snapshot in selection | Exclude with `--exclude` + reason | Track as debt, not silent |

## Verification and parity

- A test PR changing one leaf model selects that model plus its
  downstream/tests only — count matches manual `dbt ls` expectation.
- A test PR changing a staging model selects the full downstream
  subtree, proving `+` expansion works.
- CI build writes only to the PR schema: verify object list in CI
  schema and confirm no prod objects were altered (timestamps).
- Deferred refs in compiled SQL point at prod relations for
  unmodified nodes and CI schema for modified nodes:

  ```bash
  grep -rn "ci_pr_" target/compiled/ | head
  ```

- PR build time and warehouse cost recorded before/after Slim CI;
  improvement is measured, not assumed.
- Deliberately break a model in a test PR: CI goes red. Deliberately
  break a downstream test: CI goes red. Both prove selection is real.
- Prod artifacts timestamp is newer than the last prod deploy;
  stale-artifact alerting exists.

## Failure branches

- Selection is everything — macro/config/package change, dbt version
  drift, or prod manifest from an old commit. Diff versions first;
  if the change is genuinely wide, accept a full build consciously.
- Selection is zero but code changed — artifacts are newer than the
  PR branch base (prod already contains the change), wrong `--state`
  path, or files changed outside dbt paths. Check artifact commit.
- `--defer` relation not found — prod model was renamed/deleted, or
  CI role lacks read grants on prod schema. Fix grants or artifacts;
  never point CI at prod with write access to make it pass.
- CI schema collisions — PR number env var missing, so all PRs share
  one schema. Fail the job if the variable is unset.
- Tests fail in CI, pass locally — deferred prod data differs from
  dev data (real domain values, orphans). That is Slim CI working;
  fix model/test, or document the data difference.
- Incremental model builds from scratch in CI and times out — it has
  no CI relation yet, so first build is full. Pre-seed via clone
  where the warehouse supports it, or exclude with justification.
- Artifacts download fails — CI should fail, not fall back to full
  build silently or pass. Explicit failure keeps trust in green.

## Example (good vs bad)

Good: preview selection, defer, isolated schema, zero-guard.

```bash
dbt ls --select "state:modified+" --state prod-artifacts --target ci
dbt build --select "state:modified+" --state prod-artifacts \
  --defer --target ci   # schema: ci_pr_482, prod read-only
```

Bad: full refresh against a shared dev schema on every PR, secrets
in the repo, and green builds that selected nothing.

```bash
# bad: slow, collides with teammates, destroys shared state
dbt build --full-refresh --target dev
# bad: profiles.yml with a real password committed for CI
```

## Eval prompts

1. "Design Slim CI for a 300-model project on GitHub Actions:
   artifacts storage, selection command, schema isolation, cleanup,
   and the zero-node guard."
2. "Slim CI suddenly selects all 300 models on a one-line PR. Give
   ordered causes and how you distinguish each."
3. "A PR passes Slim CI but breaks prod because a downstream model
   was not rebuilt. How could that happen, and what guard prevents
   it next time?"
