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

## 2026-12-25 · Track C 红队终审与项目止损

**项目结项状态**　`ARCHIVED_STAGE1_EXPLORATION_ONLY (STAGE2_CANCELLED; CONFIRM_LOCKED)`。

红队报告 SHA256 为 `1ab84fde35eebd41907dc8ee3fa08ffbfc61d1cf638233d2a042127e1afbcd12`。原裁决 `NARROW / REVISE STAGE-2 DESIGN BEFORE SPEC` 要求先收窄并修改方案，没有批准当前草案启动或确认池解封。终审基于所报结果、确定性核算及文献，未独立复跑。研究负责人另据[工作流 §5](PARADIGM_WORKFLOW_v1.1.md)决定归档。Hill 曲率与 Jensen 效应、ecDNA 继承优势换序均有[直接前例](../04_TRACK_C_ECDNA_COARSENING_CONTROL/SOURCES.md)。当前外部生物与临床约束不足，新增投入的预期贡献有限。Stage-2、后置二项初态敏感性层和确认批全部取消，`confirm_reserved_pool` 未解封、永久封存。

保留 WC11 原筛查 FAIL 与单次探索例外 APPROVED。[Step A](../04_TRACK_C_ECDNA_COARSENING_CONTROL/results/stage1_explore/SUMMARY.md) 联合 STOP、S0 Q1 停机、S1 精确二态通过及 ActiveDiag 参照不变。[Step B](../04_TRACK_C_ECDNA_COARSENING_CONTROL/results/SUMMARY.md) 只作探索。按终审 §2、§8 记录以下边界。

- 逐拍资源预算闭合只检验账目。在 S0，固定 K0 政策迁移到 K2（ρ = 0.25）达到双向反转。0.356 为源核训练匹配剂量，目标核实际暴露有别。独立重调后强制停药主比较未检出反转（0/6）。嵌套类 16/16 验证检查只说明设计一致，风险与连续负担的权衡保留为点估计描述。
- K4 初代平均保护最低，在同矩三核中 60 拍 CIS 风险点估计最高。中间斜坡、零态和上尾尚未隔离。S1 Q1 可靠单元的 60/60 分为四个守恒主核 54/54 与非守恒诊断 6/6。K2 两档优化未决。W2 保留 `UNIDENTIFIED_UNDER_CURRENT_METADATA`，不作外部标定。
- 原计算提交、数值配置和[两阶段结果清单](../04_TRACK_C_ECDNA_COARSENING_CONTROL/results/SUMMARY.md)保持不变。[归档规格](../04_TRACK_C_ECDNA_COARSENING_CONTROL/SPEC.md)记录事后解释，不能替换当时的执行版本。按结项决定清理仓库外缓存、可重新下载的工作簿及临时审稿包，保留公开来源、工作簿指纹和独立复核入口。
