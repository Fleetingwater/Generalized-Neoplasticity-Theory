# Track C · 拷贝继承与粗观测控制

**SPEC_FROZEN_EXPLORATION_READY** · 已实现计算与蒸馏入口。预检只做工程计时和条件校准，确认池锁定。

在同一预算和观测条件下，低维二态模型能否预测另一政策下的总量分布与越界风险？固定阈值跨机制迁移与各臂独立调优分开评价。

- [唯一规格](SPEC.md) · [冻结数值](configs/spec_frozen.json) · [文献与 W2 数据边界](SOURCES.md)
- [继承核](src/kernels.py) · [五步时钟](src/sim_engine.py) · [可见历史策略](src/policies.py)
- [二态模型与顺序似然](src/surrogate.py) · [评分及识别规则](src/assessment.py) · [结果目录](results/SUMMARY.md)

## 本地验证

在仓库根目录使用 CPython 3.12，验收环境为 Python 3.12.16、NumPy 2.3.5 和 pytest 8.4.2。先按[仓库管理规范](../00_GOVERNANCE/REPO_MANAGEMENT_SPEC_v1.0.md)初始化。以下命令只运行测试。

```sh
python3 scripts/repo_setup.py doctor
python3 -m pytest -v 04_TRACK_C_ECDNA_COARSENING_CONTROL/tests
```

## 一条工程链路

以下示例需显式选择新的编号。从仓库根目录运行，计算只写外部 L2 工作目录下的 C 子目录。蒸馏只读指定运行，复核来源与账目后写入本轨 results 的新子目录。两个入口均禁止覆盖，缺配置时失败。

```sh
cd 04_TRACK_C_ECDNA_COARSENING_CONTROL
python3 src/01_compute.py --mode smoke --run-id check01
python3 src/02_distill.py --mode smoke --source-run-id check01 --result-id check01
```

## 预检与正式模式

[计算入口](src/01_compute.py)从本地配置定位 L2。运行前后检查干净提交和冻结指纹。不同模式使用同一编号下的独立子目录，拒绝覆盖。以下两条预检命令只写 L2。

```sh
python3 src/01_compute.py --mode explore_q1_q2_q3 --submode preflight_calib --run-id preflight_check
python3 src/01_compute.py --mode w2_shibata --run-id preflight_check
```

- 预检计时包含一轮独立的 K0_Mendelian 网格训练和验证，随后仅校准固定初态下的 K0_ExactTwoType。完整探索须另行授权，显式选用 `--submode full` 与新编号。校准流按设计复用地址，两批校准不得合并计数。
- [粒子滤波](src/particle.py)按轨迹独立派生 PCG64，在类型内用条件二项计数和均匀申请顺序实现同一转移律，抽数顺序与逐个体参考实现不同。[多起点拟合](src/fitting.py)只在起点间并行。`--workers` 默认 8。验证冻结后才做[留出计分](src/prediction.py)。[政策比较](src/policy_trials.py)分开记录迁移和重新调优。
- [W2](src/shibata.py)读取 L2 工作根下 pre_track_c_w2 中的 MOESM13，也接受 `--shibata-dir`。假设、筛选后计数与条件投影见 summary.json。未标记的姐妹与未知筛选链限制辨识。
- [蒸馏入口](src/02_distill.py)接受 `--mode w2_shibata` 或 `--mode explore_q1_q2_q3`，配合 `--source-run-id` 和 `--result-id`。须使用非预检的完整运行。run.json 绑定原始文件清单，repro_manifest.json 绑定该清单和发布工件。未完成、被修改或预检用的缓存不能发布。
