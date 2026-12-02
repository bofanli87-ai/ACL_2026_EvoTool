# 外部案例库 Prompt 注入：五题冒烟结果

日期：2026-12-01（Asia/Shanghai）  
模型：`evotool-qwen3:8b`  
性质：每题每条件仅 1 次的 post-hoc / manual-oracle retrieval 筛查，不是正式重复实验或 held-out 泛化结果。

## 结论

相似案例注入出现了真实行为变化，但不能单独修复所有五题，也不支持“案例越丰富越有效”。最终 runtime-context 注入的单次结果为：

| 条件 | `bfcl_55` | `bfcl_109` | `bfcl_149` | `bfcl_29` | `bfcl_56` | 合计 |
|---|---:|---:|---:|---:|---:|---:|
| `no_case` | 0 | 0 | 0 | 0 | 0 | 0/5 |
| `success_only` | 0 | 0 | 1 | 1 | 0 | 2/5 |
| `failure_correction` | 0 | 0 | 1 | 1 | 0 | 2/5 |
| `state_conditioned_case` | 0 | 1 | 1 | 0 | 0 | 2/5 |

这支持继续做 3-repeat 配对验证，但不支持立即实现自动检索或宣称外部案例库已经有效。

## 逐题观察

- `bfcl_109`：只有 `state_conditioned_case` 保持了 `1/5/10`，其余条件仍输出 `1/10/10`。状态与适用边界信息可能有增益，但目前只有一次观测。
- `bfcl_149`：三种案例条件都修复成功，输出 Music/Theater 两次调用并保留 `San Diego, CA`；案例同时影响了 Planner 子目标和 Caller 参数。
- `bfcl_29`：`success_only` 与 `failure_correction` 修复 optional 参数；`state_conditioned_case` 加入第三条边界负例后重新输出 `optional_param=true`。更多上下文产生冲突或注意力稀释，不是单调增益。
- `bfcl_55`：所有案例条件仍把第二、第三次 guide 调用生成为相同参数。Planner 的两个当前子目标都是同一个工具名，缺少显式当前实体—参数绑定；案例原则没有可绑定的结构字段。
- `bfcl_56`：所有案例条件仍重造 `homemade gluten free spaghetti`。BFCL 无真实 ToolResult，案例不能补出上游返回对象；这与结构化契约实验中只有 reference resolution/fallback 能修复的结果一致。

## 注入位置消融

先尝试将案例追加到模块 system specification，`bfcl_55` 四组均失败。随后将 Caller 案例移到每次调用的 `CURRENT_SUBGOAL` runtime context，`bfcl_55` 仍失败，但其余题出现上述差异。

因此下一轮必须固定注入位置为 runtime context，不能把 system-suffix 与 runtime-context 结果混在同一正式统计中。

## 下一步

1. 对当前四条件执行 3 次重复，先验证 `bfcl_109`、`bfcl_149`、`bfcl_29` 的信号是否稳定。
2. 增加与五种机制匹配的原成功题回归集；没有回归测量，不能判断案例是否只是把错误从一题搬到另一题。
3. 增加 `state_metadata_only` 与 `failure_correction + metadata_without_negative`，拆分 `bfcl_29` 的退化来自状态字段还是第三条负例。
4. `bfcl_55` 不再继续润色案例文本，改用 structured PlanStep 提供当前实体—参数绑定后，再比较有无案例。
5. `bfcl_56` 分开测试真实/simulated ToolResult、query-anchor fallback 与无状态条件；无状态失败不计为案例检索失败。

## 证据

- 案例种子：`experiments/case_injection/case_library_seed.jsonl`
- Runner：`scripts/run_bfcl_case_injection.py`
- `bfcl_55` runtime 注入：`results/case_injection_20261201/smoke_bfcl55_runtime_r1.episodes.jsonl`
- 其余四题 runtime 注入：`results/case_injection_20261201/smoke_remaining4_runtime_r1.episodes.jsonl`

两组输出各自包含 `.summary.json` 与 `.protocol.json`。Runner 拒绝覆盖既有结果。
