# 里程碑拆解与依赖图 · #17081

## 依赖图（Mermaid）

```mermaid
graph TD
  M1["M1 环境与规格骨架<br/>check_env.py + validate_structure.py"]
  M2["M2 滚动窗口分位与会话池<br/>pytest -k 'rolling_window or session_pool or public_constants or public_signatures'"]
  M3["M3 Tick 预算排程<br/>pytest -k 'tick_budget'"]
  M4["M4 MMR 匹配队列<br/>pytest -k 'match_queue'"]
  M5["M5 分片估算与端到端<br/>pytest -k 'shards or end_to_end'"]
  M6["M6 判分测试、变异、审计与文档<br/>sh scripts/run.sh"]
  M1 --> M2
  M2 --> M3
  M3 --> M4
  M4 --> M5
  M4 --> M6
  M5 --> M6
```

## 里程碑与检查点

| 里程碑 | 依赖 | 检查点 | 检查命令 | 估算（分钟） |
|---|---|---|---|---|
| M1 环境与规格骨架 | — | Python ≥ 3.12、关键文件与判分工具齐全；`validate_structure.py` 通过（task.yaml / instruction.md 符号 / milestones+edges / 遥测 / 审计 / 许可） | `python3 environment/check_env.py && python3 scripts/validate_structure.py` | 90 |
| M2 滚动窗口分位与会话池 | M1 | RollingWindow 等号边界、capacity 丢最旧（按插入顺序）、nearest-rank 分位、stats 键序与 avg 2 位舍入、bool/NaN/Inf/空白零副作用；SessionPool TTL 等号过期、过期优先清理、LRU 淘汰、touch 复活、disconnect/sweep/stats；公开常量/异常/签名/属性 | `python3 -m pytest tests/test_outputs.py -k 'rolling_window or session_pool or public_constants or public_signatures' -q` | 90 |
| M3 Tick 预算排程 | M2 | `(-wait_ticks, room_id)` 优先级与稳定 tie-break、`cost == remaining` 含等号、贪心跳过装不下的继续检查、`wait_ticks` 缺省 0、全量校验与输入不变 | `python3 -m pytest tests/test_outputs.py -k 'tick_budget' -q` | 90 |
| M4 MMR 匹配队列 | M3 | 窗口随等待步进增长并封顶（步边界含等号、负跨度钳制）、重复入队 `DuplicatePlayer(pid)`、锚点 `(joined_at, player_id)`、最近 MMR 与 tie-break、`abs(mmr 差) <= window`、成员排序、锚点凑不齐停止、一 tick 多房、参数校验 | `python3 -m pytest tests/test_outputs.py -k 'match_queue' -q` | 90 |
| M5 分片估算与端到端 | M4 | `estimate_game_shards` 逐字公式、整数上取整 `rooms_needed`、`rooms_per_shard`/`shards` 下限 1、`room_cost <= 0` 拒绝、溢出守卫、全部参数校验；窗口→排程→匹配→会话池→分片端到端一致 | `python3 -m pytest tests/test_outputs.py -k 'shards or end_to_end' -q` | 90 |
| M6 判分测试、变异、审计与文档 | M4, M5 | 空提交失败、参考解 52 条全通过、变异 110/110 被杀、ruff/mypy 0、模型试做与反作弊审计 completed/passed、遥测 6/6 | `sh scripts/run.sh` | 150 |

依赖边（6 条）：M1→M2, M2→M3, M3→M4, M4→M5, M4→M6, M5→M6（与 `milestones.json` 的 `edges` 一致）。

## 遥测记录

`scripts/run_milestones.py` 按拓扑序回放每个里程碑的检查命令，并写出 `docs/run-telemetry.jsonl`；
每行包含 `milestone_id, timestamp, started_at, finished_at, wait_ms, tokens_in, tokens_out, agent_turns`
（另附 `check`, `exit_code`, `duration_ms`, `mode`）。回放为确定性 shell / pytest 工作，不调用 LLM，
因此 token 与 turn 计数为 0；`wait_ms` 记录检查前的外部等待（回放无等待，为 0）；
`started_at` / `finished_at` / `timestamp` 为真实 UTC 时间戳，`duration_ms` 为实测耗时。
