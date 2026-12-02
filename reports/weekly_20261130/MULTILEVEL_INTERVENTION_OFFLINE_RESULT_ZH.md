# Multi-level PlanStep 干預：離線上限與 Caller 實驗結果

日期：2026-11-30（Asia/Shanghai）  
分支：`codex/multilevel-intervention-pilot`  
性質：case-specific post-hoc mechanism pilot，不是 held-out 泛化結果

## 結論

已完成可復用的 typed PlanStep 契約層，支持：

- `locked_args`：Planner 已確定參數不可被 Caller 改寫；
- `omitted_args`：明確禁止把兄弟步驟或未請求 optional 字段帶入當前調用；
- `source_spans`：檢查實體字符串是否忠實保留；
- `argument_refs`：後續步驟引用此前 ToolResult，並記錄使用真實 state 還是 fallback；
- 工具 Schema 的 required、type、enum 和額外字段校驗；
- recorded baseline、deterministic contract、Caller + contract 三個實驗條件；
- Protocol、輸入 SHA256、逐題 Trace 和 Summary 輸出。

純離線 deterministic contract 上限測試中，五個 recorded baseline 均失敗，手工結構契約均通過：

| 案例 | Recorded baseline | Deterministic contract | Contract accepted |
|---|---:|---:|---:|
| `bfcl_55` | 0/1 | 1/1 | 1/1 |
| `bfcl_109` | 0/1 | 1/1 | 1/1 |
| `bfcl_149` | 0/1 | 1/1 | 1/1 |
| `bfcl_29` | 0/1 | 1/1 | 1/1 |
| `bfcl_56` | 0/1 | 1/1 | 1/1 |

這只能支持以下機制判斷：**當上游已提供正確的步驟—實體—參數綁定時，確定性契約可以阻止 Caller 改寫、跨步串值、optional 參數誤開和下游對象重造。**

它不能支持「自動方法已修復五題」，因為 `structured_steps.json` 是根據五題 query 和 source tool schema 人工編寫，尚未驗證 Planner 能自動生成正確 PlanStep，也沒有在新題上驗證泛化。

## `bfcl_56` 狀態來源區分

兩種離線條件都通過，但來源不同：

| 條件 | 下游 `recipe` 來源 | Step 1 狀態 |
|---|---|---|
| query-anchor | `fallback` | `no_execution` |
| simulated-state | `state` | `simulated_success` |

結果文件保留 `reference_sources` 字段，因此不能把 query fallback 或 simulated state 誤報為真實工具執行結果。

## 實現位置

- 契約層：`src/policy/structured_contract.py`
- 實驗 runner：`scripts/run_bfcl_multilevel_interventions.py`
- 五題 PlanStep：`experiments/multilevel_intervention/structured_steps.json`
- 操作說明：`experiments/multilevel_intervention/README_ZH.md`
- 單元測試：`tests/test_structured_plan_contract.py`

## 離線證據

- `results/multilevel_intervention_20261130/offline_query_anchor.episodes.jsonl`
- `results/multilevel_intervention_20261130/offline_query_anchor.episodes.summary.json`
- `results/multilevel_intervention_20261130/offline_query_anchor.episodes.protocol.json`
- `results/multilevel_intervention_20261130/offline_simulated_state.episodes.jsonl`
- `results/multilevel_intervention_20261130/offline_simulated_state.episodes.summary.json`
- `results/multilevel_intervention_20261130/offline_simulated_state.episodes.protocol.json`

## 已完成驗證

- Python syntax compile 通過；
- `test_structured_plan_contract.py` 的 6 個測試通過；
- 既有 `test_json_schema_prompt.py` 通過；
- 既有 `test_planner_context_history.py` 的測試通過；
- query-anchor 和 simulated-state 兩組結果均成功寫盤；
- 輸出拒絕覆蓋已有文件。

當前虛擬環境未安裝 `pytest`，上述測試使用 Python 直接導入並逐一調用 test function；沒有為此安裝新依賴。

## 下一個需要模型的實驗

運行 `caller_contract`：Caller 先生成參數，再由同一份 PlanStep 契約執行 lock、omit、reference resolution 和 schema validation。每題重複 3 次，用於確認模型輸出波動是否都被契約吸收。

