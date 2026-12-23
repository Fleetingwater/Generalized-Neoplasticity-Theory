# Track C · 拷贝继承与粗观测控制

**SPEC_FROZEN_EXPLORATION_READY** · 现阶段只完成规格、核心引擎、单元验收和工程烟测。尚无探索或确认结论。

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

[计算](src/01_compute.py)和[蒸馏](src/02_distill.py)均仅开放 smoke。w2_shibata 和 explore_q1_q2_q3 预留入口会明确退出，不能据烟测评价模型。确认池锁定。
