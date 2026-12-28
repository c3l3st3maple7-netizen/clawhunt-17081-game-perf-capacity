# 任务：游戏后端实时对局容量工程：滚动帧耗时窗口分位、Tick 预算房间调度、MMR 匹配队列、会话池与分片估算

## 背景

一款实时对战游戏的单服每帧预算只有几十毫秒：房间一多就开始丢帧，匹配队列里等久了的人和刚进来的人找不到一起打的房，掉线会话一直占着连接池，扩容又只能拍脑袋。团队要把帧耗时统计、Tick 排程、匹配、会话与容量估算做成可复现、可判分的环境。

本题交付一个纯内存的参考实现模块 `app/game_tick_capacity.py`（不访问网络、不读写数据库或文件、不读取系统时钟或随机源），以及配套的判分测试、变异测试、里程碑拆解、遥测回放、模型试做与反作弊审计记录。

## 环境约定

- Python 3.12（判分在 Python 3.12.x 上运行）；运行期仅使用 Python 标准库（`math`、`collections`、`typing`），**纯内存数据结构，不使用数据库**，无网络访问，无第三方 SDK。
- 交付目录 `app/`（包内模块 `game_tick_capacity.py`）；环境变量 `HARBOR_WORKDIR` 指向提交根目录，判分命令 `HARBOR_WORKDIR=<submission> python3 -m pytest tests/test_outputs.py -v`。
- 时间戳统一用 Unix 秒（`float`），所有时间由调用方以 `now` 显式传入，时区无关；实现**不得**导入 `time`、`datetime`、`random`、`secrets`、`uuid` 等时钟/随机源，也不得导入 `socket`、`urllib`、`http`、`requests`、`httpx`、`os`、`sys`、`subprocess`、`sqlite3`、`pickle`。
- 运行期配置只读环境变量，代码内不得出现任何真实凭证、真实个人数据或生产数据；参考解不得引用 `tests` 或 `HARBOR_WORKDIR`。
- 实现**不得**为通过测试而硬编码测试夹具的字符串字面量：参考解模块中不得出现测试夹具使用的房间、玩家、会话标识（见 `tests/test_outputs.py`，本说明不列举）。
- 所有数值运算为 IEEE-754 双精度 `float`（整数运算除外）；任何中间结果出现非有限值（`NaN`/`Inf`）时抛 `ValueError`。

## 模块公开符号总览

模块 `app/game_tick_capacity.py` 必须导出以下全部符号（名称与取值逐字一致）：

### 常量

| 常量 | 值 | 说明 |
|---|---|---|
| `WINDOW_STATS_KEYS` | `("count", "avg", "p50", "p95", "p99")` | `RollingWindow.stats()` 返回 dict 的键元组（顺序一致） |
| `SESSION_STATS_KEYS` | `("active", "capacity", "evicted_total")` | `SessionPool.stats()` 返回 dict 的键元组（顺序一致） |
| `PLAN_KEYS` | `("scheduled", "deferred", "used_ms")` | `TickBudget.plan()` 返回 dict 的键元组（顺序一致） |
| `SHARD_ESTIMATE_KEYS` | `("rooms_needed", "rooms_per_shard", "shards")` | `estimate_game_shards()` 返回 dict 的键元组（顺序一致） |
| `AVG_DECIMALS` | `2` | `RollingWindow.stats()["avg"]` 的 `round` 小数位数 |
| `DEFAULT_TARGET_UTILIZATION` | `0.8` | `estimate_game_shards` 的 `target_utilization` 默认值 |
| `DEFAULT_HEADROOM` | `1.2` | `estimate_game_shards` 的 `headroom` 默认值 |

### 异常

