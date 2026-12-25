# Track C · WC11 条件探索

**K0_FORMAL_GATE = FAIL_OR_UNIDENTIFIED** · Step B BLOCKED

原风险带筛查 FAIL。一次性探索例外 APPROVED。固定初态，结论限于已选择的工作点。
已复核 113,400 条轨迹、72 个批次，最大资源残差 1.13686837722e-13 RU。
每政策训练 200 条、独立验证 400 条。每个留出政策独立测试 2000 条，每个入集起点预测 2000 条。
每格两端点分别按实际入集数 × 3 做一万次整轨迹重抽。区间条件于训练和验证，未计入重新拟合与选点。
K0 两项同时上界限为 0.030 和 0.080。活跃真二态为独立诊断，不参与准入。

|情景|源臂|收敛|触边|入集|每端点比较数|最差观测上界|最差风险上界|
|---|---|---:|---:|---:|---:|---:|---:|
|S0|K0_ExactTwoType|35/36|35|2|6|0.007749|0.084000|
|S1|K0_ExactTwoType|36/36|36|5|15|0.007402|0.063500|
|S1|TrueTwoType_ActiveDiag|35/36|31|2|6|0.010528|0.115000|

## 停机依据

- S0_ZeroCopyCost incomplete convergence or empty near set
- S0_ZeroCopyCost AT_Tight Y CALIBRATION_OR_FIT_FAILED
- S0_ZeroCopyCost AT_Tight R CALIBRATION_OR_FIT_FAILED
- S0_ZeroCopyCost AT_Wide Y CALIBRATION_OR_FIT_FAILED
- S0_ZeroCopyCost AT_Wide R CALIBRATION_OR_FIT_FAILED p5-s0
- S0_ZeroCopyCost AT_Low Y CALIBRATION_OR_FIT_FAILED
- S0_ZeroCopyCost AT_Low R CALIBRATION_OR_FIT_FAILED

止于算法校准。未运行后续核、Q2/Q3 或正式 W2。当前结果不足以判定整个二态模型类的表达能力。

[起点与入集](audit_units.csv) · [逐起点拟合](starts.csv) · [留出政策](key_metrics.csv)

留出表点估计为验证第一名，范围覆盖完整近等优集。逐候选区间与退化标志按起点保留。
拟合目标为因果矩/EKF 近似预测 NLL。触边、未收敛、精度不足与不可辨分别记录。
