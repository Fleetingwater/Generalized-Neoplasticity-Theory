# 研究门禁

| 轨道 | 门禁状态 | 依据与范围 |
|---|---|---|
| A | W2 FROZEN | [解冻要求](../02_TRACK_A_PERTURBATION_RECOVERY/W2_FREEZE_DECISION.md)继续有效 |
| B1 | ARCHIVED_NEGATIVE_AND_INCOMPLETE_BOUNDARY | [结项边界](../03_TRACK_B_RESOURCE_GOVERNANCE/B1_CLOSURE_SUMMARY.md)不变，W5 与 H3 保持锁定 |
| C | APPROVE Q2+Q3+W2 + Q1(S1 ONLY, MODIFIED OPTION B) | 2026-12-25 GPT 审计批准[限定范围](../04_TRACK_C_ECDNA_COARSENING_CONTROL/SPEC.md)。[原 Step A](../04_TRACK_C_ECDNA_COARSENING_CONTROL/results/stage1_explore/SUMMARY.md) 全局 STOP 保留，S0 K0 未通过、S1 K0 通过。WC11 原筛查 FAIL，探索例外 APPROVED |

Track C 在 Step A 后公开收窄范围。S0 和 S1 的 Q2/Q3 全流程独立于 EKF。W2 仅做原表条件分析。Q1 只在 S1 执行，S0 Q1 继续停机，不补抽或改判。保持 36 起点及完整近等优集，不设收敛豁免。观测和风险误差容差分别为 0.030、0.080，活跃诊断只作描述。确认池封存。[审计记录](AUDIT_LOG.md)