- `class DuplicatePlayer(Exception)`：`enqueue` 遇到已等待的 `player_id` 时抛出；**唯一参数为冲突的 `player_id`**（`DuplicatePlayer(pid)`）。
- `class DuplicateSession(Exception)`：`connect` 遇到已存在的 `session_id` 时抛出；唯一参数为冲突的 `session_id`。
- `class UnknownSession(Exception)`：`touch` 遇到不存在的 `session_id` 时抛出；唯一参数为 `session_id`。
- 以上异常均直接继承 `Exception`（不是 `ValueError` 子类）；**所有参数校验失败一律抛 `ValueError`**。

### 类与公共函数（签名与默认值逐字一致）

```python
class RollingWindow:
    def __init__(self, window_sec: float, capacity: int) -> None: ...
    def add(self, value_ms: float, now: float) -> int: ...
    def percentile(self, p: float, now: float) -> float: ...
    def stats(self, now: float) -> dict[str, Any]: ...

class TickBudget:
    def __init__(self, base_room_ms: float, per_player_ms: float, budget_ms: float) -> None: ...
    def room_cost(self, players: int) -> float: ...
    def plan(self, rooms: list[dict[str, Any]]) -> dict[str, Any]: ...

class MatchQueue:
    def __init__(self, room_size: int, base_window: int, window_step: int, step_sec: float, max_window: int) -> None: ...
    def enqueue(self, player_id: str, mmr: int, now: float) -> None: ...
    def window_for(self, joined_at: float, now: float) -> int: ...
    def tick(self, now: float) -> list[list[str]]: ...
    def waiting_count(self) -> int: ...

class SessionPool:
    def __init__(self, max_sessions: int, idle_ttl_sec: float) -> None: ...
    def connect(self, session_id: str, now: float) -> list[str]: ...
    def touch(self, session_id: str, now: float) -> None: ...
    def disconnect(self, session_id: str) -> bool: ...
    def sweep(self, now: float) -> list[str]: ...
    def stats(self, now: float) -> dict[str, Any]: ...

def estimate_game_shards(peak_players: int, players_per_room: int, room_base_ms: float, per_player_ms: float,
                         tick_budget_ms: float, target_utilization: float = DEFAULT_TARGET_UTILIZATION,
                         headroom: float = DEFAULT_HEADROOM) -> dict[str, int]: ...
```

### 公开属性

- `RollingWindow`：`window_sec`（float）、`capacity`（int）。
- `TickBudget`：`base_room_ms`、`per_player_ms`、`budget_ms`（均为 float）。
- `MatchQueue`：`room_size`、`base_window`、`window_step`、`max_window`（int）、`step_sec`（float）。
- `SessionPool`：`max_sessions`（int）、`idle_ttl_sec`（float）、`evicted_total`（int，初值 0，累计被淘汰的会话数）。
- 所有实例之间完全独立，不使用类级共享可变状态。

## 输入校验通则（所有接口共同遵守）

1. **标识字符串**（`room_id`、`player_id`、`session_id`）：必须满足 `isinstance(x, str)` 且 `x.strip()` 非空。空串 `""`、纯空白 `"   "`、`None`、`int`、`bytes` 等一律 `ValueError`。原始字符串**原样使用**（不 `strip`、不改大小写、不做 Unicode 归一化）；`strip()` 仅用于拒绝全空白。
2. **整型参数**（`capacity`、`players`、`wait_ticks`、`room_size`、`base_window`、`window_step`、`max_window`、`mmr`、`max_sessions`、`peak_players`、`players_per_room`）：必须满足 `isinstance(x, int) and not isinstance(x, bool)`。**`bool` 不是整数**（`True`/`False` 拒绝）；`float` 即使是整数值（如 `1.0`）也拒绝。不满足 → `ValueError`。
3. **实数参数**（`window_sec`、`value_ms`、`now`、`p`、`base_room_ms`、`per_player_ms`、`budget_ms`、`step_sec`、`joined_at`、`idle_ttl_sec`、`room_base_ms`、`tick_budget_ms`、`target_utilization`、`headroom`）：必须是 `int` 或 `float`（**不是 `bool`**）且 `math.isfinite(x)` 为真；拒绝 `NaN`、`Inf`、`-Inf`；统一转成 `float` 后再参与运算与比较。不满足 → `ValueError`。
4. **校验先于副作用**：任何参数校验失败都不得改变对象状态（不写入、不删除、不清理过期样本、不递增计数器、不改变 LRU 顺序）。实现的校验必须全部在任何修改之前完成。
5. 校验失败的异常类型一律为 `ValueError`（`assert`、`TypeError`、`KeyError`、`OverflowError`、`ZeroDivisionError` 泄漏均视为缺陷）。
6. **溢出守卫**：任何由合法输入计算出的中间量（`room_cost`、`usable`、时间跨度、步数商、比率等）若不为有限值，抛 `ValueError`，不得泄漏 `OverflowError`。

