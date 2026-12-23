# GSE222193 样本元数据核查

**W2 PENDING**
总样本数为 126 个唯一 GSM（本次输入的 assay sample）。
计数不能直接用作独立个体、生物学重复或真实纵向随访数。

## 输入

- ftp://ftp.ncbi.nlm.nih.gov/geo/series/GSE222nnn/GSE222193/matrix/GSE222193_series_matrix.txt.gz

请与 GEO 目录、全部平台和原文样本表核对覆盖范围。
台账目录参考为 126 个 assay sample。数量一致仍需核对样本身份。

## 计数口径

策略和类型保留提交者标注。组学线索来自标题、特征、策略、文库或样本来源的关键词，处理与恢复条件优先采用特征中的处理、时间、基因型等标签组合。标题线索和未标注项须人工复核，不能据此确认撤除、恢复或稳态。
CSV 中特征及多值字段以 JSON 数组保留顺序。缺失提示针对原始字段，分组线索不补填原值。

## 组学线索

| 分类 | GSM 数 |
| --- | ---: |
| RNA-seq | 60 |
| CUT&RUN | 24 |
| gDNA | 16 |
| ATAC-seq | 14 |
| ChIP-seq | 12 |

## 文库策略

| 分类 | GSM 数 |
| --- | ---: |
| RNA-Seq | 60 |
| OTHER | 40 |
| ATAC-seq | 14 |
| ChIP-Seq | 12 |

## 样本类型

| 分类 | GSM 数 |
| --- | ---: |
| SRA | 126 |

## 明确的处理标签

| 分类 | GSM 数 |
| --- | ---: |
| treatment: Constant RNAi (29°C) | 52 |
| treatment: Transient RNAi (24h 29°C L1) | 38 |
| treatment: No RNAi (control 18°C) | 30 |
| treatment: Transient RNAi (24h 29°C early L3) | 6 |

## 时间与恢复标签（保留原单位）

| 分类 | GSM 数 |
| --- | ---: |
| time: Day 4 AEL | 34 |
| time: Day 10 AEL | 30 |
| time: D11 AEL | 22 |
| time: Day 5 AEL | 18 |
| time: D9 AEL | 16 |
| time: 24h recovery | 2 |
| time: 96h recovery | 2 |
| time: 144h recovery | 2 |

## 处理与恢复条件

