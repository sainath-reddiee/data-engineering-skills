---
name: dbt-macros-jinja
description: "Use when writing or refactoring dbt macros and Jinja: reusable SQL fragments, adapter dispatch, vars, generate_schema_name, or fixing macro compile errors."
category: dbt
version: 1.0.0
license: MIT
updated: 2026-12-27
related_tool: dbt-jinja-macro-playground
related_guide: "dbt macros, Jinja patterns, and adapter dispatch"
---

# dbt Macros and Jinja

Macros earn their place when the same SQL logic repeats with real
variation, or when adapter differences must hide behind one call.
A macro that obscures simple SQL, queries the warehouse at compile
time without need, or generates unreadable compiled output costs
more than the duplication it removed. Compiled SQL is the product;
Jinja is just how you write it.

## When to use

- The same expression, join pattern, or test logic repeats across
  3+ models with parameter variation.
- Adapter-specific SQL (date functions, quoting) needs dispatch so
  models stay portable.
- Project-wide conventions: `generate_schema_name`, surrogate key
  generation, cents-to-dollars, safe division.
- A generic test needs custom logic beyond built-ins.
- Refactoring copy-pasted SQL into one tested definition.
- Debugging Jinja compile errors inside macros.

## When not to use

- Logic used once: write plain SQL in the model. Indirection with
  one caller is pure cost.
- Business logic that reviewers must read in the model to understand
  the mart. Hiding the core calculation in a macro harms review.
- Generating entire models from config tables ("meta-programming"
  the DAG) without a very strong reason: lineage, tests, and docs
  all degrade.
- Compile-time warehouse queries (`run_query`) for convenience:
  they break `dbt parse` in CI without warehouse access, slow
  compilation, and make builds non-deterministic.
- Reimplementing `dbt_utils` macros that are already installed:
  check packages first.

## Required inputs

- Existing macros in `macros/` and installed packages in
  `packages.yml`, to reuse instead of duplicating.
- `target/manifest.json` or `dbt ls` output showing which models
  call an existing macro you plan to change.
- Adapter(s) the project runs on, for dispatch decisions.
- Project Jinja conventions: whitespace control, argument style,
  macro file naming, documentation blocks.
- Profiles target name only (for example `dev`), never credentials
  or secret values from `profiles.yml`.
- Example call sites with real arguments, to design the signature.

## Guardrails

- Compile and inspect output on a non-prod target before merging.
  Read the generated SQL in `target/compiled/` as a reviewer would.
- Never let a macro silently swallow invalid arguments. Validate
  inputs and raise `exceptions.raise_compiler_error` with a message
  naming the macro and the bad value.
- Quote identifiers through adapter-aware helpers where needed;
  string-interpolating raw user input into SQL is an injection and
  breakage risk even inside a warehouse project.
- Changing a shared macro is a project-wide change: compile-diff
  affected models and build `state:modified+` before merge.
- Avoid `run_query` / `adapter.get_relation` at parse time. Guard
  unavoidable compile-time queries with `{% if execute %}` so
  parsing and docs generation still work offline.
- Keep macro arguments explicit. Reading global `var()`s deep inside
  macros makes call sites lie about behaviour.
- Document every macro: purpose, arguments, example call, and the
  SQL it emits. Undocumented macros get copy-pasted around instead
  of reused.

## Workflow

1. Check for existing solutions first: project macros, then
   installed packages.

   ```bash
   ls macros/
   grep -rn "macro cents_to_dollars" macros/ dbt_packages/ 2>/dev/null
   cat packages.yml
   ```

2. Design the signature from call sites. Small, explicit, defaults
   only where the default is genuinely the common case:

   ```sql
   {# macros/cents_to_dollars.sql
      Convert integer cents to dollars.
      Usage: {{ cents_to_dollars('amount_cents') }}            #}
   {% macro cents_to_dollars(column_name, precision=2) %}
       round(cast({{ column_name }} as numeric) / 100, {{ precision }})
   {% endmacro %}
   ```

3. Validate arguments and fail loudly at compile time:

   ```sql
   {% macro safe_divide(numerator, denominator) %}
       {% if numerator is none or denominator is none %}
           {{ exceptions.raise_compiler_error(
               "safe_divide requires numerator and denominator") }}
       {% endif %}
       ({{ numerator }} / nullif({{ denominator }}, 0))
   {% endmacro %}
   ```

4. Use adapter dispatch when SQL genuinely differs by warehouse,
   instead of `if adapter.type` scattered through models:

   ```sql
   {% macro date_add_days(date_col, days) %}
       {{ return(adapter.dispatch('date_add_days')(date_col, days)) }}
   {% endmacro %}

   {% macro snowflake__date_add_days(date_col, days) %}
       dateadd(day, {{ days }}, {{ date_col }})
   {% endmacro %}

   {% macro duckdb__date_add_days(date_col, days) %}
       ({{ date_col }} + interval {{ days }} day)
   {% endmacro %}

   {% macro default__date_add_days(date_col, days) %}
       {{ exceptions.raise_compiler_error(
           "date_add_days not implemented for " ~ adapter.type) }}
   {% endmacro %}
   ```

5. Generate repeated column lists from explicit Jinja lists, keeping
   the list visible in the model or macro call:

   ```sql
   {% set statuses = ['placed', 'shipped', 'delivered', 'cancelled'] %}
   select
       order_id,
       {% for status in statuses %}
       sum(case when order_status = '{{ status }}' then 1 else 0 end)
           as orders_{{ status }}{% if not loop.last %},{% endif %}
       {% endfor %}
   from {{ ref('stg_orders') }}
   group by 1
   ```