## 1. `RollingWindow(window_sec: float, capacity: int)` — 滚动帧耗时窗口

### 1.1 构造

- `window_sec`：有限实数且 `> 0`（`0`、负数、`NaN`、`Inf`、`bool` → `ValueError`）；保存为 `self.window_sec`（float）。
- `capacity`：整型且 `>= 1`（`0`、负数、`bool`、`float` → `ValueError`）；保存为 `self.capacity`（int）。
- 初始窗口为空（`stats(now)["count"] == 0`）。

### 1.2 `add(value_ms: float, now: float) -> int`

按顺序校验 `value_ms`（有限实数且 `>= 0`；`0.0` 合法，负数/`NaN`/`Inf`/`bool` → `ValueError`）与 `now`（有限实数）。校验失败不得改变窗口（不清理、不追加、不丢弃）。

校验通过后：

1. **清理**：丢弃所有不满足 `now - ts <= window_sec` 的既有样本（**等号保留**：`now - ts == window_sec` 的样本仍保留；超过则丢弃）。清理按样本是否满足条件逐条执行，与插入顺序无关；`now < ts`（乱序时间戳）时 `now - ts < 0 <= window_sec`，样本被保留。
2. **追加**：把 `(float(now), float(value_ms))` 追加到样本序列尾部（按插入顺序保存）。
3. **容量上限**：当样本数 `> capacity` 时，丢弃**最早插入**的样本（队首），直到样本数等于 `capacity`（按插入顺序丢弃，与时间戳大小无关）。
4. 返回本次操作后窗口内的样本数（`int`，满足 `1 <= n <= capacity`）。

### 1.3 `percentile(p: float, now: float) -> float`

按顺序校验 `p`（有限实数且 `0 < p <= 100`；`0`、负数、`100.1`、`NaN`、`Inf`、`bool` → `ValueError`）与 `now`（有限实数）。然后先按 §1.2 第 1 步清理窗口，再计算：

- 窗口为空：返回 `0.0`（不抛异常，`now` 仍必须合法）。
- 非空：把样本值按升序排序（`float` 列表）；`n = len(values)`；`rank = max(1, ceil(p / 100 * n))`（nearest-rank，`math.ceil`；`p` 参与浮点运算）；返回 `values[rank - 1]`（float）。
- 示例：`n = 10` 时 `p50 → rank 5 → values[4]`，`p95 → rank ceil(9.5) = 10 → values[9]`，`p99 → values[9]`，`p100 → values[9]`；`n = 1` 时任意 `p ∈ (0, 100]` 都返回唯一值。
- `percentile` 不修改样本（除清理过期样本外）。

### 1.4 `stats(now: float) -> dict[str, Any]`

校验 `now`，清理窗口后返回**新建的 dict**，键集合与顺序严格等于 `WINDOW_STATS_KEYS`：

```
count, avg, p50, p95, p99
```

- `count`：当前窗口样本数（int）。
- `avg`：`count == 0` 时为 `0.0`；否则 `round(sum(values) / count, AVG_DECIMALS)`，即 `round(sum(values) / count, 2)`（Python 内置 `round`，banker's rounding）。
- `p50`、`p95`、`p99`：分别等于 `percentile(50, now)`、`percentile(95, now)`、`percentile(99, now)`（窗口为空时均为 `0.0`）。
- 修改返回的 dict 不影响窗口内部状态；再次调用返回最新统计。

