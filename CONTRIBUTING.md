# Contributing

Thanks for considering a contribution. This is a solo-maintained repo, so response times are best-effort — a clear, small pull request gets reviewed fastest.

## The quality bar for a skill

- **One job per skill.** If the name needs an "and", it is probably two skills.
- **Frontmatter:** `name` (lowercase `[a-z0-9-]`, ≤64 chars, exactly matching the folder name) and `description` saying what the skill does **and** when to use it (≤1024 chars; the validator enforces this repo's tighter 120–320 char band and a "use when" trigger). Add `license: MIT` to new skills.
- **Required sections** (validator-enforced): When to use, When not to use, Required inputs, Guardrails, Workflow, Decision table, Verification and parity, Failure branches, Example, Eval prompts (at least 3).
- **Production depth, not a template.** Real decision points, real failure branches, verification steps that would catch a silently wrong result. A skill that only restates vendor docs will be asked for more.
- **Safety:** no secrets, credentials, tokens or real customer data in examples; no pipe-to-shell installs; destructive or costly operations (drops, deletes, large backfills, resizes) must sit behind an explicit user-confirmation gate in the skill text; skills never ask the user for keys.
- **No vendor marketing.** Comparisons must state trade-offs, including when the honest answer is "don't use this tool".
- **Length:** keep the body focused; put genuine depth in `references/` next to the `SKILL.md` rather than bloating the main file.

## Before you open a PR

```bash
python3 scripts/validate.py --root .
python3 scripts/build_index.py --root .   # if you added/renamed a skill, commit the regenerated skills.json
```

Both must pass. Note the validator warns (does not fail) that `related_tool` values are unchecked when `plans/verified-tool-slugs.txt` is absent.

## Pull requests

- **One skill per PR** (a fix to an existing skill counts as one).
- Describe the **real-world use case**: what you were doing, what the agent did wrong without the skill, and how you tested the skill (paste the prompt and summarise the result — no fake transcripts).
- If you changed behaviour, update the eval prompts to cover it.
- No sign-off/DCO requirement; by contributing you agree your contribution is licensed under the repo's MIT license.

## Skill requests and bugs

Open an issue with: the job you needed done, your stack (e.g. Snowflake + dbt + Airflow versions if relevant), and what went wrong. "Skill X told the agent to do Y, which is wrong because Z" is the most useful bug report there is.

## Honesty rules

No invented benchmarks, install counts, stars or testimonials — in skills, READMEs or PR descriptions. AI-assisted drafting is fine and normal here; claiming human review, testing or production use that did not happen is not.
