#!/usr/bin/env python3
"""Validate the Harbor task package structure, milestone DAG, telemetry, audit record, license notes
and anti-cheat invariants for #17081."""
from __future__ import annotations

import ast
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
TASK_ID = "17081"
MODULE_REL = "app/game_tick_capacity.py"
REQUIRED_FILES = (
    "task.yaml", "instruction.md", "milestones.json", "README.md", "pyproject.toml", "LICENSE",
    "starter/app/__init__.py", "starter/app/game_tick_capacity.py",
    "solution/solve.sh", "solution/app/__init__.py", "solution/app/game_tick_capacity.py",
    "tests/test_outputs.py", "scripts/run.sh", "scripts/validate_structure.py",
    "scripts/mutation_check.py", "scripts/run_milestones.py",
    "environment/README.md", "environment/requirements-dev.txt", "environment/check_env.py",
    "docs/SOURCES.md", "docs/PROVENANCE.md", "docs/audit_record.json", "docs/mutation_report.json",
    "docs/run-telemetry.jsonl", "docs/test-results.txt", "docs/dag.md",
    "docs/model-trial.md", "docs/anti-cheat-audit.md",
    ".github/workflows/ci.yml", ".gitignore",
)
TELEMETRY_FIELDS = ("milestone_id", "timestamp", "started_at", "finished_at",
                    "wait_ms", "tokens_in", "tokens_out", "agent_turns")
REQUIRED_TASK_KEYS = ("id", "name", "format", "difficulty", "task_type", "domain", "instruction",
                      "milestones", "solution", "tests", "entrypoint", "grading")
FORBIDDEN_IMPORTS = {"socket", "urllib", "http", "requests", "httpx", "ftplib", "smtplib", "os", "sys",
                     "subprocess", "sqlite3", "pickle"}