## 2. `TickBudget(base_room_ms, per_player_ms, budget_ms)` — Tick 预算房间调度

### 2.1 构造

- `base_room_ms`：有限实数且 `>= 0`；保存为 float。
- `per_player_ms`：有限实数且 `>= 0`；保存为 float。
- `budget_ms`：有限实数且 `> 0`；保存为 float。
- 任一违反 → `ValueError`。

### 2.2 `room_cost(players: int) -> float`

- 校验 `players`：整型且 `>= 1`（`0`、负数、`bool`、`float` → `ValueError`）。
- 返回 `base_room_ms + per_player_ms * players`（float，不取整）；结果非有限 → `ValueError`。`room_cost` 无副作用。

### 2.3 `plan(rooms: list[dict[str, Any]]) -> dict[str, Any]`

**校验（全部在任何计算之前，任一失败 → `ValueError`）**：

1. `rooms` 必须是 `list` 或 `tuple`（`dict`、`str`、`set`、生成器等一律 `ValueError`，不按字符/键迭代）。
2. 每个元素必须是 `dict`。
3. 键 `room_id`：非空 str（通则 1），**必填**（缺失/`None`/空白 → `ValueError`）。
4. 键 `players`：整型且 `>= 1`（通则 2），**必填**（缺失/`0`/`bool`/`float` → `ValueError`）。
5. 键 `wait_ticks`：**可选**，缺省为 `0`；若存在必须为整型且 `>= 0`（`bool`、`float`、负数 → `ValueError`）。
6. 其他键一律忽略；不修改输入 `rooms` 与其中的 dict。

**算法**：

1. 计算每个房间的 `cost = room_cost(players)`。
2. 按 `(-wait_ticks, room_id)` 升序排序——等待 tick 多的优先；`wait_ticks` 相同按 `room_id` 的 Python 字符串字典序（Unicode 码点）升序；两者都相同则保持输入顺序（排序稳定）。
3. 贪心装入：`remaining = budget_ms`；按排序顺序逐个房间判断：若 `cost <= remaining`（**含等号**，恰好装下也排入），加入 `scheduled` 并 `remaining -= cost`；否则加入 `deferred` 并**继续检查后续房间**（不因一个房间装不下而停止）。
4. 返回 dict，键顺序严格为 `PLAN_KEYS`：`scheduled`（排入的 `room_id` 列表，按装入选定顺序）、`deferred`（被推迟的 `room_id` 列表，按上述排序顺序）、`used_ms = budget_ms - remaining`（float）。
5. 空 `rooms`（`[]` 或 `()`）合法 → `{"scheduled": [], "deferred": [], "used_ms": 0.0}`。

## 3. `MatchQueue(room_size, base_window, window_step, step_sec, max_window)` — MMR 匹配队列

### 3.1 构造

- `room_size`：整型且 `>= 2`（`0`、`1`、负数、`bool`、`float` → `ValueError`）；保存为 int。
- `base_window`：整型且 `>= 0`；保存为 int。
- `window_step`：整型且 `>= 0`；保存为 int。
- `max_window`：整型且 `>= 0`，且必须 `max_window >= base_window`（相等合法，`max_window < base_window` → `ValueError`）；保存为 int。
- `step_sec`：有限实数且 `> 0`；保存为 float。
- 任一违反 → `ValueError`。初始队列为空（`waiting_count() == 0`）。

### 3.2 `enqueue(player_id: str, mmr: int, now: float) -> None`

- 按顺序校验：`player_id`（通则 1）、`mmr`（整型，通则 2；**允许为任意整数，含 0 与负数**）、`now`（有限实数）。校验失败不改变队列。
- 若 `player_id` 已在等待队列中 → `raise DuplicatePlayer(pid)`（唯一参数为 `player_id`）；已有条目（评分、入队时间）保持不变。
- 否则记录 `(int(mmr), float(now))`，该玩家的等待起点为 `now`。

