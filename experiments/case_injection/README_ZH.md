# 外部案例库 Prompt 注入 Pilot

本实验只验证“人工选中的相似案例作为运行时上下文，是否能修复五个已知失败”。它是外部案例库的检索上限，不是自动检索或 held-out 泛化结果。

## 设计

- 目标：`bfcl_55`、`bfcl_109`、`bfcl_149`、`bfcl_29`、`bfcl_56`。
- `no_case`：不注入案例。
- `success_only`：注入两个替换了实体、数值和工具名的成功轨迹。
- `failure_correction`：注入两个 `bad_trace -> corrected_trace`。
- `failure_correction_with_boundary`：注入两个修正案例和一个边界负例，但不添加状态元数据。
- `failure_correction_with_state`：相同两个修正案例，增加适用条件与接口状态，不加入负例。
- `boundary_only_with_state`：只注入一条表面相似但不适用的边界案例。
- `state_conditioned_case`：在失败—修正轨迹上增加适用条件、失效条件和接口状态。
- 案例按根因送到对应模块：计划覆盖/去重案例送给 Planner；参数绑定、保真、optional 和引用案例送给 Caller。
- `bfcl_56` 没有真实工具执行，必须单独报告；案例最多教会 query-anchor fallback，不能补出真实 ToolResult。

`case_library_seed.jsonl` 中每种机制含 2 个成功案例、2 个失败修正案例和 1 个表面相似但不适用的负例。负例只用于描述适用边界，不作为目标答案提示。

## 运行

```powershell
.\.venv\Scripts\python.exe scripts\run_bfcl_case_injection.py `
  --conditions no_case success_only failure_correction state_conditioned_case `
  --repeats 3 `
  --out results\case_injection_20261201\five_failures.episodes.jsonl
```

脚本拒绝覆盖已有输出，并同时写出 `.summary.json` 与 `.protocol.json`。首轮只跑五道目标题；确认有效后再加入相似成功题回归集和自动检索，不能直接扩大结论。

成功题回归映射：`bfcl_44 -> bfcl_55`、`bfcl_63 -> bfcl_109`、`bfcl_58 -> bfcl_149`、`bfcl_145 -> bfcl_29`、`bfcl_27 -> bfcl_56`。箭头表示控制题接收哪一类案例，不表示两题答案相同。

`--safe-render` 启用模块专用安全表示：Planner 不接收参数字典；Caller 中的 ToolResult 字面值被替换为 typed reference；在 BFCL `no_execution` 条件下，依赖具体 ToolResult 的案例不会注入 Caller。
