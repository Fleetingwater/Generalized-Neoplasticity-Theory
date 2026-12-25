# Track C · ecDNA inheritance and adaptive control

**Stage 1 · 2026-12-25 · `STAGE1_EXPLORATION_COMPLETE (CONFIRM_LOCKED)`**

[Results · 结果索引](results/SUMMARY.md) · [Step B tables](results/stage1_step_b/SUMMARY.md) · [Protocol](SPEC.md) · [Frozen settings](configs/spec_frozen.json) · [Sources](SOURCES.md)

**Does a policy transfer when the inheritance law changes?** At WC11, one fixed policy reversed its risk ranking against constant exposure. After separate searches for each kernel, none of six primary comparisons met the reversal criterion. All findings are exploratory.

## Model · 研究范围

这是无量纲机制模型。每拍共享 580 RU，先维护、再为分裂抽签扣账。最大逐拍资源残差为 **1.14 × 10⁻¹³ RU**。政策只能读取时钟、带噪总量观测和既往动作，无法读取拷贝数、继承核、真实群体状态或结局标签。S0 的拷贝成本为零，S1 有维护、复制和增殖负担。

[继承核](src/kernels.py)以等分的 K0 Mendelian 为基准。K1 为互补二项分配，K2 为 Beta–Binomial 过离散分配（ρ = 0.10、0.25）。K3、K4 是同矩消融。独立抽取姐妹边缘分布的 `K1_Uncoupled_Marginal` 可产生拷贝净源汇，只作诊断。资源守恒与拷贝守恒分开核查。

**WC11 原 8/8 风险带筛查 FAIL，单次探索例外 APPROVED。** 只满足 7/8 项，S1 Tight 为 22/400 = 0.055，低于 0.06。固定初态为 271 个零拷贝和 9 个六拷贝单元，后者位于 Hill 抗性曲线的凹区平台。以下结果条件于这个经过筛选的工作点、60 拍观察窗和有限政策网格，不能推及临床疗效。

## Control · 固定迁移与逐核调优

Step B 共 **2,685,400 条新轨迹**。Q2/Q3 从训练到评分采用[离散模型](src/sim_engine.py)，独立于 Q1 的 EKF。每候选训练、验证、测试分别为 200、400、2,000 条。恒定低剂量对照的暴露目标在训练期冻结。

Δ = R_T(CIS) − R_T(AT)。CIS 持续使用最大强度，AT 按观测阈值切换。Δ 为正表示 AT 在 60 拍内首次超过 340 的风险较低。下表为强制停药类，区间来自 10,000 次整轨迹重抽，按登记比较族同时覆盖，条件于选定政策。

| S0 · 95% simultaneous intervals | K0 Mendelian | K2（ρ = 0.25） |
|---|---:|---:|
| [Q2 · 固定迁移](results/stage1_step_b/q2_migration.csv) | +0.5010 [+0.4665, +0.5355] | −0.2890 [−0.3235, −0.2545] |
| [Q3 · 逐核调优](results/stage1_step_b/q3_fair_search.csv) | +0.4960 [+0.4670, +0.5250] | +0.0265 [−0.0025, +0.0555] |

- **Q2** 在 S0 把 K0 选中的 (310, 265) 直接迁移到该 K2 格，满足同约束下 K0 下界 > +0.08、目标上界 < −0.08 的反转标准。两类政策选中同一规则并共用样本，只计一次现象。
- **Q3** 该 K2 格另选 (285, 240)。两情景主比较 **0/6** 反转。含 CIS 的嵌套类在验证集 16/16 满足风险约束，0/16 选中 CIS。搜索只在冻结网格内择优。
- **首越与持续负担** 分开看。D_T 为各时点群体总量除以 340 后的时间平均。Q3 强制停药类下，S0 K2（ρ = 0.10）首越风险从 0.3070 降至 0.0075，D_T 却从 0.365 升至 0.779。其余三个 K2 格的 D_T 为 CIS 0.217–0.286、AT 0.759–0.771。S1 两格的首越均为零，重抽退化，不能判定等效。

