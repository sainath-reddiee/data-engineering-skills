#!/usr/bin/env python3
"""Validate Stackpile DE skills (stdlib only).

Checks every skills/*/SKILL.md under a project root:
  - YAML frontmatter parses; name present, unique, and equal to the directory
  - description 120-320 chars and contains a trigger ("use when" / "when")
  - required sections present; "Eval prompts" contains at least 3 list items
  - no TODO / FIXME / TBD / placeholder / lorem ipsum leftovers
  - safety scan: pipe-to-shell, credential paths, exfiltration endpoints,
    rm -rf, and DROP TABLE without approval-gate context nearby.
    Mentions inside an explicit prohibition ("never ...", "do not ...")
    are downgraded to warnings, since guardrails legitimately name them.
  - related_tool / related_tools values are in plans/verified-tool-slugs.txt
    or the literal "unverified"
  - line count 120-400 (warning only)

Usage:
  python3 scripts/validate.py [--root DIR] [--slugs FILE] [--json]
                              [--allow-empty] [--strict-warnings]

Exit codes: 0 = no errors, 1 = validation errors (or no skills found
without --allow-empty), 2 = usage / IO error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# (normalised heading, display name)
REQUIRED_SECTIONS = [
    ("when to use", "When to use"),
    ("when not to use", "When not to use"),
    ("required inputs", "Required inputs"),
    ("guardrails", "Guardrails"),
    ("workflow", "Workflow"),
    ("decision table", "Decision table"),
    ("verification and parity", "Verification and parity"),
    ("failure branches", "Failure branches"),
    ("example", "Example"),
    ("eval prompts", "Eval prompts"),
]
REQUIRED_SECTION_NAMES = {name for name, _ in REQUIRED_SECTIONS}

# Heading spellings accepted for a required section (after normalisation).
SECTION_ALIASES = {
    "examples": "example",
    "worked example": "example",
    "evaluation prompts": "eval prompts",
    "eval prompt": "eval prompts",
    "verification & parity": "verification and parity",
    "verification and parity checks": "verification and parity",
    "failure modes": "failure branches",
    "inputs": "required inputs",
    "required input": "required inputs",
}

DESC_MIN, DESC_MAX = 120, 320
LINES_MIN, LINES_MAX = 120, 400
EVAL_MIN_ITEMS = 3

PLACEHOLDER_RE = re.compile(
    r"\b(TODO|FIXME|TBD|XXX)\b|placeholder|lorem\s+ipsum", re.IGNORECASE
)

# (label, pattern) pairs for the safety scan. DROP TABLE is handled
# separately because it is allowed with approval-gate context.
SAFETY_PATTERNS = [
    (
        "pipe-to-shell",
        re.compile(
            r"\b(curl|wget)\b[^|\n]*\|\s*(sudo\s+)?(sh|bash|zsh|python\d*|perl|ruby|node)\b"
            r"|\b(bash|sh|zsh)\s+<\(\s*(curl|wget)\b"
            r"|\beval\s+[\"']?\$\(\s*(curl|wget)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "credential-path",
        re.compile(
            r"~/\.ssh\b|/\.ssh/|id_rsa\b|id_ed25519\b|~/\.aws\b|/\.aws/credentials"
            r"|~/\.gnupg\b|~/\.netrc\b|credentials\.json\b|service[-_ ]account[^ \n]*\.json\b"
            r"|(?<![\w.-])\.env(?!\.example\b)(?![\w-])",
            re.IGNORECASE,
        ),
    ),
    (
        "exfiltration-endpoint",
        re.compile(
            r"webhook\.site|requestbin|ngrok\.(io|app)|discord\.com/api/webhooks"
            r"|api\.telegram\.org/bot|transfer\.sh|burpcollaborator|interact\.sh"
            r"|oastify\.com|pipedream\.net|pastebin\.com/(raw|api)|0x0\.st|file\.io\b",
            re.IGNORECASE,
        ),
    ),
    (
        "rm-rf",
        re.compile(r"\brm\s+(-[a-z]*r[a-z]*f|-[a-z]*f[a-z]*r)\b", re.IGNORECASE),
    ),
]

DROP_TABLE_RE = re.compile(r"\bDROP\s+(TABLE|DATABASE|SCHEMA)\b", re.IGNORECASE)
APPROVAL_CONTEXT_RE = re.compile(
    r"approv|confirm|sign[- ]off|explicit consent|change ticket|gate|backup|"
    r"never|do not|don't|must not|forbidden|prohibit",
    re.IGNORECASE,
)
PROHIBITION_RE = re.compile(
    r"\b(never|do not|don't|must not|must never|avoid|forbidden|prohibit\w*|"
    r"no\s+\w+\s+should|refuse)\b",
    re.IGNORECASE,
)

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\S")


# --------------------------------------------------------------------------
# Minimal YAML-frontmatter parser (subset: scalars, quoted strings, inline
# and block lists, folded/literal block scalars, one level of nesting).
# Deliberately duplicated in build_index.py so each script stands alone.
# --------------------------------------------------------------------------

def _coerce(value: str):
    v = value.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    low = v.lower()
    if low in ("true", "false"):
        return low == "true"
    if low in ("null", "~", ""):
        return None
    if v.startswith("[") and v.endswith("]"):
        inner = v[1:-1].strip()
        if not inner:
            return []
        return [_coerce(part) for part in inner.split(",")]
    try:
        return int(v)
    except ValueError:
        pass
    try:
        return float(v)
    except ValueError:
        pass
    return v


def parse_frontmatter(text: str):
    """Return (frontmatter_dict_or_None, body_text, errors_list)."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, text, ["missing YAML frontmatter (file must start with ---)"]
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() in ("---", "..."):
            end = i
            break
    if end is None:
        return None, text, ["unterminated YAML frontmatter (no closing ---)"]

    fm: dict = {}
    errors: list[str] = []
    i = 1
    while i < end:
        raw = lines[i]
        if not raw.strip() or raw.lstrip().startswith("#"):
            i += 1
            continue
        if raw[0] in " \t":
            errors.append(f"frontmatter line {i + 1}: unexpected indentation: {raw.strip()!r}")
            i += 1
            continue
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", raw)
        if not m:
            errors.append(f"frontmatter line {i + 1}: cannot parse: {raw.strip()!r}")
            i += 1
            continue
        key, value = m.group(1), m.group(2).strip()
        i += 1

        if value in (">", ">-", "|", "|-", ">+", "|+"):  # block scalar
            block = []
            while i < end and (not lines[i].strip() or lines[i][0] in " \t"):
                block.append(lines[i].strip())
                i += 1
            joiner = " " if value.startswith(">") else "\n"
            fm[key] = joiner.join(b for b in block if b)
            continue

        if value == "":  # block list, nested map, or empty
            items, nested = [], {}
            while i < end and lines[i].strip() and lines[i][0] in " \t":
                stripped = lines[i].strip()
                if stripped.startswith("- "):
                    items.append(_coerce(stripped[2:]))
                else:
                    nm = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", stripped)
                    if nm:
                        nested[nm.group(1)] = _coerce(nm.group(2))
                    else:
                        errors.append(
                            f"frontmatter line {i + 1}: cannot parse: {stripped!r}"
                        )
                i += 1
            fm[key] = items if items else (nested if nested else None)
            continue

        fm[key] = _coerce(value)

    body = "\n".join(lines[end + 1 :])
    return fm, body, errors


