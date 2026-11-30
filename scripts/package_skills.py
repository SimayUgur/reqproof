"""Package the plugin's skills as standalone zips for skill marketplaces and directories.

Usage:
    python scripts/package_skills.py            # regenerate references and build dist/skills/*.zip
    python scripts/package_skills.py --check    # fail if generated references are out of date (CI)

Each zip holds one folder named after the skill with SKILL.md, its reference files, the
Apache-2.0 LICENSE and a short README. Zips are deterministic (fixed timestamps, sorted entries),
so the same sources always produce the same bytes.
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

from reqproof import __version__
from reqproof.quality import RULES

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "plugin" / "skills"
OUT = ROOT / "dist" / "skills"
RULES_REF = SKILLS / "requirements-quality" / "reference" / "rules.md"
REPO = "https://github.com/SimayUgur/reqproof"
FIXED_TIME = (2026, 11, 30, 0, 0, 0)


def rules_markdown() -> str:
    lines = [
        "# reqproof quality rules",
        "",
        f"Generated from reqproof {__version__} (`reqproof rules`). Each rule names the ISO/IEC/IEEE 29148",
        "characteristic it protects. `error` blocks the quality gate by default; `warning` should be resolved or",
        "accepted explicitly; `info` is a prompt for review. Teams change severities in `reqproof.yaml`.",
        "",
        "| Rule | Name | Default severity | Characteristic | What it flags |",
        "|---|---|---|---|---|",
    ]
    for rule in RULES.values():
        lines.append(
            f"| {rule.id} | {rule.name} | {rule.severity.value} | {rule.characteristic} | {rule.description} |"
        )
    return "\n".join(lines) + "\n"


def readme(name: str) -> str:
    return (
        f"# {name} (reqproof skill)\n\n"
        f"Part of reqproof {__version__}, the open-source requirements-quality and evidence layer for AI coding "
        f"agents.\nSource, documentation and issues: {REPO}\n\n"
        "## Install\n\n"
        f"1. Copy the `{name}` folder into your agent's skills directory "
        f"(Claude Code: `~/.claude/skills/{name}/` or `.claude/skills/{name}/`).\n"
        "2. Install the CLI the skill uses:\n\n"
        "```bash\n"
        f'pipx install "reqproof[all] @ git+{REPO}@v{__version__}"\n'
        "```\n\n"
        "For Claude Code you can install everything (all skills, subagents, hooks and the MCP server) as a plugin "
        "instead:\n\n"
        "```text\n/plugin install reqproof --marketplace SimayUgur/reqproof\n```\n\n"
        "Licensed under Apache-2.0 (see LICENSE). Free to use; no account or API key needed.\n"
    )


def build_zip(skill_dir: Path) -> Path:
    name = skill_dir.name
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / f"reqproof-{name}-{__version__}.zip"
    entries: dict[str, bytes] = {
        f"{name}/LICENSE": (ROOT / "LICENSE").read_bytes(),
        f"{name}/README.md": readme(name).encode(),
    }
    for file in sorted(skill_dir.rglob("*")):
        if file.is_file() and not file.name.startswith("."):
            entries[f"{name}/{file.relative_to(skill_dir).as_posix()}"] = file.read_bytes()
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname in sorted(entries):
            info = zipfile.ZipInfo(arcname, date_time=FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, entries[arcname])
    return target


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="only verify generated references are current")
    args = ap.parse_args()
    expected = rules_markdown()
    if args.check:
        current = RULES_REF.read_text(encoding="utf-8") if RULES_REF.exists() else ""
        if current != expected:
            print(f"{RULES_REF.relative_to(ROOT)} is out of date; run python scripts/package_skills.py")
            return 1
        print("Skill references are up to date.")
        return 0
    RULES_REF.parent.mkdir(parents=True, exist_ok=True)
    RULES_REF.write_text(expected, encoding="utf-8")
    for skill_dir in sorted(p for p in SKILLS.iterdir() if (p / "SKILL.md").is_file()):
        print(f"built {build_zip(skill_dir).relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
