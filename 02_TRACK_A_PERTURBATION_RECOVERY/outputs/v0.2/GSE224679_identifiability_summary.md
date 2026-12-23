# GSE224679 样本元数据核查

**W2 PENDING**
总样本数为 9 个唯一 GSM（本次输入的 assay sample）。
计数不能直接用作独立个体、生物学重复或真实纵向随访数。

## 输入

- ftp://ftp.ncbi.nlm.nih.gov/geo/series/GSE224nnn/GSE224679/matrix/GSE224679-GPL18573_series_matrix.txt.gz
- ftp://ftp.ncbi.nlm.nih.gov/geo/series/GSE224nnn/GSE224679/matrix/GSE224679-GPL19057_series_matrix.txt.gz

请与 GEO 目录、全部平台和原文样本表核对覆盖范围。

## 计数口径

策略和类型保留提交者标注。组学线索来自标题、特征、策略、文库或样本来源的关键词，处理与恢复条件优先采用特征中的处理、时间、基因型等标签组合。标题线索和未标注项须人工复核，不能据此确认撤除、恢复或稳态。
CSV 中特征及多值字段以 JSON 数组保留顺序。缺失提示针对原始字段，分组线索不补填原值。

## 组学线索

| 分类 | GSM 数 |
| --- | ---: |
| scRNA-seq | 9 |

## 文库策略

| 分类 | GSM 数 |
| --- | ---: |
| RNA-Seq | 9 |

## 样本类型

| 分类 | GSM 数 |
| --- | ---: |
| SRA | 9 |

## 明确的处理标签

| 分类 | GSM 数 |
| --- | ---: |
| 未标注 | 9 |

## 时间与恢复标签（保留原单位）

| 分类 | GSM 数 |
| --- | ---: |
| 未标注 | 9 |

## 处理与恢复条件

| 分类 | GSM 数 |
| --- | ---: |
| 未标注 | 8 |
| 标题线索 wt | 1 |

## 标题中的处理与恢复线索（单列复核）

| 分类 | GSM 数 |
| --- | ---: |
| 未标注 | 8 |
| wt | 1 |

## 平台

| 分类 | GSM 数 |
| --- | ---: |
| GPL19057 | 7 |
| GPL18573 | 2 |

## 缺失字段提示

| 字段 | 缺失 GSM 数 |
| --- | ---: |
| Sample_geo_accession | 0 |
| Sample_title | 0 |
| Sample_source_name_ch1 | 0 |
| Sample_characteristics_ch1 | 0 |
| Sample_library_strategy | 0 |
| Sample_type | 0 |