6. Custom generic tests are macros with a test block. Return failing
   rows, accept `model` and `column_name`:

   ```sql
   {# macros/test_non_negative.sql #}
   {% test non_negative(model, column_name) %}
       select {{ column_name }} as failing_value
       from {{ model }}
       where {{ column_name }} < 0
   {% endtest %}
   ```

   ```yaml
   columns:
     - name: gross_total
       tests: [non_negative]
   ```

7. Schema-name customisation follows the standard override pattern.
   Keep dev/CI isolation intact: custom schemas must still prefix
   with the target schema outside prod.

   ```sql
   {% macro generate_schema_name(custom_schema_name, node) %}
       {%- set default_schema = target.schema -%}
       {%- if custom_schema_name is none -%}
           {{ default_schema }}
       {%- elif target.name == 'prod' -%}
           {{ custom_schema_name | trim }}
       {%- else -%}
           {{ default_schema }}_{{ custom_schema_name | trim }}
       {%- endif -%}
   {% endmacro %}
   ```

   Only adopt this if the project wants it; changing schema
   generation relocates every model and is a migration, not a tweak.

8. Verify: compile callers, read generated SQL, build on dev.

   ```bash
   dbt compile --select fct_orders --target dev
   cat target/compiled/<project>/models/marts/fct_orders.sql
   dbt build --select fct_orders --target dev
   ```

## Decision table

| Need | Pattern | Avoid |
|---|---|---|
| Repeated expression with parameters | Simple macro, explicit args | Copy-paste with drift |
| Adapter-specific function | `adapter.dispatch` + per-adapter macros | `if adapter.type` in every model |
| Repeated column/pivot generation | Jinja list + `for` loop, list visible | Querying warehouse for column list at compile time |
| Custom data assertion | Generic test macro (`{% test %}`) | Singular test copied per model |
| Surrogate keys | Existing `dbt_utils.generate_surrogate_key` if installed | Hand-rolled hash with null-handling bugs |
| Environment-dependent schema | `generate_schema_name` override | Hard-coded schema strings in models |
| Config values per environment | `var()` at call site, passed in | Macro reading hidden globals |
| One-off logic | Plain SQL in model | Macro with a single caller |

## Verification and parity

- Compiled SQL for every caller reads as clean, reviewable SQL:
  no stray commas, no empty clauses, correct quoting.
- Behaviour parity when refactoring: compiled SQL before/after the
  macro extraction is identical, or differences are intentional
  and listed. Diff `target/compiled/` snapshots to prove it.
- `dbt parse` succeeds without warehouse execution (no unguarded
  compile-time queries).
- Invalid argument produces a clear compiler error naming the
  macro, verified by a deliberate bad call on dev.
- Models calling a changed shared macro build and test green:
  `dbt build --select "state:modified+" --target dev`.
- Macro documented with purpose, arguments, and example; a new
  teammate can call it without reading its body.

## Failure branches

- `Macro 'x' not found` — file outside `macro-paths`, typo, or
  package not installed (`dbt deps`). Check `dbt_project.yml` paths.
- Jinja syntax errors (`unexpected end of print statement`) —
  unbalanced `{{ }}` / `{% %}`, SQL containing literal braces.
  Compile one model and bisect the macro.
- Compiled SQL has trailing commas or empty `where` — loop/comma
  handling. Use `loop.last` guards and inspect compiled output.
- Works on dev adapter, breaks in prod — dispatch missing an
  implementation, or adapter-specific function used directly.
  Add the missing `adapter__` variant; never branch in models.
- `dbt parse` fails in CI but works locally — unguarded `run_query`
  needs warehouse access CI lacks. Guard with `{% if execute %}`
  or remove the compile-time query.
- Macro change breaks distant models — shared-macro blast radius.
  Compile-diff callers from the manifest before merging; treat as
  project-wide change with downstream build verification.
- Whitespace chaos in compiled SQL — add `{%- -%}` trimming where
  readability matters; correctness first, cosmetics second.

## Example (good vs bad)

Good: explicit args, validation, documented, compiled SQL obvious.

```sql
{% macro cents_to_dollars(column_name, precision=2) %}
    round(cast({{ column_name }} as numeric) / 100, {{ precision }})
{% endmacro %}

-- call site
select {{ cents_to_dollars('total_cents') }} as order_total
from {{ ref('stg_orders') }}
-- compiles to: round(cast(total_cents as numeric) / 100, 2)
```

Bad: hidden global state, compile-time warehouse query, generates a
whole query nobody can review, no validation.

```sql
{% macro build_orders() %}
    {% set cols = run_query("select column_name from ...").columns[0].values() %}
    select {% for c in cols %}{{ c }},{% endfor %} 1
    from {{ var('orders_table') }}   -- which table? depends on hidden var
{% endmacro %}
```

## Eval prompts

1. "Write a `safe_divide` macro with argument validation and show
   its compiled output in a mart model. When would you not make
   this a macro?"
2. "Our `dateadd` usage breaks on DuckDB CI but works on Snowflake
   prod. Design the dispatch macros and the verification steps."
3. "A shared macro change alters compiled SQL for 80 models. Walk
   through proving parity (or intentional change) before merge."
