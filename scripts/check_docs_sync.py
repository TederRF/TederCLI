#!/usr/bin/env python3
"""Validate that public documentation stays synchronized with the CLI and repo rules.

Checks (stdlib only, no extras needed):
1. No hardcoded personal Windows user paths (C:\\Users\\) in README.md or docs/.
2. No removed family references (image-radiator) in docs/tutorials/.
3. No unimplemented --format a3dcomp claims in CHANGELOG.md or active docs.
4. Core top-level CLI commands are listed in docs/reference/cli.md.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

REQUIRED_CLI_COMMANDS = (
    "init",
    "run",
    "watch",
    "doctor",
    "demo",
    "schema",
    "explain",
    "recommend",
    "image trace",
    "synth",
    "design new",
    "validate",
    "sim submit",
    "jobs list",
    "tune",
    "optimize",
    "create",
    "sweep",
    "yield",
    "bench",
    "array build",
    "import gerber",
    "export model",
    "export fab",
    "runs list",
    "compare",
    "report",
    "manifest",
    "analyze metrics",
    "families list",
    "kb list",
    "hfss sessions",
    "gui",
    "mcp",
)


def main() -> int:
    errors: list[str] = []

    # 1. No personal Windows user paths in public docs.
    doc_files = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
    personal_path_re = re.compile(r"[A-Za-z]:\\Users\\[^\\\s`\"']+", re.IGNORECASE)
    for path in doc_files:
        text = path.read_text(encoding="utf-8", errors="replace")
        match = personal_path_re.search(text)
        if match:
            errors.append(f"{path.relative_to(ROOT)}: hardcoded personal path {match.group(0)!r}")

    # 2. No removed family in tutorials.
    for path in sorted((ROOT / "docs" / "tutorials").rglob("*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        if "image-radiator" in text:
            errors.append(f"{path.relative_to(ROOT)}: references removed family 'image-radiator'")

    # 3. No unimplemented a3dcomp export claim.
    for rel in ("CHANGELOG.md", "docs/change-status.md", "docs/hfss-capabilities-plan.md"):
        path = ROOT / rel
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            if "step|sat|a3dcomp" in text:
                errors.append(f"{rel}: claims unimplemented 'step|sat|a3dcomp' export format")

    # 4. Ensure key CLI commands are documented in docs/reference/cli.md.
    cli_md = (ROOT / "docs" / "reference" / "cli.md").read_text(encoding="utf-8")
    for cmd in REQUIRED_CLI_COMMANDS:
        head = cmd.split()[0]
        if head not in cli_md:
            errors.append(f"docs/reference/cli.md: missing CLI command '{cmd}'")

    # 5. Ensure tune and optimize commands are explicitly named and not shadowed in cli.py.
    cli_py = (ROOT / "src" / "antenna_cli" / "cli.py").read_text(encoding="utf-8")
    if '@main.command("tune")' not in cli_py:
        errors.append('src/antenna_cli/cli.py: tune must use @main.command("tune")')
    if '@main.command("optimize")' not in cli_py:
        errors.append('src/antenna_cli/cli.py: optimize_cmd must use @main.command("optimize")')

    if errors:
        print("docs sync check FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print("docs sync check passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
