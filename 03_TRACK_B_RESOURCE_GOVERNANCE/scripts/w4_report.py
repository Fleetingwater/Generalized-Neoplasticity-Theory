"""W4 exploration v0.1, deterministic reduction and read-only publication."""
import csv
from collections import defaultdict
from math import fsum
from pathlib import Path
from statistics import mean, median, variance

from run_w4_exploration import (COSTS, DEGENERATE, MARK, OUT, ROOT, SEAL, SPEC, check,
                                digest, json, opened, read_table, write_table)
from w4_statistics import Cell, summarize
from w4_verify import verify

REPORT = "W4_EXPLORATION_SUMMARY_v0.1.md"
ARM = {("central", "random"): "CR", ("central", "adaptive"): "CA",
       ("partitioned", "random"): "PR", ("partitioned", "adaptive"): "PA"}
KIND = {"maintenance":"维护", "load":"负载"}
WHEN = {"early":"早", "late":"晚"}
BRANCH = {"endo":"自然", "rescue":"切边", "mean":"Mean", "rms":"RMS",
          "donor":"供体", "packet":"单包", "matched":"匹配"}


def load(name):
    with (OUT/name).open(encoding="utf8") as f:
        check(f.readline().strip() == MARK, "Missing scope")
        return json.load(f)


def pick(rows, **criteria):
    return [r for r in rows if all(r[k] == v for k, v in criteria.items())]


def one(rows, **criteria):
    matched = pick(rows, **criteria)
    check(len(matched) == 1, f"Not a single cell {criteria}: {len(matched)}")
    return matched[0]


def arm(r):
    return ARM[r["arch"], r["sampling"]]


def fmt(x):
    if x is None:
        return "—"
    return f"{x:.6g}" if isinstance(x, float) else str(x)


def table(head, rows):
    output = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for row in rows:
        check(len(row) == len(head), "Table length")
        output.append("| " + " | ".join(map(fmt, row)) + " |")
    return "\n".join(output)


def interval(r):
    return "方差为零，留空" if r["lower"] is None else f"[{r['lower']:.6g}, {r['upper']:.6g}]"


def timing(raw):
    result = []
    for exp, phase in [("calibration","II"), ("donor","II"), ("A","II"),
                       ("B","I"), ("B","II"), ("C","II")]:
        selected = pick(raw, exp=exp, stage=phase)
        for name in ["all", *sorted({r["branch"] for r in selected})]:
            paths = selected if name == "all" else pick(selected, branch=name)
            xs = [float(r["seconds"]) for r in paths]
            shared = [float(r["shared_seconds"]) for r in paths]
            charged = [a+b for a,b in zip(xs,shared)]
            result.append(dict(exp=exp, stage=phase, branch=name, n=len(xs), mean_s=mean(xs),
                               var_s2=variance(xs), median_s=median(xs), min_s=min(xs), max_s=max(xs),
                               shared_s=fsum(shared), total_s=fsum(charged),
                               allocated_mean_s=mean(charged), allocated_var_s2=variance(charged)))
    return result


def pulse_path_checks(raw):
    """Compare tick sequences, since counts alone can hide different action times."""
    selected = {r["run_id"]:r for r in raw if r["exp"] == "A" and r["timing"] == "late"
                and r["branch"] in ("endo","packet")}
    records = []
    for job in sorted({rid.split("-")[0] for rid in selected}):
        rows = defaultdict(list)
        for file in sorted((OUT/"ticks").glob(job+"_*.csv")):
            with file.open(encoding="utf8", newline="") as f:
                check(f.readline().strip() == MARK, "Tick marker")
                stream = csv.reader(f)
                head = next(stream)
                cols = [head.index(k) for k in ("protections","accepted","requested","estimates","f")]
                for row in stream:
                    if row[0] in selected:
                        rows[row[0]].append(tuple(row[i] for i in cols))
        for rid in rows:
            r = selected[rid]
            if r["branch"] != "endo":
                continue
            alt = one([selected[k] for k in rows], branch="packet", pulse=r["pulse"], rep=r["rep"])
            other = alt["run_id"]
            check(len(rows[rid]) == len(rows[other]) == 128, "Invalid packet window")
            diff = [sum(x[i] != y[i] for x,y in zip(rows[rid],rows[other])) for i in range(5)]
            records.append(dict(mode=r["mode"], arm=arm(r), pulse=r["pulse"], rep=r["rep"],
                                endo=rid, packet=other, protection_ticks=diff[0], accepted_ticks=diff[1],
                                request_ticks=diff[2], estimate_ticks_printed=diff[3],
                                service_ticks_printed=diff[4]))
    check(len(records)==512, "Missing packet pairs")
    return records