### 3.3 `window_for(joined_at: float, now: float) -> int`

- 校验 `joined_at`、`now` 为有限实数。
- 计算 `elapsed = now - joined_at`；若 `elapsed` 非有限 → `ValueError`；`quotient = elapsed / step_sec`；若 `quotient` 非有限 → `ValueError`。
- `steps = max(0, floor(quotient))`（`math.floor`；`elapsed < 0` 时钳制为 `0`；**步边界含等号**：`elapsed == step_sec` 时 `steps == 1`）。
- 返回 `min(max_window, base_window + window_step * steps)`（int；结果不超过 `max_window`）。

### 3.4 `tick(now: float) -> list[list[str]]`

校验 `now`（有限实数）。循环执行直到不能再组房：

1. 若等待人数 `< room_size`，停止。
2. **锚点**：等待最久的玩家 = `joined_at` 最小者；`joined_at` 相同取 `player_id` 字典序最小者（即 `min` 按 `(joined_at, player_id)` 升序）。
3. 锚点的匹配窗口 `window = window_for(anchor_joined_at, now)`（按锚点自己的入队时间计算）。
4. **候选**：队列中除锚点外，`abs(mmr - anchor_mmr) <= window`（**含等号**）的所有玩家；按 `(abs(mmr - anchor_mmr), mmr, player_id)` 升序排序——MMR 差最小优先，差相同取 MMR 较小者，再相同取 `player_id` 字典序较小者。
5. 若候选不足 `room_size - 1` 人：**停止本 tick**（不再尝试其他锚点，返回已组成的房间列表）。
6. 取候选前 `room_size - 1` 人，与锚点组成一房：成员列表按 `player_id` 字典序升序排序（`sorted(...)`）；从等待队列移除全部成员；把该成员列表追加到结果。
7. 继续循环（同一 `tick` 可组成多房），直到剩余人数不足 `room_size` 或下一个锚点凑不齐。
8. 返回组成的房间列表（`list[list[str]]`）；无从组房时返回 `[]`。

### 3.5 `waiting_count() -> int`

返回当前等待队列中的玩家数（int）。

## 4. `SessionPool(max_sessions, idle_ttl_sec)` — 会话池（TTL + LRU）

### 4.1 构造

- `max_sessions`：整型且 `>= 1`；保存为 int。
- `idle_ttl_sec`：有限实数且 `> 0`；保存为 float。
- 任一违反 → `ValueError`。`evicted_total = 0`。内部按"最近使用顺序"维护有序表：队首 front = 最久未使用（LRU），队尾 back = 最近使用（MRU）；每个条目保存 `last_active`（最近一次 `connect`/`touch` 传入的 `now`）。

### 4.2 `connect(session_id: str, now: float) -> list[str]`

按顺序校验 `session_id`（通则 1）与 `now`（有限实数）；校验失败不得改变池状态。

1. **重复检查**：若 `session_id` 已在池中（**包括已过期但尚未清理的条目**）→ `raise DuplicateSession(sid)`（唯一参数为 `session_id`），**不得先清理过期会话**（状态不变）。
2. **清理过期**：移除池中所有满足 `now - last_active >= idle_ttl_sec`（**等号即过期**）的会话，按 LRU 顺序（队首→队尾）把它们的 id 追加到返回列表。
3. **LRU 淘汰**：若清理后仍 `len >= max_sessions`，循环弹出队首（最久未使用）会话并追加其 id，直到空出位置。
4. `evicted_total += len(evicted)`（步骤 2 与 3 淘汰的全部会话都计入）。
5. 把新会话插入队尾，`last_active = now`。
6. 返回本次被淘汰的 id 列表（先过期清理、后 LRU 淘汰的顺序；无淘汰返回 `[]`）。

