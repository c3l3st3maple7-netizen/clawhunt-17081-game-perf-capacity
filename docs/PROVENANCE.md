# 可追溯性 / Provenance · #17081

| 项 | 内容 |
|---|---|
| 任务 ID | 17081 |
| 标题 | 游戏后端实时对局容量工程：滚动帧耗时窗口分位、Tick 预算房间调度、MMR 匹配队列、会话池与分片估算 |
| 类型 / 领域 | 性能与容量工程 · 游戏后端 · expert · Ultra Long Horizon（估算 18h / 72h 窗口） |
| 作者 | maple-api（原创，2026-12-27 初版；2026-12-28 第三方对抗性 QA 加固） |
| 初版位置 | 本地 PoC `bids-20261227/17081`（归档，不改动） |
| 加固版本 | `poc-17081`（本仓库，公开 GitHub 仓库交付） |
| 构造方式 | 依据题面规格从零编写参考解、判分测试、变异体、遥测回放与审计记录；未使用任何第三方代码、题面或数据集 |
| 外部素材 | 无。所有房间、玩家、会话标识、帧耗时样本、MMR 评分、Tick 预算、时间戳与容量数值均为测试内联生成的虚构夹具 |
| 真实数据 / 凭证 / 隐私 | 无（审计脚本对夹具字面量与凭证形态做静态扫描，0 命中） |
| 运行期依赖 | Python 3.12 标准库（`math`、`collections`、`typing`）；纯内存，无数据库、无网络 |
| 判分工具依赖 | pytest、ruff、mypy、PyYAML（MIT 系许可，仅开发/判分） |
| 授权 | 见根目录 `LICENSE` 与 `docs/SOURCES.md`：允许买方用于 AI 模型训练与评测、改写加工与再分发 |
| 复现产物 | `docs/test-results.txt`（`sh scripts/run.sh` 原样输出，绝对路径已脱敏）、`docs/mutation_report.json`、`docs/run-telemetry.jsonl`、`docs/audit_record.json` |
| 提交历史 | 公开仓库 `clawhunt-17081-game-perf-capacity` 的 Git 提交保留每一步构造记录 |

## 对抗性 QA 加固记录（2026-12-28）