def name(r):
    if r["exp"] == "A":
        return f"{r['mode']} {arm(r)} {KIND[r['pulse']]}{WHEN[r['timing']]} {BRANCH[r['branch']]}"
    variant = r["entry"] if r["stage"] == "I" else "ρ=" + r["rho"]
    return f"{r['stage']} {r['env']} {arm(r)} {variant} {BRANCH[r['branch']]}"


def report(result, complete, times, audit, packet_checks, laws):
    g, d = result["groups"], result["contrasts"]
    out = []
    put = out.append
    h1 = [r for r in d if r["J"] == 6]
    h2 = [r for r in d if r["J"] == 4]
    check(len(h1) == 6 and len(h2) == 4, "Wrong comparison family")
    check(all(r["status"] in ("zero_variance","includes_zero") for r in h1) and
          all(r["status"] in ("zero_variance","margin_not_met") for r in h2),
          "Narrative does not match v0.1 output")
    put("# B1 W4 轻量探索 v0.1\n\n2026-12-22 · [冻结规格](../../RESEARCH_SPEC_B1_v0.3_W3_LOCK_CANDIDATE.md) · [落锁增补](../../RESEARCH_SPEC_B1_v0.3_LOCK_ADDENDUM.md)")
    put("**主层未见完整机制链或达到预设门槛的风险反转。** 两类脉冲的六个主交互中，五个调整区间包含零，另一个在 32 个重复中均为零。较高复制投入的阶段 I 端点有后代优势迹象，但各格功能损害并不一致。L=16 的初拍越界来自预算不足。")
    put(f"运行限定于 `w4_exploration_only`。前置验收 48/48，开始前工作区干净。"
        f"共 {len(g)} 个目标组，每组 32 条路径。另有 8 层各 256 条 e₀ 校准、各 32 条独立供体。"
        f"合计 {complete['paths']:,} 条路径、{complete['ticks']:,} 个正式拍，墙钟 {complete['wall']:.2f} 秒。"
        f"80 个任务均结束，无补抽重复或按结局排除。逐拍独立复算最大资源残差 {max(x['max_residual'] for x in audit)} RU。"
        "确认和 H3 保持锁定。[计划](plan.json) · [逐任务计时](jobs.csv) · [独立复核](audit.csv)")
    put("**读表。** CR、CA、PR、PA 依次为中心随机、中心自适应、分区随机、分区自适应。e₀ 为每槽需求 3、迁移率 1/8，e₁ 为 15/4、1/2。"
        "主层 L=8，四区共享 300 RU/拍。所有重复均用相同编号与事件地址配对，跨组不可视为新增独立重复。"
        "同一编号先算有理数差，再汇总。D 指累计损失，loss 为 D/(T+1)，lag 为含删失的 B_lag。")
    put("## A　等成本脉冲与通道边")
    put("阶段 II 独立核，维护与负载分开。三拍预备段各供给 300，区域 2 早或晚工单只耗 4 RU，其余 896 RU 隔离。"
        "第 0 拍需求为 2L，之后进入 e₁。所有早晚粗状态匹配，设施差分别为 19/16000、−19/64000。"
        "在第 0 拍第 3 步后核对全状态相等，再仅改变未来新包通道。模式 I 只用已到测量，模式 II 另按协议处理超时。")
    put("### 主诊断和模式敏感性")
    put("交互量取自然支晚减早，再减切边支晚减早。mse 为估计均方误差。CA 模式 I 是登记主比较。按 §9.1 的六项族给出双侧 Student t 参考区间，每项使用 32 个配对重复。模式 II 及其他臂只作描述。零方差时不使用零宽区间。")
    put(table(["模式","工单","读出","交互均值","样本方差","调整区间","正 / 负 / 零"],
              [(r["mode"],KIND[r["pulse"]],r["metric"],r["mean"],r["variance"],
                interval(r) if r["J"] else "描述", f"{r['positive']} / {r['negative']} / {r['zero']}")
               for r in pick(d, contrast="pulse_interaction",arch="central",sampling="adaptive")
               if r["metric"] in ("mse","lag","loss")]))
    put("维护脉冲的模式 I 响应负担交互全为零，属于样本零效应且方差不足。负载脉冲的模式 I 响应交互有 31 对为零。"
        "模式 II 的负载归一化损失交互方向与模式 I 相反。各层均保留，不能把区间跨零解释为等价。")
    put("### 同状态救援和外生对照")
    put("下表为 CA 的 D 均值。Ψ 是相同起点自然减切边的配对损失均值，SE 以重复为单位。正值表示切边后损失下降，负值为反向。"
        "Mean、RMS 与供体均保留实际设施和维护。跨历史交互不单独识别纯中介效应。")
    arows = []
    for r in pick(d, exp="A",contrast="psi",metric="D",arch="central",sampling="adaptive"):
        cell = {k:r[k] for k in Cell._fields if k!="branch"}
        arows.append((r["mode"],KIND[r["pulse"]]+WHEN[r["timing"]],
                      *(one(g,**cell,branch=k)["D"] for k in ("endo","rescue","mean","rms","donor")),
                      r["mean"],r["se"]))
    put(table(["模式","历史","自然","切边","Mean","RMS / 到期拍","供体","Ψ","SE"], arows))
    put("模式 I 下，四种历史的 Ψ 均值均为正，标准误大于相应点估计。模式 II 的两条维护史均为负。"
        "这些方向不构成稳定的救援收益。各臂自然减对照、两条历史各自的差及方差见 [contrasts.csv](contrasts.csv)。")
    packets = pick(d, contrast="single_packet")
    changes = {k:sum(r["positive"]+r["negative"] for r in pick(packets,metric=k))
               for k in ("D","mse","actions","first_lost","first_k")}
    put(f"**单包核查。** 仅替换晚史区域 2 的首个上行映射。跨两模式、四臂、两类工单共 512 对，其中"
        f"丢失结果改变 {changes['first_lost']} 对，到期拍改变 {changes['first_k']} 对，MSE 改变 {changes['mse']} 对，"
        f"实际保护序列改变 {sum(x['protection_ticks']>0 for x in packet_checks)} 对，累计损失改变 {changes['D']} 对。"
        "这批样本缺少从首包传到动作和损失的路径证据。[逐对动作检查](packet_checks.csv)")
    max_gap = max(abs(float(r["baseline_ok"])-float(r["mean_ok"])) for r in laws)
    put("**有效到期拍。** §8.1 中 RMS 用同一经验行的 (p, τ) 联合抽样，已同时匹配潜在误差方差和到期拍与成败的联合律。"
        f"全部 64 个路径方向层逐 k 精确核对一致。Mean 的成功概率质量与基线最大绝对差为 {max_gap:.6g}。"
        "因此 RMS 和到期拍匹配共用一列，不另设新的映射。仲裁后的实际执行分布不在匹配保证内。"
        "每个模式和臂只用自己的标准 e₀ 校准。供体按目标 Config 与重复号一对一，四个成对历史同步取同一完整供体场，不跨层或重复号循环。"
        "[参数、前后半窗差和到期概率](calibration_laws.csv)")
    put("## B　主环境粗网格")
    put("模式 I，全四臂，仅取预登记 e₀ 和 e₁。阶段 I 运行 0–31 拍，阶段 II 运行 0–127 拍。"
        "普通同状态分叉使用阶段 I 第 8 拍、阶段 II 独立核第 32 拍。两支此前历史逐拍相同，故全窗损失之差等于剩余窗损失之差。")
    put("### 阶段 II 独立核风险")
    main = pick(g, exp="B",stage="II",rho="0",branch="endo")
    put(table(["环境","臂","越界数 / 32","R_T","D","D 样本方差","MSE","年龄","lag"],
              [(r["env"],arm(r),f"{int(r['exit_sum'])} / 32",r["exit"],r["D"],r["D_var"],
                r["mse"],r["age"],r["lag"]) for r in main]))
    put(table(["环境","采样","风险差 C−P","配对方差","四项调整区间","差为零的配对数"],
              [(r["env"],r["sampling"],r["mean"],r["variance"],interval(r),r["zero"]) for r in h2]))
    put("两种采样的风险差点估计均未跨环境变号。e₁ 随机臂的中心、分区均全数越界，风险差方差为零。"
        "没有同一种采样的两侧区间分别越过 +0.05 和 −0.05。架构、采样主效应及交互均留在配对表中。")
    put("### 阶段 I 固定性状与阶段 II 遗传核")
    put("阶段 I 的 mm、mp、pm、pp 对应 (a,b) 的 (−,−)、(−,+)、(+,−)、(+,+)，第一位控制复制，第二位控制维护。"
        "从 (2,0) 侵入，每个环境、臂和重复共享同位置恢复 z₀ 的匹配轨迹。"
        "后代优势的描述读数为该创始谱系成功出生数除以其在位亲代拍数，再减匹配基线对应比率。"
        "另列出生数差、末拍数量与频率差和资源份额差。资源份额按该谱系占用的全窗在位槽拨款占比，条件于当前槽统一 q。")
    put(table(["端点","出生数差","每亲代拍出生率差","末拍数量差","频率差","资源份额差","H_C","H_C 格范围"],
              [lineage_row(d,entry) for entry in ("mm","mp","pm","pp")]))
    put("上表按 2 环境 × 4 臂等权描述，不扩大独立样本数。pm、pp 有较高出生率的支持迹象，mm、mp 的出生率差为负。"
        "功能损害存在零值或反向值，不能按单次谱系扩张定性。")
    b2 = pick(g, exp="B",stage="II",branch="endo")
    put("阶段 II 在最早实际改变性状的成功出生后、迁移前配对，仅把该创始者当次重置为 z₀。"
        f"共 {sum(r['n'] for r in b2)} 次候选搜索，未出现 {sum(r['first_change_absent'] for r in b2)} 次，"
        f"末拍空窗 {sum(r['first_change_final'] for r in b2)} 次。按下一功能截面起算 H_C。"
        "下表分开列每轨迹重抽性状、转移后的实际复制与总维护投入、竞争成功子代性状的皮尔逊相关系数均值。"
        "无变异或零方差的相关系数留空，有效轨迹数见组表。")
    put(table(["ρ","R_T","D","H_C","H_C 格范围","重抽相关","投入相关","出生相关"],
              [kernel_row(b2,d,rho) for rho in ("3/4","0","-3/4")]))
    put("每种核的 H_C 在不同格中均有正有负。相关方向限于指定抽样层，不把上述等权平均当作新的主比较。")
    put("## C　" + DEGENERATE)
    put("阶段 II、独立核、模式 I，L=16，N=64，总预算 300，q₀=4，h₀=4/5，A=32。"
        "256 条轨迹均在第 0 拍越界。下表仅核验这条边界并报告连续损失，不据此推断架构等效或反转。")
    put(table(["环境","臂","满足率","τ𝒱","R_T","D","D 样本方差","D/128"],
              [(r["env"],arm(r),r["f0"],0,r["exit"],r["D"],r["D_var"],r["loss"])
               for r in pick(g,exp="C")]))
    put("## 耗时与精度规划输入")
    put("六个并发工作进程上限，墙钟包含仿真、读出、逐拍落盘与供体和校准建表，不含后续汇总、复核及 Git。"
        "seconds 是一次 run 调用的秒数，含读出。B 的共享前缀、配对复制及初始化时间在 shared_seconds 只给自然支记一次。"
        "按路径分摊列把这部分计入作业总额再除以路径数。A 的分叉和通道建表用时另记在 jobs.csv 的 setup 中。该比率用于复算此设计的成本，不等于从新初态独立运行的速度。"
        "逐组用时、配对样本方差与 SE 仅供后续精度规划。没有据此扩充样本。")
    put(table(["层","阶段","路径数","run 均值 s","中位 s","run 方差 s²","含共享分摊 s"],
              [(r["exp"],r["stage"],r["n"],r["mean_s"],r["median_s"],r["var_s2"],
                r["allocated_mean_s"]) for r in pick(times,branch="all")]))
    put(f"并发作业耗时相加为 {sum(x['worker_wall'] for x in audit):.2f} 秒，不应和墙钟时间相加。"
        "[按分支耗时及方差](runtime.csv) · [按组统计](groups.csv) · [逐对差值](paired_differences.csv) · [组内协方差](covariance.csv)")
    put("## 证据边界与复核")
    put("**支持迹象**限于方向一致的读数，例如较高复制端点的亲代拍出生率。"
        "**零效应**仅指样本内差值为零，例如单包干预的保护序列和累计损失。"
        "**反向效应**指点估计与相应预期方向相反，例如模式 II 维护史的救援均值为负。"
        "**待确认、方差不足**适用于只有零差的重复，不据此推断总体等价。非零方差但区间跨零的比较仍未决。")
    put("所有文件首行为范围标识，读取 CSV 或 JSON 时跳过首行。"
        "[raw](raw/) 按任务保留目标和来源轨迹，rep 为配对键，run_id 与 [ticks](ticks/) 关联。"
        "表中 exact 依次为 D、loss、MSE、年龄、lag 的有理数。"
        "逐拍信号按 12 位有效数字显示，资源按精确的 1/4 RU 网格复核。"
        "向量按区域序号排列，以竖线分隔。发送列每项依次为上行 u 或下行 d 与区号、连续延迟、潜在到期拍差、丢失位。"
        "上行发于 n，下行发于 n+1/4，accepted 记录实际采纳的下行序号，−1 表示未采纳。"
        "第 0–4 拍预装采样，缺少上行记录即未发。按 [随机性登记](../../configs/w4_rng_event_registry.json) 和计划中的源层地址可复演。")
    put("机会指在位亲代拍数，尝试为生成候选次数，出生为成功匹配数。变异机会按启用变异核的成功出生计，重抽可能返回原型。"
        "年龄按拍计，未收到观测时按 n+1 编码。等待取所有异常区的受限等待总拍数除以异常区数，未异常不混入。"
        "响应必须是异常后决策、合法采纳且实际转移正额的动作。删失列为未响应区数 / 异常区数。"
        "组表同时给出等待的逐轨迹均值、未观测比例、恢复与删失、信号和治理分项。协方差分母取轨迹数，样本方差分母取轨迹数减一。")
    put("## 附表　逐组读出与资源")
    put("每行代表 32 条配对路径的组均值，异常区数和删失数为总数。费用单位 RU，按正式窗统计，预备段 4 RU 工单已单列。"
        "另有每区每拍决策和控制器维护各 1 RU。完整分项含迁移、废弃、期末承诺、分母、方差和耗时见组表。"
        "C 仅在退化对照节列示边界和连续损失，底账留作复核。")
    for exp, phase, mode in (("A","II","I"),("A","II","II"),("B","I","I"),("B","II","I")):
        subset = pick(g,exp=exp,stage=phase,mode=mode)
        put(f"### 实验 {exp} · 阶段 {phase} · 模式 {mode}")
        put(table(["组","R_T","D","MSE","年龄","等待","删失 / 异常","lag","机会","尝试","出生",
                   "变异机会","重抽","改变","run 秒","秒² 方差"],
                  [(name(r), r["exit"],r["D"],r["mse"],r["age"],r["pooled_wait"],
                    f"{r['censored_sum']:.0f} / {r['eligible_sum']:.0f}",r["lag"],
                    r["opportunities"],r["attempts"],r["births"],r["mutation_opportunities"],
                    r["mutations"],r["changed"],r["seconds"],r["seconds_var"]) for r in subset]))
        put(table(["组","任务","复制","设施维护","传感","通信","响应","决策","控制器维护","迁移","废弃"],
                  [(name(r), *(r[k] for k in COSTS)) for r in subset]))
    text = "\n\n".join(out)+"\n"
    check(all(term not in text for term in ("证实","证明原创","内生信息致盲成立")), "Claim boundary")
    return text