### 4.3 `touch(session_id: str, now: float) -> None`

- 校验 `session_id` 与 `now`（校验失败不改变状态）。
- `session_id` 不在池中 → `raise UnknownSession(sid)`（唯一参数为 `session_id`）。
- 在池中（包括已过期但尚未清理的条目）：把 `last_active` 更新为 `now`（**复活**：若曾过期但未被清理，touch 后重新计为活跃），并把该会话移到队尾（MRU）。不改变 `evicted_total`。

### 4.4 `disconnect(session_id: str) -> bool`

- 校验 `session_id`（通则 1）。
- 存在（无论是否过期）→ 从池中删除并返回 `True`；不存在 → 返回 `False`。
- 不计入 `evicted_total`，不改变其他会话的顺序与 `last_active`。

### 4.5 `sweep(now: float) -> list[str]`

- 校验 `now`。
- 移除池中所有满足 `now - last_active >= idle_ttl_sec` 的会话（按 LRU 顺序返回被移除的 id 列表）。
- `evicted_total += 移除数量`；无过期返回 `[]`。

### 4.6 `stats(now: float) -> dict[str, Any]`

- 校验 `now`；**不修改池状态**（不清理过期条目）。
- 返回新建 dict，键顺序严格为 `SESSION_STATS_KEYS`：
  - `active`：满足 `now - last_active < idle_ttl_sec` 的会话数（已过期但未清理的不计入；int）。
  - `capacity`：`max_sessions`（int）。
  - `evicted_total`：累计淘汰数（int）。
- 修改返回的 dict 不影响池内部状态。

## 5. `estimate_game_shards(...) -> dict[str, int]` — 分片估算

```python
def estimate_game_shards(peak_players: int, players_per_room: int, room_base_ms: float, per_player_ms: float,
                         tick_budget_ms: float, target_utilization: float = DEFAULT_TARGET_UTILIZATION,
                         headroom: float = DEFAULT_HEADROOM) -> dict[str, int]
```

校验顺序（任一失败 → `ValueError`）：

1. `peak_players`：整型且 `>= 0`。
2. `players_per_room`：整型且 `>= 1`。
3. `room_base_ms`：有限实数且 `>= 0`。
4. `per_player_ms`：有限实数且 `>= 0`。
5. `tick_budget_ms`：有限实数且 `> 0`。
6. `target_utilization`：有限实数且 `0 < target_utilization <= 1`（`0`、负数、`> 1`、`NaN`、`Inf`、`bool` → `ValueError`）。
7. `headroom`：有限实数且 `>= 1.0`（`0.99`、`0`、负数、`NaN`、`Inf`、`bool` → `ValueError`；`1.0` 合法）。

计算（逐字）：

```
room_cost = room_base_ms + per_player_ms * players_per_room        # 必须有限且 > 0，否则 ValueError
usable = tick_budget_ms * target_utilization                        # 必须有限
rooms_per_shard = max(1, math.floor(usable / room_cost))           # 商必须有限
rooms_needed = (peak_players + players_per_room - 1) // players_per_room   # 精确整数上取整，peak==0 时为 0
ratio = rooms_needed * headroom / rooms_per_shard                   # 必须有限
shards = max(1, math.ceil(ratio))
```

- 返回 dict，键顺序严格为 `SHARD_ESTIMATE_KEYS`：`rooms_needed`、`rooms_per_shard`、`shards`（均为 int）。
- `rooms_per_shard` 至少为 `1`（`usable < room_cost` 时取 1）；`shards` 至少为 `1`（`peak_players == 0` 或 `rooms_needed == 0` 时 `ratio == 0.0` → `shards == 1`）。
- `room_cost <= 0`（即 `room_base_ms == 0` 且 `per_player_ms == 0`）→ `ValueError`（不得除以 0）。
- `headroom == 1.0` 合法（无预留）；`headroom == 1.2` 为默认值。

