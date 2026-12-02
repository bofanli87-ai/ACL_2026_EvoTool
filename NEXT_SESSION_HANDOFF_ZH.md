# 下一会话交接记录

更新时间：2026-12-02（Asia/Shanghai）

## 当前分支

- 分支：`master`
- 当前提交：`372c80b`（已合并 `codex/multilevel-intervention-pilot`）
- 当前研究重点：验证结构化共享状态与外部案例库的最小机制，不再继续堆叠全局 Prompt 规则或调 Selection。

当前工作树已经整合导师报告线、Multi-level PlanStep Pilot 和案例注入 Pilot。本周主报告为 `EVOTOOL_MENTOR_RESPONSE_AND_ROOT_CAUSE_REPORT_ZH.md`。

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

## 2026-12-02补充完成

### 1. `bfcl_145` 安全表示回归门槛

15 episodes已完整运行。`no_case`、`success_only`、`failure_correction`、`failure_correction_with_boundary` 和 `state_conditioned_case` 均为3/3。安全表示现已在 `bfcl_58`、`bfcl_27` 和 `bfcl_145` 三个已发现的回归控制上保持成功。

证据：`reports/weekly_20261130/case_injection_safe_bfcl145_20261202/`。

### 2. 8B–30B五题匹配对照

相同脚本、冻结策略、输入和三次重复下：8B为3/15，30B为6/15。两者均在 `bfcl_109` 上3/3；30B唯一新增稳定解决的是 `bfcl_29`。其余三题均为0/3。因此，模型规模只解释本轮五题中的一题，不能替代结构绑定和STATE接口。

证据：

- `reports/weekly_20261130/better_model_8b_matched_20261202/`
- `reports/weekly_20261130/better_model_30b_20261202/`

## 下一步优先级

1. 以现有 typed state 字段建立最小运行时共享状态闭环，隔离 Planner 与 Caller 的责任。
2. 冻结已通过回归门槛的 safe-render，设计最小自动案例检索；先只覆盖已有机制簇，不扩大案例库。
3. 自动检索实验继续使用 frozen-plan／配对 A/B，并同时运行对应成功题，避免把 Planner 波动误报为收益。
4. 自动 structured-plan generator 仍是主要瓶颈；应单独报告生成正确率和contract执行收益，不把人工PlanStep上限当成自动方法成绩。

## 操作禁区

- 不读取、输出或提交 `.env`。
- 不批量删除、移动或覆盖 `results/`、`outputs/`、`output/`、`tmp/` 中的研究证据。
- 不把外层 MUSE Git 状态当作 EvoTool Git 状态。
- 不执行 `git reset --hard`、`git checkout --` 或其他会丢失修改的命令。
