#!/usr/bin/env python3
"""Build skills.json from skill frontmatter (stdlib only).

Reads skills/*/SKILL.md under a project root, parses the YAML frontmatter
of each, and writes a deterministic JSON index sorted by skill name:

  {
    "count": N,
    "skills": [
      {"name": ..., "description": ..., "related_tool": ...,
       ...any other frontmatter fields...,
       "path": "skills/<name>/SKILL.md", "line_count": N},
      ...
    ]
  }

Directories under skills/ without a SKILL.md are skipped with a warning on
stderr. The index is NOT written (exit 1) if any SKILL.md has unparseable
frontmatter, a missing/non-string name, or a duplicate name, so a broken
skill can never silently produce a half-true index. No timestamp is
embedded, so re-running on unchanged input produces identical output.

Usage:
  python3 scripts/build_index.py [--root DIR] [--out FILE] [--allow-empty]
                                 [--stdout]

Exit codes: 0 = index written (or printed), 1 = bad/duplicate/missing
frontmatter or no skills without --allow-empty, 2 = usage / IO error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


# --------------------------------------------------------------------------
# Minimal YAML-frontmatter parser (subset: scalars, quoted strings, inline
# and block lists, folded/literal block scalars, one level of nesting).
# Deliberately duplicated in validate.py so each script stands alone.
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
    """Return (frontmatter_dict_or_None, errors_list)."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, ["missing YAML frontmatter (file must start with ---)"]
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() in ("---", "..."):
            end = i
            break
    if end is None:
        return None, ["unterminated YAML frontmatter (no closing ---)"]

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

    return fm, errors


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="project root containing skills/ (default: parent of scripts/)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="output file (default: <root>/skills.json)",
    )
    parser.add_argument(
        "--allow-empty",
        action="store_true",
        help="write an empty index instead of failing when no skills exist",
    )
    parser.add_argument(
        "--stdout",
        action="store_true",
        help="print the index to stdout instead of writing a file",
    )
    args = parser.parse_args(argv)

    root = args.root
    skills_dir = root / "skills"
    if not skills_dir.is_dir():
        print(f"error: skills directory not found: {skills_dir}", file=sys.stderr)
        return 2

    entries = []
    errors: list[str] = []
    names_seen: dict[str, str] = {}
    skipped = 0

    for skill_dir in sorted(p for p in skills_dir.iterdir() if p.is_dir()):
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.is_file():
            skipped += 1
            print(f"warning: {skill_dir.name}: no SKILL.md, skipped", file=sys.stderr)
            continue
        try:
            text = skill_md.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(f"{skill_dir.name}: cannot read SKILL.md: {exc}")
            continue
        fm, fm_errors = parse_frontmatter(text)
        errors.extend(f"{skill_dir.name}: {e}" for e in fm_errors)
        if fm is None:
            continue
        name = fm.get("name")
        if not name or not isinstance(name, str):
            errors.append(f"{skill_dir.name}: frontmatter 'name' missing or not a string")
            continue
        if name.casefold() in names_seen:
            errors.append(
                f"{skill_dir.name}: duplicate skill name {name!r} "
                f"(also in {names_seen[name.casefold()]})"
            )
            continue
        names_seen[name.casefold()] = skill_dir.name
        entry = dict(fm)
        entry["path"] = f"skills/{skill_dir.name}/SKILL.md"
        entry["line_count"] = len(text.splitlines())
        entries.append(entry)

    if errors:
        for msg in errors:
            print(f"error: {msg}", file=sys.stderr)
        print(f"build_index: {len(errors)} error(s); index not written.",
              file=sys.stderr)
        return 1
    if not entries and not args.allow_empty:
        print(
            f"error: no skills with SKILL.md under {skills_dir} "
            f"({skipped} dir(s) skipped); index not written. "
            f"Use --allow-empty to write an empty index.",
            file=sys.stderr,
        )
        return 1

    entries.sort(key=lambda e: e["name"].casefold())
    payload = {"count": len(entries), "skills": entries}
    rendered = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"

    if args.stdout:
        sys.stdout.write(rendered)
    else:
        out = args.out or (root / "skills.json")
        try:
            out.write_text(rendered, encoding="utf-8")
        except OSError as exc:
            print(f"error: cannot write {out}: {exc}", file=sys.stderr)
            return 2
        print(f"build_index: wrote {out} ({len(entries)} skill(s), "
              f"{skipped} dir(s) skipped).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
