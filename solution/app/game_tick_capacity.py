"""Reference solution for Harbor task #17081 (游戏后端 · 性能与容量工程).

In-memory capacity structures for a real-time game backend: rolling tick-time window with
nearest-rank percentiles, tick-budget room scheduler, MMR matchmaking queue, TTL+LRU
session pool and game shard estimation.

The module is pure: standard library only, no clock, no randomness, no I/O, no network.
Every timestamp is supplied explicitly by the caller as a finite Unix-second float.
"""
from __future__ import annotations

import math
from collections import OrderedDict
from typing import Any

WINDOW_STATS_KEYS = ("count", "avg", "p50", "p95", "p99")
SESSION_STATS_KEYS = ("active", "capacity", "evicted_total")
PLAN_KEYS = ("scheduled", "deferred", "used_ms")
SHARD_ESTIMATE_KEYS = ("rooms_needed", "rooms_per_shard", "shards")
AVG_DECIMALS = 2
DEFAULT_TARGET_UTILIZATION = 0.8
DEFAULT_HEADROOM = 1.2


class DuplicatePlayer(Exception):
    """Player id is already waiting in the match queue."""


class DuplicateSession(Exception):
    """Session id is already present in the pool."""


class UnknownSession(Exception):
    """Session id is not present in the pool."""


def _require_int(value: Any, name: str, minimum: int | None = None) -> int:
    """Return value as int; bool is not an int, other types and out-of-range values raise ValueError."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an int")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return value


def _require_number(value: Any, name: str) -> float:
    """Return value as a finite float; bool, non-numeric, NaN and +/-Inf raise ValueError."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite")
    return number


