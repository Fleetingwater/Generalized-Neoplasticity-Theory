# Track C · 拷贝继承与粗观测控制

**2026-12-25 · APPROVE Q2+Q3+W2 + Q1(S1 ONLY, MODIFIED OPTION B)**

[Step A](results/stage1_explore/SUMMARY.md) 原双情景门禁为 FAIL_OR_UNIDENTIFIED。S0 未通过，S1 通过。独立审计在读取结果后批准按任务分开执行。WC11 原筛查 FAIL、一次性探索例外 APPROVED 均保留。

在同一预算和观测条件下，低维二态模型能否预测另一政策下的总量分布与首越风险？固定阈值跨机制迁移与各臂独立调优分开评价。

- [唯一规格](SPEC.md) · [冻结数值](configs/spec_frozen.json) · [文献与 W2 数据边界](SOURCES.md)
- [继承核](src/kernels.py) · [五步时钟](src/sim_engine.py) · [可见历史策略](src/policies.py)
- [二态模型](src/surrogate.py) · [多起点拟合](src/fitting.py) · [留出计分](src/prediction.py) · [政策比较](src/policy_trials.py) · [结果目录](results/SUMMARY.md)

## 运行前

从仓库根目录按[仓库管理规范](../00_GOVERNANCE/REPO_MANAGEMENT_SPEC_v1.0.md)初始化，使用 CPython 3.12 和 NumPy。先完成测试和来源核验，在干净提交上运行。不得重跑 Step A。不得补抽 S0 K0 校准、放宽容差或访问确认池。

```sh
python3 scripts/repo_setup.py doctor
python3 -m pytest -v
cd 04_TRACK_C_ECDNA_COARSENING_CONTROL
```

## Stage-1 Step B

[计算入口](src/01_compute.py)使用新的运行编号与独立探索样本。先读已提交的 [Step A 起点与入集记录](results/stage1_explore/audit_units.csv)及[逐候选结果](results/stage1_explore/candidates.csv)，确认 S1 正式 K0 资格。运行分为以下三个部分。

1. **Q2/Q3 · S0 与 S1**。从选参到评分只使用离散模型。先评估 K0_Mendelian 阈值向其他核的固定迁移，再独立调优，并保留训练期冻结的等暴露恒定剂量对照。K0_ExactTwoType 政策比较使用专属独立流。非守恒臂另列，两者均不改变原主比较族。
2. **Q1 · 仅 S1**。保留 36 起点、完整近等优集以及 0.030、0.080 两个端点容差。S0 标记为 `S0_Q1_STOPPED_PER_STEP_A_AUDIT`。S1 K0 与活跃诊断读出仅作并列参照。不得把诊断上界当作底噪，或删去未通过的预测。
3. **W2 · 原表核查**。[条件分析](src/shibata.py)使用 MOESM13，支持 `--shibata-dir`。保留 `UNIDENTIFIED_UNDER_CURRENT_METADATA`，不标定 K2 或资源成本。

在本轨目录按以下顺序执行。第一条命令依次完成两情景政策比较与 S1 的预测评估。第二条使用同一运行编号单独分析原表。

```sh
python3 src/01_compute.py --mode stage1_step_b --run-id stage1_step_b --workers 8
python3 src/01_compute.py --mode w2_shibata --run-id stage1_step_b
```

## 结果登记

[蒸馏入口](src/02_distill.py)核对来源、轨迹数、账目及文件清单。仅发布至新的 `results/stage1_step_b/`。历史 `results/stage1_explore/` 保持只读。正式结果及结论范围见[结果索引](results/SUMMARY.md)。

```sh
python3 src/02_distill.py --mode stage1_step_b --source-run-id stage1_step_b --result-id stage1_step_b
```
