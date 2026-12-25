# Track C · ecDNA inheritance and adaptive control

**2026-12-25 · `ARCHIVED_STAGE1_EXPLORATION_ONLY (STAGE2_CANCELLED; CONFIRM_LOCKED)`**

[结果索引](results/SUMMARY.md) · [原始汇总](results/stage1_step_b/SUMMARY.md) · [归档规格](SPEC.md) · [冻结配置](configs/spec_frozen.json) · [文献与数据](SOURCES.md)

**Stage 1 closed with exploratory results only.** A policy trained on one inheritance law reversed its risk ranking against continuous treatment in one transfer setting. After separate searches for each kernel, none of six primary comparisons met the reversal criterion. Stage 2 was cancelled. The confirmation pool was never opened and remains permanently locked.

## Closure · 结项决定

2026-12-25 红队终审建议缩小范围、修改设计后再立项。项目随后依据[工作流 §5](../00_GOVERNANCE/PARADIGM_WORKFLOW_v1.1.md)决定止损，取消 Stage-2、二项初态敏感性层和确认批。`confirm_reserved_pool` 从未解封，永久封存。[治理记录](../00_GOVERNANCE/AUDIT_LOG.md)区分了审计建议与项目决定。

[近邻研究](SOURCES.md)已覆盖两项拟议贡献。Taleb & West（2023）和 West 等（2026）讨论 Hill 拐点两侧的曲率和 Jensen 效应。Gnanasekar 等（2026）展示了固定与随机 ecDNA 继承的相对收益如何随最适拷贝状态变化。外源剂量波动与子代分配的作用对象不同，但共享的数学原理已有前例。当前药效方向与资源成本缺少足够的生物或临床依据，继续扩充能回答的新增问题有限。归档只保留选定模型和工作点的探索结果。

## Scope · 模型与准入

WC11 从 271 个零拷贝、9 个六拷贝单元开始，观察 60 拍。每拍补入 580 RU，未用余额作废。**逐拍资源预算闭合**的最大绝对残差为 1.14 × 10⁻¹³ RU。该数值只检查账目一致性，资源单位没有物理质量或能量标定。控制器只读时钟、带噪总量和既往动作。S0 无拷贝成本，S1 有拷贝相关维护、复制和增殖负担。

**WC11 原 8/8 筛查 FAIL，单次探索例外 APPROVED。** 仅 7/8 项入带，S1 Tight 为 22/400 = 0.055，低于 0.06。开发中使用过 K0 风险和政策优势选点。以下区间均条件于固定初态、所选设计与冻结的拟合和政策选择，不能据此推断临床疗效。

## Control · 政策迁移与重调

Step B 共 2,685,400 条新轨迹。Q2/Q3 用[离散模型](src/sim_engine.py)独立评估，无 EKF 依赖。政策基准 `K0_Mendelian` 以等分为主，正拷贝母本有 0.01 的对称突变概率。完全等分的 `K0_ExactTwoType` 另作校准和额外对照。K1 为互补二项核，K2 为过离散 Beta–Binomial 核。

Δ = R_T(CIS) − R_T(AT)。CIS 持续使用最大强度，AT 依据观测切换。Δ 为正表示 AT 在观察窗内首次超过 340 的风险较低。下表为强制停药类，每项测试 2,000 条轨迹，95% 同时区间按登记比较族进行 10,000 次整轨迹重抽。

| S0 · WC11 | K0 Mendelian 的 Δ | K2（ρ = 0.25）的 Δ |
|---|---:|---:|
| [Q2 固定迁移](results/stage1_step_b/q2_migration.csv) | +0.5010 [+0.4665, +0.5355] | −0.2890 [−0.3235, −0.2545] |
| [Q3 逐核重调](results/stage1_step_b/q3_fair_search.csv) | +0.4960 [+0.4670, +0.5250] | +0.0265 [−0.0025, +0.0555] |

**Q2 仅一处达到预登记双向反转。** S0 源核选中的 AT(310, 265) 迁移至 K2（ρ = 0.25）后，K0 下界高于 +0.08、目标上界低于 −0.08。两政策类共用同一规则和测试样本。该结论只涉及这条迁移政策。

恒定低剂量 `u_const = 0.356` 按 **K0 源核训练暴露** 冻结，测试总暴露为 21.36。K1 和两档 K2 上恒定剂量的首越风险点估计均低于迁移 AT。目标核的实际暴露不同，无法单独归因于给药时序。

| S0 评估核 | 迁移 AT 风险 | 恒定低剂量风险 | AT 实际平均暴露 |
|---|---:|---:|---:|
| K0 Mendelian | 0.4245 | 0.5505 | 21.768 |
| K1 | 0.3195 | 0.1670 | 19.455 |
| K2（0.10） | 0.3150 | 0.0240 | 18.104 |
| K2（0.25） | 0.3170 | 0.0010 | 16.941 |

**Q3 强制停药类的 6 个主比较均未检出反转。** S0 的 K2（0.25）改选 (285, 240)，Δ 区间跨零。含 CIS 的嵌套类在验证集 16/16 通过包含关系检查，0/16 选中 CIS。该检查只说明设计一致，有限网格的结果不能排除其他条件下的反转。

**点估计提示潜在的风险与连续负担权衡。** D_T 是总量除以 340 后的时间平均。S0 的 K2（0.10）从 CIS 改为重调后的强制 AT，风险从 0.3070 降至 0.0075，D_T 从 0.365 升至 0.779。S1 的两档 K2 在两政策下都未观察到首越，重抽退化，不能判定风险为零或两者等效。暴露也不能直接换算为毒性。

## Inheritance · 单代保护与多代风险