| # | 发现 | 处置 |
|---|---|---|
| 1 | 初版 `instruction.md`（2,116 字符）只有 5 条目标概述：未列 7 个公共常量取值、3 个异常的参数约定、5 个类/17 个方法/1 个函数的签名与默认值、校验通则、`RollingWindow` 清理/容量丢弃顺序/nearest-rank/`stats` 键序与 `avg` 舍入、`TickBudget` 排序与稳定 tie-break、`MatchQueue` 窗口/锚点/候选/成员排序/停止条件、`SessionPool` TTL 等号与 LRU/复活语义、`estimate_game_shards` 逐字公式与零成本约定 → 仅依据题面的模型必然口径不一致 | 重写 `instruction.md`（18,396 字符）：逐字列全上述规格、校验顺序、溢出守卫与边界汇总表；`test_instruction_documents_public_api` 校验 54 个符号 + 26 个短语，`validate_structure.py` 每次 gate 复核 48 个符号 |
| 2 | `bool` 被当作整数/实数接受：`RollingWindow(True, 10)`、`capacity=True`、`TickBudget(0, 0, True)`、`room_cost(True)`、`MatchQueue(True, ...)`、`enqueue(pid, True, ...)`、`SessionPool(True, 30)`、`estimate_game_shards(True, ...)`、`headroom=False`、`target_utilization=True` → bool 静默变成 1/0，绕过边界 | `_require_int`（`isinstance(value, bool)` 拒绝）与 `_require_number`（拒绝 bool）统一守卫；全部入口的 `True`/`False` 参数化测试覆盖并 `ValueError` |
| 3 | `NaN`/`Inf` 绕过：`RollingWindow(window_sec=nan, ...)` 因 `nan <= 0` 为 False 被接受，样本永不过期（`now - ts <= nan` 恒 False 反而全部清空）；`add(value_ms=nan/inf)` 因 `nan < 0` 为 False 入库；`add(..., now=nan)` 触发清理把所有样本静默清空；`TickBudget(1, 1, inf)` 被接受；`MatchQueue(..., step_sec=nan/inf, ...)` 被接受；`idle_ttl_sec=nan` 永不；`estimate_game_shards(..., headroom=inf)` 使 `math.ceil(inf)` 抛 `OverflowError` 泄漏 | `_require_number` 用 `math.isfinite` 拒绝 NaN/±Inf；`now`/`value_ms`/`window_sec`/`step_sec`/`idle_ttl_sec`/`headroom`/`target_utilization` 全部经此校验；测试断言校验失败后对象状态完全不变 |
| 4 | 空白/非 str 标识被接受或强转：初版 `enqueue("", ...)`/`enqueue("   ", ...)`/`enqueue(None, ...)` 可入队；`plan` 用 `str(r["room_id"])` 把 `5`/`None` 强转为 `"5"`/`"None"`；`connect("", ...)` 可建会话；`touch(None, ...)` 抛 `UnknownSession(None)` 而非 `ValueError` | `_require_identifier` 要求 `isinstance(x, str)` 且 `strip()` 非空（原样使用、不 strip）；统一用于 `room_id`/`player_id`/`session_id`；全部先校验后副作用，一律 `ValueError` |
| 5 | `plan()` 校验缺失：`rooms` 为 `dict`/`str`/`set`/生成器时直接迭代（字符串按字符、dict 按键）；元素非 dict 抛 `AttributeError`/`TypeError`；缺 `room_id`/`players` 抛 `KeyError`；`players=True` 被 `int(True)` 当 1；`players=1.5` 被接受；`wait_ticks="5"` 在排序时抛 `TypeError`，`wait_ticks=1.9` 被 `int()` 截断，负数/`bool` 被接受；第二个房间非法时若第一个已排入仍会先改局部状态 | 全量前置校验：`rooms` 仅 `list`/`tuple`；元素必须 `dict`；`room_id` 非空 str 必填；`players` int≥1 必填；`wait_ticks` 可缺省为 0、若存在 int≥0；任一失败 → `ValueError`；额外键忽略、输入不变 |
| 6 | `TickBudget.room_cost(players)` 接受 float/bool：`room_cost(1.5)` 返回 `base + per_player*1.5`、`room_cost(True)` 当 1；`room_cost(10**400)` 抛 `OverflowError`、`TickBudget(1e308,1e308,1.0).room_cost(2)` 返回 `inf` 而非报错；初版 `round(..., 6)` 取整未在题面出现 | `_require_int(players, "players", 1)`；`try/except OverflowError` + `math.isfinite(cost)` 守卫；题面逐字 `base_room_ms + per_player_ms * players`（不取整） |
| 7 | `TickBudget.plan` 的 `used_ms` 与取整口径未定义（初版对 cost/remaining 做 `round(..., 6)`）；空 `rooms`、全部装不下、`cost == remaining` 等边界未写进题面；`wait_ticks` 缺省值与稳定排序未写 | 题面逐字定义 `remaining = budget_ms`、`used_ms = budget_ms - remaining`、稳定排序 `(-wait_ticks, room_id)`、`cost <= remaining` 含等号、贪心继续检查后续房间；6 条 `tick_budget` 测试锁定（含等号装下、贪心跳过超大房、缺省 `wait_ticks=0`、`room_id` tie-break、输入不被修改） |
| 8 | `MatchQueue` 构造校验缺口：`room_size=2.5` 被 `int()` 截为 2、`base_window=1.5` 截为 1、`max_window=nan` 通过 `nan < base` 为 False、`step_sec=nan/inf` 通过 `<= 0` 为 False、`window_step=True` 被接受 | 全部参数经 `_require_int`（room_size≥2, base/window_step/max≥0, max≥base）/`_require_number`（step_sec>0 有限）；`max_window == base_window` 合法并测试 |
| 9 | `MatchQueue.enqueue` 无参数校验：`mmr=1.5`/`True` 被 `int()` 截断、`now=nan` 入库破坏锚点比较（`nan` 排序行为未定义）、`player_id=""`/`None` 可入队；校验与重复检查的先后顺序未定义 | 先校验 `player_id`/`mmr`（整型，负值合法）/`now` 再查重；`DuplicatePlayer(pid)` 唯一参数为冲突 id；校验失败不改变队列；重复入队保留原 `(mmr, joined_at)` |
| 10 | `MatchQueue.window_for` 实现用 `int((now - joined_at) // step_sec)`：`now` 与 `joined_at` 合法但差值溢出为 `inf` 时 `int(inf)` 抛 `OverflowError`；`elapsed < 0` 钳制为 0 未写；步边界含等号未写；无参数校验 | 显式 `math.isfinite(elapsed)`、`math.isfinite(quotient)` 守卫 → `ValueError`；题面写 `steps = max(0, floor(elapsed / step_sec))`、`min(max_window, base_window + window_step * steps)`；测试覆盖 9.999/10.0/19.999/20.0 边界、负跨度、极端值、`1e-308` 步长 |
| 11 | `MatchQueue.tick` 语义缺口：锚点 `(joined_at, player_id)`、候选排序 `(abs diff, mmr, player_id)`、`abs(mmr 差) <= window` 含等号、成员 `sorted` 升序、锚点凑不齐即停止（不试其他锚点）、一 tick 可组多房、无候选时的返回值 —— 均只在代码里，题面无规定；`tick(now)` 无校验 | 全部写入题面并由 8 条 `match_queue` 测试锁定；`tick` 先校验 `now`；`tick` 极端跨度溢出抛 `ValueError` 而非 `OverflowError` |
| 12 | `SessionPool` 构造校验缺口：`max_sessions=1.5` 截为 1、`max_sessions=True` 当 1；`idle_ttl_sec=nan` 永不；`idle_ttl_sec=inf` 被视为永不过期；无参数校验 | `_require_int(max_sessions, ≥1)`、`_require_number(idle_ttl_sec)` + `> 0`；全部测试 `bool`/`NaN`/`Inf` 拒绝 |
| 13 | `SessionPool.connect` 语义缺口：重复检查（含"已过期但未清理"的 id 仍算重复）与过期清理的先后（重复时不得先清理）、过期清理按 LRU 顺序、`evicted_total` 同时累计过期清理与 LRU 淘汰、返回列表顺序（先过期后 LRU）均未写入题面；无参数校验；可用 `evicted_total` 未在文档声明 | 题面逐条写明；实现先校验 → 重复检查 → 过期清理 → LRU 淘汰 → 计数 → 插入；测试覆盖满员/非满员清理、多过期 LRU 顺序、重复含过期且无副作用、`evicted_total` 累计 |
| 14 | `SessionPool.touch` 语义缺口：对"已过期但未清理"的会话 touch 合法并复活（`last_active = now`、移到 MRU）、`UnknownSession(sid)` 参数、无参数校验 | 题面写明并测试（`test_session_pool_duplicate_including_expired_unswept`：touch 后 25.0 → active=1，35.0 精确过期）；`touch` 先校验 |
| 15 | `SessionPool.disconnect`/`sweep`/`stats` 语义缺口：`disconnect` 未知返回 `False` 且不计 `evicted_total`、`sweep` 返回 LRU 顺序列表并累加、`stats(now)` 不清理过期条目且 `active` 只计 `now - last < ttl`、返回 dict 键序与新副本 | 全部写入题面；测试覆盖 `disconnect` 不计数、`sweep` 顺序与边界等号 12.0/10.0、`stats(10.0)` 边界不计 active 且不清理、`stats` 键序与副本隔离 |
| 16 | `estimate_game_shards` 缺陷：`room_cost == 0` 时初版返回硬编码 `10**9` 个房间/分片（任意常量、无定义）；`rooms_needed = math.ceil(peak / players_per_room)` 用浮点除法，大整数（如 `10**400`）抛 `OverflowError` 或精度丢失；`headroom=nan` 导致 `math.ceil(nan)` 报错位置错误、`inf` 抛 `OverflowError`；`peak_players=True`/`players_per_room=10.5` 被接受；`target_utilization`/`headroom` 默认值未列为常量 | `room_cost <= 0` → `ValueError`；`rooms_needed = (peak + players_per_room - 1) // players_per_room` 精确整数上取整；`try/except OverflowError` + 全部 `math.isfinite` 守卫；7 常量公开并逐字写入题面；测试覆盖零成本、`10**400`、溢出、`rooms_per_shard`/`shards` 下限与 ceil 边界 |
| 17 | `RollingWindow` 语义缺口：`add` 返回当前样本数、清理（`now - ts <= window_sec` 等号保留）先于追加、超容量丢**最早插入**（与时间戳无关）、`value_ms=0` 合法、乱序 `now` 保留未来样本、负 `now` 合法、`percentile` 空窗口返回 `0.0`、nearest-rank `max(1, ceil(p/100*n))`、`stats` 键序与 `avg = round(sum/count, 2)`、`stats` 返回新副本 | 全部写入题面；8 条 `rolling_window` 测试锁定（等号边界 60.0/60.0001、插入顺序丢弃、零值、负 now、乱序、`p` 边界与空窗口、avg 舍入 1.67/15.0/1.5、副本） |
| 18 | 浮点求和溢出：两个 `1e308` 样本使 `sum(values)` 为 `inf`，`stats` 返回 `avg: inf`，`round(inf, 2)` 静默产出非有限值 | `stats` 对 `total` 做 `math.isfinite` 守卫 → `ValueError`；测试 `test_rolling_window_negative_now_and_out_of_order` 尾部断言并同时确认 `percentile(100)` 仍返回 `1e308` |
| 19 | 初版判分测试仅 10 条、变异仅 3 个、`audit_record.json` 全部 `pending`、无模型试做/反作弊审计/环境清单/许可/依赖图/遥测/CI/README AC 对照；`task.yaml` 的 `database: sqlite` 与纯内存题面不一致 | 扩充为 **52 条测试**（15 条包级 + 37 条行为/边界/校验/隔离/端到端）、**110 个语义变异体**全部被杀（`docs/mutation_report.json`，变异子进程设 `HARBOR_MUTATION_RUN=1` 只由行为测试杀变异）、7 项反作弊审计（`docs/anti-cheat-audit.md`）、洁净室模型试做（`docs/model-trial.md`）、`environment/`、`LICENSE`、`docs/{PROVENANCE,model-trial,anti-cheat-audit,dag}.md`、`docs/run-telemetry.jsonl`、`.github/workflows/ci.yml` 全量补齐；`task.yaml` 改 `database: none` |

