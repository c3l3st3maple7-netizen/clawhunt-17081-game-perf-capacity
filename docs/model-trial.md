# 模型试做记录 · #17081

- **目的**：交付前验证 `instruction.md` 足以让模型从零实现任务并通过判分（AC5）。
- **试做模型**：`claude`（任务作者同系列模型；在隔离目录 `.trial-17081/` 中仅依据 `instruction.md` 与 `starter/` 桩重新实现，不参考 `solution/` 代码）。
- **试做时间**：2026-12-28T11:42:00Z（UTC）。
- **环境**：Python 3.12.16 · 纯内存（pytest 夹具禁用 socket）· 无网络。
- **输入**：`instruction.md`（18,396 字符）+ `starter/app/*`（192 字符）；估算 `tokens_in = ceil(chars/4) = 4599`。
- **产出**：`.trial-17081/app/game_tick_capacity.py`（328 行，12,414 字符）；估算 `tokens_out = ceil(chars/4) = 3104`。
- **判分（全量）**：`HARBOR_GATE_RUN=1 HARBOR_WORKDIR=.trial-17081 python3 -m pytest tests/test_outputs.py` → **`52 passed in 0.13s`**（exit 0，外部实测 0.33 秒，见 `docs/audit_record.json` 的 `model_trial.duration_sec`）。
- **结论**：`instruction.md` 列出的 7 个常量取值、3 个异常（唯一参数为冲突 id）、5 个类的构造/方法签名与默认值、校验通则（非空 str、bool 非整数、NaN/Inf 拒绝、校验先于副作用、溢出守卫）、`RollingWindow` 的等号清理/插入顺序容量丢弃/nearest-rank/`stats` 键序与 `avg` 舍入、`TickBudget` 的 `(-wait_ticks, room_id)` 稳定排序/含等号装下/贪心继续、`MatchQueue` 的窗口增长/封顶/锚点 tie-break/最近 MMR/锚点凑不齐停止/多房/成员排序、`SessionPool` 的 TTL 等号过期/过期优先清理/LRU/touch 复活/`stats` 不清理、`estimate_game_shards` 的逐字公式/整数上取整/零成本拒绝/下限 1、全部边界汇总表足以独立复现全部判分行为；无需查看参考解。
- **对抗性 QA 暴露的题面缺口（已在试做前修复）**：初版题面仅 2,116 字符、5 条概述，未列公共常量/异常/签名默认值、校验通则、过期与淘汰语义、排序 tie-break、回滚语义与容量公式边界 —— 见 `docs/PROVENANCE.md`（19 项）。
- **局限**：不是第三方盲测模型；token 为字符数估算（未接真实分词器）；试做目录 `.trial-17081/` 被 `.gitignore` 排除，不进入交付仓库。