## 6. 边界条件汇总

| 场景 | 约定 |
|---|---|
| `now - ts == window_sec` | 保留样本（`<=`） |
| `now - ts > window_sec` | 丢弃样本 |
| `add` 后样本数超过 `capacity` | 丢弃最早插入的样本（队首），返回 `capacity` |
| `add(value_ms=0.0, ...)` | 合法（`>= 0`） |
| `add` 的 `value_ms < 0` | `ValueError`，窗口状态不变 |
| 空窗口 `percentile(p, now)` | 返回 `0.0`（`p`、`now` 仍须合法） |
| `percentile` 的 `p <= 0` / `> 100` / `NaN` / `Inf` / `bool` | `ValueError` |
| `percentile` 的 `p == 100` | 合法；返回最大值（rank = n） |
| `stats` 空窗口 | `{"count": 0, "avg": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0}` |
| `stats()["avg"]` | `round(sum(values) / count, 2)`（如 `1, 2, 2 → 1.67`） |
| `window_sec <= 0` / `capacity < 1` | `ValueError` |
| `TickBudget` 的 `budget_ms <= 0` | `ValueError` |
| `room_cost` 的 `players < 1` / `bool` / `float` | `ValueError` |
| `plan` 的 `cost == remaining` | 排入（`<=`） |
| `plan` 中高优先级房间装不下 | 记入 `deferred`，继续检查后续房间 |
| `plan` 的 `(-wait_ticks, room_id)` 完全相等 | 保持输入顺序（稳定排序） |
| `plan` 的 `wait_ticks` 缺省 | 视为 `0`；存在但负数/`bool`/`float` → `ValueError` |
| `plan` 的 `rooms` 为 `dict`/`str`/`set`/生成器 | `ValueError` |
| `plan` 不修改输入 | 输入 `rooms` 与其中 dict 保持不变 |
| `MatchQueue` 的 `room_size < 2` | `ValueError` |
| `max_window < base_window` | `ValueError`；相等合法 |
| `window_for` 的 `elapsed == step_sec` | `steps == 1`（步边界含等号） |
| `window_for` 的 `elapsed < 0` | `steps == 0`（钳制），返回 `base_window` |
| `window_for` 达到 `max_window` | 封顶，不再增长 |
| `enqueue` 重复 `player_id` | `DuplicatePlayer(pid)`，原条目不变 |
| `enqueue` 的 `mmr` 为负 / `0` | 合法；`bool` / `float` → `ValueError` |
| `tick` 的锚点 `abs(mmr 差) == window` | 候选（`<=`） |
| `tick` 的锚点凑不齐 `room_size - 1` 人 | 停止本 tick（不尝试其他锚点） |
| `tick` 一房成员 `player_id` | 按字典序升序排序 |
| `tick` 一次可组多房 | 按锚点顺序依次组房，直到不能组 |
| `enqueue` 参数非法且 `player_id` 已在队列中 | 先校验 → `ValueError`（不是 `DuplicatePlayer`） |
| `SessionPool` 的 `max_sessions < 1` / `idle_ttl_sec <= 0` | `ValueError` |
| `connect` 的 `session_id` 已存在（含已过期未清理） | `DuplicateSession(sid)`，不清理、不改变状态 |
| `now - last_active == idle_ttl_sec` | 过期（`>=`）：`connect` 清理 / `sweep` 移除 / `stats` 不计 `active` |
| `connect` 满员 | 先清过期（按 LRU 顺序），再从队首 LRU 淘汰 |
| `connect` 返回列表 | 先过期清理、后 LRU 淘汰的顺序；`evicted_total` 累加其长度 |
| `touch` 已过期未清理的会话 | 合法：更新 `last_active` 并移到 MRU（复活） |
| `touch` 未知会话 | `UnknownSession(sid)` |
| `disconnect` 未知会话 | 返回 `False`；不计入 `evicted_total` |
| `sweep` 无过期 | 返回 `[]`，`evicted_total` 不变 |
| `stats(now)` | 不清理过期条目；`active` 只计 `now - last_active < idle_ttl_sec` |
| `estimate_game_shards` 的 `peak_players == 0` | `rooms_needed = 0`，`shards = 1` |
| `estimate_game_shards` 的 `room_cost == 0` | `ValueError` |
| `estimate_game_shards` 的 `usable < room_cost` | `rooms_per_shard = 1` |
| `estimate_game_shards` 的 `headroom == 1.0` | 合法；`< 1.0` → `ValueError` |
| `estimate_game_shards` 的 `target_utilization == 1.0` | 合法；`> 1.0` → `ValueError` |
| 任一接口的 `bool` 传入整型/实数参数 | `ValueError`（`True`/`False` 不得当作 1/0） |
| 任一接口的 `NaN`/`Inf`/`-Inf` | `ValueError` |

