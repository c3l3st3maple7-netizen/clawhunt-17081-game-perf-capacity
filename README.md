# Harbor 任务环境 · #17081 游戏后端实时对局容量工程：滚动帧耗时窗口分位、Tick 预算房间调度、MMR 匹配队列、会话池与分片估算

- 类型：性能与容量工程 · 领域：游戏后端 · 难度：expert · 超长程（Ultra Long Horizon，估算 18h / 72h 窗口）
- 运行时：Python 3.12.16，**纯内存数据结构**（标准库 `math`/`collections`/`typing`），**无网络、无数据库、无第三方运行期依赖**
- 入口：`sh scripts/run.sh`（版本 → 结构校验 → 空提交必失败 → 参考解注入 → 变异测试 → 参考解 pytest -v → ruff → mypy）

## 目录（1:1 文件清单）

| 路径 | 说明 |
|---|---|
| `task.yaml` | Harbor 任务定义（id=17081、expert、harbor、database none、grading 开关） |
| `instruction.md` | 完整任务说明（背景、环境约定、7 个常量、3 个异常、5 个类/17 个方法/1 个函数的逐字签名与默认值、校验通则、RollingWindow / TickBudget / MatchQueue / SessionPool / estimate_game_shards 全部规则、边界汇总、判分与交付物） |
| `milestones.json` | 6 个里程碑拆解、`depends_on` + 显式 `edges`（6 条）、每里程碑检查点/检查命令、遥测字段与 `log_path` |
| `docs/dag.md` | 依赖图（Mermaid）+ 里程碑检查点表 + 遥测说明 |
| `environment/README.md` | 运行时/网络/并发模型/依赖说明与复现步骤 |
| `environment/requirements-dev.txt` | 仅判分工具：`pytest>=8`、`ruff>=0.5`、`mypy>=1.10`、`PyYAML>=6.0` |
| `environment/check_env.py` | 运行时自检（Python ≥ 3.12、`math.ceil` 探针、关键文件与判分工具齐全） |
| `starter/app/{__init__,game_tick_capacity}.py` | 空提交骨架（192 字节 `NotImplementedError` 桩） |
| `solution/solve.sh` + `solution/app/{__init__,game_tick_capacity}.py` | 参考解注入脚本与完整参考实现 |
| `tests/test_outputs.py` | 判分测试（52 条：15 条包级检查 + 37 条行为/边界/校验/隔离/端到端用例，含禁网夹具） |
| `scripts/run.sh` | 一键 gates（`100755`），结果写入 `docs/test-results.txt`（已脱敏绝对路径） |
| `scripts/validate_structure.py` | 结构/DAG+edges/遥测/审计/许可/变异/纯内存确定性/输入守卫/溢出守卫静态校验 |
| `scripts/mutation_check.py` | 变异测试：110 个语义变异体全部被杀 → `docs/mutation_report.json` |
| `scripts/run_milestones.py` | 按拓扑序回放里程碑检查并写 `docs/run-telemetry.jsonl` |
| `docs/SOURCES.md` / `docs/PROVENANCE.md` / `LICENSE` | 来源与授权说明、可追溯与对抗性 QA 加固记录、授权全文 |
| `docs/audit_record.json` / `docs/model-trial.md` / `docs/anti-cheat-audit.md` | 模型试做（completed/passed）与反作弊审计（7 项 pass） |
| `docs/test-results.txt` / `docs/mutation_report.json` / `docs/run-telemetry.jsonl` | 实测产物（每次 gate 重新生成） |
| `.github/workflows/ci.yml` | GitHub Actions：Python 3.12 上跑 `check_env.py` + `sh scripts/run.sh` + 遥测回放 |
| `.gitignore` | 排除缓存、venv、试做目录、临时 DB |

## 复现（干净环境）

```sh
python3 -m venv .venv && . .venv/bin/activate
python -m pip install -r environment/requirements-dev.txt
python environment/check_env.py
sh scripts/run.sh
python3 scripts/run_milestones.py
```

退出码 0 且最后一行输出 `ALL GATES PASSED` 表示环境可稳定复现（`docs/test-results.txt` 保存已脱敏原样输出）。

## 实测结果（Python 3.12.16，见 `docs/test-results.txt`）

- 结构校验：`ok: true`（6 milestones / 6 dag_edges / acyclic / telemetry_rows 6 / mutants 110）
- 空提交：退出码非 0 — `36 failed, 16 passed`（starter 桩全部行为用例报错）
- 参考解：`52 passed`
- 变异测试：**110/110 killed，kill_rate 1.0**
- `ruff`：`All checks passed!` · `mypy`：`Success: no issues found in 2 source files`
- 模型试做（洁净室，仅依据 `instruction.md` + `starter/`）：`52 passed`（328 行 / 12,414 字符，tokens 估算 in 4599 / out 3104，见 `docs/audit_record.json`）

## 验收标准（AC）1:1 对照

| # | 验收标准 | 交付物 / 机制 | 测试 / 证据 |
|---|---|---|---|
| 1 | 一个 Harbor 任务环境「游戏后端·性能与容量工程」：任务说明、环境、参考解、判分测试齐全，环境可稳定复现 | `task.yaml`、`instruction.md`（18,396 字符）、`environment/`、`solution/`、`tests/`、`scripts/run.sh`（100755） | `test_task_yaml_and_layout`、`test_environment_manifest`、`test_environment_self_check`、`test_instruction_documents_public_api`；`sh scripts/run.sh` 退出 0 |
| 2 | 参考解通过判分，空提交不通过 | `solution/solve.sh` 注入参考实现；starter 为 `NotImplementedError` 桩 | `scripts/run.sh` 第 2/7 步（空提交 36 failed, 16 passed，exit 1）与第 5/7 步（参考解 52 passed） |
| 3 | 测试经变异测试验证并附结果 | `scripts/mutation_check.py` 110 个语义变异体 → `docs/mutation_report.json`（含每个变异体失败用例） | `test_mutation_report`（mutants 110, killed 110, kill_rate 1.0） |
| 4 | 附里程碑拆解、依赖图、各里程碑检查点 | `milestones.json`（6 里程碑 + 6 条显式 `edges`）、`docs/dag.md`（Mermaid）、`docs/run-telemetry.jsonl`（6 行 8 字段） | `test_milestones_dag`、`test_telemetry_records`、`scripts/run_milestones.py` 6/6 exit 0 |
| 5 | 交付前完成一次模型试做与反作弊审计并附记录 | `docs/audit_record.json`、`docs/model-trial.md`、`docs/anti-cheat-audit.md` | `test_audit_record_schema`（completed/passed、tokens、7 项检查全 pass） |
| 6 | 附来源与授权说明 | `docs/SOURCES.md`、`docs/PROVENANCE.md`（19 项对抗性 QA 加固记录）、`LICENSE` | `test_sources_license`、`validate_structure.py` 许可关键词复核通过 |

## 已知范围与限制

- 纯内存、单进程、离线；所有结构不保证线程安全（调用方加锁）。
- 不承诺超出 IEEE-754 双精度可表示范围的极大整数；此类输入按通则抛 `ValueError`。
- 模型试做为同系列模型准洁净室试做，token 为字符数估算。
