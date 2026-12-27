#!/usr/bin/env python3
"""Package this skill into a distributable .skill (zip) file.

参照 Anthropic package_skill.py 的打包方式：
  - 输出 <output-dir>/<skill-name>.skill（zip，DEFLATED）
  - 归档根目录为 <skill-name>/
  - 排除 __pycache__、node_modules、*.pyc、.DS_Store 和根目录的 evals/

另外排除运行时不用的内容：
  - .git、.github、.venv、venv、.pytest_cache、build、dist
  - vendor/（平台相关的本地依赖，运行 `bash scripts/fetch_vendor.sh` 或 `pip install -r requirements.txt` 生成）

用法：
    python3 scripts/package_skill.py [--out dist] [--include-vendor]
"""
from __future__ import annotations

import argparse
import fnmatch
import re
import sys
import zipfile
from pathlib import Path

EXCLUDE_DIRS = {"__pycache__", "node_modules", ".git", ".github", ".venv",
                "venv", ".pytest_cache", "build", "dist", "*.egg-info"}
EXCLUDE_FILES = {".DS_Store"}
EXCLUDE_GLOBS = {"*.pyc", "*.pyo"}
ROOT_EXCLUDE_DIRS = {"evals"}
VENDOR_DIR = "vendor"


def _parse_frontmatter(text: str) -> dict:
    """简单的 frontmatter 解析器，不依赖 PyYAML。"""
    if not text.startswith("---"):
        raise ValueError("SKILL.md must start with YAML frontmatter")
    m = re.match(r"^---\r?\n(.*?)\r?\n---", text, re.DOTALL)
    if not m:
        raise ValueError("invalid frontmatter block")
    data = {}
    for line in m.group(1).splitlines():
        if not line.strip() or line.startswith((" ", "\t", "#")):
            continue
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        data[k.strip()] = v.strip().strip('"').strip("'")
    return data


def validate_skill(skill_dir: Path) -> list:
    errors = []
    md = skill_dir / "SKILL.md"
    if not md.is_file():
        return ["SKILL.md not found"]
    try:
        fm = _parse_frontmatter(md.read_text(encoding="utf-8"))
    except ValueError as e:
        return [str(e)]
    allowed = {"name", "description", "license", "allowed-tools", "metadata", "compatibility"}
    extra = set(fm) - allowed
    if extra:
        errors.append(f"unexpected frontmatter field(s): {', '.join(sorted(extra))}")
    name = fm.get("name", "")
    if not name:
        errors.append("missing required field: name")
    else:
        if len(name) > 64:
            errors.append("name exceeds 64 characters")
        if name != name.lower() or "--" in name or name.startswith("-") or name.endswith("-"):
            errors.append(f"invalid name: {name!r}")
        if skill_dir.name != name:
            errors.append(f"directory name {skill_dir.name!r} must match skill name {name!r}")
    desc = fm.get("description", "")
    if not desc:
        errors.append("missing required field: description")
    elif len(desc) > 1024:
        errors.append("description exceeds 1024 characters")
    compat = fm.get("compatibility", "")
    if compat and len(compat) > 500:
        errors.append("compatibility exceeds 500 characters")
    return errors


def _should_exclude(rel: Path, include_vendor: bool) -> bool:
    parts = rel.parts
    # rel 相对于 skill_dir.parent，parts[0] 是 skill 目录名
    for part in parts:
        if part in EXCLUDE_DIRS or any(fnmatch.fnmatch(part, p) for p in EXCLUDE_DIRS if "*" in p):
            return True
        if part == VENDOR_DIR and not include_vendor:
            return True
    if len(parts) > 1 and parts[1] in ROOT_EXCLUDE_DIRS:
        return True
    name = rel.name
    if name in EXCLUDE_FILES:
        return True
    return any(fnmatch.fnmatch(name, pat) for pat in EXCLUDE_GLOBS)


def package_skill(skill_dir: Path, out_dir: Path, include_vendor: bool = False) -> Path:
    skill_dir = skill_dir.resolve()
    errors = validate_skill(skill_dir)
    if errors:
        raise SystemExit("Validation failed:\n  - " + "\n  - ".join(errors))

    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{skill_dir.name}.skill"
    added = 0
    with zipfile.ZipFile(out_file, "w", zipfile.ZIP_DEFLATED) as zf:
        for fp in sorted(skill_dir.rglob("*")):
            if not fp.is_file():
                continue
            arc = fp.relative_to(skill_dir.parent)
            if _should_exclude(arc, include_vendor):
                continue
            zf.write(fp, arc)
            added += 1
    print(f"packaged {added} files -> {out_file} ({out_file.stat().st_size} bytes)")
    return out_file


def main(argv=None) -> int:
    here = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="Package wenshushu-transfer skill into .skill")
    ap.add_argument("--out", default=str(here / "dist"), help="output directory (default: ./dist)")
    ap.add_argument("--include-vendor", action="store_true",
                    help="include vendor/ local deps (platform-specific)")
    args = ap.parse_args(argv)
    out = package_skill(here, Path(args.out), include_vendor=args.include_vendor)
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