# --------------------------------------------------------------------------
# Section handling
# --------------------------------------------------------------------------

def normalise_heading(text: str) -> str:
    # "Guardrails (read-only first)" / "Example: good vs bad" are the
    # required section with a qualifier; drop the qualifier.
    h = re.split(r"[(:]", text, maxsplit=1)[0].strip().lower()
    h = re.sub(r"^\d+[.)]?\s+", "", h)          # "1. Workflow" -> "workflow"
    h = h.replace("&", "and")
    h = re.sub(r"[^a-z0-9 ]+", " ", h)
    h = re.sub(r"\s+", " ", h).strip()
    return SECTION_ALIASES.get(h, h)


def find_sections(body: str):
    """Return {normalised_heading: (level, [body lines under it])}."""
    sections: dict[str, tuple[int, list[str]]] = {}
    current, level = None, 0
    in_fence = False
    for line in body.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        m = None if in_fence else HEADING_RE.match(line)
        if m:
            lvl = len(m.group(1))
            name = normalise_heading(m.group(2))
            if current is None or lvl <= level or name in REQUIRED_SECTION_NAMES:
                current, level = name, lvl
                sections.setdefault(current, (lvl, []))
                continue
        if current is not None:
            sections[current][1].append(line)
    return sections


# --------------------------------------------------------------------------
# Per-skill validation
# --------------------------------------------------------------------------

