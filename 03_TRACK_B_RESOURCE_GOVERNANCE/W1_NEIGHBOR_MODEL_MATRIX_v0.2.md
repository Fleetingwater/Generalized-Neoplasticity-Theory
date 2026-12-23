# W1 近邻模型逐式对照矩阵 v0.2

2026-12-22　**W1 HOLD (Pending W3 Lock & Red-Team Sign-off)**　W4 LOCKED

依据[专项方程审计 §3–5、§9 及来源索引](../00_GOVERNANCE/reviews/B1_h_to_channel_ORIGINAL_EQUATION_AUDIT_2026-12-22.md)修订首版。覆盖范围沿用审计所读版本，以下文献定位供复核，未复现论文实验。B1 列指[候选规格 v0.3](RESEARCH_SPEC_B1_v0.3_W3_LOCK_CANDIDATE.md)。原文符号只在各自小节内有效。

## 1　按台账 §6 对照

在已核查的主模型中，尚未找到由共享维护和负载塑造跨期公共设施，再同时改变测量与双向到达并反馈复制的完整组合。现有模型已覆盖多个环节。下表末行均为拟检验差异，未证明原模型无法给出。

| 字段 | R04 Pepper | R05 Grajzel | R06 West | R07 El Mouden | R08 Sigmund | R10 Goldsby | B1 Endo |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 状态变量 | 分化层与真实计数 | 突变和野生型数量 | 格点、克隆与突变计数 | 个体与群体投入、亲缘 | 策略人数和互动组成 | 基因组、位置、硬件、消息与调度 | 谱系、账本、设施、双向在途包、记忆 |
| 可遗传性状 | 增殖和分化性状 | 突变型增殖优势 | driver／passenger | policing 与自利投入 | 社会学习策略，非细胞遗传 | 可复制指令序列 | 三份额策略及共同变异核 |
| 局部繁殖规则 | 缺口刺激分裂 | 四种群体跃迁 | 邻空位分裂与死亡 | 繁殖、扩散、局部竞争 | 收益驱动模仿 | 程序复制与群体繁殖资格 | 实付复制机会、空位与亲代竞争 |
| 整体功能 | 组织稳态供给 | 分区稳态与突变积累 | 组织结构下的克隆演化 | 群体资源与适合度 | 公共品收益与治理 | 工作贡献与群体繁殖 | 产出、覆盖、首越及连续缺口 |
| 资源预算 | 目标数量反馈 | 密度和分化补给 | 空间容量约束 | 分配、资源恢复与个体费用 | 贡献、罚款及执行成本 | 虚拟 CPU、工作收益与损伤 | 同账分项、预留、到期及损耗 |
| 物理结构 | 连续分化层 | 层级组织单分区 | 空间格点 | 群体及岛屿 | 有限总体随机组 | 数字多细胞及邻位 | 固定区域环和本地接口 |
| 迁移 | 分化供给与跨区迁移分辨 | 下层补给 | 显式混合 | 后代迁出 | 抽组与模仿 | 邻位和群体更新，不强配 m | 区域间交换 |
| 观测通道 | 直接读真实数量 | 当前密度信号 | 模拟测序作分析 | 收益依赖实际投入 | q(Y) 事件揭露 | 程序接收、定位、缓冲 | 噪声、丢包、时间戳与超时 |
| 通信/响应代价 | 真态直接反馈 | 转移调节强度 | 主模型无测序反馈控制 | ca 和恢复效率 b | 罚款及执行成本 | 指令周期、满丢与等待读取 | 逐跳收费、处理及执行承诺 |
| 已证明或已模拟结果 | 分化损伤促增殖 | 分区大小相关选择阈值 | 空间和混合改变选择 | 监督条件影响合作 | 制度排序可随惩罚条件反转 | 工作损伤与生殖分工 | 尚无运行结果 |
| B1 是否是其特例 | 真态反馈极限有交集 | 密度极限有交集 | 空间竞争有交集 | 有常数可约情形 | 当轮门控可重合 | 状态重编码未排除 | 完整包含关系均未证 |
| B1 何种可观察预测不能由该模型给出 | 同数量下信息时效差 | 同密度下维护历史差 | 同占位混合下命令差 | 等成本异时脉冲 | 同当轮揭露下跨轮差 | 同完整执行状态下设施干预差 | 逐状态条件分布与独立留出误差待验 |

