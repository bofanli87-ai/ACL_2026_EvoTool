# 下一会话交接记录

更新时间：2026-12-02（Asia/Shanghai）

## 当前分支

- 分支：`codex/multilevel-intervention-pilot`
- 基线：`codex/weekly-context-transfer-report` 的 `0241411`
- 当前研究重点：验证结构化共享状态与外部案例库的最小机制，不再继续堆叠全局 Prompt 规则或调 Selection。

本分支尚未整合 `main` 的 2026-11-08 导师报告线。后续若需要统一成果，应新建整合分支做三方比较，不要直接覆盖任一分支。

## 本周已完成

### 1. Multi-level PlanStep 干预 Pilot

已实现 typed `PlanStep` 契约层，包含：

- `locked_args`、`omitted_args`、`source_spans`；
- `argument_refs` 与 ToolResult/fallback 来源记录；
- required、type、enum 和额外字段校验；
- recorded baseline、deterministic contract、structured prompt only、runtime contract only、Caller + contract；
- 自动 structured-plan 生成 Pilot；
- protocol、输入 SHA256、逐题 trace 和 summary。

正式结论见：

- `reports/weekly_20261130/MULTILEVEL_INTERVENTION_OFFLINE_RESULT_ZH.md`
- `experiments/multilevel_intervention/README_ZH.md`

关键判断：人工正确 PlanStep 能稳定约束 Caller，但这是 case-specific 机制上限，不是自动 Planner 或 held-out 泛化证据。自动生成 PlanStep 仍是当前瓶颈。

### 2. 外部案例库 Prompt 注入 Pilot

已完成 5 道失败题 × 4 条件 × 3 次、状态/边界消融、成功题回归和安全案例表示实验。

正式结论见：

- `reports/weekly_20261130/CASE_INJECTION_RESULT_ZH.md`
- `reports/weekly_20261130/CASE_INJECTION_SMOKE_RESULT_ZH.md`
- `experiments/case_injection/README_ZH.md`

关键判断：

- `bfcl_109`、`bfcl_29` 存在稳定正向信号；
- 原始案例表示会污染 Planner 或诱导无状态 ToolResult 幻觉；
- 安全表示保留两道正向题收益，并消除 `bfcl_58`、`bfcl_27` 的已确认回归；
- 仍是人工 oracle 路由，不是自动检索或 held-out 泛化结果。

## 证据与复现入口

本分支保留两类本周结果的：

- `*.episodes.jsonl`
- `*.summary.json`
- `*.protocol.json`

路径：

- `results/multilevel_intervention_20261130/`
- `results/case_injection_20261201/`

运行入口：

- `scripts/run_bfcl_multilevel_interventions.py`
- `scripts/run_bfcl_case_injection.py`

Runner 拒绝覆盖已有输出。重跑必须使用新文件名，并保留 protocol 与输入 SHA256。

## 当前未完成

`bfcl_145` 的安全案例表示 15-episode 控制因额度限制未完成；没有部分输出或残留实验进程。续跑命令：

```powershell
.\.venv\Scripts\python.exe scripts\run_bfcl_case_injection.py `
  --safe-render `
  --cases bfcl_145 `
  --conditions no_case success_only failure_correction failure_correction_with_boundary state_conditioned_case `
  --repeats 3 `
  --out results\case_injection_20261201\safe_control_bfcl145_r3.episodes.jsonl
```

完成该控制后，再决定是否进入自动检索。不要先扩大案例库或增加新任务。

## 下一步优先级

1. 完成 `bfcl_145` 安全表示控制，确认回归门槛。
2. 以现有 typed state 字段建立最小运行时共享状态闭环，隔离 Planner 与 Caller 的责任。
3. 在共享状态稳定后，再实现状态条件化自动案例检索。
4. 使用 frozen-plan／配对 A/B，避免把 Planner 波动误报为 Caller 或案例机制收益。
5. 另建整合分支合并 `main` 报告线与本研究线；不要在当前分支直接硬合并。

## 操作禁区

- 不读取、输出或提交 `.env`。
- 不批量删除、移动或覆盖 `results/`、`outputs/`、`output/`、`tmp/` 中的研究证据。
- 不把外层 MUSE Git 状态当作 EvoTool Git 状态。
- 不执行 `git reset --hard`、`git checkout --` 或其他会丢失修改的命令。
