"""Grading tests for Harbor task #17081 (游戏后端 · 性能与容量工程).

Behaviour, boundary, validation, isolation and end-to-end tests for app/game_tick_capacity.py
plus package-level checks for task.yaml, milestone DAG, telemetry, mutation report, audit
record, license/sources and the public API documentation in instruction.md.
"""
from __future__ import annotations

import ast
import importlib
import inspect
import json
import math
import os
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

TASK_ROOT = Path(__file__).resolve().parents[1]
WORKDIR = Path(os.environ.get("HARBOR_WORKDIR", TASK_ROOT / "solution")).resolve()
if str(WORKDIR) not in sys.path:
    sys.path.insert(0, str(WORKDIR))

gt: Any = importlib.import_module("app.game_tick_capacity")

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
PUBLIC_SYMBOLS = (
    # constants
    "WINDOW_STATS_KEYS", "SESSION_STATS_KEYS", "PLAN_KEYS", "SHARD_ESTIMATE_KEYS",
    "AVG_DECIMALS", "DEFAULT_TARGET_UTILIZATION", "DEFAULT_HEADROOM",
    # exceptions and classes
    "DuplicatePlayer", "DuplicateSession", "UnknownSession",
    "RollingWindow", "TickBudget", "MatchQueue", "SessionPool",
    # constructor and method signatures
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
    # fields and result keys
    "window_sec", "capacity", "base_room_ms", "per_player_ms", "budget_ms",
    "room_size", "base_window", "window_step", "step_sec", "max_window",
    "max_sessions", "idle_ttl_sec", "evicted_total",
    "scheduled", "deferred", "used_ms", "count", "avg", "p50", "p95", "p99", "active",
)
INSTRUCTION_PHRASES = (
    "Python 3.12", "HARBOR_WORKDIR", "HARBOR_WORKDIR=<submission>", "math.isfinite", "math.ceil",
    "math.floor", "IEEE-754", "NaN", "Inf", "bool", "None", "ValueError",
    "round(sum(values) / count, 2)", "now - ts <= window_sec", "now - last_active >= idle_ttl_sec",
    "(-wait_ticks, room_id)", "abs(mmr - anchor_mmr) <= window",
    "min(max_window, base_window + window_step * steps)",
    "max(1, math.ceil(ratio))", "(peak_players + players_per_room - 1) // players_per_room",
    "max(1, math.floor(usable / room_cost))", "usable = tick_budget_ms * target_utilization",
    "room_cost <= 0", "ruff", "mypy", "kill_rate 1.0",
)
FORBIDDEN_IMPORTS = {"socket", "urllib", "http", "requests", "httpx", "ftplib", "smtplib",
                     "os", "sys", "subprocess", "sqlite3", "pickle"}
