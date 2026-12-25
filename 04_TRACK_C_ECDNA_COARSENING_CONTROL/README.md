# Track C · 拷贝继承与粗观测控制

**2026-12-24 · Stage-1 条件探索获批。** WC11 的 8/8 风险带筛查为 FAIL，已披露 K0 选点的一次性探索例外获批。完整 K0 算法门禁决定后续主比较能否启动。确认池继续封存。

在同一预算和观测条件下，低维二态模型能否预测另一政策下的总量分布与首越风险？固定阈值跨机制迁移与各臂独立调优分开评价。

- [唯一规格](SPEC.md) · [冻结数值](configs/spec_frozen.json) · [文献与 W2 数据边界](SOURCES.md)
- [继承核](src/kernels.py) · [五步时钟](src/sim_engine.py) · [可见历史策略](src/policies.py)
- [二态模型](src/surrogate.py) · [多起点拟合](src/fitting.py) · [留出计分](src/prediction.py) · [政策比较](src/policy_trials.py) · [结果目录](results/SUMMARY.md)

## 运行前

从仓库根目录按[仓库管理规范](../00_GOVERNANCE/REPO_MANAGEMENT_SPEC_v1.0.md)初始化，使用 CPython 3.12 和 NumPy。先完成测试和来源核验，在干净提交上运行。正式门禁前禁止 K1–K4 多拍轨迹。

```sh
python3 scripts/repo_setup.py doctor
python3 -m pytest -v
cd 04_TRACK_C_ECDNA_COARSENING_CONTROL
```

## 一次性 Stage-1

[计算入口](src/01_compute.py)为指定编号建立独立缓存，已有运行不覆盖。下列命令使用冻结探索流，不能换编号当作新的独立重复。

```sh
python3 src/01_compute.py --mode explore_q1_q2_q3 --submode full --run-id stage1_explore_v1 --workers 8
```

- **Step A** 对固定初态的 S0 和 S1 分别执行 `K0_ExactTwoType`，另在 S1 运行独立的 `TrueTwoType_ActiveDiag`。用因果矩/EKF 近似预测 NLL 搜索，每格各族 12 起点。验证锁定完整近等优集后，再逐解进行精确离散闭环评估。
- **Step B** 仅在两层正式 K0 均通过时自动启动后续主矩阵、非守恒诊断及 Q2/Q3。若返回 `FAIL_OR_UNIDENTIFIED`，仅蒸馏已完成的门禁诊断，不补样或改阈值。
- **W2** 仅在 Step B 完成后、蒸馏前执行下行命令。[附件核查](src/shibata.py)读取 MOESM13，接受 `--shibata-dir`。保留 `UNIDENTIFIED_UNDER_CURRENT_METADATA`，不为继承核或成本提供标定。

```sh
python3 src/01_compute.py --mode w2_shibata --run-id stage1_explore_v1
```

## 结果登记

[蒸馏入口](src/02_distill.py)核对来源、样本计数与文件清单，按实际出口发布门禁诊断或完整探索摘要。未完成、被修改或仅用于开发的缓存不能发布。

```sh
python3 src/02_distill.py --mode explore_q1_q2_q3 --source-run-id stage1_explore_v1 --result-id stage1_explore
```
