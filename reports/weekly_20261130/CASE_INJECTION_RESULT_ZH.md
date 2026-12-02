# 外部案例库 Prompt 注入：正式小实验结果

日期：2026-12-01（Asia/Shanghai）  
模型：`evotool-qwen3:8b`  
范围：5 道已知失败题、人工 oracle 案例路由、每条件 3 次；另含状态/负例消融与成功题回归。  
限制：post-hoc mechanism pilot，不是自动检索结果，也不是 held-out 泛化证据。

## 结论

相似案例可以稳定修复部分错误，但原始成功/失败轨迹直接拼入 Prompt 并不安全。首轮证据支持继续研究“受约束的模块专用案例表示”，不支持直接上线通用案例检索。

稳定正向信号：

- `bfcl_29`：`success_only`、`failure_correction`、`failure_correction_with_boundary` 均 `3/3`，无案例 `0/3`。
- `bfcl_109`：只有修正案例与边界案例同时出现时为 `3/3`；两者单独均 `0/3`。收益来自案例组合的非线性交互，不是状态元数据本身。

稳定能力边界：

- `bfcl_55`：所有案例条件均 `0/3`。两个 Planner 子目标只有同一个工具名，没有当前实体—参数绑定，案例原则缺少可绑定的运行时字段。
- `bfcl_56`：所有案例条件均 `0/3`。没有真实 ToolResult 时，案例不能补出上游返回对象。

稳定负向信号：

- `bfcl_58`：无案例 `3/3`，失败修正案例 `0/3`。Planner 把案例中的参数对象生成为额外步骤，2 次调用膨胀成 4 次。
- `bfcl_27`：无案例 `3/3`，成功案例 `0/3`。模型在无工具执行环境中虚构 transactions 与 starting balance，说明含 ToolResult 的成功示例会诱导 state hallucination。
- `bfcl_29`：同一组失败修正案例不带状态元数据为 `3/3`，增加状态元数据后为 `0/3`。更多元数据会产生注意力干扰，效果不是单调的。

## 五道失败题正式结果

| 条件 | `bfcl_55` | `bfcl_109` | `bfcl_149` | `bfcl_29` | `bfcl_56` | 总计 |
|---|---:|---:|---:|---:|---:|---:|
| `no_case` | 0/3 | 0/3 | 3/3 | 0/3 | 0/3 | 3/15 |
| `success_only` | 0/3 | 0/3 | 3/3 | 3/3 | 0/3 | 6/15 |
| `failure_correction` | 0/3 | 0/3 | 3/3 | 3/3 | 0/3 | 6/15 |
| `state_conditioned_case` | 0/3 | 3/3 | 3/3 | 0/3 | 0/3 | 6/15 |

`bfcl_149` 在正式运行的无案例条件已经 `3/3`，因此不能计作案例修复。它在此前 smoke 的无案例条件曾失败，显示跨运行基线波动；这一题只能说明案例条件没有破坏本次成功，不能支持净收益。

## 状态与边界案例消融

| 条件 | `bfcl_109` | `bfcl_29` |
|---|---:|---:|
| 修正案例 | 0/3 | 3/3 |
| 修正案例 + 状态元数据 | 0/3 | 0/3 |
| 仅边界案例 + 状态元数据 | 0/3 | 0/3 |
| 修正案例 + 边界案例，无状态元数据 | 3/3 | 3/3 |
| 修正案例 + 边界案例 + 状态元数据 | 3/3 | 0/3 |

因此：

1. `bfcl_109` 需要“错误修正 + 何时不适用”共同出现；单独添加状态标签没有收益。
2. `bfcl_29` 已能从简洁修正案例获益，状态元数据反而使修复失效。
3. 当前 `state_conditioned_case` 不能被解释为更先进或更稳定的条件。

## 成功题回归

五道控制题先各运行 1 次；出现退化的条件再补齐 3 次。

| 控制题 | 案例机制 | 对照 | 退化条件 | 结果 |
|---|---|---:|---:|---|
| `bfcl_58` | 覆盖 + source span | 3/3 | failure correction 0/3 | Planner 将参数字典生成为额外步骤 |
| `bfcl_27` | ToolResult 引用 | 3/3 | success only 0/3 | 在 `no_execution` 状态下虚构交易与余额 |
| `bfcl_145` | optional/default | 1/3 | 所有案例条件 0/3 | 参数顺序变化；但基线自身不稳定 |
| `bfcl_44` | 重复工具参数绑定 | 1/1 | 无 | 所有案例条件保持成功 |
| `bfcl_63` | 数值保真 | 1/1 | 无 | 所有案例条件保持成功 |

## 方法判断

当前实验验证的不是完整“外部案例库”，而是人工检索上限下的 Prompt 注入。结果表明案例库若要可用，至少需要以下运行时契约：