## 2　六篇的方程、代码与覆盖边界

### 2.1　R04 Pepper 等（2007）

[正式 PDF](https://journals.plos.org/ploscompbiol/article/file?id=10.1371/journal.pcbi.0030250&type=printable) Methods · Tissue homeostasis，刊页 2543 式 (4)–(5)。令 \(N\) 为真实数量、\(K\) 为初始目标、\(r\) 为内禀增殖率。非干细胞与干细胞反馈分别为

\[
p_i=r(K_n-N_n)/K_n\quad\text{随后截断到 }[0,1],\qquad
p_0=\max(0,r(K_0-N_0)/K_0)+\max(0,r(K_n-N_n)/K_n).
\]

Experiment 4A（2536–2537 页）已有分化受损、下游补给减少、增殖刺激增强并作用于突变克隆的回路。分界为真态直接代入，无维护设施及受损信息传递层。覆盖正文模型与正式 PDF，未核作者另供源码。

### 2.2　R05 Grajzel 等（2020）

[正文](https://pmc.ncbi.nlm.nih.gov/articles/PMC6983402/) Results 式 (4)、(8)，\(N=N_m+N_w\)，调节因子及四个速率为

\[
\rho^\pm(N)=\exp\!\left[\mp\frac{\beta(N-N^0)}{2N^0}\right],\quad
\begin{aligned}
k_m^+&=N_m r_m^+\rho^+(N), & k_m^-&=N_m r^-\rho^-(N),\\
k_w^+&=(N_w r^++\delta^+)\rho^+(N), & k_w^-&=N_w r^-\rho^-(N).
\end{aligned}
\]

\(m,w\) 指突变型和野生型，\(\delta^+\) 为下层分化补给。Discussion 以信号浓度解释密度调节，并说明空间及长期记忆的简化。随机出生死亡与测量误差须分开。改变固定 \(\beta\) 仍属原参数化，改成独立动态存量的函数则扩展了模型。审计覆盖 NCBI 正文 XML 式 (1)–(13)。[正式 SI](https://www.pnas.org/lookup/suppl/doi:10.1073/pnas.1913104117/-/DCSupplemental) 未获取，不作全附件排除证明。

### 2.3　R06 West 等（2021）

[论文](https://www.nature.com/articles/s41467-021-22123-1) Methods · Model overview，PDF 第 7 页式 (1)–(2)、第 8 页混合规则。

\[
P_b=b\frac{(1+s_d)^{k_d}}{(1+s_p)^{k_p}},\qquad P_d=d .
\]

driver、passenger 计数影响出生概率。[作者 README](https://github.com/MathOnco/tissue-structure-modulates-evolution) 说明向邻近空位分裂，格点占位和混合共同改变竞争。模拟测序和异质性测量供分析使用，未进入治理闭环。审计范围含正文、[九页补充图](https://static-content.springer.com/esm/art%3A10.1038%2Fs41467-021-22123-1/MediaObjects/41467_2021_22123_MOESM1_ESM.pdf) 和仓库说明，未逐文件审计全部 Java 扩展。

### 2.4　R07 El Mouden 等（2010）

[刊页 2142 式 (4) 及 2143 式 (5)–(8)](https://gardner.wp.st-andrews.ac.uk/files/2015/05/ElMoudenWestGardner_2010.pdf#page=4) 区分个体与组平均投入 \(a,a'\) 和自利水平 \(z,z'\)。

\[
w\propto\left(a'+(1-a')\frac z{z'}\right)
\left[1-(1-ba')z'\right]-ca .
\]

\(b\) 是恢复自利导致的群体资源损失的效率，不能当作通用检测率。\(a'\) 同时影响分配与恢复。若共同常数成功率 \(0<p\le1\) 同时缩放两个因子中的有效治理，令 \(\tilde a=pa,\ \tilde a'=pa',\ \tilde c=c/p\)，则 \(\tilde c\tilde a=ca\)，原投入域 \([0,1]\) 变成 \([0,p]\)。这是比较中的重参数化边界。状态依赖成功、异质失败付费或决策延迟不能直接套用。

[附录第 2151 页](https://gardner.wp.st-andrews.ac.uk/files/2015/05/ElMoudenWestGardner_2010.pdf#page=13) 岛屿模型 (A16)、(A19) 保留繁殖、迁出与代际亲缘，

\[
w=mF/\bar F+(1-m)F/[(1-m)F'+m\bar F],\qquad
r_t=\frac1n+\frac{n-1}{n}(1-m)^2r_{t-1}.
\]

\(F,F',\bar F\) 为个体、群体平均与总体平均繁殖量，\(n\) 为群内繁殖位数，\(m\) 为后代迁出概率，\(r_t\) 含自身项。资源恢复因子未规定跨期现金承诺和由设施决定的到达过程。审计覆盖正文和 (A1)–(A24)，不外推至所有后续模型。

### 2.5　R08 Sigmund 等（2010）

[SI §5 第 10 页式 (18)–(19)](https://personal.math.ubc.ca/~hauert/publications/reprints/sigmund_nature10supp.pdf#page=10) 在无 pool-punishers 时取 \(M=X+Y+Z+W,\ 2\le N\le M\)。四类依次为只贡献者、违约者、不参与者、同伴惩罚者。给定一个 \(X\) 与一个 \(W\) 同组，把其余成员中出现违约者的概率简记为审计符号

\[
q(Y)=1-\frac{\binom{M-Y-2}{N-2}}{\binom{M-2}{N-2}},\qquad
\Delta P_X=-\frac{(N-1)W}{M-1}\beta q(Y),\qquad
\Delta P_W=-\frac{(N-1)X}{M-1}\gamma q(Y).
\]

\(q(0)=0\)。没有违约者就看不出谁拒绝惩罚。额外罚款和执行成本经 SI 式 (1) 的社会学习影响策略演化。已有内生可识别性门控和[机制排序变化](https://personal.math.ubc.ca/~hauert/publications/reprints/sigmund_nature10.pdf)。分界为当轮事件揭露，无跨期可维护存量、传播延迟与跨轮到达控制。覆盖三页正文及十二页 SI 式 (1)–(21)，未复现仿真。

### 2.6　R10 Goldsby 等（2014）

[论文 PDF](https://journals.plos.org/plosbiology/article/file?id=10.1371/journal.pbio.1001858&type=printable) 第 8 页 Materials and Methods、Table 1，第 9 页 Figure S2、S4 图注。程序已有位置感知、发送、广播和接收。S2 展示通信及位置参与分化，工作可诱发基因组指令突变，信息处理程序也可能受损。按审计，论文所链 gls 分支的两处固定快照如下。

| 仓库与提交 | 对照路径和规则 |
| --- | --- |
| ealib，2014-01-27，`93d2c50dea516fcd9e38448b90854113d10ed498` | [libea/include/ea/digital_evolution/isa.h](https://github.com/heathergoldsby/ealib/blob/93d2c50dea516fcd9e38448b90854113d10ed498/libea/include/ea/digital_evolution/isa.h) 的 `tx_msg`、`rx_msg`、`bc_msg`、`append_isa`。[hardware.h](https://github.com/heathergoldsby/ealib/blob/93d2c50dea516fcd9e38448b90854113d10ed498/libea/include/ea/digital_evolution/hardware.h) 的 `deposit_message`、`pop_msg`、`execute`。向已占据邻居直接投递，接收缓冲少于 10 条才追加，满时丢新消息。只有程序执行读取才按 FIFO 弹出。 |
| ealife，2014-03-28，`d326e2171e26e07d219cff74de07342c5d22d235` | [src/main.cpp](https://github.com/heathergoldsby/ealife/blob/d326e2171e26e07d219cff74de07342c5d22d235/src/main.cpp) 的 `gls_configuration` 注册上述指令，默认各耗一个虚拟 CPU 周期。[src/gls.h](https://github.com/heathergoldsby/ealife/blob/d326e2171e26e07d219cff74de07342c5d22d235/src/gls.h) 定位工作突变与群体繁殖规则。 |

程序读取慢可造成内生等待、拥塞和漏收。缓冲等待与多跳传播时间应分别测量。比较必须保留位置、基因组、硬件执行状态、缓冲内容与次序、调度和损伤历史的有效状态。若设施只是这些状态的编码，新增符号没有提供区分。审计未核验论文各运行构建版本、全部演化基因组或轨迹，不能据此断言拥塞实际发生的频率，也不排除可编程扩展的表示能力。

## 3　六篇之外的控制论先例

- **C01　Hu 等，Automatica 2019。** [§2.1 Definition 1，式 (1)–(2)](https://merl.com/publications/docs/TR2019-021.pdf#page=6) 规定 \(\Pr(\gamma(k)=1\mid s(k)=s,p(k)=p)=1-\theta(s,p)\)。这里 \(1-\theta\) 是成功率，\(\theta\) 才是丢包率。物理状态和发射功率影响到达，进而更新控制误差。已有状态依赖丢包与通信控制联合设计。
- **C02　Nayyar 等，IEEE TAC 2013。** [§II，2247–2248 页式 (1)–(4)](https://web.eecs.umich.edu/~teneket/pubs/NAYYAR,BASAR,.pdf#page=2) 将能量采集、电池存量、是否发送及接收历史联合建模。资源存量限制观察机会，已知协议下不发送亦可传递信息。B1 必须分清未发、在途、超时和真实丢失，不能把无消息解释为必然无信息。

两例均约束原创性范围。下一轮证据检索还需覆盖维护与修复控制、环境反馈下的合作演化、数字生命通信损伤。

## 4　九项可约极限与状态抽象

### 4.1　逐项承认可约域

| 序号 | 限制条件 | 允许的解释 |
| --- | --- | --- |
| 1 | h 恒定，仅改变恢复比例 | 折入 R07 的常数 b。 |
| 2 | h 恒定，只增加与当轮治理投入成比例的费用 | 同价格语义和动作域下用固定成本吸收。动态线性费用仍可保留预算记忆。 |
| 3 | 即时独立成功率 p 只缩放平均罚款 | 等效罚款 pB 或 pβ。失败仍扣费时不缩放执行费。 |
| 4 | h=H(Z) 是旧状态的确定函数 | 代入消元，可能需状态依赖规则，但未证明需独立存量。 |
| 5 | 设施快速趋于准稳态 | 限时间尺度作近似，必须报告误差，不能声称精确等价。 |
| 6 | 均在下一次相关决策前到达，间隔内对象和信号不变 | 正延迟可能只改变记账时间。 |
| 7 | 策略不读消息或始终付不起响应 | 信道虽有差别，行动和风险可相同。 |
| 8 | h 始终饱和在同一边界或通道敏感系数为零 | 当前域可能无通道增量，仍要检查直接物理服务路径。 |
| 9 | h 重编码 R10 程序、硬件或缓冲余量 | 检查保留这些状态后的充分性和干预差，不能以队列命名判新。 |

### 4.2　比较契约和可合并性

对每一类先冻结旧状态 \(Z\)、映射 \(\phi:X\to Z\)、共同环境、允许初态与干预、价格、任务、策略及动作对应。原模型仅允许在原状态和原规则内改变其明示参数。额外引入历史滤波器、时变效率或隐藏设施要单列扩展。保留 §2 各模型的全部相关状态，含 R07 的亲缘和 R10 的执行上下文。不同量纲或动作无可靠对应时记“不可比较”，不能宣称胜出。v0.3 的删边对照只代表各自限定子类。

固定合法策略 \(\pi\)，若存在可达的 \(x,x'\) 满足 \(\phi(x)=\phi(x')\) 且对某可测集合 \(A\) 有

\[
P^\pi(\phi(X_{t+1})\in A\mid x)\ne P^\pi(\phi(X_{t+1})\in A\mid x'),
\]

则同一个只依赖 \(Z\) 的马尔可夫核无法同时满足两项条件分布。比较观测、行动、成本、功能过程时使用它们与下一粗状态的**联合核**。比较整个策略类时要求同一粗状态下可行动作集相同，且逐动作比较这些核。依据 [M01 Kemeny & Snell §6.3，定理 6.3.2，印刷页 124](https://math.pku.edu.cn/teachers/yaoy/Fall2011/Kemeny-Snell_Chapter6.3-4.pdf) 和 [M02 Li、Walsh、Littman §3.3 Definition 3(1)](https://www.microsoft.com/en-us/research/wp-content/uploads/2016/02/camera-ready-9.pdf#page=4)。联合输出检验是此处的比较要求。

此见证针对指定投影下逐状态、所有允许初态或干预的精确等价。它不排除特定初始分布下的弱等价、均值拟合或增加记忆后的扩展。只配平人口或当轮成本不足。尚未完成六篇各自的映射证明。

### 4.3　维护时序见证的适用范围

按[专项审计 §5.3–5.4](../00_GOVERNANCE/reviews/B1_h_to_channel_ORIGINAL_EQUATION_AUDIT_2026-12-22.md)，令 \(a=1-\delta_h\)，无截断且未来投入、负载固定时

\[
h_{t+k}=a^kh_t+\sum_{j=0}^{k-1}a^{k-1-j}(\alpha_hM_{t+j}-\beta_hU_{t+j}),\quad
\partial h_{t+k}/\partial M_t=\alpha_h a^{k-1}.
\]

等额投入 \(d\) 在相邻两步迟投减早投的期末差为 \(\alpha_h d\delta_h\)。原报告用简化高斯阈值策略给出不同保护概率。这里仅沿用判别逻辑。真实闭环还存在后续行为、物理服务和截断效应。须按候选规格构造合法历史，核平所有保留状态并检查新发包的联合核，已在途消息不回溯改变。

## 5　三项分开裁决

| 裁决 | 可接受证据 | 当前状态 |
| --- | --- | --- |
| A　证据覆盖 | 逐篇原式、更新规则、固定代码与未读项明确，补证或书面限定结论范围 | 部分覆盖。R05 正式 SI、R10 构建对应及其他 §2 边界保留 |
| B　结构不可约性 | 各指定状态映射下的可达反例或等价构造，保持动作与联合输出；排除 §4.1 中适用的可约解释 | 待 W3 与完整状态见证。解析子例不能代签 |
| C　独立预测增量 | 相同校准和调参预算，在独立保留目标上优于明确对照，给出精度和反证条件 | 未评价。无独立目标时不得判通过 |

反转单列 H2，不作为上述三项的替代。解锁审查可以仅对受限机制检验签发条件许可，须明确范围、未决证据、W3 LOCK 与红队签署。条件许可不等于三项均通过，也不授权宣称原创性。当前无签署，维持 **W1 HOLD (Pending W3 Lock & Red-Team Sign-off)** 和 **W4 LOCKED**。
