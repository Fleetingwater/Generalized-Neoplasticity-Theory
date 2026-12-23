# Track B1 · Resource governance

**Archived** · Does maintenance history alter future observations, responses and functional loss under the same budget? This dimensionless model has no external biological calibration.

| Evidence | Main finding |
|---|---|
| [近邻矩阵](W1_NEIGHBOR_MODEL_MATRIX_v0.2.md) · [比较契约](W1_V04_NEIGHBOR_COMPARISON_CONTRACT_v0.1.md) | 八项先例限制可主张的增量。Row 1、2a、4 均未裁决。 |
| [v0.3 规格](RESEARCH_SPEC_B1_v0.3_W3_LOCK_CANDIDATE.md) · [落锁增补](RESEARCH_SPEC_B1_v0.3_LOCK_ADDENDUM.md) · [解析验收](W4_LIMIT_VERIFICATION_v1.md) | 有限预算与受限观测。L=16、总预算 300 只作预算不足对照。 |
| [v0.1 探索](outputs/w4_exploration_v0.1/W4_EXPLORATION_SUMMARY_v0.1.md) · [六项阴性边界](V03_NEGATIVE_EXPLORATION_RECORD.md) | 12,544 条路径，六项主交互未通过，预设风险反转未出现。 |
| [只读诊断](outputs/w4_exploration_v0.1_diagnostics/W4_V01_LOG_DIAGNOSTICS_REPORT.md) · [字段审计](outputs/w4_exploration_v0.1_diagnostics/SCHEMA_AUDIT.md) | 独立核两支均在分叉后首越的 165 对中，162 对有连续损失差。 |
| [v0.4 设计](RESEARCH_SPEC_B1_v0.4_DESIGN_GATE.md) · [B01 增补](RESEARCH_SPEC_B1_v0.4.1_B01_CLOSED.md) · [限额探索](outputs/w4_exploration_v0.4.1/W4_V041_EXPLORATION_SUMMARY.md) | 49,639 / 60,416 条路径，墙钟超限。窗内 H1 达标 0/12，维护单包完整链 1/128。 |

[结项记录](B1_CLOSURE_SUMMARY.md)保留 **INCOMPLETE_CAP_HIT / NO_FULL_VERDICT_INCOMPLETE**。两轮历史审计所覆盖的路径最大资源残差均为 0 RU。该结论仅限已记录的路径。

## Reproduction · 复现范围

- [实现](src/gnt_b1/)与[测试](tests/)按[首页命令](../README.md)离线核验。[封存](configs/v041_prerun_seal.json)绑定测试、代码及规格。
- **v0.1** 的[运行脚本](scripts/run_w4_exploration.py)使用[冻结登记](configs/w4_rng_event_registry.json)中的 32 个配对重复。技术复现需另建隔离副本，保留空的 `outputs/` 父目录。先运行 `python scripts/run_w4_exploration.py`，再运行 `python scripts/run_w4_exploration.py --report` 生成明细和汇总。不能覆盖现有输出。时间戳、耗时和整包摘要可能不同。
- [诊断脚本](scripts/extract_w4_v01_diagnostics.py)要求历史清单的全部 220 项逐字节匹配。公开摘表或新生成的结果无法替代这些原件。
- **v0.4.1** 使用[独立随机域](configs/w4_v041_rng_event_registry.json)。日历墙钟、休眠和人工停机不能仅凭种子复原。一次名额已用尽，禁止重跑、补抽或启用确认池。

[公开版留存说明](outputs/PRUNED_ARTIFACTS_NOTE.md) · [治理记录](../00_GOVERNANCE/README.md)
