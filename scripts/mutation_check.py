#!/usr/bin/env python3
"""Mutation testing for #17081: apply semantic mutants to the reference module and require every one killed.

Each mutant is a single exact substring replacement in app/game_tick_capacity.py. The mutant is run
against the grading tests in a temporary copy (HARBOR_MUTATION_RUN=1 skips report-artifact checks so
only behavioural tests can kill it). Results go to docs/mutation_report.json with the failing test
names recorded for every killed mutant.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TASK_ROOT = Path(__file__).resolve().parents[1]
MODULE = "app/game_tick_capacity.py"
FAILED_RE = re.compile(r"FAILED\s+tests/test_outputs\.py::(\w+)")

MUTANTS: list[tuple[str, str, str, str]] = [
    # -- constants -----------------------------------------------------------
    (
        "window_stats_keys_swapped",
        "WINDOW_STATS_KEYS swaps p95 and p99",
        'WINDOW_STATS_KEYS = ("count", "avg", "p50", "p95", "p99")',
        'WINDOW_STATS_KEYS = ("count", "avg", "p50", "p99", "p95")',
    ),
    (
        "session_stats_keys_swapped",
        "SESSION_STATS_KEYS swaps capacity and evicted_total",
        'SESSION_STATS_KEYS = ("active", "capacity", "evicted_total")',
        'SESSION_STATS_KEYS = ("active", "evicted_total", "capacity")',
    ),
    (
        "plan_keys_swapped",
        "PLAN_KEYS swaps deferred and used_ms",
        'PLAN_KEYS = ("scheduled", "deferred", "used_ms")',
        'PLAN_KEYS = ("scheduled", "used_ms", "deferred")',
    ),
    (
        "shard_keys_swapped",
        "SHARD_ESTIMATE_KEYS swaps rooms_needed and rooms_per_shard",
        'SHARD_ESTIMATE_KEYS = ("rooms_needed", "rooms_per_shard", "shards")',
        'SHARD_ESTIMATE_KEYS = ("rooms_per_shard", "rooms_needed", "shards")',
    ),
    (
        "avg_decimals_wrong",
        "AVG_DECIMALS changed from 2 to 3",
        "AVG_DECIMALS = 2",
        "AVG_DECIMALS = 3",
    ),
    (
        "default_utilization_wrong",
        "DEFAULT_TARGET_UTILIZATION changed from 0.8 to 0.75",
        "DEFAULT_TARGET_UTILIZATION = 0.8",
        "DEFAULT_TARGET_UTILIZATION = 0.75",
    ),
    (
        "default_headroom_wrong",
        "DEFAULT_HEADROOM changed from 1.2 to 1.5",
        "DEFAULT_HEADROOM = 1.2",
        "DEFAULT_HEADROOM = 1.5",
    ),
    # -- validators ----------------------------------------------------------
    (
        "bool_as_int_accepted",
        "_require_int accepts bool as integer",
        "if isinstance(value, bool) or not isinstance(value, int):",
        "if not isinstance(value, int):",
    ),
    (
        "bool_as_number_accepted",
        "_require_number accepts bool as real number",
        "if isinstance(value, bool) or not isinstance(value, (int, float)):",
        "if not isinstance(value, (int, float)):",
    ),
    (
        "nan_accepted",
        "_require_number accepts NaN and Inf",
        "if not math.isfinite(number):",
        "if False:",
    ),
    (
        "blank_identifier_allowed",
        "_require_identifier accepts whitespace-only identifiers",
        "if not isinstance(value, str) or not value.strip():",
        "if not isinstance(value, str):",
    ),
    (
        "minimum_bound_strict",
        "_require_int rejects the exact minimum (uses < instead of <= free check)",
        "if minimum is not None and value < minimum:",
        "if minimum is not None and value <= minimum:",
    ),
    (
        "minimum_check_disabled",
        "_require_int skips the minimum bound check entirely",
        "if minimum is not None and value < minimum:",
        "if False:",
    ),
    # -- RollingWindow -------------------------------------------------------
    (
        "rw_window_zero_allowed",
        "RollingWindow accepts window_sec == 0",
        "if self.window_sec <= 0:",
        "if self.window_sec < 0:",
    ),
    (
        "rw_capacity_min_zero",
        "RollingWindow accepts capacity == 0",
        '_require_int(capacity, "capacity", 1)',
        '_require_int(capacity, "capacity", 0)',
    ),
    (
        "rw_value_negative_allowed",
        "RollingWindow.add accepts negative value_ms",
        "if value < 0:",
        "if value < -1:",
    ),
    (
        "rw_value_zero_rejected",
        "RollingWindow.add rejects value_ms == 0",
        "if value < 0:",
        "if value <= 0:",
    ),
    (
        "rw_prune_strict",
        "RollingWindow prunes samples at now - ts == window_sec",
        "if now - ts <= self.window_sec]",
        "if now - ts < self.window_sec]",
    ),
    (
        "rw_prune_disabled",
        "RollingWindow never prunes expired samples",
        "if now - ts <= self.window_sec]",
        "if True]",
    ),
    (
        "rw_no_capacity_drop",
        "RollingWindow never drops samples beyond capacity",
        "while len(self._samples) > self.capacity:",
        "while False:",
    ),
    (
        "rw_drop_newest",
        "RollingWindow drops the newest sample instead of the oldest",
        "self._samples.pop(0)",
        "self._samples.pop()",
    ),
    (
        "rw_add_returns_wrong",
        "RollingWindow.add returns capacity instead of current count",
        "return len(self._samples)",
        "return self.capacity",
    ),
    (
        "rw_p_lower_inclusive",
        "RollingWindow.percentile accepts p == 0",
        "if not 0.0 < q <= 100.0:",
        "if not 0.0 <= q <= 100.0:",
    ),
    (
        "rw_p_upper_exclusive",
        "RollingWindow.percentile rejects p == 100",
        "if not 0.0 < q <= 100.0:",
        "if not 0.0 < q < 100.0:",
    ),
    (
        "rw_empty_percentile_wrong",
        "RollingWindow.percentile returns -1.0 on empty window",
        "if not self._samples:\n            return 0.0",
        "if not self._samples:\n            return -1.0",
    ),
    (
        "rw_rank_floor",
        "nearest-rank uses floor instead of ceil",
        "math.ceil(q / 100.0 * len(values))",
        "math.floor(q / 100.0 * len(values))",
    ),
    (
        "rw_rank_index_off",
        "nearest-rank returns values[rank] instead of values[rank - 1]",
        "return values[rank - 1]",
        "return values[rank]",
    ),
    (
        "rw_rank_ignores_p",
        "nearest-rank always uses p = 50",
        "math.ceil(q / 100.0 * len(values))",
        "math.ceil(0.5 * len(values))",
    ),
    (
        "rw_avg_no_round",
        "stats avg is not rounded to AVG_DECIMALS",
        "avg = round(total / count, AVG_DECIMALS) if count else 0.0",
        "avg = total / count if count else 0.0",
    ),
    (
        "rw_avg_empty_wrong",
        "stats avg returns 1.0 on empty window",
        "avg = round(total / count, AVG_DECIMALS) if count else 0.0",
        "avg = round(total / count, AVG_DECIMALS) if count else 1.0",
    ),
    (
        "rw_stats_p95_uses_p50",
        "stats p95 computes p50",
        '"p95": self._percentile(95.0, moment),',
        '"p95": self._percentile(50.0, moment),',
    ),
    (
        "rw_count_wrong",
        "stats count returns capacity",
        "count = len(values)",
        "count = self.capacity",
    ),
    (
        "rw_sum_overflow_allowed",
        "stats accepts a non-finite sample sum",
        "if not math.isfinite(total):",
        "if False:",
    ),
    # -- TickBudget ----------------------------------------------------------
    (
        "tb_base_negative_allowed",
        "TickBudget accepts negative base_room_ms",
        "if self.base_room_ms < 0:",
        "if self.base_room_ms < -1:",
    ),
    (
        "tb_per_player_negative_allowed",
        "TickBudget accepts negative per_player_ms",
        "if self.per_player_ms < 0:",
        "if self.per_player_ms < -1:",
    ),
    (
        "tb_budget_zero_allowed",
        "TickBudget accepts budget_ms == 0",
        "if self.budget_ms <= 0:",
        "if self.budget_ms < 0:",
    ),
    (
        "tb_players_zero_allowed",
        "room_cost accepts players == 0",
        'count = _require_int(players, "players", 1)',
        'count = _require_int(players, "players", 0)',
    ),
    (
        "tb_cost_formula_wrong",
        "room_cost uses players - 1",
        "cost = self.base_room_ms + self.per_player_ms * count",
        "cost = self.base_room_ms + self.per_player_ms * (count - 1)",
    ),
    (
        "tb_cost_overflow_leak",
        "room_cost leaks OverflowError for huge players",
        "        try:\n            cost = self.base_room_ms + self.per_player_ms * count\n"
        "        except OverflowError as exc:\n            raise ValueError(\"room cost must be finite\") from exc",
        "        cost = self.base_room_ms + self.per_player_ms * count",
    ),
    (
        "tb_plan_sort_ascending",
        "plan sorts wait_ticks ascending (newest first)",
        "key=lambda item: (-item[1], item[0])",
        "key=lambda item: (item[1], item[0])",
    ),
    (
        "tb_plan_sort_no_id",
        "plan tie-break drops room_id lexical order",
        "key=lambda item: (-item[1], item[0])",
        "key=lambda item: (-item[1],)",
    ),
    (
        "tb_fit_strict",
        "plan rejects cost == remaining exact fit",
        "if cost <= remaining:",
        "if cost < remaining:",
    ),
    (
        "tb_no_deduct",
        "plan never deducts scheduled cost from remaining budget",
        "remaining -= cost",
        "remaining -= 0.0",
    ),
    (
        "tb_stop_on_first_defer",
        "plan stops checking rooms after the first deferred room",
        "deferred.append(room_id)",
        "deferred.append(room_id)\n                break",
    ),
    (
        "tb_wait_default_one",
        "missing wait_ticks defaults to 1 instead of 0",
        'room.get("wait_ticks", 0)',
        'room.get("wait_ticks", 1)',
    ),
    (
        "tb_wait_negative_allowed",
        "plan accepts wait_ticks == -1",
        '_require_int(room.get("wait_ticks", 0), "wait_ticks", 0)',
        '_require_int(room.get("wait_ticks", 0), "wait_ticks", -1)',
    ),
    (
        "tb_rooms_iterable_allowed",
        "plan accepts any iterable (str/dict/set/generator) as rooms",
        "if not isinstance(rooms, (list, tuple)):",
        "if False:",
    ),
    (
        "tb_room_dict_check_removed",
        "plan does not check that each room is a dict",
        'if not isinstance(room, dict):\n                raise ValueError("each room must be a dict")',
        'if False:\n                raise ValueError("each room must be a dict")',
    ),
    (
        "tb_used_ms_wrong",
        "plan reports used_ms == budget_ms",
        '"used_ms": self.budget_ms - remaining',
        '"used_ms": self.budget_ms',
    ),
    # -- MatchQueue ----------------------------------------------------------
    (
        "mq_room_size_min_one",
        "MatchQueue accepts room_size == 1",
        '_require_int(room_size, "room_size", 2)',
        '_require_int(room_size, "room_size", 1)',
    ),
    (
        "mq_max_window_equality_rejected",
        "MatchQueue rejects max_window == base_window",
        "if self.max_window < self.base_window:",
        "if self.max_window <= self.base_window:",
    ),
    (
        "mq_max_window_inverted_allowed",
        "MatchQueue accepts max_window < base_window",
        "if self.max_window < self.base_window:",
        "if False:",
    ),
    (
        "mq_step_sec_zero_allowed",
        "MatchQueue accepts step_sec == 0",
        "if self.step_sec <= 0:",
        'if self.step_sec < 0:',
    ),
    (
        "mq_duplicate_allowed",
        "enqueue overwrites a duplicate player instead of raising",
        "if pid in self._waiting:\n            raise DuplicatePlayer(pid)",
        "if False:\n            raise DuplicatePlayer(pid)",
    ),
    (
        "mq_duplicate_arg_missing",
        "DuplicatePlayer raised without the conflicting player id",
        "raise DuplicatePlayer(pid)",
        "raise DuplicatePlayer()",
    ),
    (
        "mq_quotient_inf_allowed",
        "_window_for accepts a non-finite step quotient",
        "if not math.isfinite(quotient):",
        "if False:",
    ),
    (
        "mq_no_negative_clamp",
        "window_for does not clamp negative elapsed to zero steps",
        "steps = max(0, math.floor(quotient))",
        "steps = math.floor(quotient)",
    ),
    (
        "mq_boundary_strict",
        "window_for treats the step boundary as exclusive (ceil - 1)",
        "steps = max(0, math.floor(quotient))",
        "steps = max(0, math.ceil(quotient) - 1)",
    ),
    (
        "mq_no_cap",
        "window_for does not cap at max_window",
        "return min(self.max_window, self.base_window + self.window_step * steps)",
        "return self.base_window + self.window_step * steps",
    ),
    (
        "mq_step_ignored",
        "window_for ignores window_step growth",
        "self.base_window + self.window_step * steps",
        "self.base_window + self.window_step * 0",
    ),
    (
        "mq_base_ignored",
        "window_for ignores base_window",
        "self.base_window + self.window_step * steps",
        "self.window_step * steps",
    ),
    (
        "mq_anchor_newest",
        "tick anchors the most recently queued player",
        "min(self._waiting, key=lambda pid: (self._waiting[pid][1], pid))",
        "max(self._waiting, key=lambda pid: (self._waiting[pid][1], pid))",
    ),
    (
        "mq_anchor_no_id_tiebreak",
        "anchor tie-break ignores player_id order",
        "key=lambda pid: (self._waiting[pid][1], pid))",
        "key=lambda pid: (self._waiting[pid][1],))",
    ),
    (
        "mq_window_diff_strict",
        "candidate filter treats |mmr diff| == window as out of window",
        "if pid != anchor and abs(self._waiting[pid][0] - anchor_mmr) <= window",
        "if pid != anchor and abs(self._waiting[pid][0] - anchor_mmr) < window",
    ),
    (
        "mq_candidate_ignores_mmr_tiebreak",
        "candidate ordering ignores the lower-mmr tie-break",
        "key=lambda pid: (abs(self._waiting[pid][0] - anchor_mmr), self._waiting[pid][0], pid)",
        "key=lambda pid: (abs(self._waiting[pid][0] - anchor_mmr), pid)",
    ),
    (
        "mq_candidate_ignores_id_tiebreak",
        "candidate ordering ignores the player_id tie-break",
        "key=lambda pid: (abs(self._waiting[pid][0] - anchor_mmr), self._waiting[pid][0], pid)",
        "key=lambda pid: (abs(self._waiting[pid][0] - anchor_mmr), self._waiting[pid][0])",
    ),
    (
        "mq_members_unsorted",
        "room members are returned in anchor-first order, not sorted",
        "members = sorted([anchor, *candidates[: self.room_size - 1]])",
        "members = [anchor, *candidates[: self.room_size - 1]]",
    ),
    (
        "mq_shortage_forms_partial",
        "tick forms an undersized room when the anchor has too few candidates",
        "if len(candidates) < self.room_size - 1:\n                break",
        "if False:\n                break",
    ),
    (
        "mq_take_too_few",
        "tick takes room_size - 2 candidates instead of room_size - 1",
        "candidates[: self.room_size - 1]",
        "candidates[: self.room_size - 2]",
    ),
    (
        "mq_only_anchor_removed",
        "tick removes only the anchor, leaving matched candidates queued",
        "for member in members:\n                del self._waiting[member]",
        "del self._waiting[anchor]",
    ),
    (
        "mq_single_group_only",
        "tick forms at most one room per call",
        "while len(self._waiting) >= self.room_size:",
        "for _once in ([0] if len(self._waiting) >= self.room_size else []):",
    ),
    (
        "mq_waiting_count_wrong",
        "waiting_count returns room_size",
        "return len(self._waiting)",
        "return self.room_size",
    ),
    # -- SessionPool ---------------------------------------------------------
    (
        "sp_max_sessions_min_zero",
        "SessionPool accepts max_sessions == 0",
        '_require_int(max_sessions, "max_sessions", 1)',
        '_require_int(max_sessions, "max_sessions", 0)',
    ),
    (
        "sp_ttl_zero_allowed",
        "SessionPool accepts idle_ttl_sec == 0",
        "if self.idle_ttl_sec <= 0:",
        "if self.idle_ttl_sec < 0:",
    ),
    (
        "sp_expired_strict",
        "session expiry boundary is exclusive (now - last > ttl)",
        "if now - last >= self.idle_ttl_sec]",
        "if now - last > self.idle_ttl_sec]",
    ),
    (
        "sp_duplicate_allowed",
        "connect overwrites a duplicate session instead of raising",
        "if sid in self._sessions:\n            raise DuplicateSession(sid)",
        "if False:\n            raise DuplicateSession(sid)",
    ),
    (
        "sp_duplicate_arg_missing",
        "DuplicateSession raised without the conflicting session id",
        "raise DuplicateSession(sid)",
        "raise DuplicateSession()",
    ),
    (
        "sp_duplicate_skips_expired",
        "connect treats an expired-but-unswept id as new instead of duplicate",
        "if sid in self._sessions:\n            raise DuplicateSession(sid)",
        "if sid in self._sessions and moment - self._sessions[sid] < self.idle_ttl_sec:\n"
        "            raise DuplicateSession(sid)",
    ),
    (
        "sp_connect_no_expired_purge",
        "connect does not purge expired sessions first",
        "for stale in self._expired(moment):",
        "for stale in []:",
    ),
    (
        "sp_evict_most_recent",
        "connect evicts the most recently used session instead of LRU",
        "oldest, _ = self._sessions.popitem(last=False)",
        "oldest, _ = self._sessions.popitem(last=True)",
    ),
    (
        "sp_capacity_overflow",
        "connect allows the pool to exceed max_sessions before evicting",
        "while len(self._sessions) >= self.max_sessions:",
        "while len(self._sessions) > self.max_sessions:",
    ),
    (
        "sp_connect_no_evicted_count",
        "connect does not add evictions to evicted_total",
        "self.evicted_total += len(evicted)",
        "self.evicted_total += 0",
    ),
    (
        "sp_touch_unknown_silent",
        "touch silently ignores an unknown session",
        "raise UnknownSession(sid)",
        "return",
    ),
    (
        "sp_touch_arg_missing",
        "UnknownSession raised without the session id",
        "raise UnknownSession(sid)",
        "raise UnknownSession()",
    ),
    (
        "sp_touch_no_move",
        "touch does not move the session to the most-recently-used end",
        "self._sessions.move_to_end(sid)",
        "pass",
    ),
    (
        "sp_touch_no_refresh",
        "touch does not refresh last_active",
        "        self._sessions[sid] = moment\n        self._sessions.move_to_end(sid)",
        "        self._sessions[sid] = self._sessions[sid]\n        self._sessions.move_to_end(sid)",
    ),
    (
        "sp_disconnect_always_true",
        "disconnect returns True for an unknown session",
        "        if sid not in self._sessions:\n            return False\n"
        "        del self._sessions[sid]\n        return True",
        "        if sid not in self._sessions:\n            return True\n"
        "        del self._sessions[sid]\n        return True",
    ),
    (
        "sp_disconnect_counts_evicted",
        "disconnect increments evicted_total",
        "        del self._sessions[sid]\n        return True",
        "        del self._sessions[sid]\n        self.evicted_total += 1\n        return True",
    ),
    (
        "sp_sweep_no_count",
        "sweep does not add removals to evicted_total",
        "self.evicted_total += len(expired)",
        "self.evicted_total += 0",
    ),
    (
        "sp_sweep_reversed",
        "sweep returns expired ids in reverse LRU order",
        "expired = self._expired(moment)",
        "expired = list(reversed(self._expired(moment)))",
    ),
    (
        "sp_sweep_no_remove",
        "sweep reports expired sessions but does not remove them",
        "for stale in expired:\n            del self._sessions[stale]",
        "for stale in []:\n            del self._sessions[stale]",
    ),
    (
        "sp_stats_active_inclusive",
        "stats counts boundary-expired sessions as active",
        "if moment - last < self.idle_ttl_sec)",
        "if moment - last <= self.idle_ttl_sec)",
    ),
    (
        "sp_stats_active_counts_all",
        "stats active counts every stored session including expired",
        "active = sum(1 for last in self._sessions.values() if moment - last < self.idle_ttl_sec)",
        "active = len(self._sessions)",
    ),
    (
        "sp_stats_capacity_wrong",
        "stats capacity reports current stored count",
        '"capacity": self.max_sessions',
        '"capacity": len(self._sessions)',
    ),
    # -- estimate_game_shards ------------------------------------------------
    (
        "est_peak_negative_allowed",
        "estimate_game_shards accepts negative peak_players",
        'peak = _require_int(peak_players, "peak_players", 0)',
        'peak = _require_int(peak_players, "peak_players")',
    ),
    (
        "est_ppr_min_zero",
        "estimate_game_shards accepts players_per_room == 0",
        'per_room = _require_int(players_per_room, "players_per_room", 1)',
        'per_room = _require_int(players_per_room, "players_per_room", 0)',
    ),
    (
        "est_base_negative_allowed",
        "estimate_game_shards accepts negative room_base_ms",
        "if base < 0:",
        "if base < -1:",
    ),
    (
        "est_per_player_negative_allowed",
        "estimate_game_shards accepts negative per_player_ms",
        "if per_player < 0:",
        "if per_player < -1:",
    ),
    (
        "est_budget_zero_allowed",
        "estimate_game_shards accepts tick_budget_ms == 0",
        "if budget <= 0:",
        "if budget < 0:",
    ),
    (
        "est_util_zero_allowed",
        "estimate_game_shards accepts target_utilization == 0",
        "if not 0.0 < utilization <= 1.0:",
        "if not 0.0 <= utilization <= 1.0:",
    ),
    (
        "est_util_above_one_allowed",
        "estimate_game_shards accepts target_utilization up to 1.5",
        "if not 0.0 < utilization <= 1.0:",
        "if not 0.0 < utilization <= 1.5:",
    ),
    (
        "est_headroom_below_one_allowed",
        "estimate_game_shards accepts headroom down to 0.5",
        "if margin < 1.0:",
        "if margin < 0.5:",
    ),
    (
        "est_zero_cost_allowed",
        "estimate_game_shards divides by room_cost == 0",
        "if room_cost <= 0:",
        "if room_cost < 0:",
    ),
    (
        "est_rps_no_min_one",
        "rooms_per_shard is not clamped to at least 1",
        "rooms_per_shard = max(1, math.floor(shard_fit))",
        "rooms_per_shard = math.floor(shard_fit)",
    ),
    (
        "est_rps_ceil",
        "rooms_per_shard uses ceil instead of floor",
        "rooms_per_shard = max(1, math.floor(shard_fit))",
        "rooms_per_shard = max(1, math.ceil(shard_fit))",
    ),
    (
        "est_rooms_needed_floor",
        "rooms_needed uses floor division without rounding up",
        "rooms_needed = (peak + per_room - 1) // per_room",
        "rooms_needed = peak // per_room",
    ),
    (
        "est_headroom_ignored",
        "shards ignore headroom",
        "ratio = rooms_needed * margin / rooms_per_shard",
        "ratio = rooms_needed / rooms_per_shard",
    ),
    (
        "est_shards_floor",
        "shards use floor instead of ceil",
        "shards = max(1, math.ceil(ratio))",
        "shards = math.floor(ratio)",
    ),
    (
        "est_shards_no_min",
        "shards are not clamped to at least 1",
        "shards = max(1, math.ceil(ratio))",
        "shards = math.ceil(ratio)",
    ),
    (
        "est_ratio_overflow_leak",
        "shards calculation leaks OverflowError for huge peak_players",
        "    try:\n        ratio = rooms_needed * margin / rooms_per_shard\n"
        "    except OverflowError as exc:\n        raise ValueError(\"shard ratio must be finite\") from exc",
        "    ratio = rooms_needed * margin / rooms_per_shard",
    ),
]


def main() -> int:
    workdir = Path(sys.argv[1]).resolve()
    source = (workdir / MODULE).read_text(encoding="utf-8")
    killed = 0
    results = []
    for label, description, old, new in MUTANTS:
        count = source.count(old)
        if count != 1:
            results.append({
                "label": label, "description": description, "module": MODULE,
                "status": "invalid", "reason": f"anchor matched {count} times", "failed_tests": [],
            })
            continue
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "work"
            shutil.copytree(workdir, copy)
            (copy / MODULE).write_text(source.replace(old, new, 1), encoding="utf-8")
            env = dict(os.environ)
            env["HARBOR_WORKDIR"] = str(copy)
            env["HARBOR_MUTATION_RUN"] = "1"
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "tests/test_outputs.py", "-q", "-p", "no:cacheprovider",
                 "--tb=no"],
                cwd=TASK_ROOT, env=env, capture_output=True, text=True,
            )
            is_killed = proc.returncode != 0
            failed = list(dict.fromkeys(FAILED_RE.findall(proc.stdout + "\n" + proc.stderr)))[:12]
            killed += int(is_killed)
            row: dict[str, object] = {
                "label": label, "description": description, "module": MODULE,
                "status": "killed" if is_killed else "survived",
                "returncode": proc.returncode, "failed_tests": failed,
            }
            if not is_killed:
                row["output_tail"] = (proc.stdout + proc.stderr)[-600:]
            results.append(row)
    total = len(MUTANTS)
    invalid = [r["label"] for r in results if r["status"] == "invalid"]
    report = {
        "task_id": "17081",
        "python": platform.python_version(),
        "mutants": total,
        "killed": killed,
        "invalid": invalid,
        "kill_rate": round(killed / total, 3) if total else 0.0,
        "results": results,
    }
    out = TASK_ROOT / "docs" / "mutation_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"task_id": "17081", "python": report["python"], "mutants": total,
                      "killed": killed, "kill_rate": report["kill_rate"], "invalid": invalid},
                     ensure_ascii=False))
    return 0 if (killed == total and not invalid) else 1


if __name__ == "__main__":
    sys.exit(main())