NON_DETERMINISTIC_IMPORTS = {"time", "datetime", "random", "secrets", "uuid"}
FORBIDDEN_CALLS = ("open(", "eval(", "exec(", "__import__(", "compile(")
LICENSE_KEYWORDS = ("AI", "training", "evaluation", "modify", "redistribute")
INSTRUCTION_SYMBOLS = (
    "WINDOW_STATS_KEYS", "SESSION_STATS_KEYS", "PLAN_KEYS", "SHARD_ESTIMATE_KEYS",
    "AVG_DECIMALS", "DEFAULT_TARGET_UTILIZATION", "DEFAULT_HEADROOM",
    "DuplicatePlayer", "DuplicateSession", "UnknownSession",
    "RollingWindow", "TickBudget", "MatchQueue", "SessionPool",
    "def __init__(self, window_sec: float, capacity: int) -> None",
    "def add(self, value_ms: float, now: float) -> int",
    "def percentile(self, p: float, now: float) -> float",
    "def stats(self, now: float) -> dict[str, Any]",
    "def __init__(self, base_room_ms: float, per_player_ms: float, budget_ms: float) -> None",
    "def room_cost(self, players: int) -> float",
    "def plan(self, rooms: list[dict[str, Any]]) -> dict[str, Any]",
    "def __init__(self, room_size: int, base_window: int, window_step: int, step_sec: float, max_window: int) -> None",
    "def enqueue(self, player_id: str, mmr: int, now: float) -> None",
    "def window_for(self, joined_at: float, now: float) -> int",
    "def tick(self, now: float) -> list[list[str]]",
    "def waiting_count(self) -> int",
    "def __init__(self, max_sessions: int, idle_ttl_sec: float) -> None",
    "def connect(self, session_id: str, now: float) -> list[str]",
    "def touch(self, session_id: str, now: float) -> None",
    "def disconnect(self, session_id: str) -> bool",
    "def sweep(self, now: float) -> list[str]",
    "def estimate_game_shards(peak_players: int, players_per_room: int, room_base_ms: float, per_player_ms: float",
    "now - ts <= window_sec", "now - last_active >= idle_ttl_sec", "(-wait_ticks, room_id)",
    "abs(mmr - anchor_mmr) <= window", "min(max_window, base_window + window_step * steps)",
    "max(1, math.ceil(ratio))", "(peak_players + players_per_room - 1) // players_per_room",
    "max(1, math.floor(usable / room_cost))", "math.isfinite", "math.ceil", "math.floor",
    "NaN", "Inf", "ValueError", "bool", "None",
)
FIXTURE_LITERALS = (
    "p-alpha", "p-beta", "p-gamma", "p-delta", "p-epsilon", "p-zeta", "p-omega",
    "s-alpha", "s-beta", "s-gamma", "s-delta", "s-epsilon",
    "r-alpha", "r-beta", "r-gamma", "r-delta", "r-epsilon",
    "pl-1", "pl-2", "pl-3", "pl-4", "pl-5", "pl-6", "pl-7", "pl-8",
    "sess-1", "sess-2", "sess-3", "sess-4", "room-1", "room-2", "room-3", "room-4",
    "boom-17081",
)


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def main() -> int:
    errors: list[str] = []
    meta = yaml.safe_load((ROOT / "task.yaml").read_text(encoding="utf-8"))
    for key in REQUIRED_TASK_KEYS:
        if key not in meta:
            errors.append(f"task.yaml missing key: {key}")
    if meta.get("format") != "harbor":
        errors.append("format must be harbor")
    if str(meta.get("id")) != TASK_ID:
        errors.append(f"task.yaml id must be {TASK_ID}")
    for key in ("instruction", "milestones", "solution", "tests", "entrypoint"):
        if not (ROOT / str(meta.get(key, ""))).exists():
            errors.append(f"referenced file missing: {meta.get(key)}")
    if str(meta.get("grading", {}).get("min_kill_rate")) != "1.0":
        errors.append("task.yaml grading.min_kill_rate must be 1.0")
    bootstrap = os.environ.get("HARBOR_TELEMETRY_BOOTSTRAP") == "1"
    for rel in REQUIRED_FILES:
        if bootstrap and rel in ("docs/run-telemetry.jsonl", "docs/test-results.txt", "docs/mutation_report.json"):
            continue
        if not (ROOT / rel).exists():
            errors.append(f"required file missing: {rel}")
    instruction = (ROOT / "instruction.md").read_text(encoding="utf-8")
    if len(instruction) < 8000:
        errors.append("instruction.md shorter than 8000 chars")
    for sym in INSTRUCTION_SYMBOLS:
        if sym not in instruction:
            errors.append(f"instruction.md does not document {sym}")

    ms = json.loads((ROOT / "milestones.json").read_text(encoding="utf-8"))
    nodes = ms.get("milestones", [])
    ids = [n["id"] for n in nodes]
    if len(nodes) < 5:
        errors.append("fewer than 5 milestones")
    if len(set(ids)) != len(ids):
        errors.append("duplicate milestone ids")
    graph = {n["id"]: list(n.get("depends_on", [])) for n in nodes}
    for n in nodes:
        if not n.get("checkpoint"):
            errors.append(f"{n['id']} missing checkpoint")
        if not n.get("check"):
            errors.append(f"{n['id']} missing check command")
        for dep in graph[n["id"]]:
            if dep not in graph:
                errors.append(f"{n['id']} depends on unknown {dep}")
    derived_edges = {(dep, k) for k, deps in graph.items() for dep in deps}
    explicit = ms.get("edges")
    if not isinstance(explicit, list):
        errors.append("milestones.json missing explicit edges list")
    else:
        explicit_edges = {(e.get("from"), e.get("to")) for e in explicit}
        if explicit_edges != derived_edges:
            errors.append("milestones.json edges do not match depends_on")
    indeg = {k: len([d for d in v if d in graph]) for k, v in graph.items()}
    rev: dict[str, list[str]] = {k: [] for k in graph}
    for k, deps in graph.items():
        for d in deps:
            if d in rev:
                rev[d].append(k)
    queue = [k for k, v in indeg.items() if v == 0]
    seen = 0
    while queue:
        cur = queue.pop()
        seen += 1
        for nxt in rev[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)
    if seen != len(graph):
        errors.append("milestone DAG has a cycle")
    tele = ms.get("telemetry", {})
    fields = " ".join(tele.get("fields", [])).lower()
    for need in ("milestone_id", "timestamp", "started_at", "finished_at", "wait_ms", "token"):
        if need not in fields:
            errors.append(f"telemetry fields missing {need}")
    log_path = ROOT / str(tele.get("log_path", ""))
    if not log_path.exists():
        if not bootstrap:
            errors.append(f"telemetry log missing: {tele.get('log_path')}")
    else:
        rows = [json.loads(x) for x in log_path.read_text(encoding="utf-8").splitlines() if x.strip()]
        if not bootstrap and {r.get("milestone_id") for r in rows} != set(ids):
            errors.append("telemetry rows do not cover every milestone")
        for r in rows:
            for field in TELEMETRY_FIELDS:
                if field not in r:
                    errors.append(f"telemetry row {r.get('milestone_id')} missing {field}")
            for field in ("started_at", "finished_at", "timestamp"):
                try:
                    datetime.fromisoformat(str(r.get(field, "")).replace("Z", "+00:00"))
                except ValueError:
                    errors.append(f"telemetry row {r.get('milestone_id')} bad {field}")
            if not isinstance(r.get("exit_code"), int):
                errors.append(f"telemetry row {r.get('milestone_id')} missing exit_code")
            elif r["exit_code"] != 0:
                errors.append(f"telemetry row {r.get('milestone_id')} exit_code != 0")
    edges = sum(len([d for d in v if d in graph]) for v in graph.values())

    runner = ROOT / "scripts" / "run.sh"
    mode = os.stat(runner).st_mode & 0o777
    if mode != 0o755:
        errors.append(f"scripts/run.sh mode {oct(mode)} != 0o755")
    if not os.access(ROOT / "solution" / "solve.sh", os.X_OK):
        errors.append("solution/solve.sh not executable")

    sources = (ROOT / "docs" / "SOURCES.md").read_text(encoding="utf-8")
    for kw in ("AI 训练", "授权", "许可", "原创", "不含任何真实生产数据"):
        if kw not in sources:
            errors.append(f"SOURCES.md missing keyword: {kw}")
    lic = (ROOT / "LICENSE").read_text(encoding="utf-8").lower()
    for kw in LICENSE_KEYWORDS:
        if kw.lower() not in lic:
            errors.append(f"LICENSE missing keyword: {kw}")
    prov = (ROOT / "docs" / "PROVENANCE.md").read_text(encoding="utf-8")
    if TASK_ID not in prov or "原创" not in prov:
        errors.append("PROVENANCE.md missing task id or originality note")

    audit = json.loads((ROOT / "docs" / "audit_record.json").read_text(encoding="utf-8"))
    if str(audit.get("task_id")) != TASK_ID:
        errors.append("audit_record task_id mismatch")
    trial = audit.get("model_trial", {})
    if trial.get("status") != "completed" or trial.get("result") != "passed":
        errors.append("audit_record model_trial not completed/passed")
    if not (isinstance(trial.get("tokens_in"), int) and trial["tokens_in"] > 0):
        errors.append("audit_record model_trial tokens_in missing")
    if not (isinstance(trial.get("tokens_out"), int) and trial["tokens_out"] > 0):
        errors.append("audit_record model_trial tokens_out missing")
    anti = audit.get("anti_cheat", {})
    if anti.get("status") != "passed":
        errors.append("audit_record anti_cheat not passed")
    if len(anti.get("checks", [])) < 5:
        errors.append("audit_record anti_cheat needs >= 5 checks")
    for check in anti.get("checks", []):
        if check.get("result") != "pass":
            errors.append(f"anti_cheat check failed: {check.get('name')}")

    mut_path = ROOT / "docs" / "mutation_report.json"
    mut = None
    if mut_path.exists() and not bootstrap:
        mut = json.loads(mut_path.read_text(encoding="utf-8"))
        if str(mut.get("task_id")) != TASK_ID:
            errors.append("mutation report task_id mismatch")
        if mut.get("mutants", 0) < 18 or mut.get("killed") != mut.get("mutants"):
            errors.append("mutation report does not show all mutants killed (need >= 18)")
        if mut.get("kill_rate") != 1.0:
            errors.append("mutation kill_rate is not 1.0")
        if not str(mut.get("python", "")).startswith("3.12"):
            errors.append("mutation report python is not 3.12")
        if mut.get("invalid"):
            errors.append("mutation report has invalid mutants")
        for row in mut.get("results", []):
            if row.get("status") != "killed":
                errors.append(f"mutant not killed: {row.get('label')} ({row.get('status')})")
            if not row.get("failed_tests"):
                errors.append(f"mutant has no failing test recorded: {row.get('label')}")
            if not row.get("description"):
                errors.append(f"mutant has no description: {row.get('label')}")
    elif not bootstrap:
        errors.append("docs/mutation_report.json missing")

    sol_path = ROOT / "solution" / MODULE_REL
    sol_text = sol_path.read_text(encoding="utf-8")
    if _imports(sol_path) & FORBIDDEN_IMPORTS:
        errors.append("solution module imports a forbidden network/OS/DB module")
    if _imports(sol_path) & NON_DETERMINISTIC_IMPORTS:
        errors.append("solution module imports a clock/random module (must be deterministic)")
    if "tests" in sol_text or "HARBOR_WORKDIR" in sol_text:
        errors.append("solution module references tests/HARBOR_WORKDIR")
    for marker in FORBIDDEN_CALLS:
        if marker in sol_text:
            errors.append(f"solution module contains forbidden call: {marker}")
    for guard in ("isinstance(value, bool)", "math.isfinite", "math.ceil", "math.floor", "OrderedDict",
                  "move_to_end", "popitem(last=False)", "def _require_int", "def _require_number",
                  "def _require_identifier", "raise DuplicatePlayer(pid)", "raise DuplicateSession(sid)",
                  "raise UnknownSession(sid)", "except OverflowError as exc"):
        if guard not in sol_text:
            errors.append(f"solution module lacks required guard/mechanism: {guard}")
    for literal in FIXTURE_LITERALS:
        if literal in sol_text:
            errors.append(f"solution module contains fixture literal: {literal}")
    stub_path = ROOT / "starter" / MODULE_REL
    stub_text = stub_path.read_text(encoding="utf-8")
    if "NotImplementedError" not in stub_text:
        errors.append("starter stub does not raise NotImplementedError")
    if len(stub_text) > 600:
        errors.append("starter stub looks like a real implementation")

    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    if "scripts/run.sh" not in ci or "3.12" not in ci or "run_milestones.py" not in ci:
        errors.append("ci.yml must run scripts/run.sh and run_milestones.py on Python 3.12")

    req = (ROOT / "environment" / "requirements-dev.txt").read_text(encoding="utf-8").lower()
    for pkg in ("pytest", "ruff", "mypy", "pyyaml"):
        if pkg not in req:
            errors.append(f"requirements-dev.txt missing {pkg}")

    results_path = ROOT / "docs" / "test-results.txt"
    if results_path.exists() and not bootstrap:
        results_text = results_path.read_text(encoding="utf-8")
        if "ALL GATES PASSED" not in results_text:
            errors.append("docs/test-results.txt has no ALL GATES PASSED marker")
        if "/workspace" in results_text or "bounty-work" in results_text:
            errors.append("docs/test-results.txt contains an absolute workspace path")
        if "FAIL:" in results_text:
            errors.append("docs/test-results.txt contains FAIL:")
    elif not bootstrap:
        errors.append("docs/test-results.txt missing")

    if errors:
        print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps({
        "ok": True, "task_id": TASK_ID, "milestones": len(nodes), "dag_edges": edges,
        "acyclic": True, "telemetry_rows": len(ids),
        "mutants": (mut or {}).get("mutants", 0) if (mut_path.exists() and not bootstrap) else 0,
        "checks": ["task.yaml", "instruction.md", "milestones.json+edges", "telemetry",
                   "run.sh 100755", "SOURCES.md", "LICENSE", "PROVENANCE.md", "audit_record.json",
                   "mutation_report.json", "environment", "ci.yml", "starter-stub",
                   "deterministic-pure-memory", "bool/NaN guards", "lru-order", "nearest-rank",
                   "expiry-boundary", "overflow-guard"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
