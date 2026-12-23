EXPLORATORY DIAGNOSTICS ONLY — READ-ONLY EXTRACTION FROM v0.1 LOGS

# v0.1 既有日志字段审计

2026-12-22。编写抽提脚本前逐个检查 [封存目录](../w4_exploration_v0.1/) 中的表头、行数及 [清单](../w4_exploration_v0.1/manifest.csv) 的 220 个文件哈希。各源文件首行为范围标识，跳行后解析 UTF-8 CSV 或 JSON。源清单 SHA256 为 `5700f13ced3f5907cb886254d27be89c1095add017d6fc387b8ea5a7afbbc126`。依据 [v0.3 §§2–8](../../RESEARCH_SPEC_B1_v0.3_W3_LOCK_CANDIDATE.md) 及[独立审计 §6](../../../00_GOVERNANCE/reviews/B1_W4_DIAGNOSTIC_AUDIT_2026-12-22.md)。

## 实际结构

| 源 | 文件数 | 数据行 | 作用 |
|---|---:|---:|---|
| raw/*_paths.csv | 80 | 12,544 | 每条轨迹的设置、重复号、首越与终点，run_id 唯一 |
| raw/*_laws.csv | 8 | 256 | 路径方向和有效拍校准层，无单包 ID |
| ticks/*.csv | 120 | 1,359,872 | 逐拍，按 run_id、n 对齐，数组用竖线分隔 |
| plan.json | 1 | 80 项任务、8 个来源层 | 固定模式、架构、时钟与配对元数据 |
| audit.csv | 1 | 80 | 任务级账本校核，不能补齐任何逐拍事件 |
| jobs.csv | 1 | 80 | 配置与任务索引 |

以下是全量源字段。

**raw/AI0_paths.csv**

`exp,stage,L,env,mode,arch,sampling,entry,rho,pulse,timing,branch,rep,run_id,source_id,fork,label,tau,exit,D,loss,D1,D2,mse,age,never,lag,wait,eligible,censored,wait_sum,recovery,recovery_censored,first_change,first_p,first_lost,first_k,first_sigma,first_tau,f0,h0,desc_count,desc_rate,desc_share,desc_ru_share,corr_redraw,corr_invest,corr_born,mutation_opportunities,opportunities,births,attempts,mutations,changed,deaths,moves,actions,received,updates,drops,timeouts,expired,superseded,sent,desc_births,desc_exposure,desc_attempts,released,committed,task,replication,maintenance,sense,comm,response,decision,upkeep,move,waste,S_end,J_end,Q_cancel,prelude,J_start,exact,seconds,shared_seconds`

**raw/AI0_laws.csv**

`job,mode,arch,sampling,region,path,direction,phase,sends,k,count,lost_real,sigma,rms,variance_gap,p,tau,d_sigma,d_p,d_tau,baseline_ok,rms_ok,baseline_loss,rms_loss,mean_ok,mean_loss`

**ticks/AI0_01.csv**

`run_id,n,h,f,v,estimates,ages,A,M,U,task,replication,maintenance,sense,comm,response,decision,upkeep,move,waste,S,J,Q,commitments,releases,accepted,protections,sends_tau_k_lost,requested,timeouts,attempts,deaths,births,redraws,changes,migration,occupancy,residual`

**audit.csv**

`job,paths,ticks,chunks,groups,calibration,donor,A,B,C,max_residual,hours,worker_wall,supplied,cancelled,task,replication,maintenance,sense,comm,response,decision,upkeep,move,waste,committed,released,actions,Q_cancel,S_end,J_start,J_end,seconds,shared_seconds`

**jobs.csv**

`job,paths,ticks,wall,setup,config`

**plan.json**

`start,version,python,pool,seal,spec,workers,trials,source_files,jobs,arms,strata,target_design,order,donor_pairing`

目标范围为 A 的 5,632 条、720,896 拍及 B 的 4,352 条、311,296 拍。另有独立校准 2,048 条、供体源 256 条与 C 的 256 条，均不混入 A/B 目标分母。A 两模式四臂均有维护和负载早晚历史，packet 只有晚史。B 只有模式 I，两阶段和两主环境；阶段 II 三核均有 endo 和 matched，**只有 ρ=0 有 rescue**。matched 是一次性性状重置，禁止当成救援。每格 rep=0…31，多个格共享同一批编号。

## 字段可辨识性

| 项目 | 直接读取 | 按日志确定性重算 | UNRECOVERABLE |
|---|---|---|---|
| 设施、功能、资源 | 四区 h、f、A、M、U、v、拍末 occupancy、动作、全环总账 | 由任务和已发生的维护、负载按冻结式核账，按需求与设施验算 f、v、逐拍损失，首拍 h 取基线或工单精确值 | 原始未舍入 h、f、v 字段和第 3 步缓冲原件未保存；由输入重算的数值单列为派生，不作内存原件 |
| 评分和请求 | estimates 为第 4 步后四区 e，requested 只表示 n+5 采样位，protections 为当拍合法保护，accepted 是被采纳的命令序号或 −1 | 分区 s=e，中心 s=3e/4+Σe/16，保护请求按 s≥1/5 推导，用 commitments 数及已采纳动作交叉核对 | 原始保护请求位、未舍入 e、s、原始测量 y 与创新未保存。12 位有效数印刷精度不足以区分阈值时不硬判 |
| 包和时钟 | sends_tau_k_lost 为方向及区号 / 连续 τ / 潜在 k / 丢失位，含失包 | 同方向同区域每拍至多一包，键为 run_id、方向、区域、发送拍。上行 n、下行 n+1/4，资格 n+k，按丢失位、期限与观察窗标注；余量 k−相位−τ。按传感端区域统计真实 h（上行源区、下行目的区），重复设施只用于路径磨损 | 原始包和请求对象、未舍入时间戳、逐跳成败、在途快照、随机地址及逐包噪声、RMS 抽中行均未记录，不能据校准表补值。打印 τ 仅支持近似连续距离，以 k 判拍 |
| 超时与动作 | timeouts 是当拍总数；下行有 requested、accepted、protections | 初装 0–4 或已发正请求定义期待。连续主时钟成功上行至多 3 拍，第 n 拍核对 n−4 的缺采或失包。模式 II 每区每拍至多一个超时，反解到件后、超时前 e=(4e后−1)/3，同拍所有超时一并撤去算 s 前；按对应下行包追踪至执行或截尾 | 原始期待表、控制器内部记忆、到件队列及前后未舍入估计不可直接核对；窗外实际采纳、执行不可观察 |
| 差异先后 | 配对逐拍可见列，run_id、source_id、fork、rep、prelude、J_start | A 在第 0 拍、B II 在第 32 拍第 3 步后（B I 另核对第 8 拍前缀）。分叉前整拍比较除 run_id 外所有字段，界拍只比较当时已确定的字段；A 无负拍明细。包与请求按相对序号对齐 | 完整 X*、队列字节、隐含性状与承诺明细、采样噪声等无法认证。单包缺独立早史 packet 分支 |
| 性状与维护 | 仅区域总投入和占用量，单元性状、槽位转移明细未写出 | 拍初人数取上拍末，首拍满槽。预订跳数按实际新发包与固定路径逐跳计入，R后=64U−A−跳数，保护时转移=R后，否则为零。R前=R后+转移，基础维护=M−转移。以 8×人数核账 | 个体性状、谱系、各型频率、性状组成与动作分别造成的 D 因果百分比均不可恢复。可做固定 q 下的在位分配、空槽和追加维护的会计分解 |
| 首越与覆盖 | raw 的 tau、exit、D、exact | 按 rep 保留从未越界，分别列全样本比例、越界者条件比例与分位数。第 32 拍功能仍在干预前，另按指定 n<32、n≥32 分账 | ρ=±3/4 的救援、交叉环境、B 模式 II 未运行，禁止补造。零损失占比无定义，不作零效应 |

原始数值型信号以 12 位有效数字导出。首差只能就记录精度和可核验派生值报告。未知字段统一标 `UNRECOVERABLE`，已知无事件、右删失和分母为零分开编码。只做既有轨迹的确定性重算，不从组表逆推个体或新建反事实。