## 7. 判分与门禁

```sh
HARBOR_WORKDIR=<submission> python3 -m pytest tests/test_outputs.py -v
```

判分包含：

- **包级检查**：`task.yaml` / 里程碑 DAG 与显式 `edges` / 遥测记录（8 字段）/ 变异报告（全部被杀）/ 审计记录（模型试做 completed+passed、反作弊 checks 全部 pass）/ 来源与许可 / `instruction.md` 公开 API 文档 / 环境清单与自检 / README 交付说明 / 禁网夹具与确定性 / starter 桩 / 参考解安全扫描。
- **行为测试**：`RollingWindow`（构造校验、等号边界、capacity 丢最旧、nearest-rank 分位与空窗口、`stats` 键序与 `avg` 舍入、零/负/溢出校验）、`TickBudget`（构造与 `room_cost` 校验、`(-wait_ticks, room_id)` 排序与稳定 tie-break、等号装下、贪心继续、`wait_ticks` 缺省、输入校验与不修改输入）、`MatchQueue`（窗口增长/封顶/步边界/负跨度、重复入队、锚点 tie-break、最近 MMR 选取与 tie-break、成员排序、锚点凑不齐停止、多房、边界等号、校验）、`SessionPool`（TTL 等号过期、过期优先清理、LRU 淘汰、touch 刷新与复活、disconnect、sweep、stats 键序与 active、校验先于副作用）、`estimate_game_shards`（逐字公式、整数上取整、`rooms_per_shard`/`shards` 下限、零/溢出守卫、参数校验）、端到端组合场景。
- **门禁**：`ruff` 0、`mypy` 0、空提交必须失败、参考解全量通过、变异测试 kill_rate 1.0、里程碑遥测 6/6 exit 0。

## 8. 交付物

- `app/game_tick_capacity.py`：实现全部公开接口
- `tests/test_outputs.py`：判分测试全部通过
- `scripts/run.sh`：一键复现 gates（结构校验 → 空提交必失败 → 参考解注入 → 变异测试 → 参考解 pytest -v → ruff → mypy）
- 任务包其余文件：`task.yaml`、`milestones.json`、`environment/`、`solution/`、`starter/`、`scripts/`、`docs/`、`README.md`、`LICENSE`、`.github/workflows/ci.yml`

## 9. 范围与限制

- 纯内存、单进程、离线环境；不涉及数据库、网络、持久化或跨进程共享。
- 所有结构**不保证线程安全**（需要并发时由调用方加锁）。
- 不承诺超出 IEEE-754 双精度可表示范围的极大整数或极大实数；此类输入按通则第 6 条抛 `ValueError`。
- 时间戳允许为负（Unix 秒语义）；乱序 `now` 的样本按 §1.2 规则处理。
- `estimate_game_shards` 的 `ratio` 使用 IEEE-754 双精度运算；测试的精确边界只使用二进制可精确表示的值（如 `headroom = 1.0`、`1.25`、`1.5`、`target_utilization = 0.5`、`0.75`、`0.8`）。