def _require_identifier(value: Any, name: str) -> str:
    """Return a non-empty, non-blank str identifier verbatim (no strip, no case folding)."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


class RollingWindow:
    """Sliding window of tick samples; a sample stays while now - ts <= window_sec."""

    def __init__(self, window_sec: float, capacity: int) -> None:
        self.window_sec = _require_number(window_sec, "window_sec")
        if self.window_sec <= 0:
            raise ValueError("window_sec must be positive")
        self.capacity = _require_int(capacity, "capacity", 1)
        self._samples: list[tuple[float, float]] = []

    def _prune(self, now: float) -> None:
        self._samples = [(ts, v) for ts, v in self._samples if now - ts <= self.window_sec]

    def add(self, value_ms: float, now: float) -> int:
        value = _require_number(value_ms, "value_ms")
        if value < 0:
            raise ValueError("value_ms must be >= 0")
        moment = _require_number(now, "now")
        self._prune(moment)
        self._samples.append((moment, value))
        while len(self._samples) > self.capacity:
            self._samples.pop(0)
        return len(self._samples)

    def percentile(self, p: float, now: float) -> float:
        q = _require_number(p, "p")
        if not 0.0 < q <= 100.0:
            raise ValueError("p must be in (0, 100]")
        moment = _require_number(now, "now")
        return self._percentile(q, moment)

    def _percentile(self, q: float, moment: float) -> float:
        self._prune(moment)
        if not self._samples:
            return 0.0
        values = sorted(v for _, v in self._samples)
        rank = max(1, math.ceil(q / 100.0 * len(values)))
        return values[rank - 1]

    def stats(self, now: float) -> dict[str, Any]:
        moment = _require_number(now, "now")
        self._prune(moment)
        values = sorted(v for _, v in self._samples)
        count = len(values)
        total = sum(values)
        if not math.isfinite(total):
            raise ValueError("sample sum must be finite")
        avg = round(total / count, AVG_DECIMALS) if count else 0.0
        return {
            "count": count,
            "avg": avg,
            "p50": self._percentile(50.0, moment),
            "p95": self._percentile(95.0, moment),
            "p99": self._percentile(99.0, moment),
        }


class TickBudget:
    """Packs rooms into one server tick; older waiting rooms are scheduled first."""

    def __init__(self, base_room_ms: float, per_player_ms: float, budget_ms: float) -> None:
        self.base_room_ms = _require_number(base_room_ms, "base_room_ms")
        if self.base_room_ms < 0:
            raise ValueError("base_room_ms must be >= 0")
        self.per_player_ms = _require_number(per_player_ms, "per_player_ms")
        if self.per_player_ms < 0:
            raise ValueError("per_player_ms must be >= 0")
        self.budget_ms = _require_number(budget_ms, "budget_ms")
        if self.budget_ms <= 0:
            raise ValueError("budget_ms must be positive")

    def room_cost(self, players: int) -> float:
        count = _require_int(players, "players", 1)
        try:
            cost = self.base_room_ms + self.per_player_ms * count
        except OverflowError as exc:
            raise ValueError("room cost must be finite") from exc
        if not math.isfinite(cost):
            raise ValueError("room cost must be finite")
        return cost

    def plan(self, rooms: list[dict[str, Any]]) -> dict[str, Any]:
        if not isinstance(rooms, (list, tuple)):
            raise ValueError("rooms must be a list or tuple of dicts")
        parsed: list[tuple[str, int, float]] = []
        for room in rooms:
            if not isinstance(room, dict):
                raise ValueError("each room must be a dict")
            room_id = _require_identifier(room.get("room_id"), "room_id")
            if "players" not in room:
                raise ValueError("room is missing players")
            wait_ticks = _require_int(room.get("wait_ticks", 0), "wait_ticks", 0)
            players = _require_int(room.get("players"), "players", 1)
            cost = self.room_cost(players)
            parsed.append((room_id, wait_ticks, cost))
        ordered = sorted(parsed, key=lambda item: (-item[1], item[0]))
        remaining = self.budget_ms
        scheduled: list[str] = []
        deferred: list[str] = []
        for room_id, _wait_ticks, cost in ordered:
            if cost <= remaining:
                scheduled.append(room_id)
                remaining -= cost
            else:
                deferred.append(room_id)
        return {"scheduled": scheduled, "deferred": deferred, "used_ms": self.budget_ms - remaining}


class MatchQueue:
    """MMR matchmaking queue: the longest-waiting player anchors a room and its window grows over time."""

    def __init__(self, room_size: int, base_window: int, window_step: int, step_sec: float, max_window: int) -> None:
        self.room_size = _require_int(room_size, "room_size", 2)
        self.base_window = _require_int(base_window, "base_window", 0)
        self.window_step = _require_int(window_step, "window_step", 0)
        self.max_window = _require_int(max_window, "max_window", 0)
        if self.max_window < self.base_window:
            raise ValueError("max_window must be >= base_window")
        self.step_sec = _require_number(step_sec, "step_sec")
        if self.step_sec <= 0:
            raise ValueError("step_sec must be positive")
        self._waiting: dict[str, tuple[int, float]] = {}

    def enqueue(self, player_id: str, mmr: int, now: float) -> None:
        pid = _require_identifier(player_id, "player_id")
        rating = _require_int(mmr, "mmr")
        moment = _require_number(now, "now")
        if pid in self._waiting:
            raise DuplicatePlayer(pid)
        self._waiting[pid] = (rating, moment)

    def window_for(self, joined_at: float, now: float) -> int:
        start = _require_number(joined_at, "joined_at")
        moment = _require_number(now, "now")
        return self._window_for(start, moment)

    def _window_for(self, joined_at: float, moment: float) -> int:
        elapsed = moment - joined_at
        if not math.isfinite(elapsed):
            raise ValueError("time span must be finite")
        quotient = elapsed / self.step_sec
        if not math.isfinite(quotient):
            raise ValueError("window step count must be finite")
        steps = max(0, math.floor(quotient))
        return min(self.max_window, self.base_window + self.window_step * steps)

    def tick(self, now: float) -> list[list[str]]:
        moment = _require_number(now, "now")
        formed: list[list[str]] = []
        while len(self._waiting) >= self.room_size:
            anchor = min(self._waiting, key=lambda pid: (self._waiting[pid][1], pid))
            anchor_mmr, anchor_at = self._waiting[anchor]
            window = self._window_for(anchor_at, moment)
            candidates = sorted(
                (
                    pid
                    for pid in self._waiting
                    if pid != anchor and abs(self._waiting[pid][0] - anchor_mmr) <= window
                ),
                key=lambda pid: (abs(self._waiting[pid][0] - anchor_mmr), self._waiting[pid][0], pid),
            )
            if len(candidates) < self.room_size - 1:
                break
            members = sorted([anchor, *candidates[: self.room_size - 1]])
            for member in members:
                del self._waiting[member]
            formed.append(members)
        return formed

    def waiting_count(self) -> int:
        return len(self._waiting)


class SessionPool:
    """Bounded session pool: expired sessions are evicted first, then least-recently-used."""

    def __init__(self, max_sessions: int, idle_ttl_sec: float) -> None:
        self.max_sessions = _require_int(max_sessions, "max_sessions", 1)
        self.idle_ttl_sec = _require_number(idle_ttl_sec, "idle_ttl_sec")
        if self.idle_ttl_sec <= 0:
            raise ValueError("idle_ttl_sec must be positive")
        self._sessions: OrderedDict[str, float] = OrderedDict()
        self.evicted_total = 0

    def _expired(self, now: float) -> list[str]:
        return [sid for sid, last in self._sessions.items() if now - last >= self.idle_ttl_sec]

    def connect(self, session_id: str, now: float) -> list[str]:
        sid = _require_identifier(session_id, "session_id")
        moment = _require_number(now, "now")
        if sid in self._sessions:
            raise DuplicateSession(sid)
        evicted: list[str] = []
        for stale in self._expired(moment):
            del self._sessions[stale]
            evicted.append(stale)
        while len(self._sessions) >= self.max_sessions:
            oldest, _ = self._sessions.popitem(last=False)
            evicted.append(oldest)
        self.evicted_total += len(evicted)
        self._sessions[sid] = moment
        return evicted

    def touch(self, session_id: str, now: float) -> None:
        sid = _require_identifier(session_id, "session_id")
        moment = _require_number(now, "now")
        if sid not in self._sessions:
            raise UnknownSession(sid)
        self._sessions[sid] = moment
        self._sessions.move_to_end(sid)

    def disconnect(self, session_id: str) -> bool:
        sid = _require_identifier(session_id, "session_id")
        if sid not in self._sessions:
            return False
        del self._sessions[sid]
        return True

    def sweep(self, now: float) -> list[str]:
        moment = _require_number(now, "now")
        expired = self._expired(moment)
        for stale in expired:
            del self._sessions[stale]
        self.evicted_total += len(expired)
        return expired

    def stats(self, now: float) -> dict[str, Any]:
        moment = _require_number(now, "now")
        active = sum(1 for last in self._sessions.values() if moment - last < self.idle_ttl_sec)
        return {"active": active, "capacity": self.max_sessions, "evicted_total": self.evicted_total}


def estimate_game_shards(
    peak_players: int,
    players_per_room: int,
    room_base_ms: float,
    per_player_ms: float,
    tick_budget_ms: float,
    target_utilization: float = DEFAULT_TARGET_UTILIZATION,
    headroom: float = DEFAULT_HEADROOM,
) -> dict[str, int]:
    """Estimate rooms per shard and shards needed for a peak player count."""
    peak = _require_int(peak_players, "peak_players", 0)
    per_room = _require_int(players_per_room, "players_per_room", 1)
    base = _require_number(room_base_ms, "room_base_ms")
    if base < 0:
        raise ValueError("room_base_ms must be >= 0")
    per_player = _require_number(per_player_ms, "per_player_ms")
    if per_player < 0:
        raise ValueError("per_player_ms must be >= 0")
    budget = _require_number(tick_budget_ms, "tick_budget_ms")
    if budget <= 0:
        raise ValueError("tick_budget_ms must be positive")
    utilization = _require_number(target_utilization, "target_utilization")
    if not 0.0 < utilization <= 1.0:
        raise ValueError("target_utilization must be in (0, 1]")
    margin = _require_number(headroom, "headroom")
    if margin < 1.0:
        raise ValueError("headroom must be >= 1.0")
    try:
        room_cost = base + per_player * per_room
    except OverflowError as exc:
        raise ValueError("room cost must be finite") from exc
    if not math.isfinite(room_cost):
        raise ValueError("room cost must be finite")
    if room_cost <= 0:
        raise ValueError("room cost must be positive")
    usable = budget * utilization
    if not math.isfinite(usable):
        raise ValueError("usable tick time must be finite")
    shard_fit = usable / room_cost
    if not math.isfinite(shard_fit):
        raise ValueError("rooms per shard must be finite")
    rooms_per_shard = max(1, math.floor(shard_fit))
    rooms_needed = (peak + per_room - 1) // per_room
    try:
        ratio = rooms_needed * margin / rooms_per_shard
    except OverflowError as exc:
        raise ValueError("shard ratio must be finite") from exc
    if not math.isfinite(ratio):
        raise ValueError("shard ratio must be finite")
    shards = max(1, math.ceil(ratio))
    return {"rooms_needed": rooms_needed, "rooms_per_shard": rooms_per_shard, "shards": shards}
