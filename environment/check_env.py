#!/usr/bin/env python3
"""Runtime self-check for Harbor task #17081: Python >= 3.12, stdlib modules, required files, dev tools."""
from __future__ import annotations

import importlib.util
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = (
    "task.yaml", "instruction.md", "milestones.json", "README.md", "pyproject.toml", "LICENSE",
    "starter/app/__init__.py", "starter/app/game_tick_capacity.py",
    "solution/solve.sh", "solution/app/__init__.py", "solution/app/game_tick_capacity.py",
    "tests/test_outputs.py", "scripts/run.sh", "scripts/validate_structure.py",
    "scripts/mutation_check.py", "scripts/run_milestones.py",
    "environment/README.md", "environment/requirements-dev.txt", "environment/check_env.py",
    "docs/SOURCES.md", "docs/PROVENANCE.md", "docs/audit_record.json", "docs/dag.md",
    ".github/workflows/ci.yml", ".gitignore",
)
DEV_TOOLS = ("pytest", "yaml", "ruff", "mypy")


def main() -> int:
    errors: list[str] = []
    if sys.version_info < (3, 12):  # noqa: UP036 - explicit runtime guard for older interpreters
        errors.append(f"python >= 3.12 required, got {sys.version}")
    for rel in REQUIRED:
        if not (ROOT / rel).exists():
            errors.append(f"missing {rel}")
    missing_tools = [tool for tool in DEV_TOOLS if importlib.util.find_spec(tool) is None]
    if missing_tools:
        errors.append(f"missing dev tools: {', '.join(missing_tools)}")
    probe = math.ceil(95 / 100.0 * 10)
    if probe != 10:
        errors.append("math.ceil nearest-rank probe failed")
    info = {
        "ok": not errors,
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "stdlib": {"math": True, "collections": True, "typing": True},
        "errors": errors,
    }
    print(json.dumps(info, ensure_ascii=False))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
