# Track C · 结果登记

当前无 Q1、Q2 或 Q3 探索结果。单元验收与 SMOKE_ONLY 仅检查定义、守恒、路径边界与可复现性，不参加任何风险、模型或政策比较。

[轨道导读](../README.md) · [判定规则](../SPEC.md)

## 2026-12-23 · SMOKE_ONLY

[一次计算与蒸馏](core-check-20261223/SUMMARY.md)覆盖 60 拍和 30 个观测时点。[账目复算](core-check-20261223/key_metrics.csv)的最大绝对残差低于冻结容差。[样本流转](core-check-20261223/audit_units.csv)为一条输入、一条纳入、零排除。

[复现清单](core-check-20261223/repro_manifest.json)中的 source_commit 为烟测当时的基线提交。测试在本轨首次提交前执行，source_dirty 为 true。实际代码以清单中逐文件 SHA256 与包含本记录的提交为准。已核对输入、配置、源码和输出的字节指纹，按管理规范清理可重建的 L2 烟测缓存。