該條件仍使用人工 PlanStep，因此仍是結構執行層驗證。後續應新增 `structured_plan_generator` 條件，單獨評估 Planner 能否從 query 和 tool schema 生成正確契約。

## Caller + Contract 在線結果（2026-12-01）

模型：`evotool-qwen3:8b`  
條件：人工 PlanStep 寫入 Caller 上下文，Caller 生成後再執行相同 contract  
重複：每題 3 次

| 案例 | Recorded baseline | Caller + contract | Contract accepted |
|---|---:|---:|---:|
| `bfcl_55` | 0/3 | 3/3 | 3/3 |
| `bfcl_109` | 0/3 | 3/3 | 3/3 |
| `bfcl_149` | 0/3 | 3/3 | 3/3 |
| `bfcl_29` | 0/3 | 3/3 | 3/3 |
| `bfcl_56` | 0/3 | 3/3 | 3/3 |

主運行共 30 行 episode，summary 和 protocol 均完整，stderr 為空。原始進程正常退出。

### Contract 實際是否修改模型輸出

| 案例 | Caller step traces | 被 contract 修改 | 解讀 |
|---|---:|---:|---|
| `bfcl_55` | 9 | 0 | 模型看到 typed PlanStep 後，三輪均直接生成正確的三組參數 |
| `bfcl_109` | 9 | 0 | 模型直接保持 `1/5/10`，沒有再把 5 改為 10 |
| `bfcl_149` | 6 | 0 | 模型直接保留 `San Diego, CA` |
| `bfcl_29` | 6 | 0 | 模型直接省略 `optional_param` |
| `bfcl_56` | 9 | 6 | 兩個下游步驟每輪都需要 reference resolution |

前四題的改善發生在運行時 contract 修改之前。當前結果支持的是：**將步驟—實體—參數綁定作為結構化上下文提供給 Caller，可以穩定修復這四題。** 因為模型三輪都遵守了結構，這四題尚不能單獨證明 validator／強制覆蓋的額外收益。

`bfcl_56` 的 query-anchor 條件不同：Caller 三輪都為兩個下游步驟生成 `homemade gluten-free spaghetti`，contract 共 6 次將其改為 fallback `spaghetti` 後才通過。因此該題提供了運行時 reference/fallback 真正改變結果的證據。

### `bfcl_56` simulated-state 對照

單獨運行 3 次 simulated-state：

- 成功：3/3；
- contract accepted：3/3；
- Step 1 狀態：`simulated_success`；
- Step 2/3 的 reference source：全部為 `state`；
- Caller 原始輸出已是 `recipe=spaghetti`，contract 沒有改變參數值。

這說明在本例中，明確的上游 ToolResult 能讓 Caller 直接復用正確對象；沒有 ToolResult 時則需要顯式 query-anchor fallback。simulated state 仍是上限／機制對照，不能當作真實執行結果。

### 在線證據文件

- `results/multilevel_intervention_20261130/caller_contract_query_anchor_20261201.episodes.jsonl`
- `results/multilevel_intervention_20261130/caller_contract_query_anchor_20261201.episodes.summary.json`
- `results/multilevel_intervention_20261130/caller_contract_query_anchor_20261201.episodes.protocol.json`
- `results/multilevel_intervention_20261130/caller_contract_simulated_state_20261201.episodes.jsonl`
- `results/multilevel_intervention_20261130/caller_contract_simulated_state_20261201.episodes.summary.json`
- `results/multilevel_intervention_20261130/caller_contract_simulated_state_20261201.episodes.protocol.json`

## 下一步必要消融

為拆分「結構化上下文」和「運行時強制契約」的作用，下一輪至少增加：

1. `structured_prompt_only`：向 Caller 展示相同 PlanStep，但不在生成後 lock／omit／resolve。
2. `runtime_contract_only`：不展示 locked args，只在生成後執行 contract。
3. 原成功題回歸集：確認 case-specific 結構不會破壞正常調用。
4. `structured_plan_generator`：由 Planner 從 query 和 tool schema 自動生成 PlanStep，這才開始測真正可泛化方法。

