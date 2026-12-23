# Public edition · 数据留存与校验

[发布清单](../../00_GOVERNANCE/RELEASE_SHA256SUMS.txt)按仓库根目录列出本版文件，排除清单自身。下列三份历史清单描述探索或抽提完成时的内容，含公开版省略的文件。历史哈希不能用于验证同名公开摘表。

| Stage | Original manifest | Public evidence |
|---|---|---|
| v0.1 | [220 项](w4_exploration_v0.1/manifest.csv) | [报告](w4_exploration_v0.1/W4_EXPLORATION_SUMMARY_v0.1.md)正文、审计与耗时、[18 行配对统计](w4_exploration_v0.1/contrasts.csv) |
| Diagnostics | [22 项](w4_exploration_v0.1_diagnostics/extraction_manifest.csv) | [诊断报告](w4_exploration_v0.1_diagnostics/W4_V01_LOG_DIAGNOSTICS_REPORT.md)、字段核查及分组汇总 |
| v0.4.1 | [418 项](w4_exploration_v0.4.1/manifest_sha256.json) | [残缺批报告](w4_exploration_v0.4.1/W4_V041_EXPLORATION_SUMMARY.md)、44 个对比、单包链、路径计时与会计审计 |

公开版不分发逐拍流、逐路径表、大型明细或含本机路径的日志。早期清理记录另存为[压缩校验清单](PRUNED_SHA256.csv.gz)。历史报告正文中的原件状态指当时的复核范围。公开阅读版调整链接，v0.1 报告省略逐组明细附表。签核绑定文件、审计意见、引擎与测试保留原字节。

锁定的 v0.4 设计 §5 直接引用 `contrasts.csv`。该路径保留原表 3,824 条中的 18 条，不重算或舍入。筛选限定阶段 II、L=8、模式 I、独立核、自然支。A 保留中心自适应的六项脉冲交互和四项救援损失，B 保留两环境两采样的八项架构风险与损失差。筛选与符号及结果无关。

历史 v0.1 输入可用完整原件核查。v0.4.1 的 98 份逐路径流、98 份逐拍收据、8 份校准表及其 8 份原生副本在本次备份前已清理，只有校验值。保留的计时和审计表无法替代这些证据。参见[复现范围](../README.md)。