1. **模块专用表示**：Planner 只接收抽象 plan difference，不接收完整参数对象；Caller 只接收与当前步骤相关的 argument difference。
2. **状态可用性过滤**：当前 `tool_execution=no_execution` 时，不得检索依赖真实 ToolResult 的成功案例。
3. **输出去字面化**：案例中的 ToolResult ID、金额、实体值应替换成 typed reference，例如 `<step_1.output.product_id>`，禁止作为可复制字面量进入 Prompt。
4. **案例数量与冲突控制**：先用 1–2 条最小案例；边界案例只有在能改变适用判定时加入，不能默认“越多越好”。
5. **结构状态前置**：当前步骤缺少实体—参数绑定或 ToolResult 时，先补结构化共享状态；不继续靠案例措辞弥补缺失字段。
6. **回归门槛**：任何案例入库前必须通过目标机制题与匹配成功题；修复 1 题同时破坏 1 题不能进入正式库。

## 证据文件

- 正式五题：`results/case_injection_20261201/formal_five_r3.episodes.jsonl`
- 状态/负例消融：`results/case_injection_20261201/ablation_109_29_r3.episodes.jsonl`
- 无状态边界消融：`results/case_injection_20261201/ablation_boundary_no_state_109_29_r3.episodes.jsonl`
- 控制题筛查：`results/case_injection_20261201/control_smoke_r1.episodes.jsonl`
- `bfcl_58` 回归重复：`results/case_injection_20261201/regression_bfcl58_r3.episodes.jsonl`
- `bfcl_145` 回归重复：`results/case_injection_20261201/regression_bfcl145_r3.episodes.jsonl`
- `bfcl_27` 回归重复：`results/case_injection_20261201/regression_bfcl27_r3.episodes.jsonl`

每组结果均包含 `.summary.json` 与 `.protocol.json`，并记录输入 SHA256。Runner 拒绝覆盖已有结果。

## 安全案例表示补充实验

在发现 Planner 参数污染和无状态 ToolResult 幻觉后，Runner 增加 `--safe-render`：

- Planner 只看到工具序列／计划差异与 lesson，不看到参数字典；
- Caller 中的具体 ToolResult 替换为 `<prior_tool_result>`；
- BFCL `no_execution` 条件下，依赖具体 ToolResult 的案例不注入 Caller。

已完成的 3-repeat 结果：

| 任务 | 安全条件 | 结果 | 与原始案例表示比较 |
|---|---|---:|---|
| `bfcl_109` | 修正案例 + 边界案例 | 3/3 | 保留正向收益 |
| `bfcl_29` | 修正案例 | 3/3 | 保留正向收益 |
| `bfcl_29` | 修正案例 + 边界案例 | 3/3 | 保留正向收益 |
| `bfcl_58` 控制题 | 失败修正案例 | 3/3 | 原始表示 0/3，Planner 污染被消除 |
| `bfcl_27` 控制题 | success-only | 3/3 | 原始表示 0/3；安全路由拒绝依赖真实 ToolResult 的案例 |

安全表示初步实现了“保留两道正向题收益，同时消除两道已确认回归”。但这仍是人工 oracle 路由结果，尚未验证自动检索。

证据文件：

- `results/case_injection_20261201/safe_bfcl109_r3.episodes.jsonl`
- `results/case_injection_20261201/safe_bfcl29_r3.episodes.jsonl`
- `results/case_injection_20261201/safe_control_bfcl58_r3.episodes.jsonl`
- `results/case_injection_20261201/safe_control_bfcl27_r3.episodes.jsonl`

## `bfcl_145` 安全表示回归补充实验

2026-12-02完成此前暂停的15-episode控制。五个条件均为3/3：

| 条件 | 成功次数 |
|---|---:|
| `no_case` | 3/3 |
| `success_only` | 3/3 |
| `failure_correction` | 3/3 |
| `failure_correction_with_boundary` | 3/3 |
| `state_conditioned_case` | 3/3 |

此前原始案例表示实验中，`bfcl_145` 的无案例条件自身只有1/3，所有案例条件均为0/3，因此无法区分案例回归和基线波动。安全表示补充运行中，无案例和四种案例条件全部稳定成功，说明当前安全渲染没有在该控制题上产生可见回归。

结合此前结果，安全表示现在通过了三类已发现的回归控制：

- `bfcl_58`：避免案例参数对象污染Planner；
- `bfcl_27`：避免在no-execution环境复制或虚构ToolResult；
- `bfcl_145`：optional/default案例没有破坏交换参数和导数调用。

这使安全表示通过了当前小规模回归门槛，但仍不能证明自动检索安全，因为案例仍由人工oracle路由，控制题数量也很小。下一步可以开始最小自动检索实验，但必须冻结当前安全渲染，并继续把匹配成功题作为入库门槛。

证据文件：

- `reports/weekly_20261130/case_injection_safe_bfcl145_20261202/safe_control_bfcl145_r3.episodes.jsonl`
- `reports/weekly_20261130/case_injection_safe_bfcl145_20261202/safe_control_bfcl145_r3.episodes.summary.json`
- `reports/weekly_20261130/case_injection_safe_bfcl145_20261202/safe_control_bfcl145_r3.episodes.protocol.json`