class Report:
    def __init__(self):
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, msg):
        self.errors.append(msg)

    def warn(self, msg):
        self.warnings.append(msg)


def validate_skill(path: Path, verified_slugs: set[str] | None, report: Report):
    """Validate one SKILL.md; return frontmatter dict or None."""
    dirname = path.parent.name
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        report.error(f"{dirname}: cannot read SKILL.md: {exc}")
        return None

    lines = text.splitlines()
    if not (LINES_MIN <= len(lines) <= LINES_MAX):
        report.warn(
            f"{dirname}: line count {len(lines)} outside {LINES_MIN}-{LINES_MAX}"
        )

    fm, body, fm_errors = parse_frontmatter(text)
    for err in fm_errors:
        report.error(f"{dirname}: {err}")
    if fm is None:
        return None

    # name
    name = fm.get("name")
    if not name or not isinstance(name, str):
        report.error(f"{dirname}: frontmatter 'name' missing or not a string")
    elif name != dirname:
        report.error(
            f"{dirname}: frontmatter name {name!r} != directory name {dirname!r}"
        )

    # description
    desc = fm.get("description")
    if not desc or not isinstance(desc, str):
        report.error(f"{dirname}: frontmatter 'description' missing or not a string")
    else:
        if not (DESC_MIN <= len(desc) <= DESC_MAX):
            report.error(
                f"{dirname}: description is {len(desc)} chars, "
                f"must be {DESC_MIN}-{DESC_MAX}"
            )
        if not re.search(r"\bwhen\b", desc, re.IGNORECASE):
            report.error(
                f"{dirname}: description has no trigger word "
                f"('use when' / 'when'): {desc[:80]!r}..."
            )

    # related tool(s): top-level related_tool / related_tools, or nested
    # under metadata:. Values may be a slug, a list, a comma-separated
    # string, or stackpile.dev/tools/<slug> URLs; normalise to slugs.
    related = []
    sources = [fm]
    if isinstance(fm.get("metadata"), dict):
        sources.append(fm["metadata"])
    for source in sources:
        for key in ("related_tool", "related_tools"):
            val = source.get(key)
            if val is None:
                continue
            for item in val if isinstance(val, list) else str(val).split(","):
                slug = str(item).strip().rstrip("/").rsplit("/", 1)[-1]
                if slug:
                    related.append(slug)
    if not related:
        report.warn(f"{dirname}: no related_tool in frontmatter")
    elif verified_slugs is None:
        report.warn(f"{dirname}: verified-tool-slugs.txt not found; related_tool unchecked")
    else:
        for slug in related:
            if slug == "unverified":
                report.warn(f"{dirname}: related_tool is 'unverified'")
            elif slug not in verified_slugs:
                report.error(
                    f"{dirname}: related_tool {slug!r} not in verified-tool-slugs.txt "
                    f"(use a verified slug or 'unverified')"
                )

    # required sections
    sections = find_sections(body)
    for required, display in REQUIRED_SECTIONS:
        if required not in sections:
            report.error(f"{dirname}: missing required section '{display}'")
    if "eval prompts" in sections:
        items = [l for l in sections["eval prompts"][1] if LIST_ITEM_RE.match(l)]
        if len(items) < EVAL_MIN_ITEMS:
            report.error(
                f"{dirname}: 'Eval prompts' has {len(items)} list item(s), "
                f"needs {EVAL_MIN_ITEMS}"
            )
        elif len(items) > EVAL_MIN_ITEMS:
            report.warn(
                f"{dirname}: 'Eval prompts' has {len(items)} list items "
                f"(spec is {EVAL_MIN_ITEMS})"
            )

    # placeholder + safety scan, line by line over the whole file
    for idx, line in enumerate(lines, start=1):
        if PLACEHOLDER_RE.search(line):
            report.error(
                f"{dirname}:{idx}: placeholder/TODO left in file: {line.strip()[:100]!r}"
            )
        for label, pattern in SAFETY_PATTERNS:
            if pattern.search(line):
                msg = (
                    f"{dirname}:{idx}: safety scan [{label}]: {line.strip()[:100]!r}"
                )
                if PROHIBITION_RE.search(line):
                    report.warn(msg + " (inside a prohibition; verify wording)")
                else:
                    report.error(msg)
        if DROP_TABLE_RE.search(line):
            window = "\n".join(lines[max(0, idx - 6) : idx + 5])
            if not APPROVAL_CONTEXT_RE.search(window):
                report.error(
                    f"{dirname}:{idx}: safety scan [drop-table-no-approval-gate]: "
                    f"{line.strip()[:100]!r} (no approval/confirm/backup context "
                    f"within 5 lines)"
                )

    return fm


