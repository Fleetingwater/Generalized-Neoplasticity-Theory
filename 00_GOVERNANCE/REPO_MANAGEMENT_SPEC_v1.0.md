# GNT 仓库与本地文件管理规范 v1.0

本文件是仓库存储与交付规则的唯一入口。科学结论及准入仍按[研究工作流](PARADIGM_WORKFLOW_v1.1.md)处理。

## 三层存储

统一放在 `~/Projects/GNT/` 下。仅 L1 入 Git。无需常驻 L4 归档，只有不可再获取的外部原始数据另做离线备份。

| 层 | 位置 | 内容与寿命 |
|---|---|---|
| L1 | `Generalized-Neoplasticity-Theory/` | 规格、来源、代码、测试、可审计的小型结果 |
| L2 | `local/work/<ID>/<run_id>/` | 可重建缓存。蒸馏并核验后立即清理 |
| L3 | `local/scratch/` | 私人草稿、AI 提示词，随时可手动清空 |

在仓库根目录执行 `python3 scripts/repo_setup.py init-local`，再执行 `python3 scripts/repo_setup.py doctor`。本地配置在 `../local/config.json`，不得指向任何 Git 工作区或元数据目录。首次克隆需初始化本地钩子。工具仅使用 Python 标准库和 Git。推送前激活[项目测试环境](../README.md)，确保 `python3 -m pytest` 可用。

## 新轨道

`python3 scripts/repo_setup.py new-track --id C --slug TOPIC` 分配下一编号。初始状态 DRAFT，无实测结果。每轨仅有一个 `SPEC.md`，历史由 commit 和 tag 保存，禁止新增版本文件名或占位跳转页。另有 `README.md`、`SOURCES.md`、`configs/`、`src/`、`tests/` 和 `results/SUMMARY.md`。

1. `src/01_compute.py --run-id RUN` 只向 L2 的本轨新运行目录写入。缺配置即停止。原始输入与算力缓存不得入库。
2. `src/02_distill.py --source-run-id RUN --result-id RESULT` 仅取指定运行，向 L1 新建 `results/<result_id>/`。交付 `SUMMARY.md`、`key_metrics.csv`、必要时的紧凑 `audit_units.csv`，以及 `repro_manifest.json`。清单记录 schema、源码提交、配置与输入输出 SHA256、样本流转恒等式和复现模式。模板中的空值不代表观测值。正式结果须有真实计数、排除依据与复核结论。
3. 验证摘要、计数、哈希和复现入口后，用 `python3 scripts/repo_setup.py clean-work --track C --run-id RUN` 预览，再加 `--apply` 删除。省略筛选器会扩大范围。该命令不清理 L1 或 L3。

## 提交与推送

非代码工件单文件上限 200 KiB（204,800 字节）。每个新轨道的 L1 文件树及一次发布新增的去重 blob 累计均不得超过 2 MiB（2,097,152 字节）。中途引入后又删除的对象仍计入。禁止提交工作缓存、私稿、原始流、提示词包、本机 AI 配置（含 `AGENTS.md`）、环境文件、本机绝对路径、凭证和越界链接。Markdown 本地目标必须在同一 Git 快照中存在。

提交检查索引，推送检查全部引用更新、每一新增提交和标签消息，并在干净工作树运行 `pytest -q`。非零退出即停止，禁止绕过钩子。禁止强推和删除 main。钩子只约束已初始化的本地仓库，不等同于远端分支保护。

旧 A/B 不迁移、不重排。[旧轨基线](legacy_baseline.json)只按原路径与 blob OID 精确豁免旧布局或体积，改动后按新规检查。[封存清单](sealed_artifacts.json)仅含既有测试直接或经读取器核对 SHA256 的六项，禁止删除、替换或同时篡改清单。原有运行前封存及其源码约束继续有效。
