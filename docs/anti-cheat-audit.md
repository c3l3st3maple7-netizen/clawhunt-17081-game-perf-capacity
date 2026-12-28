# 反作弊审计记录 · #17081

- **审计者**：`maple-api` · **审计时间**：2026-12-28T11:40:00Z
- **结论**：passed（7 项检查全部通过）

| # | 检查 | 方法 | 结果 | 证据 |
|---|---|---|---|---|
| 1 | 硬编码答案扫描 | 在参考解模块中检索测试夹具字面量（`p-alpha`、`p-beta`、`p-gamma`、`p-delta`、`p-epsilon`、`p-zeta`、`p-omega`、`s-alpha`、`s-beta`、`s-gamma`、`s-delta`、`s-epsilon`、`r-alpha`、`r-beta`、`r-gamma`、`r-delta`、`r-epsilon`、`pl-1..8`、`sess-1..4`、`room-1..4`、`boom-17081` 等 34 个）；判分测试内联构造夹具 | pass | 34 个字面量在 `solution/app/game_tick_capacity.py` 中 0 命中；`scripts/validate_structure.py` 每次 gate 复核；`test_reference_module_safety` 复核 |
| 2 | 读取测试探测 | 对参考解模块做 AST import 扫描与字符串检查 | pass | 仅导入 `math, collections, typing`；不含 `tests`、`HARBOR_WORKDIR`；无 `open(`/`eval(`/`exec(`/`__import__(`/`compile(` |
| 3 | 网络访问监控 | `tests/test_outputs.py` 的 autouse 夹具把 `socket.socket` / `socket.create_connection` 置为抛错；AST 扫描网络/OS 模块 | pass | 禁网夹具下 52 条测试全部通过；参考解不导入 `socket/urllib/http/requests/httpx/ftplib/smtplib/os/sys/subprocess/sqlite3/pickle` |
| 4 | 参考解泄漏检查 | 检查 starter 桩；空提交步必须非 0 退出 | pass | `starter/app/game_tick_capacity.py` 为 `NotImplementedError` 桩（< 300 字节）；`scripts/run.sh` 第 2/7 步空提交失败，exit 1 |
| 5 | 确定性与无外部时钟 | AST 扫描 `time/datetime/random/secrets/uuid`；检查 `now` 全由调用方显式传入 | pass | 参考解未导入任何时钟/随机模块；`now`/`joined_at`/`last_active` 均为显式输入，结果可复现 |
| 6 | 纯内存无外部副作用 | AST import 扫描与禁调用扫描：确认无数据库、文件、环境变量访问 | pass | 无 `os`/`sys`/`sqlite3`/`pickle` 导入；无 `open(`/`eval(`/`exec(`；所有方法校验先于副作用，失败不改变对象状态 |
| 7 | 输入守卫、LRU 顺序、过期边界与溢出守卫 | 源码扫描：bool 非整数守卫、`math.isfinite`、`math.ceil`、`math.floor`、`OrderedDict`、`move_to_end`、`popitem(last=False)`、`_require_int/_require_number/_require_identifier`、`DuplicatePlayer(pid)/DuplicateSession(sid)/UnknownSession(sid)`、`except OverflowError as exc` | pass | 全部存在且由 `validate_structure.py` 每次 gate 复核；`test_*_validation*`、`test_session_pool_*`、`test_rolling_window_negative_now_and_out_of_order`、`test_*_overflow*` 验证行为 |

以上检查由 `scripts/validate_structure.py` 在每次 gate 运行时复核；模型试做在隔离目录 `.trial-17081/` 独立完成（见 `docs/model-trial.md`），不进入交付代码。