### Matched moments · 同矩消融

给定母本拷贝数 k，K1、K3、K4 的单女儿均值为 k、方差为 k/2，姐妹协方差为 −k/2。K3 在 k ≥ 2 时单步不会到零，k = 1 时三核均有 1/4 的单女儿零拷贝概率。K4 允许罕见的极端跳跃。

| Q2 · CIS 首越风险 | K4 | K1 | K3 |
|---|---:|---:|---:|
| S0 | 0.8015 | 0.6465 | 0.6340 |
| S1 | 0.2130 | 0.0475 | 0.0440 |

点估计均为 **K4 > K1 ≈ K3**。向中低拷贝斜坡多步扩散、逐渐恢复敏感性，是值得检验的解释。消融同时改变单步到零的概率与其他尾部特征，当前比较无法识别哪条路径占主导，也未检验 K1 与 K3 等效。

## Prediction · 二态替代与准入边界

[Step A](results/stage1_explore/SUMMARY.md) 原联合门禁维持 **FAIL_OR_UNIDENTIFIED · STOP**。S0 精确二态仅 35/36 收敛，一项风险误差区间为 [0.0040, 0.0840]，精度不足。S1 精确二态 36/36 收敛且 15/15 通过。ActiveDiag 35/36 收敛，风险仅 1/6 通过，只作参照，未扣除偏差。审计在看到校准结果后收窄范围，**S0 Q1 继续停机**。

[Q1 · 仅 S1](results/stage1_step_b/q1_s1_metrics.csv) 用因果矩近似拟合，按配对验证结果保留全部近等优解，再做精确离散闭环预测。有效 95% 同时区间上界须分别满足 L_Y ≤ 0.030、首越风险绝对误差 ≤ 0.080。保留[全部起点](results/stage1_step_b/q1_s1_starts_summary.csv)，不设收敛豁免。

| 目标 | 收敛 | 留出政策结果 |
|---|---:|---|
| K0 Mendelian、K1、K3、K4、独立诊断臂 | 各 36/36 | 入集解 × 政策共 60/60 双端点 PASS |
| K2 ρ = 0.10、0.25 | 34/36、31/36 | 均为 `OPTIMIZATION_UNRELIABLE`，AT_Low 风险重抽退化 |

这组结果没有给出可靠的二态模型结构失配证据，也不保证近似拟合无偏。

## W2 · Shibata 2026

[MOESM13](SOURCES.md) 的 **7,031 对**记录在[六种筛选假设](results/stage1_step_b/w2_shibata_summary.csv)下，可见样本 ρ_mom = 0.26003，条件 ρ_K2 投影包络为 **[0.03744, 0.29486]**。两个冻结值都在端点之间，包络内部可有空隙，也没有置信区间含义。无标签镜像满足 ½ Beta(a,a+1) + ½ Beta(a+1,a) = Beta(a,a)，不同生成参数可给出相同观测分布。ρ_asym 与 ρ_K2 保持 `UNIDENTIFIED_UNDER_CURRENT_METADATA`，不能据此标定 K2 或资源成本。

## Reproduce Step B · 独立复现

从完整的里程碑克隆根目录运行。先按[首页](../README.md)激活 Python 环境，准备 C 编译器和约 4 GB 可用空间。将[原始 MOESM13 工作簿](SOURCES.md)按原文件名放在 `../local/work/pre_track_c_w2/`。下列命令在新副本检出[清单](results/stage1_step_b/repro_manifest.json)记录的计算提交，仅读取 Step A，避免覆盖已发布目录。使用相同软件和计算后端时，可逐字节比对六份结果。运行耗时和原始批次清单单独记录。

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

## Stage 2 · 拟议路线

待预注册检验亚阈值凸区爬坡与凹区平台的差异，并按 `init_fixed_N_binom` 增设二项初态敏感性层。确认批须另行冻结假设、比较族、预算与停止条件并取得批准。`confirm_reserved_pool` 继续封存。当前发布不启动 Stage 2。
