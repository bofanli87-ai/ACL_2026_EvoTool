# EvoTool 工具调用实验数据与代码

本页按 2026 年 12 月的八组实验列出原始输出、输入和执行程序。点击数据列可查看逐题记录。原项目说明和引用信息保留在下方。

| 实验 | 原始记录 | 执行代码 |
| --- | --- | --- |
| 01 模型规模 | [8B](reports/weekly_20261130/better_model_8b_matched_20261202/episodes.jsonl) / [30B](reports/weekly_20261130/better_model_30b_20261202/episodes.jsonl) | [模型对照](bad_cases/run_focused_validation.py) |
| 02 人工计划与执行约束 | [离线](results/multilevel_intervention_20261130/offline_query_anchor.episodes.jsonl) / [在线](results/multilevel_intervention_20261130/caller_contract_query_anchor_20261201.episodes.jsonl) / [消融](results/multilevel_intervention_20261130/prompt_contract_ablation_20261201.episodes.jsonl) | [首版](https://github.com/bofanli87-ai/ACL_2026_EvoTool/blob/b7e2a6a053b5c197217e7766436d79149976cca4/scripts/run_bfcl_multilevel_interventions.py) / [约束](src/policy/structured_contract.py) |
| 03 自动计划与共享状态 | [首轮](results/multilevel_intervention_20261130/generated_plan_pilot_20261201.episodes.jsonl) / [校验与重试](results/multilevel_intervention_20261203/) / [配对](results/coarse_shared_state_20261206/paired_r3.episodes.jsonl) | [自动计划](scripts/run_bfcl_multilevel_interventions.py) / [共享状态](scripts/run_bfcl_coarse_shared_state_pilot.py) / [状态结构](src/policy/shared_state.py) |
| 04 外部案例 | [首轮及消融](results/case_injection_20261201/) / [145 补测](reports/weekly_20261130/case_injection_safe_bfcl145_20261202/) / [V2](outputs/case_library_v2/) / [V3](outputs/case_library_v3/) / [V4](outputs/case_library_v4/) | [首轮](scripts/run_bfcl_case_injection.py) / [V2](outputs/case_library_v2/run_experiment.py) / [V3](outputs/case_library_v3/run_experiment.py) / [V4](outputs/case_library_v4/run_experiment.py) |
| 05 组合与单题回退 | [五题](outputs/evotool_review/state_case_combined_corrected_20261206/episodes.jsonl) / 第 56 题 [仅案例](outputs/evotool_review/bfcl56_case_only_query_anchor_v3_20261206/episodes.jsonl) / [仅状态](outputs/evotool_review/bfcl56_state_only_query_anchor_v3_20261206/episodes.jsonl) / [组合](outputs/evotool_review/bfcl56_combined_query_anchor_v3_20261206/episodes.jsonl) | [组合执行器](scripts/run_bfcl_state_case_combined.py) / [任务标签](experiments/multilevel_intervention/coarse_shared_state.json) |
| 06 结构化路由 | [逐题输出](outputs/router_bfcl_20261212/results/) / [分组和路由决定](outputs/router_bfcl_20261212/protocol.json) | [运行](outputs/router_bfcl_20261212/run.py) / [分流](outputs/router_bfcl_20261212/router.py) |
| 07 初稿与专家复核 | [按方法查看](outputs/router_v2_20261212/results/) / [题目](outputs/router_v2_20261212/questions.json) / [参考答案](outputs/router_v2_20261212/labels.json) / [复核判分](outputs/router_v2_20261212/REVIEWED_SCORES.json) | [运行](outputs/router_v2_20261212/experiment.py) / [专家](outputs/router_v2_20261212/experts.py) / [专项题生成](outputs/router_v2_20261212/special.py) |
| 08 工具干扰 | 新增 [0](outputs/router_tools_20261213/results/level_0/) / [5](outputs/router_tools_20261213/results/level_5/) / [10](outputs/router_tools_20261213/results/level_10/) / [20](outputs/router_tools_20261213/results/level_20/) / [50](outputs/router_tools_20261213/results/level_50/) 个工具的[逐题配对](outputs/router_tools_20261213/results/) | [工具池](outputs/router_tools_20261213/prepare.py) / [筛选](outputs/router_tools_20261213/selection.py) / [运行](outputs/router_tools_20261213/run.py) |

### 记录格式与复核

- 01–05 的 `episodes.jsonl` 每行是一次运行。V2、V3 的目标题分为 `smoke_r1` 和 `repeat_r2_r3`，控制题在 `controls_r1_r3`。V4 的单轮与三轮数据分开。05 的 [excluded](outputs/evotool_review/excluded/) 为模块注入错误的无效批次，不计分。第 56 题定向复跑与五题批次独立。
- 06 有 657 条已保存记录，测试题取六个条件完整的 98 题。07 有 2,250 条，按题号和方法匹配。08 读取 `*.pair.json` 中的 `arms`，`ast` 为原判，`reviewed` 为复核判分，另有[两道中止题的重试记录](outputs/router_tools_20261213/results/errors.jsonl)。[BFCL 输入](outputs/evotool_review/generalization/raw/) 和 [AST 评分器](src/eval_bfcl_ast.py)。
- 克隆后在仓库根目录用 Python 3.11 运行 `python scripts/check_december.py`，核对 [outputs 的 SHA-256 清单](outputs/SHA256SUMS) 并离线复算 06–08，无需调用模型。大型文件可在 GitHub 点击 Raw 或下载后查看。
- 为便于浏览，07 按方法、08 按干扰数量分目录。运行 `python scripts/check_december.py --export ../bfcl-work` 在新目录还原 Windows 执行布局。原始脚本依赖本地 Ollama 和 Qwen3，部分脚本使用 Windows 文件锁。V4 单独运行使用导出副本中的 `run_portable.py`。案例协议中的本机路径已改为相对路径，历史协议哈希指向当时的输入版本。不同重试批次共用的脚本保留可获得的版本。
- [历史文档](reports/archive/) 和 [原项目规范](SPEC.md)。

---


<div align="center">

# EvoTool: Self-Evolving Tool-Use Policy Optimization in LLM Agents<br>via Blame-Aware Mutation and Diversity-Aware Selection

_Shuo Yang, Soyeon Caren Han, Xueqi Ma_<br>
_Yan Li, Mohammad Reza Ghasemi Madani, Eduard Hovy_

The University of Melbourne

**ACL 2026 · Official Implementation**

<p>
  <a href="https://aclanthology.org/2026.acl-long.2016/"><img src="https://img.shields.io/badge/ACL_2026-Paper-B31B1B?style=for-the-badge" alt="Paper (ACL 2026)"></a>
  <a href="https://huggingface.co/papers/2603.04900"><img src="https://img.shields.io/badge/%F0%9F%A4%97%20Hugging%20Face-Paper-FFD21E?style=for-the-badge" alt="Paper on Hugging Face"></a>
  <a href="https://syang2000.github.io/ACL_2026_EvoTool/replay.html"><img src="https://img.shields.io/badge/%E2%96%B6_Interactive_Replay-6D28D9?style=for-the-badge" alt="Interactive Replay"></a>
</p>
<p>
  <a href="https://syang2000.github.io/ACL_2026_EvoTool/"><img src="https://img.shields.io/badge/%F0%9F%8C%90_Project_Page-Results_%C2%B7_Figures_%C2%B7_Interactive_Replay-2563EB?style=for-the-badge" alt="Project Page: results, figures, interactive replay"></a>
</p>

<p>
  <a href="CASE_STUDY.md"><img src="https://img.shields.io/badge/Case_Study-475569?style=flat-square" alt="Case Study"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-2EA44F?style=flat-square" alt="License: MIT"></a>
</p>

</div>

EvoTool is a self-evolving framework that optimizes a modular tool-use policy with a gradient-free evolutionary loop. The policy is decomposed into four modules — **Planner** (task decomposition), **Selector** (tool choice), **Caller** (argument construction), and **Synthesizer** (final answer) — each defined by an evolvable natural-language prompt specification. Three mechanisms drive the loop: **Trajectory-Grounded Blame Attribution** reads diagnostic traces to localize each failure to the responsible module; **Feedback-Guided Targeted Mutation** edits only that module via natural-language critique; and **Diversity-Aware Population Selection** preserves complementary candidates rather than a single greedy winner. Across four tool-use benchmarks, EvoTool outperforms strong baselines by over 5 points on both GPT-4.1 and Qwen3-8B.

<p align="center">
  <img src="docs/static/paper/Method.png" alt="Overall architecture of EvoTool: (1) trajectory collection from the tool environment, (2) trajectory-grounded blame attribution by the Blamer LLM, (3) feedback-guided targeted mutation by the Mutator LLM, and (4) diversity-aware population selection over the candidate pool" width="95%">
</p>

<p align="center"><em>Overall architecture of EvoTool (Figure 2 of the paper).</em></p>

## News

- **2026-07** — Code released, with curated demo subsets, evolved-policy artifacts (`evolved_policies/`), an offline [generation-by-generation replay](docs/replay.html), and a [case study](CASE_STUDY.md).

## Installation

Requires Python >= 3.11. The runner itself only needs an OpenAI-compatible client and YAML:

```bash
git clone https://github.com/SYang2000/ACL_2026_EvoTool.git
cd ACL_2026_EvoTool
pip install -r requirements.txt
```

**Model serving.** All LLM calls go through one OpenAI-compatible endpoint (`llm.base_url`, default `http://127.0.0.1:8000/v1`). Any server works; for the paper backbone we serve Qwen3-8B locally with [vLLM](https://github.com/vllm-project/vllm) (install `vllm` yourself — it is intentionally not in `requirements.txt`):

```bash
MODEL=Qwen/Qwen3-8B bash scripts/launch_vllm.sh
```

`MODEL` (a local path or HF id) is required. Optional environment variables: `SERVED_NAME` (served model name, defaults to the basename of `MODEL`, e.g. `Qwen3-8B` — it must match `llm.model_name` in the config), `PORT` (default 8000), `VENV_PY` (python with vLLM installed, default `python`), `CUDA_VISIBLE_DEVICES` (default 0), and `HF_HOME` (passed through if set). The script starts `vllm.entrypoints.openai.api_server` with `--max-model-len 8192 --gpu-memory-utilization 0.85 --enforce-eager --trust-remote-code`; a single A100 is plenty for an 8B model.

## Quick Start / Demo

For the `bofanli87-ai` fork's paper/code alignment status, school-machine setup,
and exact BFCL Static-vs-Evolution commands, see
[SCHOOL_HANDOFF_AND_RUNBOOK_ZH.md](reports/archive/SCHOOL_HANDOFF_AND_RUNBOOK_ZH.md).

`data/` ships small demo subsets (150 instances per benchmark; τ-bench is built locally in one command, below) so the evolution loop runs out of the box. ***The paper evaluates on the four full official benchmarks***:

| Benchmark | Official source | Evaluation subsets | Metric |
|---|---|---|---|
| ToolBench | [OpenBMB/ToolBench](https://github.com/OpenBMB/ToolBench) | G1 / G2 / G3 | Pass Rate |
| RestBench | [Yifan-Song793/RestGPT](https://github.com/Yifan-Song793/RestGPT) | TMDB / Spotify | Success Rate |
| τ-bench | [sierra-research/tau-bench](https://github.com/sierra-research/tau-bench) | Retail / Airline | Pass@1 |
| BFCL | [ShishirPatil/gorilla](https://github.com/ShishirPatil/gorilla) | Single / Multi-turn | Accuracy |

Tool calls never hit live APIs — a deterministic offline executor replays or mocks every response.

<details>
<summary>τ-bench demo subset (one-time local build)</summary>

```bash
git clone https://github.com/sierra-research/tau-bench /path/to/tau-bench
python scripts/data/build_taubench.py --tau-repo /path/to/tau-bench          # -> data/taubench/samples.json
python scripts/data/build_taubench_outputs.py --tau-repo /path/to/tau-bench  # -> required_outputs.json sidecar
```

The other demo subsets are bundled; every `scripts/data/build_*.py` can also rebuild its dataset from the official source (see each script's `--help`).

</details>

**1. Smoke run (~35 s).** With a server running (here: served name `Qwen3-4B`; substitute yours):

```bash
python run.py --config configs/evotool.yaml --benchmark dummy \
  --override llm.base_url=http://127.0.0.1:8000/v1 llm.model_name=Qwen3-4B evolve.epochs=1
```

Verified expected output (final result line; exact numbers vary with the served model):

```
--> success=100.0 mean_reward=98.64 tokens=23298 time=34.4s
```

**2. Demo run on BFCL.** Add `--override evolve.epochs=1` for a faster first pass (30 generations instead of 90); a full 3-epoch run on one benchmark takes a few hours on a single A100-class GPU:

```bash
python run.py --config configs/evotool.yaml --benchmark bfcl --override evolve.epochs=1
```

Each run writes a result JSON to `results/<benchmark>__<preset>.json`, a human-readable log, and a structured per-generation run log (`results/logs/<benchmark>__<preset>.runlog.jsonl`) with blame diagnoses, prompt diffs, and learning-curve arrays — the same format that powers the [interactive replay](docs/replay.html).

## Configuration

The shipped preset is the full method:

```bash
python run.py --config configs/evotool.yaml --benchmark {bfcl,restbench,toolbench,taubench}
```

Every run uses the same data-derived budget — 3 epochs over the 90 train instances, inherited from `configs/base.yaml` — and any config field can be overridden from the CLI, e.g. `--override evolve.epochs=1 llm.model_name=Qwen3-8B`.

The config also exposes the two mechanism axes behind the paper's ablations (Tables 2–4) as plain switches on `EvolveConfig` (`src/config.py`): `evolve.mutation_target` (`blame` | `random` | `fixed:<module>` | `all` | `none`) × `evolve.selection` (`diversity` | `greedy` | `topk` | `static`), plus the mutation-guidance toggles `evolve.use_trajectory` / `evolve.use_feedback`. For example, a greedy-selection ablation is just:

```bash
python run.py --config configs/evotool.yaml --benchmark bfcl --override evolve.selection=greedy
```

## Results (from the paper)

Condensed from Table 1 of the paper (per-benchmark averages and overall). Metrics: ToolBench = Pass Rate (avg of G1/G2/G3), RestBench = Success Rate (avg of TMDB/Spotify), τ-Bench = Pass@1 (avg of Retail/Airline), BFCL = Accuracy (avg of Single/Multi-turn). Per-split numbers (G1/G2/G3, TMDB/Spotify, Retail/Airline, Single/Multi-turn) are in the paper; the [project page](https://syang2000.github.io/ACL_2026_EvoTool/) additionally shows the ablation tables.

**GPT-4.1 backbone**

| Method | ToolBench | RestBench | τ-Bench | BFCL | Overall |
|---|---|---|---|---|---|
| ReAct | 63.6 | 73.4 | 47.9 | 56.0 | 60.6 |
| CoT | 50.9 | 61.7 | 29.8 | 32.3 | 44.5 |
| Plan-and-Solve | 59.3 | 67.0 | 47.6 | 41.3 | 54.4 |
| OPRO | 65.2 | 75.1 | 47.5 | 58.9 | 62.1 |
| PromptBreeder | 63.2 | 74.7 | 43.9 | 58.8 | 60.5 |
| EvoPrompt | 66.4 | 76.9 | 48.6 | 62.1 | 63.8 |
| AdaPlanner | 56.5 | 68.2 | 50.5 | 55.2 | 57.5 |
| EasyTool | 73.9 | 82.5 | 40.6 | 56.1 | 64.4 |
| DRAFT | 75.8 | 84.8 | 38.8 | 54.9 | 64.9 |
| AnyTool | 67.7 | 76.8 | 48.3 | 58.2 | 63.3 |
| **EvoTool** | **77.7** | **86.2** | **52.0** | **63.1** | **70.6** |

**Qwen3-8B backbone**

| Method | ToolBench | RestBench | τ-Bench | BFCL | Overall |
|---|---|---|---|---|---|
| ReAct | 54.2 | 63.5 | 23.8 | 52.0 | 49.0 |
| CoT | 43.3 | 53.3 | 11.4 | 31.1 | 35.7 |
| Plan-and-Solve | 50.4 | 57.9 | 23.5 | 39.8 | 43.7 |
| OPRO | 55.5 | 64.9 | 23.5 | 54.4 | 50.2 |
| PromptBreeder | 53.9 | 64.6 | 21.0 | 54.2 | 49.0 |
| EvoPrompt | 56.5 | 66.5 | 24.3 | 55.8 | 51.4 |
| AdaPlanner | 48.1 | 59.0 | 25.6 | 51.6 | 46.3 |
| EasyTool | 62.3 | 69.8 | 15.6 | 51.0 | 51.1 |
| DRAFT | 64.5 | 73.3 | 13.4 | 49.8 | 51.8 |
| AnyTool | 57.7 | 66.4 | 19.1 | 51.1 | 49.6 |
| **EvoTool** | **66.2** | **74.6** | **25.8** | **56.7** | **57.0** |

Overall, EvoTool improves over the strongest baseline by **+5.7** (70.6 vs DRAFT's 64.9, GPT-4.1) and **+5.2** (57.0 vs DRAFT's 51.8, Qwen3-8B).

<p align="center">
  <img src="docs/static/paper/LC.png" alt="Learning curves across evolution iterations on ToolBench, RestBench, tau-Bench, and BFCL" width="95%">
  <br>
  <img src="docs/static/paper/Efficiency.png" alt="Success rate versus log total token cost under GPT-4.1 on the four benchmarks" width="95%">
</p>

*Figure 3 — Learning dynamics and efficiency comparison. (a) Learning curves across evolution iterations on four benchmarks. (b) Performance versus log token cost under GPT-4.1. (figure from the paper)*

### How the evolutionary search unfolds

<p align="center">
  <img src="docs/static/genealogy.png" alt="Illustrative genealogy tree of EvoTool's evolutionary search: from a seed population, coloured edges mark which module each accepted mutation edited; grey boxes are gate-rejected children, red dashed boxes are candidates discarded by diversity selection, green boxes survive in the final population, and the highlighted path ends at the gold returned policy." width="95%">
</p>

*An illustrative genealogy of the search process behind the learning curves above (scores are illustrative). Each generation samples one parent (∝ win frequency) and mutates exactly one module (edge colour); the gate keeps a child only if it beats its parent (grey = gate-rejected). Diversity-aware selection drops population members that win no held-out instance (red); green candidates survive in the final population, and the highlighted lineage ends at the returned policy (gold).*

### Transferability

<p align="center">
  <img src="docs/static/paper/Generalizability.png" alt="Transfer matrices: (a) cross-dataset transfer between ToolBench and RestBench under GPT-4.1; (b) cross-model transfer between Qwen3-8B and GPT-4.1" width="72%">
</p>

*Transferability across datasets and backbone models. (a) Cross-dataset transfer between ToolBench and RestBench. (b) Cross-model transfer between Qwen3-8B and GPT-4.1. (figure from the paper)*

Evolved policies transfer beyond the setting they were evolved in: a Qwen3-8B-evolved policy remains effective on GPT-4.1, beating the baseline by **+4.7** points, while a GPT-4.1-evolved policy transfers back to Qwen3-8B by a significant **+12.7** points.

## Reference artifacts

For a prompt-evolution method, the evolved prompt specifications **are** the trained artifact — the analogue of a model checkpoint. `evolved_policies/<benchmark>/theta_star.json` ships the deployed best policy Θ\* per benchmark: the four evolved module specs plus policy id and provenance. *Provenance note:* these come from a reference testbed run (Qwen3-4B backbone, 150-instance demo subsets, 90/30/30 split, seed 42, 3 epochs), not from the paper's Qwen3-8B evaluation; rerunning `run.py` regenerates comparable artifacts.

To see the mechanism at work on real run logs:

- [CASE_STUDY.md](CASE_STUDY.md) — how the loop evolved the deployed BFCL planner over 90 generations (blame diagnoses, prompt diffs, reward movements).
- [docs/replay.html](docs/replay.html) — offline interactive replay of all 90 generations ([live version](https://syang2000.github.io/ACL_2026_EvoTool/replay.html) on the project page).

## Repository layout

```
run.py                  # single entry point (--config, --benchmark, --override, --out)
configs/                # base.yaml (shared defaults) + evotool.yaml
data/                   # bundled demo subsets
scripts/
  launch_vllm.sh        # OpenAI-compatible vLLM server for the backbone
  data/build_*.py       # rebuild each dataset from its official source
  verify_data.py        # data quality gate (gold plan must pass the official metric)
  run_matrix.py, ...    # sweep helpers, analysis, evolution traces
src/
  policy/               # the 4-module policy (planner/selector/caller/synthesizer)
  evolve/               # blame attribution, targeted mutation, diversity selection
  env/ envs/            # offline executors + vendored tau-bench retail env
  evaluators.py         # official per-benchmark success metrics
evolved_policies/       # evolved Θ* prompt specs per benchmark (reference artifacts)
SPEC.md                 # implementation specification (rollout, reward, logging contracts)
docs/                   # project page, replay.html, static assets
```

## Citation

```bibtex
@inproceedings{yang-etal-2026-evotool,
    title = "{EVOTOOL}: Self-Evolving Tool-Use Policy Optimization in {LLM} Agents via Blame-Aware Mutation and Diversity-Aware Selection",
    author = "Yang, Shuo  and
      Han, Caren  and
      Ma, Xueqi  and
      Li, Yan  and
      Ghasemi Madani, Mohammad Reza  and
      Hovy, Eduard",
    editor = "Liakata, Maria  and
      Moreira, Viviane P.  and
      Zhang, Jiajun  and
      Jurgens, David",
    booktitle = "Proceedings of the 64th Annual Meeting of the {A}ssociation for {C}omputational {L}inguistics (Volume 1: Long Papers)",
    month = jul,
    year = "2026",
    address = "San Diego, California, United States",
    publisher = "Association for Computational Linguistics",
    url = "https://aclanthology.org/2026.acl-long.2016/",
    doi = "10.18653/v1/2026.acl-long.2016",
    pages = "43553--43572",
    ISBN = "979-8-89176-390-6"
}
```

## Acknowledgements

This project builds on [vLLM](https://github.com/vllm-project/vllm) for serving and the [Qwen](https://huggingface.co/Qwen/Qwen3-8B) model family as the open-weight backbone, and evaluates on four upstream benchmarks: [ToolBench](https://github.com/OpenBMB/ToolBench), [RestBench (RestGPT)](https://github.com/Yifan-Song793/RestGPT), [tau-bench](https://github.com/sierra-research/tau-bench), and [BFCL (gorilla)](https://github.com/ShishirPatil/gorilla). We thank the authors of these projects.

## License

Released under the [MIT License](LICENSE).
