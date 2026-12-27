# Security Policy

## Skills are code

A skill is a set of instructions an AI agent will follow, often with access to your warehouse, code and credentials. Treat every skill in this repo — and every skill anywhere — as code: **read it before you install it**, and re-read it when it updates.

## What these skills will never do

- Ask for API keys, passwords, tokens or other credentials. If a copy of a skill asks for one, it has been tampered with or is not from here.
- Instruct the agent to exfiltrate data, send data to third-party endpoints, or pipe remote code into a shell.
- Run destructive or costly operations (drops, deletes, truncates, large backfills, warehouse resizes) without an explicit confirmation gate in the skill text.

## Reporting a problem

If you find skill content that is unsafe — prompt injection via skill text, instructions that could exfiltrate data or run destructive commands without confirmation, credential-handling mistakes, or a guardrail that can be talked around — please report it privately first:

- Use GitHub's **private vulnerability reporting** on this repository (Security tab → Report a vulnerability), if enabled; or
- Contact the maintainer via [stackpile.dev/skills](https://stackpile.dev/skills).

Please include the skill name, the exact lines involved, and a concrete scenario showing the harm. Do not open a public issue with a working exploit against other users' warehouses before the maintainer has had a chance to fix it.

This is a solo-maintained open-source project: there is no SLA, but security reports jump the queue ahead of feature work. Fixes land as a commit to the skill plus a note in the release/commit message describing what changed, so anyone who copied the skill can re-copy the fixed version.

## Scope

In scope: the contents of `skills/`, `scripts/` and this repo's docs.
Out of scope: vulnerabilities in Snowflake, dbt, Airflow, Spark, Kafka, AWS, Muse or other third-party products (report those to the vendor), and risks from skills you obtained elsewhere or modified locally.

## Supported versions

Only the latest version on the default branch is supported. If you copied a skill into your project, you own that copy — check back here for fixes before reusing it on a new project.
