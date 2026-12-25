# Generalized Neoplasticity Theory (GNT)

Under a finite budget, when does local expansion impair a system’s ability to maintain its function? GNT is an open research program. The work makes no claim of a universal theory, clinical utility or cross-domain validation.

本项目研究有限资源下局部扩张与整体维持的关系。这里公开模型、预先登记的比较、实现与阴性结果，区分可复核的现象和现有材料无法回答的问题。

## Research tracks · 研究轨道

| Track | Status | What the evidence allows |
|---|---|---|
| [A · Perturbation and recovery](02_TRACK_A_PERTURBATION_RECOVERY/README.md) | W2 frozen | 混池取样和撤除后时间断层使同谱系恢复无法识别。 |
| [B1 · Resource governance](03_TRACK_B_RESOURCE_GOVERNANCE/README.md) | Archived | v0.3 未见预设风险反转。v0.4.1 超过时间上限，未作全批裁决。 |
| [C · ecDNA inheritance and control](04_TRACK_C_ECDNA_COARSENING_CONTROL/README.md) | `ARCHIVED (Stage-1 Exploration Only; Confirm Pool Locked)` | WC11 中一处固定迁移达到风险反转标准，逐核重调后强制停药类未检出反转（0/6）。Stage-2 取消。[探索结果](04_TRACK_C_ECDNA_COARSENING_CONTROL/results/SUMMARY.md) |

**B1 results.** The capped run recorded 49,639 of 60,416 planned paths in 5,905.459 seconds against a 2,700-second limit. Of these, 23,424 paths are verifiably within the time limit. None of the 12 in-window H1 comparisons met both the effect and precision thresholds. One maintenance packet pair out of 128 showed the full event sequence. [Closure record](03_TRACK_B_RESOURCE_GOVERNANCE/B1_CLOSURE_SUMMARY.md) · [Timing and results](03_TRACK_B_RESOURCE_GOVERNANCE/outputs/w4_exploration_v0.4.1/W4_V041_EXPLORATION_SUMMARY.md)

Future tracks D and E start with a separate proposal. Each must specify competing hypotheses, nearby models, identifiable measurements, a budget and stopping rules before exploration. 新轨道独立登记与审查，不能重启已结项的 B1 批次。详见[治理与准入](00_GOVERNANCE/README.md)。

## Verification · 离线复核

From a full clone, run the following at the repository root. The release uses CPython 3.12.16 and pytest 8.4.2. Track C also uses NumPy 2.3.5 and a C compiler for the native backend. [Local setup](00_GOVERNANCE/REPO_MANAGEMENT_SPEC_v1.0.md) keeps computation outside Git.

```sh
shasum -a 256 -c 00_GOVERNANCE/RELEASE_SHA256SUMS.txt
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install pytest==8.4.2 numpy==2.3.5
python3 scripts/repo_setup.py init-local
python3 scripts/repo_setup.py doctor
env -u B1_AUDIT_LOG PYTHONDONTWRITEBYTECODE=1 pytest -v
(cd 03_TRACK_B_RESOURCE_GOVERNANCE && PYTHONPATH=src python -B -c 'from gnt_b1.v041_gate import verify_seal; print(verify_seal()["status"])')
```

Expected **186 passed** across the repository and **PRE_RUN_SEALED** for B1. These checks do not start a research batch. The [Track C guide](04_TRACK_C_ECDNA_COARSENING_CONTROL/README.md) explains how to reproduce Step B in a separate clone. The original Step A stop remains in effect.

**Reproduction limits.** The public edition retains summary tables and historical manifests. The [v0.1 scripts](03_TRACK_B_RESOURCE_GOVERNANCE/README.md) can regenerate detailed simulation tables using the frozen exploration seeds in a separate copy. The v0.4.1 interruption and the exact set of completed paths cannot be reconstructed from seeds. Its one-time allocation is exhausted.

公开版省略逐拍日志和大型明细。v0.1 可按冻结种子在独立副本中生成明细。原诊断复算需要匹配历史校验清单的输入。v0.4.1 保留 `INCOMPLETE_CAP_HIT` 与 `NO_FULL_VERDICT_INCOMPLETE`，不补跑、不作确认。见[留存范围](03_TRACK_B_RESOURCE_GOVERNANCE/outputs/PRUNED_ARTIFACTS_NOTE.md)。

## Credits

[Bo Chen](mailto:chenbo20011017@163.com) · [Zonglin Li](mailto:1395830627@qq.com) · [Zheyu Fan](mailto:zheyufan5@163.com)

Gemini assisted with research design, ChatGPT with critical review, and Codex with implementation and testing. The authors assume full scientific responsibility. AI review cannot replace peer review.

[Citation](CITATION.cff) · [MIT for code and CC BY 4.0 for documentation](LICENSE)