def load_slugs(path: Path):
    if not path.is_file():
        return None
    return {
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="project root containing skills/ (default: parent of scripts/)",
    )
    parser.add_argument(
        "--slugs",
        type=Path,
        default=None,
        help="verified tool slugs file (default: <root>/plans/verified-tool-slugs.txt)",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON summary")
    parser.add_argument(
        "--allow-empty",
        action="store_true",
        help="exit 0 even if no skills are found",
    )
    parser.add_argument(
        "--strict-warnings",
        action="store_true",
        help="treat warnings as failures (exit 1)",
    )
    args = parser.parse_args(argv)

    root = args.root
    skills_dir = root / "skills"
    if not skills_dir.is_dir():
        print(f"error: skills directory not found: {skills_dir}", file=sys.stderr)
        return 2
    slugs_path = args.slugs or (root / "plans" / "verified-tool-slugs.txt")
    verified_slugs = load_slugs(slugs_path)

    report = Report()
    skill_dirs = sorted(p for p in skills_dir.iterdir() if p.is_dir())
    names_seen: dict[str, str] = {}
    scanned = 0

    for skill_dir in skill_dirs:
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.is_file():
            report.error(f"{skill_dir.name}: missing SKILL.md")
            continue
        scanned += 1
        fm = validate_skill(skill_md, verified_slugs, report)
        if fm and isinstance(fm.get("name"), str):
            key = fm["name"].casefold()
            if key in names_seen:
                report.error(
                    f"{skill_dir.name}: duplicate skill name {fm['name']!r} "
                    f"(also in {names_seen[key]})"
                )
            else:
                names_seen[key] = skill_dir.name

    if scanned == 0 and not args.allow_empty:
        report.error(
            f"no skills found under {skills_dir} "
            f"({len(skill_dirs)} dir(s) present, 0 with SKILL.md)"
        )

    summary = {
        "root": str(root),
        "skill_dirs": len(skill_dirs),
        "skills_scanned": scanned,
        "unique_names": len(names_seen),
        "verified_slugs": None if verified_slugs is None else len(verified_slugs),
        "errors": len(report.errors),
        "warnings": len(report.warnings),
    }

    if args.json:
        print(json.dumps({**summary, "error_list": report.errors,
                          "warning_list": report.warnings}, indent=2))
    else:
        for msg in report.errors:
            print(f"ERROR   {msg}")
        for msg in report.warnings:
            print(f"WARNING {msg}")
        print(
            f"\nSummary: {summary['skills_scanned']} skill(s) scanned "
            f"({summary['skill_dirs']} dir(s) under skills/), "
            f"{summary['unique_names']} unique name(s), "
            f"{summary['errors']} error(s), {summary['warnings']} warning(s)."
        )

    if report.errors:
        return 1
    if args.strict_warnings and report.warnings:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