## 评测维度加固（新增覆盖）

- **边界值**：`now - ts == window_sec` 保留、`> window_sec` 丢弃；`now - last_active == idle_ttl_sec` 过期（`>=`）；`cost == remaining` 排入（`<=`）；`abs(mmr 差) == window` 候选（`<=`）；`elapsed == step_sec` 进 1 步；`headroom == 1.0` 允许、`< 1.0` 拒绝；`target_utilization == 1.0` 允许；`peak_players == 0` → `shards == 1`；`rooms_per_shard` 下限 1；`shards` 下限 1；`window_for` 负跨度钳制为 `base_window`；`p == 100` 合法、`p == 0` 拒绝；`mmr` 负值/0 合法；`value_ms == 0` 合法。
- **类型与安全**：`bool` 不当整数/实数（所有接口参数化）；`NaN`/`±Inf` 拒绝；空白/非 str 标识拒绝；`rooms` 为 `dict`/`str`/`set`/生成器拒绝；`room` 非 dict、缺键、额外键；非 dict 以外的 `players`/`wait_ticks`；溢出守卫（`10**400` 玩家数、`1e308` 成本、`10**308` 比例、`-1e308..1e308` 时间跨度、`1e-308` 步长、`1e308` 样本和）全部 `ValueError`，0 个 `OverflowError` 泄漏；校验失败零副作用（状态快照比对）。
- **隔离与纯度**：全部 4 个类双实例互不影响；`plan` 不修改输入 dict；`stats` 返回 dict 为新副本；`enqueue` 校验先于重复检查；`connect` 重复时不清理过期会话；`disconnect` 不计 `evicted_total`；`stats` 不清理过期条目。
- **端到端**：`RollingWindow → TickBudget → MatchQueue → SessionPool → estimate_game_shards` 同一组数值模型串联验证（`avg 12.67/15.33`、`used_ms 5.0`、窗口 50→75 才匹配、LRU `sess-1`/`sess-2` 淘汰、`17.0/18.0/19.0` 逐条过期、`375 shards`）。
- **质量门**：`ruff`/`mypy` 0；空提交必失败；参考解 52 passed；变异 110/110 killed；遥测 6/6；CI（Python 3.12）全步骤 success。
