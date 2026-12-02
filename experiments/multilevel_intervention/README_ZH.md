# Multi-level PlanStep 干預 Pilot

本目錄是五個已知 BFCL 失敗案例的 case-specific 機制驗證，不是自動方法，也不構成 held-out 泛化結果。

## 已實現

- typed `PlanStep`；
- `locked_args`；
- `omitted_args`；
- `source_spans`；
- 對早期 `ToolResult` 的參數引用與顯式 fallback；
- 工具 Schema 類型、required、enum、額外字段校驗；
- recorded baseline、deterministic contract upper bound、structured prompt only、runtime contract only、Caller + contract 五個條件；
- Protocol、輸入 SHA256、逐題 Trace 和 Summary 輸出。

## 離線驗證

不調用模型：

```powershell
.\.venv\Scripts\python.exe scripts\run_bfcl_multilevel_interventions.py `
  --conditions baseline_recorded contract_deterministic `
  --repeats 1 `
  --state-mode query_anchor `
  --out results\multilevel_intervention_20261130\offline_query_anchor.episodes.jsonl
```

測試 simulated ToolResult：

```powershell
.\.venv\Scripts\python.exe scripts\run_bfcl_multilevel_interventions.py `
  --conditions contract_deterministic `
  --repeats 1 `
  --state-mode simulated `
  --out results\multilevel_intervention_20261130\offline_simulated_state.episodes.jsonl
```

## 需要模型的運行

確認 `configs/bfcl_aligned_evolution.yaml` 的模型 endpoint 可用後：

```powershell
.\.venv\Scripts\python.exe scripts\run_bfcl_multilevel_interventions.py `
  --conditions baseline_recorded caller_contract `
  --repeats 3 `
  --state-mode query_anchor `
  --out results\multilevel_intervention_20261130\caller_contract.episodes.jsonl
```

每個輸出同時生成 `.summary.json` 和 `.protocol.json`。腳本拒絕覆蓋已有輸出；重跑時使用新文件名。

## Prompt／Contract 消融

```powershell
.\.venv\Scripts\python.exe scripts\run_bfcl_multilevel_interventions.py `
  --conditions structured_prompt_only runtime_contract_only `
  --repeats 3 `
  --state-mode query_anchor `
  --out results\multilevel_intervention_20261130\prompt_contract_ablation.episodes.jsonl
```

- `structured_prompt_only`：Caller 看見完整 PlanStep，生成後不執行 lock、omit 或 reference resolution。
- `runtime_contract_only`：Caller 只看普通 goal，生成後才執行 contract。
- `caller_contract`：Caller 看見 PlanStep，生成後也執行 contract。

## 自動 Structured Planner Pilot

以下條件不再讀取人工 `structured_steps.json` 作為執行計畫，而是讓模型只根據 query 和完整工具 Schema 生成 PlanStep：

```powershell
.\.venv\Scripts\python.exe scripts\run_bfcl_multilevel_interventions.py `
  --conditions generated_plan_prompt_only generated_plan_contract `
  --repeats 3 `
  --state-mode query_anchor `
  --out results\multilevel_intervention_20261130\generated_plan_pilot.episodes.jsonl
```

- `generated_plan_prompt_only`：自動 PlanStep 交給 Caller，但不做運行時強制修改。
- `generated_plan_contract`：自動 PlanStep 交給 Caller，並執行 runtime contract。
- 生成器拒絕未知工具、重複 step ID、前向依賴、非 query source span、非 query fallback 和模型偽造的 `simulated_output`。

## 解讀限制

`structured_steps.json` 由五道題的 query 和 source tool schema 人工編寫。它可以驗證結構契約能否阻止 Caller 改寫、參數串線和狀態重造，但不能證明 Planner 能自動生成正確契約。下一步必須單獨評估 `structured_plan` 生成器及其泛化。