| 分类 | GSM 数 |
| --- | ---: |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/+;UAS-PhRNAi v50028/UAS-GFP / time: Day 10 AEL / treatment: No RNAi (control 18°C) | 19 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/+;UAS-PhRNAi v50028/UAS-GFP / time: Day 4 AEL / treatment: Constant RNAi (29°C) | 17 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/+;UAS-PhRNAi v50028/UAS-GFP / time: D11 AEL / treatment: Transient RNAi (24h 29°C L1) | 17 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/+;UAS-PhRNAi v50028/UAS-GFP / time: D9 AEL / treatment: Transient RNAi (24h 29°C L1) | 5 |
| genotype: eyFLP, UbiP63E(FRT.STOP)Stinger/+; tub80ts/+; Act(FRT.CD2)Gal4, UAS-RFP/UAS-PhRNAi v50028 / time: Day 10 AEL / treatment: No RNAi (control 18°C) | 3 |
| genotype: eyFLP, UbiP63E(FRT.STOP)Stinger/+; tub80ts/+; Act(FRT.CD2)Gal4, UAS-RFP/UAS-PhRNAi v50028 / time: Day 4 AEL / treatment: Constant RNAi (29°C) | 3 |
| genotype: eyFLP, UbiP63E(FRT.STOP)Stinger/+; tub80ts/+; Act(FRT.CD2)Gal4, UAS-RFP/UAS-PhRNAi v50028 / time: D9 AEL / treatment: Transient RNAi (24h 29°C L1) | 3 |
| genotype: eyFLP, UbiP63E(FRT.STOP)Stinger/+; tub80ts/+; Act(FRT.CD2)Gal4, UAS-RFP/UAS-PhRNAi v50028 / time: D11 AEL / treatment: Transient RNAi (24h 29°C L1) | 3 |
| genotype: eyFLP, UbiP63E(FRT.STOP)Stinger/+; tub80ts/+; Act(FRT.CD2)Gal4, UAS-RFP/UAS-wRNAi BL33623 / time: Day 10 AEL / treatment: No RNAi (control 18°C) | 3 |
| genotype: eyFLP, UbiP63E(FRT.STOP)Stinger/+; tub80ts/+; Act(FRT.CD2)Gal4, UAS-RFP/UAS-wRNAi BL33623 / time: Day 4 AEL / treatment: Constant RNAi (29°C) | 3 |
| genotype: eyFLP, UbiP63E(FRT.STOP)Stinger/+; tub80ts/+; Act(FRT.CD2)Gal4, UAS-RFP/UAS-wRNAi BL33623 / time: D9 AEL / treatment: Transient RNAi (24h 29°C L1) | 3 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/+;UAS-wRNAi BL33623/UAS-GFP / time: Day 10 AEL / treatment: No RNAi (control 18°C) | 3 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/+;UAS-wRNAi BL33623/UAS-GFP / time: Day 4 AEL / treatment: Constant RNAi (29°C) | 3 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/+;UAS-wRNAi BL33623/UAS-GFP / time: D9 AEL / treatment: Transient RNAi (24h 29°C L1) | 3 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/UAS-gfpRNAi BL9331;UAS-wRNAi BL33623/UAS-GFP / time: Day 5 AEL / treatment: Constant RNAi (29°C) | 3 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/UAS-gfpRNAi BL9331;UAS-PhRNAi v50028/UAS-GFP / time: Day 5 AEL / treatment: Constant RNAi (29°C) | 3 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/UAS-Stat92eRNAi BL43866;UAS-wRNAi BL33623/UAS-GFP / time: Day 5 AEL / treatment: Constant RNAi (29°C) | 3 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/UAS-Stat92eRNAi BL43866;UAS-PhRNAi v50028/UAS-GFP / time: Day 5 AEL / treatment: Constant RNAi (29°C) | 3 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/UAS-zfh1RNAi v103205;UAS-wRNAi BL33623/UAS-GFP / time: Day 5 AEL / treatment: Constant RNAi (29°C) | 3 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/UAS-zfh1RNAi v103205;UAS-PhRNAi v50028/UAS-GFP / time: Day 5 AEL / treatment: Constant RNAi (29°C) | 3 |
| genotype: eyFLP, UbiP63E(FRT.STOP)Stinger/+; tub80ts/+; Act(FRT.CD2)Gal4, UAS-RFP/UAS-PhRNAi / time: Day 10 AEL / treatment: No RNAi (control 18°C) | 2 |
| genotype: eyFLP, UbiP63E(FRT.STOP)Stinger/+; tub80ts/+; Act(FRT.CD2)Gal4, UAS-RFP/UAS-PhRNAi / time: Day 4 AEL / treatment: Constant RNAi (29°C) | 2 |
| genotype: eyFLP, UbiP63E(FRT.STOP)Stinger/+; tub80ts/+; Act(FRT.CD2)Gal4, UAS-RFP/UAS-PhRNAi / time: D9 AEL / treatment: Transient RNAi (24h 29°C L1) | 2 |
| genotype: eyFLP, UbiP63E(FRT.STOP)Stinger/+; tub80ts/+; Act(FRT.CD2)Gal4, UAS-RFP/UAS-PhRNAi / time: D11 AEL / treatment: Transient RNAi (24h 29°C L1) | 2 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/+;UAS-PhRNAi v50028/UAS-GFP / time: 24h recovery / treatment: Transient RNAi (24h 29°C early L3) | 2 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/+;UAS-PhRNAi v50028/UAS-GFP / time: 96h recovery / treatment: Transient RNAi (24h 29°C early L3) | 2 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/+;UAS-PhRNAi v50028/UAS-GFP / time: 144h recovery / treatment: Transient RNAi (24h 29°C early L3) | 2 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/UAS-gfpRNAi BL9331;UAS-wRNAi BL33623/UAS-GFP / time: Day 4 AEL / treatment: Constant RNAi (29°C) | 2 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/UAS-gfpRNAi BL9331;UAS-PhRNAi v50028/UAS-GFP / time: Day 4 AEL / treatment: Constant RNAi (29°C) | 2 |
| genotype: eyFLP, Act5C (FRT.CD2) Gal4 /+; tubGAL80ts/UAS-zfh1RNAi v103205;UAS-PhRNAi v50028/UAS-GFP / time: Day 4 AEL / treatment: Constant RNAi (29°C) | 2 |

## 标题中的处理与恢复线索（单列复核）

| 分类 | GSM 数 |
| --- | ---: |
| constant | 47 |
| transient | 38 |
| control | 35 |
| recovery | 6 |

## 平台

| 分类 | GSM 数 |
| --- | ---: |
| GPL25244 | 126 |

## 时间与组学覆盖

仅列有时间标签的记录。发育时间与撤除后时间分开解释。

| 时间标签 | 组学线索 | GSM 数 |
| --- | --- | ---: |
| time: 144h recovery | gDNA | 2 |
| time: 24h recovery | gDNA | 2 |
| time: 96h recovery | gDNA | 2 |
| time: D11 AEL | ATAC-seq | 2 |
| time: D11 AEL | CUT&RUN | 8 |
| time: D11 AEL | ChIP-seq | 4 |
| time: D11 AEL | RNA-seq | 6 |
| time: D11 AEL | gDNA | 2 |
| time: D9 AEL | ATAC-seq | 2 |
| time: D9 AEL | RNA-seq | 12 |
| time: D9 AEL | gDNA | 2 |
| time: Day 10 AEL | ATAC-seq | 2 |
| time: Day 10 AEL | CUT&RUN | 8 |
| time: Day 10 AEL | ChIP-seq | 4 |
| time: Day 10 AEL | RNA-seq | 12 |
| time: Day 10 AEL | gDNA | 4 |
| time: Day 4 AEL | ATAC-seq | 8 |
| time: Day 4 AEL | CUT&RUN | 8 |
| time: Day 4 AEL | ChIP-seq | 4 |
| time: Day 4 AEL | RNA-seq | 12 |
| time: Day 4 AEL | gDNA | 2 |
| time: Day 5 AEL | RNA-seq | 18 |

## 缺失字段提示

| 字段 | 缺失 GSM 数 |
| --- | ---: |
| Sample_geo_accession | 0 |
| Sample_title | 0 |
| Sample_source_name_ch1 | 0 |
| Sample_characteristics_ch1 | 0 |
| Sample_library_strategy | 0 |
| Sample_type | 0 |