def bounds(items):
    return f"[{min(items):.6g}, {max(items):.6g}]"


def lineage_row(contrasts, entry):
    subset = pick(contrasts, exp="B", stage="I", contrast="H_C", entry=entry)
    def values(k):
        return [r["mean"] for r in pick(subset, metric=k)]
    return (entry, *(mean(values(k)) for k in
                     ("desc_births","desc_rate","desc_count","desc_share","desc_ru_share","D")),
            bounds(values("D")))


def kernel_row(b2, contrasts, rho):
    cells = pick(b2, rho=rho)
    h = [r["mean"] for r in pick(contrasts, stage="II", contrast="H_C", rho=rho, metric="D")]
    return (rho, mean(r["exit"] for r in cells), mean(r["D"] for r in cells), mean(h), bounds(h),
            *(mean(r[k] for r in cells if r[k] is not None) for k in
              ("corr_redraw", "corr_invest", "corr_born")))


def publish():
    plan, done = load("plan.json"), load("complete.json")
    check(plan["seal"] == SEAL and plan["spec"] == SPEC and not (OUT/"failure.txt").exists(),
          "Invalid simulation provenance")
    check(all(digest(ROOT/k) == v for k,v in plan["source_files"].items()), "Changed simulation")
    check(not (OUT/REPORT).exists(), "Already published")
    audit = verify(OUT)
    raw = [r for p in sorted((OUT/"raw").glob("*_paths.csv")) for r in read_table(p)]
    laws = [r for p in sorted((OUT/"raw").glob("*_laws.csv")) for r in read_table(p)]
    check(len(laws)==256 and all(r["baseline_ok"]==r["rms_ok"] and
                                 r["baseline_loss"]==r["rms_loss"] for r in laws), "Effective law")
    checks = pulse_path_checks(raw)
    times = timing(raw)
    targets = [r for r in raw if r["exp"] in ("A","B","C")]
    result = summarize(targets)
    check(all(r["n"] == 32 for r in result["groups"]), "Report sample size changed")
    article = report(result, done, times, audit, checks, laws)
    # Publication boundary: C contributes only the signed deterministic check,
    # continuous losses and resource/time accounting. Its full raw logs stay isolated.
    keep = set(Cell._fields) | {"label", "n", "exit", "exit_sum", "h0", "f0"}
    for r in result["groups"]:
        if r["exp"] == "C":
            for k in r:
                if k not in keep and k.split("_")[0] not in ("D","D1","D2","loss","seconds",*COSTS):
                    r[k] = None
    for name, rows in dict(**result, runtime=times, audit=audit,
                           calibration_laws=laws, packet_checks=checks).items():
        write_table(OUT/(name+".csv"), rows)
    with opened(OUT/REPORT) as f:
        f.write("\n" + article)
    manifest = []
    for f in sorted(OUT.rglob("*")):
        if f.is_file():
            with f.open("rb") as stream:
                check(stream.readline().decode().rstrip()==MARK, f"Marker missing {f}")
            manifest.append(dict(file=f.relative_to(OUT), bytes=f.stat().st_size, sha256=digest(f)))
    write_table(OUT/"manifest.csv", manifest)
    for f in OUT.rglob("*"):
        if f.is_file():
            f.chmod(0o444)
    for folder in sorted(OUT.rglob("*"), reverse=True):
        if folder.is_dir():
            folder.chmod(0o555)
    OUT.chmod(0o555)
    print("Sealed", len(manifest)+1, "files;", len(targets), "targets;", len(result["groups"]), "groups")