[K1、K3、K4](src/kernels.py) 给定母本 k 时，单女儿均值均为 k，方差为 k/2，姐妹协方差为 −k/2。首列对六拷贝母本的子代分布精确求和，保护函数为 $h(j)=j^3/(8+j^3)$。其余两列为 [Q2](results/stage1_step_b/q2_migration.csv) 中 60 拍 CIS 首越风险点估计。

| 继承核 | 初代平均保护 | S0 风险 | S1 风险 |
|---|---:|---:|---:|
| K1 二项分配 | 0.9367 | 0.6465 | 0.0475 |
| K3 有限步长 | 0.9436 | 0.6340 | 0.0440 |
| K4 极端跳跃 | **0.9254** | **0.8015** | **0.2130** |

两情景均见 **K4 > K1 ≈ K3**，其中 ≈ 仅指点估计接近。K4 的初代平均保护最低，多代风险却最高。同矩或初代保护排序不足以普遍预测这里的风险排序。母本处在凹区也不能保证子代分布全在凹区。K3 从 k ≥ 2 单步不到零，后代仍可经 k = 1 到零。拷贝归零不等于细胞死亡。消融同时改变零态概率、中心停留和上尾，中间斜坡的多步扩散与其他机制的贡献尚未隔离。

## Prediction · 二态替代的适用边界

[Step A](results/stage1_explore/SUMMARY.md) 联合门禁维持 **FAIL_OR_UNIDENTIFIED · STOP**。S0 精确二态 35/36 收敛，一项风险误差区间为 [0.0040, 0.0840]，精度不足。S1 精确二态 36/36 收敛，15/15 通过。ActiveDiag 为并列诊断，35/36 收敛，风险 1/6 通过、5/6 精度不足，未扣除偏差。读取校准结果后，Q1 仅获准在 S1 继续，S0 保持停机。

[Q1 · WC11/S1](results/stage1_step_b/q1_s1_metrics.csv) 保留[全部起点](results/stage1_step_b/q1_s1_starts_summary.csv)。完整近等优集在三项留出政策下做离散闭环预测。有效 95% 同时区间上界须满足 L_Y ≤ 0.030 和风险绝对误差 ≤ 0.080。

| 评估范围 | 优化收敛 | 候选 × 政策 |
|---|---:|---|
| 4 个拷贝守恒主核（K0 Mendelian、K1、K3、K4） | 各 36/36 | 54/54 双端点通过 |
| 1 个单列非守恒诊断臂（K1_Uncoupled_Marginal） | 36/36 | 6/6 双端点通过 |
| K2（0.10、0.25） | 34/36、31/36 | 均为 `OPTIMIZATION_UNRELIABLE`，AT_Low 风险重抽退化 |

**60/60** 只涵盖优化可靠的四个主核和一个诊断臂。组合共享真值和政策，不能算作 60 个独立生物重复。低风险可削弱绝对误差门槛的区分力。通过只表示在这些单元内未观察到超标失配，不保证隐藏动力学已恢复。两档 K2 保持优化未决。

## W2 · Shibata 2026

[MOESM13](SOURCES.md) 含 7,031 对记录，按工作表区分 42 个 Folder 和 3,924 个嵌套视野。这些层级不代表独立生物重复。可见样本 ρ_mom = 0.26003。[六种筛选假设](results/stage1_step_b/w2_shibata_summary.csv)的条件 ρ_K2 投影包络为 **[0.03744, 0.29486]**，内部可有空隙，不具备置信区间含义。筛选和无标签镜像非唯一性使 ρ_asym 与 ρ_K2 保持 `UNIDENTIFIED_UNDER_CURRENT_METADATA`。不能据此标定 K2、药效或资源成本。

## Historical reproduction · 历史复核

本页对应归档文案。原始结果及其清单保留在 Git，未保留可重建的逐轨迹缓存。当前归档版 SPEC 与计算当时的指纹不同，直接在归档版启动正式计算会被拒绝。以下命令只复核仓库已归档的 Step B，在独立副本检出[原计算提交](results/stage1_step_b/repro_manifest.json)，仅读取 Step A。Stage-2 和确认批均未获执行授权。

从完整克隆根目录运行，先按[首页](../README.md)激活 Python 环境，准备 C 编译器和约 4 GB 空间。请从[来源表](SOURCES.md)重新下载 MOESM13，核对 SHA256 并按原文件名放在 `../local/work/pre_track_c_w2/`。相同软件和后端下可比对六份结果，运行时间和原始文件清单另记。

```sh
(
  set -eu
  root=$(pwd -P)
  bookdir="$root/../local/work/pre_track_c_w2"
  test -f "$bookdir/41467_2026_76566_MOESM13_ESM.xlsx"
  replay=$(mktemp -d ../gnt-replay.XXXXXXXX)
  git clone --no-hardlinks --no-checkout . "$replay/repo"
  cd "$replay/repo"
  git switch --detach 0d68c0bda537058cc3247b93317d4367b1e9b0cb
  python3 scripts/repo_setup.py init-local
  python3 scripts/repo_setup.py doctor
  track=04_TRACK_C_ECDNA_COARSENING_CONTROL
  cd "$track"
  python3 src/01_compute.py --mode stage1_step_b --run-id stage1_step_b --workers 8
  python3 src/01_compute.py --mode w2_shibata --run-id stage1_step_b --shibata-dir "$bookdir"
  python3 src/02_distill.py --mode stage1_step_b --source-run-id stage1_step_b --result-id stage1_step_b
  for file in results/stage1_step_b/SUMMARY.md results/stage1_step_b/*.csv
  do
    cmp "$root/$track/$file" "$file"
  done
)
```
