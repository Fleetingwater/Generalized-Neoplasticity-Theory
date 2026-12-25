# 研究治理审计日志

## 2026-12-23 · Track C 建轨与 SPEC 冻结

W1 复审签发 **PROCEED TO NEW-TRACK & SPEC FREEZE**。研究范围、随机过程、核族、公平政策、W2 可识别性五项全部 CLOSED，科学 Blocker List 为空。复审报告 SHA256 为 `f8d71d3bf872d6db5afd8ab1b925f089449fe4da0aab7773528bb68c194b1055`。

建立 [Track C](../04_TRACK_C_ECDNA_COARSENING_CONTROL/README.md)，状态为 SPEC_FROZEN_EXPLORATION_READY。[规格](../04_TRACK_C_ECDNA_COARSENING_CONTROL/SPEC.md)承接复审 §6.1–6.3 和原六条止损条件。[配置](../04_TRACK_C_ECDNA_COARSENING_CONTROL/configs/spec_frozen.json) SHA256 为 `93ac4c8c583236a481a05d8d49399636fe818b1a0689a6c4f4a90203858379fc`。F1–F6 分别冻结初态联合律、双端点评分、近等优识别、W2 映射、搜索与预算、暴露和结论范围。

本轮仅实施核心模块、单元测试与单次 smoke 链路。无政策搜索、W2 拟合、科研批次或确认结果。A/B 原件与既有封存清单保持不变。

## 2026-12-24 · Track C 预检修订与一次性 WC11 例外

GPT 独立签核 **APPROVE SPEC AMENDMENT & LAUNCH EXPLORATION**。科学 Blocker List 为空，Top 5 维持 CLOSED。报告 SHA256 为 `c477e0f6913fd8d0c0ddccc9e47806e5165cb0466efcc44bee63393a2a05ab4e`。报告复核范围为已提供的公式与汇总，未独立复现仿真、重抽或访问日志。

[唯一规格](../04_TRACK_C_ECDNA_COARSENING_CONTROL/SPEC.md)与[冻结配置](../04_TRACK_C_ECDNA_COARSENING_CONTROL/configs/spec_frozen.json)登记四项修订。原情景触顶、局部校准精度及计算成本促成 WC11、200/400/2000/2000 轨迹预算、因果矩/EKF 近似预测 NLL 及固定初态先行的执行分层。保留后置二项初态。近似目标及当前精度不提供无偏性、精确识别或统一功效保证。

WC11 原 8/8 风险带筛查 **FAIL**，本次一次性探索例外 **APPROVED**。S1 Tight 的 22/400 和 107/2000 均低于 0.06。选点已使用 K0 的 CIS−AT 正优势，400 条筛查、2000 条滚动及前二候选 12/12 均属开发证据，结论仅限该条件设计。W2 保留 `UNIDENTIFIED_UNDER_CURRENT_METADATA`。

正式 K0 门禁先于 K1–K4。新流 `explore_stage1_v2` 下两层各 36 起点、完整近等优集、每端点按实际族整轨迹重抽。只有两层均 PASS 方可继续。未通过即停止，保留失败、冲突及全部候选，不通过重抽或修改容差争取放行。活跃二态诊断单列。反转须用冻结后独立评估流。确认池继续封存。

## 2026-12-25 · Track C 正式 K0 门禁停机

代码提交 `c6220c5eb65564e77c131c43a1ef1c4c44dbd11a`，工作树干净。新探索流完成 3 个单元、108 个起点、113,400 条轨迹。[正式门禁](../04_TRACK_C_ECDNA_COARSENING_CONTROL/results/SUMMARY.md)为 **FAIL_OR_UNIDENTIFIED**。S0 有一个 13p 起点达到搜索上限，另有一项风险误差上界 0.0840 超过 0.080。S1 全部通过。活跃真二态诊断独立记录。未启动 Step B、Q2/Q3 或正式 W2，无补样、删解、重跑或确认池访问。

[复现清单](../04_TRACK_C_ECDNA_COARSENING_CONTROL/results/stage1_explore/repro_manifest.json)绑定源码、规格、运行清单和蒸馏表。完整原始记录按研究者要求留在仓库外供复核。

## 2026-12-25 · Track C 的 Step B 解耦授权

GPT 独立审计签发 **APPROVE Q2+Q3+W2 + Q1(S1 ONLY, MODIFIED OPTION B)**。报告 SHA256 为 `80da0bc2991db612f9bc16f68428ffec2aab5db4a962432027f4376eca91bd3d`。这是基于所报数字和依赖关系的复审，未独立重跑模型。审计 §9 十条条款见[执行细则与变更日志](../04_TRACK_C_ECDNA_COARSENING_CONTROL/SPEC.md)。[冻结配置](../04_TRACK_C_ECDNA_COARSENING_CONTROL/configs/spec_frozen.json)保持原值，SHA256 为 `c6b39d21d281659cc9c1968881d3e11d40bf2646c13aeaca217c0b927903d26a`。

这是阅读 Step A 后登记的探索性修订。保留修订 `c6220c5eb65564e77c131c43a1ef1c4c44dbd11a` 与[诊断](../04_TRACK_C_ECDNA_COARSENING_CONTROL/results/stage1_explore/SUMMARY.md) `07ae5ac02c4e12548e7412685b0bb418814de93e`。原全局 STOP，S0 K0 收敛 35/36，AT_Wide 的 p5-s0 风险误差区间 [0.0040, 0.0840] 为 IMPRECISE。S1 K0 收敛 36/36，15/15 双端点 PASS。活跃诊断收敛 35/36，观测 6 PASS，风险 1 PASS、5 IMPRECISE。各项历史状态均不改判。

- Q2/Q3 获准在 S0、S1 用独立离散政策样本运行。训练、选参、冻结、测试、评分不依赖 EKF。K0_Mendelian 仍是反转基线。K0_ExactTwoType 政策比较与非守恒诊断单列，不改变主族。固定迁移、独立搜索、训练冻结暴露和同约束双向反转判据不变。
- Q1 只在 S1 的正式 K0 资格核验后运行。S0 记 `S0_Q1_STOPPED_PER_STEP_A_AUDIT`。不重跑或补抽 Step A。维持 36 起点、收敛判据、配对验证入集与完整近优集评价，不设 +1000 豁免。按原 0.030/0.080 和有效同时区间分别报告 PASS、IMPRECISE、MISMATCH。优化不可靠与候选冲突保留独立出口。ActiveDiag 的 0.0755、0.1150 仅作参照，不校正误差或替代门槛。
- W2 独立核查 MOESM13，保持 `UNIDENTIFIED_UNDER_CURRENT_METADATA`。不标定 K2 或成本。新任务样本隔离，确认池封存。S1 Q1 结论不外推至 S0。
