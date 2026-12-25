# 研究门禁

| 轨道 | 门禁状态 | 依据与范围 |
|---|---|---|
| A | W2 FROZEN | [解冻要求](../02_TRACK_A_PERTURBATION_RECOVERY/W2_FREEZE_DECISION.md)继续有效 |
| B1 | ARCHIVED_NEGATIVE_AND_INCOMPLETE_BOUNDARY | [结项边界](../03_TRACK_B_RESOURCE_GOVERNANCE/B1_CLOSURE_SUMMARY.md)不变，W5 与 H3 保持锁定 |
| [C](../04_TRACK_C_ECDNA_COARSENING_CONTROL/README.md) | `ARCHIVED (Stage-1 Exploration Only; Confirm Pool Locked)` | 2026-12-25 · Stage-2 已取消，[结果](../04_TRACK_C_ECDNA_COARSENING_CONTROL/results/SUMMARY.md)已蒸馏归档。[确认池](../04_TRACK_C_ECDNA_COARSENING_CONTROL/SPEC.md)从未解封，永久封存。 |

## Track C · 仅归档 Stage-1 探索

**最终决定**　2026-12-25 红队要求先收窄、修订 Stage-2 设计。项目根据[工作流 §5](PARADIGM_WORKFLOW_v1.1.md)选择止损。已有研究覆盖 Hill 曲率和 ecDNA 继承收益换序，生物与临床约束不足，取消扩充、二项初态层及确认批。[近邻与限制](../04_TRACK_C_ECDNA_COARSENING_CONTROL/SOURCES.md)

**历史 Step B 授权** `APPROVE Q2+Q3+W2 + Q1(S1 ONLY, MODIFIED OPTION B)`。[审计记录](AUDIT_LOG.md) · [执行条款](../04_TRACK_C_ECDNA_COARSENING_CONTROL/SPEC.md) · [复现清单](../04_TRACK_C_ECDNA_COARSENING_CONTROL/results/stage1_step_b/repro_manifest.json)

- WC11 原 8/8 筛查 FAIL（7/8 入带），一次性探索例外 APPROVED。[Step A](../04_TRACK_C_ECDNA_COARSENING_CONTROL/results/stage1_explore/SUMMARY.md) 的联合门禁维持 `FAIL_OR_UNIDENTIFIED` 与全局 STOP。S0 K0 未通过，不重抽、不改判。S1 K0 通过，ActiveDiag 仅供参照。
- 读取校准结果后收窄范围。[Step B](../04_TRACK_C_ECDNA_COARSENING_CONTROL/results/stage1_step_b/SUMMARY.md) 的 Q2/Q3 在 S0 和 S1 独立于 EKF。固定迁移仅 S0 K2（ρ = 0.25）达到反转标准，逐核重调后强制停药类未检出反转（0/6）。W2 保持 `UNIDENTIFIED_UNDER_CURRENT_METADATA`，不标定 K2 或成本。
- Q1 仅 S1，S0 继续停机。保留 36 起点和完整近等优集，观测与风险误差容差分别为 0.030 和 0.080。四个拷贝守恒主核 54/54、单列非守恒诊断臂 6/6 通过双端点。ActiveDiag 仅作参照。K2 两档保持 `OPTIMIZATION_UNRELIABLE`，不作结构失配判定。
- `confirm_reserved_pool` 永久封存。历史资格只用于解释已归档的 Stage-1，不授予新实验或确认推断权限。