NON_DETERMINISTIC_IMPORTS = {"time", "datetime", "random", "secrets", "uuid"}
FIXTURE_LITERALS = (
    "p-alpha", "p-beta", "p-gamma", "p-delta", "p-epsilon", "p-zeta", "p-omega",
    "s-alpha", "s-beta", "s-gamma", "s-delta", "s-epsilon",
    "r-alpha", "r-beta", "r-gamma", "r-delta", "r-epsilon",
    "pl-1", "pl-2", "pl-3", "pl-4", "pl-5", "pl-6", "pl-7", "pl-8",
    "sess-1", "sess-2", "sess-3", "sess-4", "room-1", "room-2", "room-3", "room-4",
    "boom-17081",
)
GATE_RUN = os.environ.get("HARBOR_GATE_RUN") == "1"
BOOTSTRAP = os.environ.get("HARBOR_TELEMETRY_BOOTSTRAP") == "1"
MUTATION_RUN = os.environ.get("HARBOR_MUTATION_RUN") == "1"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("network is disabled for this Harbor task")

    monkeypatch.setattr(socket, "socket", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def _defaults(fn: Any) -> dict[str, Any]:
    return {name: p.default for name, p in inspect.signature(fn).parameters.items()
            if p.default is not inspect.Parameter.empty}


# -- package-level checks (AC1 / AC3 / AC4 / AC5 / AC6) ----------------------
def test_task_yaml_and_layout() -> None:
    if MUTATION_RUN:
        return
    meta = yaml.safe_load((TASK_ROOT / "task.yaml").read_text(encoding="utf-8"))
    assert meta["format"] == "harbor"
    assert str(meta["id"]) == "17081"
    assert meta["difficulty"] == "expert"
    assert str(meta["grading"]["min_kill_rate"]) == "1.0"
    assert meta["grading"]["reference_must_pass"] is True
    assert meta["grading"]["empty_must_fail"] is True
    for rel in REQUIRED_FILES:
        if (GATE_RUN or BOOTSTRAP) and rel in ("docs/test-results.txt", "docs/mutation_report.json",
                                               "docs/run-telemetry.jsonl"):
            continue
        assert (TASK_ROOT / rel).exists(), rel
    assert (os.stat(TASK_ROOT / "scripts" / "run.sh").st_mode & 0o777) == 0o755
    assert os.access(TASK_ROOT / "solution" / "solve.sh", os.X_OK)
    assert len((TASK_ROOT / "instruction.md").read_text(encoding="utf-8")) >= 300
    assert (TASK_ROOT / "environment" / "README.md").read_text(encoding="utf-8").strip()


def test_milestones_dag() -> None:
    if MUTATION_RUN:
        return
    ms = json.loads((TASK_ROOT / "milestones.json").read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in ms["milestones"]}
    assert len(nodes) >= 5
    assert {"M1", "M6"} <= set(nodes)
    for node in nodes.values():
        assert node["checkpoint"] and node["check"]
        assert all(dep in nodes for dep in node["depends_on"])
    derived_edges = {(dep, k) for k, v in nodes.items() for dep in v["depends_on"]}
    explicit_edges = {(e["from"], e["to"]) for e in ms["edges"]}
    assert explicit_edges == derived_edges, "edges must match depends_on"
    indeg = {k: len(v["depends_on"]) for k, v in nodes.items()}
    children: dict[str, list[str]] = {k: [] for k in nodes}
    for k, v in nodes.items():
        for dep in v["depends_on"]:
            children[dep].append(k)
    stack = [k for k, d in indeg.items() if d == 0]
    visited = 0
    while stack:
        cur = stack.pop()
        visited += 1
        for nxt in children[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                stack.append(nxt)
    assert visited == len(nodes)
    fields = " ".join(ms["telemetry"]["fields"]).lower()
    for need in ("milestone_id", "timestamp", "started_at", "finished_at", "wait_ms", "token"):
        assert need in fields, need
    assert ms["telemetry"]["log_path"] == "docs/run-telemetry.jsonl"


def test_telemetry_records() -> None:
    if MUTATION_RUN:
        return
    ms = json.loads((TASK_ROOT / "milestones.json").read_text(encoding="utf-8"))
    telemetry_path = TASK_ROOT / "docs" / "run-telemetry.jsonl"
    if (GATE_RUN or BOOTSTRAP) and not telemetry_path.exists():
        return
    lines = [json.loads(line) for line in telemetry_path.read_text(encoding="utf-8").splitlines()
             if line.strip()]
    ids = {m["id"] for m in ms["milestones"]}
    if not GATE_RUN and not BOOTSTRAP:
        assert len(lines) == len(ids)
        assert {row["milestone_id"] for row in lines} == ids
    for row in lines:
        for field in TELEMETRY_FIELDS:
            assert field in row, field
        for field in ("tokens_in", "tokens_out", "agent_turns"):
            assert isinstance(row[field], int) and row[field] >= 0
        assert isinstance(row["wait_ms"], int) and row["wait_ms"] >= 0
        assert datetime.fromisoformat(str(row["started_at"]).replace("Z", "+00:00"))
        assert datetime.fromisoformat(str(row["finished_at"]).replace("Z", "+00:00"))
        assert datetime.fromisoformat(str(row["timestamp"]).replace("Z", "+00:00"))
        assert isinstance(row.get("exit_code"), int)


def test_mutation_report() -> None:
    if MUTATION_RUN:
        return
    report = json.loads((TASK_ROOT / "docs" / "mutation_report.json").read_text(encoding="utf-8"))
    assert report["task_id"] == "17081"
    assert report["mutants"] >= 18
    assert report["killed"] == report["mutants"] and report["kill_rate"] == 1.0
    assert all(r["status"] == "killed" for r in report["results"])
    assert len({r["label"] for r in report["results"]}) == report["mutants"]
    assert all(r.get("description") and r.get("module") for r in report["results"])
    assert all(r.get("failed_tests") for r in report["results"])
    assert report.get("python", "").startswith("3.12")
    assert report.get("invalid") == []


def test_audit_record_schema() -> None:
    if MUTATION_RUN:
        return
    audit = json.loads((TASK_ROOT / "docs" / "audit_record.json").read_text(encoding="utf-8"))
    assert audit["task_id"] == "17081"
    trial = audit["model_trial"]
    assert trial["status"] == "completed"
    assert trial["result"] == "passed"
    assert trial["run_at"]
    assert trial["duration_sec"] > 0
    assert trial["tokens_in"] > 0 and trial["tokens_out"] > 0
    assert "passed" in trial["pytest"]
    assert trial.get("notes")
    anti = audit["anti_cheat"]
    assert anti["status"] == "passed"
    assert len(anti["checks"]) >= 5
    assert all(c["result"] == "pass" and c["method"] for c in anti["checks"])


def test_sources_license() -> None:
    if MUTATION_RUN:
        return
    text = (TASK_ROOT / "docs" / "SOURCES.md").read_text(encoding="utf-8")
    for kw in ("原创", "AI 训练", "授权", "许可", "不含任何真实生产数据"):
        assert kw in text, kw
    lic = (TASK_ROOT / "LICENSE").read_text(encoding="utf-8")
    for kw in ("AI", "training", "evaluation", "modify", "redistribute"):
        assert kw.lower() in lic.lower(), kw
    prov = (TASK_ROOT / "docs" / "PROVENANCE.md").read_text(encoding="utf-8")
    assert "17081" in prov and "原创" in prov


def test_instruction_documents_public_api() -> None:
    if MUTATION_RUN:
        return
    text = (TASK_ROOT / "instruction.md").read_text(encoding="utf-8")
    assert len(text) >= 8000
    for sym in PUBLIC_SYMBOLS:
        assert sym in text, sym
    for phrase in INSTRUCTION_PHRASES:
        assert phrase in text, phrase


def test_environment_manifest() -> None:
    if MUTATION_RUN:
        return
    readme = (TASK_ROOT / "environment" / "README.md").read_text(encoding="utf-8")
    req = (TASK_ROOT / "environment" / "requirements-dev.txt").read_text(encoding="utf-8")
    for kw in ("3.12", "无网络", "no network"):
        assert kw in readme, kw
    for pkg in ("pytest", "ruff", "mypy", "PyYAML"):
        assert pkg.lower() in req.lower(), pkg
    ci = (TASK_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "scripts/run.sh" in ci and "3.12" in ci and "run_milestones.py" in ci


def test_environment_self_check() -> None:
    if MUTATION_RUN:
        return
    proc = subprocess.run([sys.executable, "environment/check_env.py"], cwd=TASK_ROOT,
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    info = json.loads(proc.stdout.strip().splitlines()[-1])
    assert info["ok"] is True
    assert info["python"].startswith("3.12")


def test_readme_documents_delivery() -> None:
    if MUTATION_RUN:
        return
    readme = (TASK_ROOT / "README.md").read_text(encoding="utf-8")
    assert "17081" in readme
    for n in range(1, 7):
        assert f"| {n} |" in readme, f"AC row {n} missing"
    assert "ALL GATES PASSED" in readme


def test_docs_provenance_dag_audit() -> None:
    if MUTATION_RUN:
        return
    dag = (TASK_ROOT / "docs" / "dag.md").read_text(encoding="utf-8")
    assert "```mermaid" in dag
    for mid in ("M1", "M2", "M3", "M4", "M5", "M6"):
        assert mid in dag, mid
    audit_md = (TASK_ROOT / "docs" / "anti-cheat-audit.md").read_text(encoding="utf-8")
    assert "passed" in audit_md
    trial_md = (TASK_ROOT / "docs" / "model-trial.md").read_text(encoding="utf-8")
    assert "17081" in trial_md and "passed" in trial_md


def test_no_network_dependencies() -> None:
    modules = [p for p in (WORKDIR / "app").glob("*.py") if p.name != "__init__.py"]
    assert len(modules) >= 1
    for mod in modules:
        imports = _imports(mod)
        assert not imports & FORBIDDEN_IMPORTS, mod.name
        assert not imports & NON_DETERMINISTIC_IMPORTS, mod.name
        text = mod.read_text(encoding="utf-8")
        assert "tests" not in text, mod.name
        assert "HARBOR_WORKDIR" not in text, mod.name


def test_starter_is_stub() -> None:
    stub = (TASK_ROOT / "starter" / "app" / "game_tick_capacity.py").read_text(encoding="utf-8")
    assert "NotImplementedError" in stub and len(stub) < 300
    for sym in ("class RollingWindow", "class TickBudget", "class MatchQueue", "class SessionPool",
                "def estimate_game_shards", "DuplicatePlayer"):
        assert sym not in stub


def test_test_results_artifact() -> None:
    if GATE_RUN or BOOTSTRAP or MUTATION_RUN:
        return
    text = (TASK_ROOT / "docs" / "test-results.txt").read_text(encoding="utf-8")
    assert "ALL GATES PASSED" in text
    assert "passed" in text
    assert "/workspace" not in text and "bounty-work" not in text
    assert "FAIL:" not in text


def test_reference_module_safety() -> None:
    if MUTATION_RUN:
        return
    path = TASK_ROOT / "solution" / "app" / "game_tick_capacity.py"
    text = path.read_text(encoding="utf-8")
    for literal in FIXTURE_LITERALS:
        assert literal not in text, literal
    for marker in ("ghp_", "github_pat_", "AKIA", "-----BEGIN", "PRIVATE KEY"):
        assert marker not in text, marker
    for guard in ("isinstance(value, bool)", "math.isfinite", "math.ceil", "math.floor",
                  "OrderedDict", "move_to_end", "popitem(last=False)", "def _require_int",
                  "def _require_number", "def _require_identifier", "raise DuplicatePlayer(pid)",
                  "raise DuplicateSession(sid)", "raise UnknownSession(sid)", "except OverflowError as exc"):
        assert guard in text, guard


# -- constants, exceptions, signatures, attributes ---------------------------
def test_public_constants_and_exceptions() -> None:
    assert gt.WINDOW_STATS_KEYS == ("count", "avg", "p50", "p95", "p99")
    assert gt.SESSION_STATS_KEYS == ("active", "capacity", "evicted_total")
    assert gt.PLAN_KEYS == ("scheduled", "deferred", "used_ms")
    assert gt.SHARD_ESTIMATE_KEYS == ("rooms_needed", "rooms_per_shard", "shards")
    assert gt.AVG_DECIMALS == 2
    assert gt.DEFAULT_TARGET_UTILIZATION == 0.8
    assert gt.DEFAULT_HEADROOM == 1.2
    for exc in (gt.DuplicatePlayer, gt.DuplicateSession, gt.UnknownSession):
        assert issubclass(exc, Exception)
        assert not issubclass(exc, ValueError)
    assert gt.DuplicatePlayer("x").args == ("x",)
    assert gt.DuplicateSession("y").args == ("y",)
    assert gt.UnknownSession("z").args == ("z",)


def test_public_signatures_and_attributes() -> None:
    assert list(inspect.signature(gt.RollingWindow.__init__).parameters) == ["self", "window_sec", "capacity"]
    assert _defaults(gt.RollingWindow.__init__) == {}
    assert list(inspect.signature(gt.RollingWindow.add).parameters) == ["self", "value_ms", "now"]
    assert list(inspect.signature(gt.RollingWindow.percentile).parameters) == ["self", "p", "now"]
    assert list(inspect.signature(gt.RollingWindow.stats).parameters) == ["self", "now"]
    assert list(inspect.signature(gt.TickBudget.__init__).parameters) == [
        "self", "base_room_ms", "per_player_ms", "budget_ms"]
    assert list(inspect.signature(gt.TickBudget.room_cost).parameters) == ["self", "players"]
    assert list(inspect.signature(gt.TickBudget.plan).parameters) == ["self", "rooms"]
    assert list(inspect.signature(gt.MatchQueue.__init__).parameters) == [
        "self", "room_size", "base_window", "window_step", "step_sec", "max_window"]
    assert list(inspect.signature(gt.MatchQueue.enqueue).parameters) == ["self", "player_id", "mmr", "now"]
    assert list(inspect.signature(gt.MatchQueue.window_for).parameters) == ["self", "joined_at", "now"]
    assert list(inspect.signature(gt.MatchQueue.tick).parameters) == ["self", "now"]
    assert list(inspect.signature(gt.MatchQueue.waiting_count).parameters) == ["self"]
    assert list(inspect.signature(gt.SessionPool.__init__).parameters) == ["self", "max_sessions", "idle_ttl_sec"]
    assert list(inspect.signature(gt.SessionPool.connect).parameters) == ["self", "session_id", "now"]
    assert list(inspect.signature(gt.SessionPool.touch).parameters) == ["self", "session_id", "now"]
    assert list(inspect.signature(gt.SessionPool.disconnect).parameters) == ["self", "session_id"]
    assert list(inspect.signature(gt.SessionPool.sweep).parameters) == ["self", "now"]
    assert list(inspect.signature(gt.SessionPool.stats).parameters) == ["self", "now"]
    assert list(inspect.signature(gt.estimate_game_shards).parameters) == [
        "peak_players", "players_per_room", "room_base_ms", "per_player_ms", "tick_budget_ms",
        "target_utilization", "headroom"]
    assert _defaults(gt.estimate_game_shards) == {"target_utilization": 0.8, "headroom": 1.2}

    win = gt.RollingWindow(5, 2)
    assert win.window_sec == 5.0 and isinstance(win.window_sec, float)
    assert win.capacity == 2 and isinstance(win.capacity, int)
    tb = gt.TickBudget(1, 0.5, 10)
    assert (tb.base_room_ms, tb.per_player_ms, tb.budget_ms) == (1.0, 0.5, 10.0)
    assert all(isinstance(x, float) for x in (tb.base_room_ms, tb.per_player_ms, tb.budget_ms))
    mq = gt.MatchQueue(2, 10, 5, 10, 100)
    assert (mq.room_size, mq.base_window, mq.window_step, mq.max_window) == (2, 10, 5, 100)
    assert mq.step_sec == 10.0 and isinstance(mq.step_sec, float)
    pool = gt.SessionPool(2, 30)
    assert pool.max_sessions == 2 and pool.idle_ttl_sec == 30.0
    assert isinstance(pool.idle_ttl_sec, float)
    assert pool.evicted_total == 0 and isinstance(pool.evicted_total, int)


# -- RollingWindow -----------------------------------------------------------
def test_rolling_window_constructor_validation() -> None:
    for bad_window in (0, 0.0, -1, -0.5, True, False, float("nan"), float("inf"), float("-inf"), "5", None):
        with pytest.raises(ValueError):
            gt.RollingWindow(bad_window, 10)
    for bad_capacity in (0, -1, True, False, 1.0, 2.5, "2", None):
        with pytest.raises(ValueError):
            gt.RollingWindow(10, bad_capacity)
    win = gt.RollingWindow(10, 0 + 1)
    assert win.window_sec == 10.0 and win.capacity == 1
    assert win.stats(0.0) == {"count": 0, "avg": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0}


def test_rolling_window_boundary_and_percentiles() -> None:
    win = gt.RollingWindow(60, 10)
    assert win.stats(0.0)["count"] == 0
    assert win.percentile(95, 0.0) == 0.0
    for i, val in enumerate([10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0]):
        assert win.add(val, float(i)) == i + 1
    st = win.stats(9.0)
    assert st["count"] == 10
    assert st["p50"] == 50.0   # rank ceil(0.5*10)=5 -> index 4
    assert st["p95"] == 100.0  # rank ceil(9.5)=10 -> index 9
    assert st["p99"] == 100.0
    assert st["avg"] == 55.0
    # sample at ts=0 stays while now-ts <= 60 (inclusive boundary)
    assert win.stats(60.0)["count"] == 10
    assert win.stats(60.0001)["count"] == 9
    assert win.percentile(100, 60.0001) == 100.0
    # zero sample value is allowed and fills the last free slot
    assert win.add(0.0, 9.0) == 10
    after = win.stats(9.0)
    assert after["count"] == 10
    assert after["avg"] == 54.0
    assert after["p50"] == 50.0
    assert after["p99"] == 100.0


def test_rolling_window_percentile_rank_and_empty() -> None:
    win = gt.RollingWindow(10, 100)
    assert win.percentile(1, 0.0) == 0.0
    assert win.percentile(100, 0.0) == 0.0
    for bad_p in (0, 0.0, -1, 100.0001, float("nan"), float("inf"), float("-inf"), True, False, "50", None):
        with pytest.raises(ValueError):
            win.percentile(bad_p, 0.0)
    for bad_now in (float("nan"), float("inf"), float("-inf"), True, False, "0", None):
        with pytest.raises(ValueError):
            win.percentile(50, bad_now)
    win.add(7.5, 0.0)
    assert win.percentile(0.001, 0.0) == 7.5
    assert win.percentile(100, 0.0) == 7.5
    win2 = gt.RollingWindow(10, 100)
    for i, val in enumerate([5.0, 1.0, 4.0, 2.0, 3.0]):
        win2.add(val, float(i))
    # sorted values [1, 2, 3, 4, 5], n = 5
    assert win2.percentile(1, 4.0) == 1.0
    assert win2.percentile(25, 4.0) == 2.0   # ceil(1.25) = 2
    assert win2.percentile(50, 4.0) == 3.0   # ceil(2.5) = 3
    assert win2.percentile(75, 4.0) == 4.0   # ceil(3.75) = 4
    assert win2.percentile(100, 4.0) == 5.0


def test_rolling_window_capacity_drops_oldest() -> None:
    small = gt.RollingWindow(10, 3)
    assert small.add(1.0, 0.0) == 1
    assert small.add(2.0, 1.0) == 2
    assert small.add(3.0, 2.0) == 3
    assert small.add(4.0, 3.0) == 3
    assert small.stats(3.0)["avg"] == 3.0
    assert small.percentile(50, 3.0) == 3.0
    assert small.percentile(100, 3.0) == 4.0
    # dropping follows insertion order even when timestamps are out of order
    ooo = gt.RollingWindow(100, 2)
    ooo.add(9.0, 50.0)
    ooo.add(1.0, 10.0)
    ooo.add(5.0, 10.0)
    assert ooo.percentile(50, 50.0) == 1.0
    assert ooo.percentile(100, 50.0) == 5.0
    one = gt.RollingWindow(10, 1)
    one.add(1.0, 0.0)
    one.add(2.0, 1.0)
    assert one.stats(1.0)["count"] == 1
    assert one.percentile(100, 1.0) == 2.0


def test_rolling_window_stats_keys_rounding_and_copy() -> None:
    win = gt.RollingWindow(10, 10)
    empty = win.stats(0.0)
    assert tuple(empty.keys()) == gt.WINDOW_STATS_KEYS
    win.add(1.0, 0.0)
    win.add(2.0, 0.0)
    win.add(2.0, 0.0)
    st = win.stats(0.0)
    assert st["count"] == 3
    assert st["avg"] == 1.67
    assert st["p50"] == 2.0
    assert st["p95"] == 2.0
    assert st["p99"] == 2.0
    st["count"] = 999
    st["avg"] = 0.0
    again = win.stats(0.0)
    assert again["count"] == 3 and again["avg"] == 1.67
    win2 = gt.RollingWindow(10, 10)
    win2.add(10.0, 0.0)
    win2.add(20.0, 0.0)
    assert win2.stats(0.0)["avg"] == 15.0
    assert isinstance(win2.stats(0.0)["avg"], float)
    win3 = gt.RollingWindow(10, 10)
    win3.add(1.0, 0.0)
    win3.add(2.0, 0.0)
    assert win3.stats(0.0)["avg"] == 1.5


def test_rolling_window_validation_no_side_effects() -> None:
    win = gt.RollingWindow(10, 5)
    win.add(3.0, 0.0)
    snap = win.stats(0.0)
    for bad_value in (-0.1, -1, float("nan"), float("inf"), float("-inf"), True, False, "1", None):
        with pytest.raises(ValueError):
            win.add(bad_value, 0.0)
    for bad_now in (float("nan"), float("inf"), float("-inf"), True, False, "0", None):
        with pytest.raises(ValueError):
            win.add(1.0, bad_now)
    for bad_now in (float("nan"), float("inf"), float("-inf"), True, False, "0", None):
        with pytest.raises(ValueError):
            win.stats(bad_now)
    for bad_p in (0, -1, 101, float("nan"), True):
        with pytest.raises(ValueError):
            win.percentile(bad_p, 0.0)
    assert win.stats(0.0) == snap
    assert win.stats(0.0)["count"] == 1


def test_rolling_window_negative_now_and_out_of_order() -> None:
    win = gt.RollingWindow(2.0, 10)
    win.add(1.0, -10.0)
    win.add(2.0, -8.0)
    assert win.stats(-8.0)["count"] == 2
    assert win.stats(-7.999)["count"] == 1
    win.add(4.0, 100.0)
    assert win.stats(100.0)["count"] == 1
    win.add(5.0, 50.0)
    assert win.stats(50.0)["count"] == 2
    assert win.stats(100.0)["count"] == 1
    # non-finite sample sum is rejected instead of returning inf
    big = gt.RollingWindow(10.0, 5)
    big.add(1e308, 0.0)
    big.add(1e308, 0.0)
    with pytest.raises(ValueError):
        big.stats(0.0)
    assert big.percentile(100, 0.0) == 1e308


def test_rolling_window_instances_isolated() -> None:
    a = gt.RollingWindow(10, 2)
    b = gt.RollingWindow(10, 2)
    a.add(1.0, 0.0)
    a.add(2.0, 1.0)
    a.add(3.0, 2.0)
    assert a.stats(2.0)["count"] == 2
    assert b.stats(2.0)["count"] == 0
    b.add(9.0, 0.0)
    assert a.percentile(100, 2.0) == 3.0
    assert b.percentile(100, 2.0) == 9.0


# -- TickBudget --------------------------------------------------------------
def test_tick_budget_constructor_validation() -> None:
    for bad_base in (-0.1, -1, float("nan"), float("inf"), float("-inf"), True, False, "1", None):
        with pytest.raises(ValueError):
            gt.TickBudget(bad_base, 0.5, 10)
    for bad_per in (-0.1, -1, float("nan"), float("inf"), True, "0.5", None):
        with pytest.raises(ValueError):
            gt.TickBudget(2.0, bad_per, 10)
    for bad_budget in (0, 0.0, -1, float("nan"), float("inf"), float("-inf"), True, False, "10", None):
        with pytest.raises(ValueError):
            gt.TickBudget(2.0, 0.5, bad_budget)
    tb = gt.TickBudget(2, 0.5, 10)
    assert tb.base_room_ms == 2.0 and isinstance(tb.base_room_ms, float)
    assert tb.per_player_ms == 0.5 and tb.budget_ms == 10.0
    zero_base = gt.TickBudget(0, 1.0, 5.0)
    assert zero_base.room_cost(1) == 1.0
    zero_per = gt.TickBudget(1.0, 0, 5.0)
    assert zero_per.room_cost(3) == 1.0


def test_tick_budget_room_cost() -> None:
    tb = gt.TickBudget(2.0, 0.5, 10.0)
    assert tb.room_cost(4) == 4.0
    assert tb.room_cost(1) == 2.5
    assert tb.room_cost(3) == 3.5
    assert isinstance(tb.room_cost(4), float)
    for bad in (0, -1, True, False, 1.0, 2.5, "4", None):
        with pytest.raises(ValueError):
            tb.room_cost(bad)
    huge = gt.TickBudget(1e308, 1e308, 1.0)
    with pytest.raises(ValueError):
        huge.room_cost(2)
    with pytest.raises(ValueError):
        huge.room_cost(10**400)


def test_tick_budget_plan_exact_fit_and_priority() -> None:
    tb = gt.TickBudget(2.0, 0.5, 10.0)
    rooms = [
        {"room_id": "r-alpha", "players": 4, "wait_ticks": 3},
        {"room_id": "r-beta", "players": 4, "wait_ticks": 5},
        {"room_id": "r-gamma", "players": 4, "wait_ticks": 1},
        {"room_id": "r-delta", "players": 4, "wait_ticks": 5},
    ]
    result = tb.plan(rooms)
    assert tuple(result.keys()) == gt.PLAN_KEYS
    assert result["scheduled"] == ["r-beta", "r-delta"]
    assert result["deferred"] == ["r-alpha", "r-gamma"]
    assert result["used_ms"] == 8.0
    exact = gt.TickBudget(2.0, 0.5, 8.0)
    res_exact = exact.plan(rooms)
    assert res_exact["scheduled"] == ["r-beta", "r-delta"]
    assert res_exact["deferred"] == ["r-alpha", "r-gamma"]
    assert res_exact["used_ms"] == 8.0
    tight = gt.TickBudget(4.0, 0.5, 4.5)
    res_tight = tight.plan([{"room_id": "room-1", "players": 1, "wait_ticks": 0}])
    assert res_tight == {"scheduled": ["room-1"], "deferred": [], "used_ms": 4.5}


def test_tick_budget_plan_validation() -> None:
    tb = gt.TickBudget(2.0, 0.5, 10.0)
    generator = (room for room in [{"room_id": "room-1", "players": 1}])
    for bad_rooms in ({"room-1": {"players": 1}}, "room-1", {1, 2}, None, 42, generator):
        with pytest.raises(ValueError):
            tb.plan(bad_rooms)
    for bad_item in ("room", 3, None, ["room-1", 1]):
        with pytest.raises(ValueError):
            tb.plan([bad_item])
    for bad_id in ({"players": 1}, {"room_id": "", "players": 1}, {"room_id": "   ", "players": 1},
                   {"room_id": None, "players": 1}, {"room_id": 5, "players": 1},
                   {"room_id": b"r", "players": 1}):
        with pytest.raises(ValueError):
            tb.plan([bad_id])
    for bad_room in ({"room_id": "room-1"}, {"room_id": "room-1", "players": 0},
                     {"room_id": "room-1", "players": -1}, {"room_id": "room-1", "players": True},
                     {"room_id": "room-1", "players": 1.0}, {"room_id": "room-1", "players": "1"},
                     {"room_id": "room-1", "players": None}):
        with pytest.raises(ValueError):
            tb.plan([bad_room])
    for bad_wait in (-1, True, False, 1.0, "0", None):
        with pytest.raises(ValueError):
            tb.plan([{"room_id": "room-1", "players": 1, "wait_ticks": bad_wait}])
    with pytest.raises(ValueError):
        tb.plan([{"room_id": "room-1", "players": 1}, {"room_id": "room-2", "players": 0}])


def test_tick_budget_plan_defaults_stability_and_purity() -> None:
    tb = gt.TickBudget(1.0, 1.0, 4.0)
    rooms = [
        {"room_id": "r-alpha", "players": 1},                 # wait default 0, cost 2.0
        {"room_id": "r-alpha", "players": 2},                 # wait 0, cost 3.0
        {"room_id": "r-beta", "players": 1, "wait_ticks": 1},  # cost 2.0, waits first
    ]
    snapshot = json.loads(json.dumps(rooms))
    res = tb.plan(rooms)
    assert res["scheduled"] == ["r-beta", "r-alpha"]
    assert res["deferred"] == ["r-alpha"]
    assert res["used_ms"] == 4.0
    assert rooms == snapshot
    res_extra = tb.plan([{"room_id": "room-1", "players": 1, "extra": "ignored", "wait_ticks": 0}])
    assert res_extra == {"scheduled": ["room-1"], "deferred": [], "used_ms": 2.0}
    assert tb.plan([]) == {"scheduled": [], "deferred": [], "used_ms": 0.0}
    assert tb.plan(()) == {"scheduled": [], "deferred": [], "used_ms": 0.0}
    # equal wait_ticks tie-break by room_id lexicographic order (budget fits only one room)
    tie = gt.TickBudget(1.0, 1.0, 3.0)
    tie_res = tie.plan([
        {"room_id": "r-beta", "players": 1, "wait_ticks": 0},
        {"room_id": "r-alpha", "players": 1, "wait_ticks": 0},
    ])
    assert tie_res == {"scheduled": ["r-alpha"], "deferred": ["r-beta"], "used_ms": 2.0}


def test_tick_budget_plan_greedy_skips_oversized() -> None:
    tb = gt.TickBudget(2.0, 1.0, 5.0)
    rooms = [
        {"room_id": "r-old", "players": 4, "wait_ticks": 9},   # cost 6.0 > 5.0 deferred
        {"room_id": "r-mid", "players": 1, "wait_ticks": 5},   # cost 3.0 scheduled -> remaining 2.0
        {"room_id": "r-new", "players": 1, "wait_ticks": 1},   # cost 3.0 > 2.0 deferred
    ]
    res = tb.plan(rooms)
    assert res["scheduled"] == ["r-mid"]
    assert res["deferred"] == ["r-old", "r-new"]
    assert res["used_ms"] == 3.0
    all_deferred = gt.TickBudget(2.0, 1.0, 1.0).plan([{"room_id": "room-1", "players": 1}])
    assert all_deferred == {"scheduled": [], "deferred": ["room-1"], "used_ms": 0.0}


# -- MatchQueue --------------------------------------------------------------
def test_match_queue_constructor_validation() -> None:
    for bad_size in (0, 1, -1, True, False, 2.0, "2", None):
        with pytest.raises(ValueError):
            gt.MatchQueue(bad_size, 10, 5, 10.0, 100)
    for bad_base in (-1, True, 1.0, "1", None):
        with pytest.raises(ValueError):
            gt.MatchQueue(2, bad_base, 5, 10.0, 100)
    for bad_step in (-1, True, 1.0, "1", None):
        with pytest.raises(ValueError):
            gt.MatchQueue(2, 10, bad_step, 10.0, 100)
    for bad_max in (-1, True, 1.0, "1", None):
        with pytest.raises(ValueError):
            gt.MatchQueue(2, 10, 5, 10.0, bad_max)
    with pytest.raises(ValueError):
        gt.MatchQueue(2, 10, 5, 10.0, 9)
    for bad_sec in (0, 0.0, -1, float("nan"), float("inf"), float("-inf"), True, False, "10", None):
        with pytest.raises(ValueError):
            gt.MatchQueue(2, 10, 5, bad_sec, 100)
    mq = gt.MatchQueue(2, 10, 5, 10, 100)
    assert mq.room_size == 2 and mq.base_window == 10 and mq.window_step == 5 and mq.max_window == 100
    assert mq.step_sec == 10.0 and isinstance(mq.step_sec, float)
    assert mq.waiting_count() == 0
    equal = gt.MatchQueue(2, 10, 0, 1.0, 10)
    assert equal.window_for(0.0, 100.0) == 10


def test_match_queue_window_growth_and_cap() -> None:
    mq = gt.MatchQueue(room_size=2, base_window=50, window_step=50, step_sec=10.0, max_window=150)
    assert mq.window_for(0.0, 0.0) == 50
    assert mq.window_for(0.0, 9.999) == 50
    assert mq.window_for(0.0, 10.0) == 100
    assert mq.window_for(0.0, 19.999) == 100
    assert mq.window_for(0.0, 20.0) == 150
    assert mq.window_for(0.0, 1000.0) == 150
    assert mq.window_for(5.0, 5.0) == 50
    assert mq.window_for(5.0, 4.0) == 50
    assert mq.window_for(5.0, -25.0) == 50
    for bad in (float("nan"), float("inf"), float("-inf"), True, False, "0", None):
        with pytest.raises(ValueError):
            mq.window_for(bad, 0.0)
        with pytest.raises(ValueError):
            mq.window_for(0.0, bad)
    with pytest.raises(ValueError):
        mq.window_for(-1e308, 1e308)
    tiny_step = gt.MatchQueue(2, 0, 1, 1e-308, 10)
    with pytest.raises(ValueError):
        tiny_step.window_for(0.0, 100.0)


def test_match_queue_enqueue_validation_and_duplicate() -> None:
    mq = gt.MatchQueue(2, 10, 5, 10.0, 100)
    for bad_pid in ("", "   ", None, 1, b"p", ["p"]):
        with pytest.raises(ValueError):
            mq.enqueue(bad_pid, 1000, 0.0)
    for bad_mmr in (1.0, 2.5, True, False, "1000", None):
        with pytest.raises(ValueError):
            mq.enqueue("pl-1", bad_mmr, 0.0)
    for bad_now in (float("nan"), float("inf"), float("-inf"), True, "0", None):
        with pytest.raises(ValueError):
            mq.enqueue("pl-1", 1000, bad_now)
    assert mq.waiting_count() == 0
    mq.enqueue("pl-1", -1500, 0.0)
    mq.enqueue("pl-2", -1490, 1.0)
    assert mq.waiting_count() == 2
    with pytest.raises(gt.DuplicatePlayer) as excinfo:
        mq.enqueue("pl-1", 9999, 5.0)
    assert excinfo.value.args == ("pl-1",)
    with pytest.raises(ValueError):
        mq.enqueue("pl-1", True, 5.0)
    assert mq.waiting_count() == 2
    # original entry (mmr -1500, joined 0.0) is unchanged -> diff 10 == window 10 matches
    assert mq.tick(1.0) == [["pl-1", "pl-2"]]
    assert mq.waiting_count() == 0


def test_match_queue_anchor_and_closest_mmr() -> None:
    mq = gt.MatchQueue(2, 100, 0, 10.0, 100)
    mq.enqueue("p-alpha", 1000, 0.0)
    mq.enqueue("p-beta", 1050, 1.0)
    mq.enqueue("p-gamma", 1010, 2.0)
    assert mq.tick(5.0) == [["p-alpha", "p-gamma"]]
    assert mq.tick(5.0) == []
    assert mq.waiting_count() == 1
    # equidistant candidates -> lower mmr wins
    mq3 = gt.MatchQueue(2, 100, 0, 10.0, 100)
    mq3.enqueue("p-alpha", 1000, 0.0)
    mq3.enqueue("p-zeta", 900, 1.0)
    mq3.enqueue("p-beta", 1100, 1.0)
    assert mq3.tick(2.0) == [["p-alpha", "p-zeta"]]
    # same distance and same mmr -> player_id ascending
    mq4 = gt.MatchQueue(2, 100, 0, 10.0, 100)
    mq4.enqueue("p-omega", 1000, 0.0)
    mq4.enqueue("p-delta", 1050, 1.0)
    mq4.enqueue("p-beta", 1050, 1.0)
    assert mq4.tick(2.0) == [["p-beta", "p-omega"]]


def test_match_queue_room_size_three_and_members_sorted() -> None:
    mq = gt.MatchQueue(3, 50, 0, 10.0, 50)
    mq.enqueue("p-zeta", 1000, 0.0)
    mq.enqueue("p-alpha", 1010, 0.5)
    mq.enqueue("p-omega", 1020, 0.6)
    mq.enqueue("p-beta", 1030, 0.7)
    mq.enqueue("p-gamma", 2000, 0.8)
    assert mq.tick(1.0) == [["p-alpha", "p-omega", "p-zeta"]]
    assert mq.waiting_count() == 2
    assert mq.tick(1.0) == []


def test_match_queue_anchor_tie_and_shortage_stop() -> None:
    mq = gt.MatchQueue(2, 50, 0, 10.0, 50)
    mq.enqueue("pl-2", 5000, 0.0)
    mq.enqueue("pl-1", 1000, 0.0)
    mq.enqueue("pl-3", 1040, 0.5)
    assert mq.tick(1.0) == [["pl-1", "pl-3"]]
    assert mq.waiting_count() == 1
    mq2 = gt.MatchQueue(2, 10, 10, 10.0, 2000)
    mq2.enqueue("p-alpha", 1000, 0.0)
    mq2.enqueue("p-beta", 2000, 1.0)
    mq2.enqueue("p-gamma", 2005, 1.5)
    assert mq2.tick(2.0) == []
    assert mq2.waiting_count() == 3
    assert mq2.tick(990.0) == [["p-alpha", "p-beta"]]
    assert mq2.waiting_count() == 1


def test_match_queue_multiple_groups_and_boundary_window() -> None:
    mq = gt.MatchQueue(2, 100, 0, 10.0, 100)
    mq.enqueue("pl-1", 1000, 0.0)
    mq.enqueue("pl-2", 1100, 1.0)
    mq.enqueue("pl-3", 2000, 2.0)
    mq.enqueue("pl-4", 2100, 3.0)
    mq.enqueue("pl-5", 3000, 4.0)
    mq.enqueue("pl-6", 3101, 5.0)
    assert mq.tick(6.0) == [["pl-1", "pl-2"], ["pl-3", "pl-4"]]
    assert mq.waiting_count() == 2
    assert mq.tick(6.0) == []
    assert mq.waiting_count() == 2


def test_match_queue_tick_validation_and_isolation() -> None:
    mq = gt.MatchQueue(2, 10, 5, 10.0, 100)
    mq.enqueue("pl-1", 1000, 0.0)
    for bad_now in (float("nan"), float("inf"), float("-inf"), True, False, "1", None):
        with pytest.raises(ValueError):
            mq.tick(bad_now)
    assert mq.waiting_count() == 1
    ext = gt.MatchQueue(2, 10, 5, 10.0, 100)
    ext.enqueue("pl-1", 1000, -1e308)
    ext.enqueue("pl-2", 1000, -1e308)
    with pytest.raises(ValueError):
        ext.tick(1e308)
    a = gt.MatchQueue(2, 10, 0, 1.0, 10)
    b = gt.MatchQueue(2, 10, 0, 1.0, 10)
    a.enqueue("pl-1", 1000, 0.0)
    a.enqueue("pl-2", 1005, 0.0)
    b.enqueue("pl-1", 1000, 0.0)
    assert a.tick(0.0) == [["pl-1", "pl-2"]]
    assert a.waiting_count() == 0 and b.waiting_count() == 1
    assert b.tick(0.0) == []


# -- SessionPool -------------------------------------------------------------
def test_session_pool_constructor_validation() -> None:
    for bad_max in (0, -1, True, False, 1.0, 2.5, "2", None):
        with pytest.raises(ValueError):
            gt.SessionPool(bad_max, 30.0)
    for bad_ttl in (0, 0.0, -1, float("nan"), float("inf"), float("-inf"), True, False, "30", None):
        with pytest.raises(ValueError):
            gt.SessionPool(2, bad_ttl)
    pool = gt.SessionPool(2, 30)
    assert pool.max_sessions == 2 and pool.idle_ttl_sec == 30.0
    assert isinstance(pool.idle_ttl_sec, float)
    assert pool.evicted_total == 0 and isinstance(pool.evicted_total, int)


def test_session_pool_ttl_eviction_and_stats() -> None:
    pool = gt.SessionPool(max_sessions=2, idle_ttl_sec=30.0)
    assert pool.connect("sess-1", 0.0) == []
    assert pool.connect("sess-2", 1.0) == []
    with pytest.raises(gt.DuplicateSession) as excinfo:
        pool.connect("sess-1", 2.0)
    assert excinfo.value.args == ("sess-1",)
    assert pool.connect("sess-3", 2.0) == ["sess-1"]
    assert pool.stats(2.0)["active"] == 2
    assert pool.evicted_total == 1
    pool.touch("sess-2", 10.0)
    assert pool.connect("sess-4", 11.0) == ["sess-3"]
    with pytest.raises(gt.UnknownSession) as excinfo2:
        pool.touch("missing", 12.0)
    assert excinfo2.value.args == ("missing",)
    assert pool.sweep(39.99) == []
    assert pool.stats(39.99)["active"] == 2
    assert pool.sweep(40.0) == ["sess-2"]
    assert pool.stats(40.0)["active"] == 1
    assert pool.evicted_total == 3
    assert pool.sweep(41.0) == ["sess-4"]
    assert pool.evicted_total == 4
    assert pool.stats(41.0)["active"] == 0
    pool2 = gt.SessionPool(max_sessions=1, idle_ttl_sec=10.0)
    assert pool2.connect("s-alpha", 0.0) == []
    assert pool2.connect("s-beta", 10.0) == ["s-alpha"]
    assert pool2.evicted_total == 1
    assert pool2.disconnect("s-beta") is True
    assert pool2.disconnect("s-beta") is False
    assert pool2.evicted_total == 1
    assert pool2.stats(10.0)["active"] == 0


def test_session_pool_connect_purges_expired_even_when_not_full() -> None:
    pool = gt.SessionPool(5, 10.0)
    pool.connect("s-alpha", 0.0)
    pool.connect("s-beta", 5.0)
    pool.connect("s-gamma", 9.0)
    assert pool.connect("s-delta", 12.0) == ["s-alpha"]
    assert pool.evicted_total == 1
    assert pool.stats(12.0)["active"] == 3
    pool2 = gt.SessionPool(5, 10.0)
    pool2.connect("s-alpha", 0.0)
    pool2.connect("s-beta", 1.0)
    pool2.connect("s-gamma", 2.0)
    assert pool2.connect("s-delta", 30.0) == ["s-alpha", "s-beta", "s-gamma"]
    assert pool2.evicted_total == 3


def test_session_pool_duplicate_including_expired_unswept() -> None:
    pool = gt.SessionPool(2, 10.0)
    pool.connect("s-alpha", 0.0)
    pool.connect("s-beta", 1.0)
    with pytest.raises(gt.DuplicateSession) as excinfo:
        pool.connect("s-alpha", 25.0)
    assert excinfo.value.args == ("s-alpha",)
    assert pool.evicted_total == 0
    assert pool.stats(25.0) == {"active": 0, "capacity": 2, "evicted_total": 0}
    with pytest.raises(ValueError):
        pool.connect("s-gamma", float("nan"))
    with pytest.raises(ValueError):
        pool.connect("", 25.0)
    assert pool.evicted_total == 0
    pool.touch("s-alpha", 25.0)
    assert pool.stats(25.0)["active"] == 1
    assert pool.sweep(25.0) == ["s-beta"]
    assert pool.evicted_total == 1
    assert pool.sweep(34.999) == []
    assert pool.sweep(35.0) == ["s-alpha"]
    assert pool.evicted_total == 2


def test_session_pool_touch_lru_and_disconnect() -> None:
    pool = gt.SessionPool(3, 100.0)
    pool.connect("sess-1", 0.0)
    pool.connect("sess-2", 1.0)
    pool.connect("sess-3", 2.0)
    pool.touch("sess-1", 3.0)
    assert pool.connect("sess-4", 4.0) == ["sess-2"]
    with pytest.raises(gt.UnknownSession) as exc:
        pool.touch("nope", 5.0)
    assert exc.value.args == ("nope",)
    for bad in ("", "  ", None, 3):
        with pytest.raises(ValueError):
            pool.touch(bad, 5.0)
        with pytest.raises(ValueError):
            pool.disconnect(bad)
    for bad_now in (float("nan"), float("inf"), True, "1", None):
        with pytest.raises(ValueError):
            pool.touch("sess-1", bad_now)
    assert pool.stats(5.0)["active"] == 3
    assert pool.disconnect("sess-3") is True
    assert pool.disconnect("sess-3") is False
    assert pool.evicted_total == 1
    assert pool.stats(5.0)["active"] == 2
    assert pool.connect("sess-3", 6.0) == []
    assert pool.stats(6.0)["active"] == 3


def test_session_pool_sweep_order_and_stats_keys() -> None:
    pool = gt.SessionPool(4, 10.0)
    pool.connect("s-alpha", 0.0)
    pool.connect("s-beta", 1.0)
    pool.connect("s-gamma", 2.0)
    pool.connect("s-delta", 3.0)
    pool.touch("s-alpha", 4.0)
    assert tuple(pool.stats(4.0).keys()) == gt.SESSION_STATS_KEYS
    st = pool.stats(4.0)
    assert st == {"active": 4, "capacity": 4, "evicted_total": 0}
    st["active"] = 99
    assert pool.stats(4.0)["active"] == 4
    assert pool.sweep(12.0) == ["s-beta", "s-gamma"]
    assert pool.evicted_total == 2
    assert pool.stats(12.0)["active"] == 2
    assert pool.sweep(12.0) == []
    assert pool.evicted_total == 2
    pool2 = gt.SessionPool(3, 5.0)
    pool2.connect("sess-1", 0.0)
    pool2.connect("sess-2", 0.0)
    stats_expired = pool2.stats(100.0)
    assert stats_expired == {"active": 0, "capacity": 3, "evicted_total": 0}
    assert pool2.connect("sess-3", 100.0) == ["sess-1", "sess-2"]
    # stats(now) excludes a session exactly at the expiry boundary and does not sweep it
    pool3 = gt.SessionPool(3, 10.0)
    pool3.connect("sess-1", 0.0)
    assert pool3.stats(9.999)["active"] == 1
    assert pool3.stats(10.0)["active"] == 0
    assert pool3.stats(10.0)["capacity"] == 3
    assert pool3.evicted_total == 0


def test_session_pool_validation_no_side_effects_and_isolation() -> None:
    pool = gt.SessionPool(2, 10.0)
    pool.connect("sess-1", 0.0)
    snap = pool.stats(0.0)
    for bad_now in (float("nan"), float("inf"), float("-inf"), True, False, "1", None):
        with pytest.raises(ValueError):
            pool.connect("sess-2", bad_now)
        with pytest.raises(ValueError):
            pool.stats(bad_now)
        with pytest.raises(ValueError):
            pool.sweep(bad_now)
    assert pool.stats(0.0) == snap
    assert pool.evicted_total == 0
    a = gt.SessionPool(1, 10.0)
    b = gt.SessionPool(1, 10.0)
    a.connect("sess-1", 0.0)
    b.connect("sess-2", 0.0)
    assert a.sweep(100.0) == ["sess-1"]
    assert a.evicted_total == 1 and b.evicted_total == 0
    assert b.stats(100.0)["active"] == 0
    assert b.connect("sess-3", 100.0) == ["sess-2"]


# -- estimate_game_shards ----------------------------------------------------
def test_estimate_game_shards_formula() -> None:
    out = gt.estimate_game_shards(1000, 10, 2.0, 0.2, 50.0)
    assert tuple(out.keys()) == gt.SHARD_ESTIMATE_KEYS
    assert out == {"rooms_needed": 100, "rooms_per_shard": 10, "shards": 12}
    zero_peak = gt.estimate_game_shards(0, 10, 2.0, 0.2, 50.0)
    assert zero_peak == {"rooms_needed": 0, "rooms_per_shard": 10, "shards": 1}
    full = gt.estimate_game_shards(100, 10, 2.0, 0.2, 50.0, target_utilization=1.0, headroom=1.0)
    assert full == {"rooms_needed": 10, "rooms_per_shard": 12, "shards": 1}
    assert gt.estimate_game_shards(1001, 10, 2.0, 0.0, 100.0, target_utilization=1.0, headroom=1.0) == {
        "rooms_needed": 101, "rooms_per_shard": 50, "shards": 3}


def test_estimate_game_shards_boundaries() -> None:
    clamped = gt.estimate_game_shards(10, 2, 100.0, 0.0, 1.0, target_utilization=1.0, headroom=1.0)
    assert clamped == {"rooms_needed": 5, "rooms_per_shard": 1, "shards": 5}
    exact = gt.estimate_game_shards(8, 1, 1.0, 0.0, 5.0, target_utilization=1.0, headroom=1.25)
    assert exact == {"rooms_needed": 8, "rooms_per_shard": 5, "shards": 2}
    above = gt.estimate_game_shards(9, 1, 1.0, 0.0, 5.0, target_utilization=1.0, headroom=1.25)
    assert above["shards"] == 3
    single = gt.estimate_game_shards(5, 1, 1.0, 0.0, 5.0, target_utilization=1.0, headroom=1.0)
    assert single == {"rooms_needed": 5, "rooms_per_shard": 5, "shards": 1}
    floor_case = gt.estimate_game_shards(100, 10, 2.0, 0.0, 50.0, target_utilization=0.5, headroom=1.0)
    assert floor_case == {"rooms_needed": 10, "rooms_per_shard": 12, "shards": 1}
    util_high = gt.estimate_game_shards(100, 10, 2.0, 0.0, 50.0, target_utilization=1.0, headroom=1.0)
    assert util_high == {"rooms_needed": 10, "rooms_per_shard": 25, "shards": 1}


def test_estimate_game_shards_validation() -> None:
    for bad_peak in (-1, True, False, 1.0, "1", None):
        with pytest.raises(ValueError):
            gt.estimate_game_shards(bad_peak, 10, 2.0, 0.2, 50.0)
    for bad_ppr in (0, -1, True, False, 1.0, "10", None):
        with pytest.raises(ValueError):
            gt.estimate_game_shards(100, bad_ppr, 2.0, 0.2, 50.0)
    for bad_base in (-0.1, float("nan"), float("inf"), float("-inf"), True, False, "2", None):
        with pytest.raises(ValueError):
            gt.estimate_game_shards(100, 10, bad_base, 0.2, 50.0)
    for bad_per in (-0.1, float("nan"), float("inf"), True, "0.2", None):
        with pytest.raises(ValueError):
            gt.estimate_game_shards(100, 10, 2.0, bad_per, 50.0)
    for bad_budget in (0, 0.0, -1, float("nan"), float("inf"), float("-inf"), True, False, "50", None):
        with pytest.raises(ValueError):
            gt.estimate_game_shards(100, 10, 2.0, 0.2, bad_budget)
    for bad_util in (0, 0.0, -0.1, 1.01, 1.5, float("nan"), float("inf"), float("-inf"), True, False, "0.8", None):
        with pytest.raises(ValueError):
            gt.estimate_game_shards(100, 10, 2.0, 0.2, 50.0, target_utilization=bad_util)
    for bad_head in (0.99, 0.0, -1.0, 0.5, float("nan"), float("inf"), float("-inf"), True, False, "1.2", None):
        with pytest.raises(ValueError):
            gt.estimate_game_shards(100, 10, 2.0, 0.2, 50.0, headroom=bad_head)


def test_estimate_game_shards_zero_cost_and_overflow() -> None:
    with pytest.raises(ValueError):
        gt.estimate_game_shards(100, 10, 0.0, 0.0, 50.0)
    with pytest.raises(ValueError):
        gt.estimate_game_shards(100, 10, 0, 0, 50.0)
    assert gt.estimate_game_shards(10, 10, 0.0, 1.0, 10.0, 1.0, 1.0) == {
        "rooms_needed": 1, "rooms_per_shard": 1, "shards": 1}
    assert gt.estimate_game_shards(10, 10, 1.0, 0.0, 10.0, 1.0, 1.0) == {
        "rooms_needed": 1, "rooms_per_shard": 10, "shards": 1}
    with pytest.raises(ValueError):
        gt.estimate_game_shards(100, 10, 1e308, 1e308, 50.0)
    with pytest.raises(ValueError):
        gt.estimate_game_shards(10, 1, 1.0, 0.0, 1e308, 1.0, 1e308)
    with pytest.raises(ValueError):
        gt.estimate_game_shards(10**400, 1, 1.0, 0.0, 1.0, 1.0, 1e308)


# -- end to end --------------------------------------------------------------
def test_end_to_end_game_tick_pipeline() -> None:
    window = gt.RollingWindow(2.0, 20)
    budget = gt.TickBudget(1.0, 0.25, 5.0)
    queue = gt.MatchQueue(2, 50, 25, 1.0, 100)
    pool = gt.SessionPool(3, 15.0)

    for i, ms in enumerate([8.0, 12.0, 10.0, 16.0]):
        window.add(ms, float(i))
    st = window.stats(3.0)
    assert st == {"count": 3, "avg": 12.67, "p50": 12.0, "p95": 16.0, "p99": 16.0}
    assert window.add(20.0, 4.0) == 3
    assert window.stats(4.0) == {"count": 3, "avg": 15.33, "p50": 16.0, "p95": 20.0, "p99": 20.0}

    plan = budget.plan([
        {"room_id": "r-alpha", "players": 4, "wait_ticks": 2},
        {"room_id": "r-beta", "players": 8, "wait_ticks": 4},
        {"room_id": "r-gamma", "players": 2, "wait_ticks": 1},
    ])
    assert plan == {"scheduled": ["r-beta", "r-alpha"], "deferred": ["r-gamma"], "used_ms": 5.0}

    queue.enqueue("p-alpha", 1200, 0.0)
    queue.enqueue("p-beta", 1260, 0.0)
    queue.enqueue("p-gamma", 1280, 1.0)
    assert queue.tick(0.0) == []
    assert queue.tick(1.0) == [["p-alpha", "p-beta"]]
    assert queue.waiting_count() == 1

    assert pool.connect("s-alpha", 0.0) == []
    assert pool.connect("s-beta", 1.0) == []
    assert pool.connect("s-gamma", 2.0) == []
    pool.touch("s-alpha", 3.0)
    assert pool.connect("s-delta", 4.0) == ["s-beta"]
    assert pool.stats(4.0) == {"active": 3, "capacity": 3, "evicted_total": 1}
    assert pool.sweep(17.0) == ["s-gamma"]
    assert pool.stats(17.0) == {"active": 2, "capacity": 3, "evicted_total": 2}
    assert pool.sweep(18.0) == ["s-alpha"]
    assert pool.sweep(19.0) == ["s-delta"]
    assert pool.stats(19.0)["active"] == 0

    shards = gt.estimate_game_shards(2000, 8, 1.0, 0.25, 5.0, target_utilization=1.0, headroom=1.5)
    assert shards == {"rooms_needed": 250, "rooms_per_shard": 1, "shards": 375}


def test_math_and_nan_helpers_consistent() -> None:
    # sanity: the spec's nearest-rank formula matches math.ceil on IEEE-754 doubles
    assert math.ceil(95 / 100.0 * 10) == 10
    assert math.isnan(float("nan"))
