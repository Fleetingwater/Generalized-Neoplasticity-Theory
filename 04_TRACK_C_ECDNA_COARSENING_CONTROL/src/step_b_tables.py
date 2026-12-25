"""Reconcile the independent modules and retain failures and complete candidate panels."""
import json
from itertools import product

from .config import CFG, P
from .distillation import _candidate_rows, _verify_paths, table, w2_tables
from .kernels import EXACT, MENDELIAN
from .policy_trials import FORCED, NESTED, select_grid
from .routing import INIT, S0_STOP, S1, arms, historical, targets, verify_step_a
from .shibata import UNKNOWN


def _read(root, name):
    return json.loads((root/name).read_bytes())


def _check_policies(folder, item):
    detail = _read(folder,"comparisons.json")
    if item["rows"] != detail["rows"] or item["paths"] != detail["paths"]:
        raise ValueError("policy report mismatch")
    design = set(product(("Q2", "Q3"), arms(), (FORCED,NESTED)))
    actual = {(r["question"],(r["kernel"],r["rho"]),r["family"]) for r in item["rows"]}
    if design != actual or len(item["rows"]) != len(design):
        raise ValueError("missing policy comparison")
    searches = {}
    for search in detail["searches"]:
        grid = search["grid"]
        if select_grid(grid) != search["selected"] or len(grid) != 31:
            raise ValueError("policy freeze mismatch")
        searches[search["experiment"], search["kernel"], search["rho"]] = search
    if len(searches) != 9 or len(detail["tests"]) != 16:
        raise ValueError("wrong search budget")
    for r in item["rows"]:
        sel = (searches["Q2", MENDELIAN, None] if r["question"] == "Q2"
               else searches["Q3", r["kernel"], r["rho"]])
        frozen = next(p for p in sel["grid"] if p["policy"] == r["policy"])
        if (r["policy"] != sel["selected"][r["family"]] or
                r["u_const"] != frozen["u_const"] or
                abs(r["u_const"] - frozen["train"]["E_T"]/P["T"]) > 1e-12 or
                r["nested_validation_ok"] is False or
                r["family"] == FORCED and r["cis_selected"] or
                abs(r["CIS_R_T"] - r["R_T"] - r["delta_R"]) > 1e-12):
            raise ValueError("selection, exposure, nesting or risk discrepancy")


def verify(folder, summary):
    from .exploration import check_starts
    groups, cells = summary["comparisons"], summary["q1"]
    if (summary["step_a"] != verify_step_a() or summary["S0_Q1"] != S0_STOP or
            [g["scenario"] for g in groups] != list(CFG["scenarios"]) or
            [(c["scenario"],c["kernel"],c["rho"]) for c in cells] != targets()):
        raise ValueError("wrong approval or coverage")
    seen = set()
    for prefix, units in (("policy", groups), ("target", cells)):
        for i, u in enumerate(units,1):
            path = folder/f"{prefix}-{i:02}"
            if u["folder"] != path.name or u["init"] != INIT:
                raise ValueError("unit metadata mismatch")
            if prefix == "policy":
                _check_policies(path,u)
            else:
                fit = u["fit"]
                reliable = check_starts(fit)
                near = set(fit["near"])
                if (u != _read(path,"cell.json") or reliable != (u["optimization"]=="RELIABLE")
                        or u["family_size"] != 3*len(near) or u["batches"] != 15+3*len(near)
                        or set(u["policies"]) != set(CFG["Q1"]["P_test"])
                        or any(set(p["candidates"]) != near or p["eps_Y"] != .03 or
                               p["eps_R"] != .08 for p in u["policies"].values())):
                    raise ValueError("incomplete Q1 score family")
            _verify_paths(path,u,seen)
    units = groups+cells
    if (summary["paths"] != sum(u["paths"] for u in units)
            or summary["batches"] != len(seen)
            or summary["max_residual"] != max(u["max_residual"] for u in units)):
        raise ArithmeticError("aggregate ledger mismatch")


def _policy_md(rows, question):
    primary = [r for r in rows if r["role"]=="primary" and
               (question=="Q2" or r["family"]==FORCED)]
    hits = sum(r["verdict"]=="REVERSAL" for r in primary)
    lines = [f"## {question} · " + ("固定迁移" if question=="Q2" else "独立搜索"),
             "", f"主比较 {len(primary)} 项，满足双向反转 {hits} 项。F 为强制停药类，N 为含 CIS 的嵌套类。"
             "按高阈值、低阈值、是否强制停药列出政策。Δ 为 CIS 风险减所选政策风险。", "",
             "|情景|核|类|政策|CIS 风险|所选风险|Δ [95% 同时区间]|恒定剂量|恒定风险|",
             "|---|---|---|---|---:|---:|---:|---:|---:|"]
    for r in rows:
        name = r["kernel"] + (f" {r['rho']}" if r["rho"] is not None else "")
        cls = "F" if r["family"] == FORCED else "N"
        lines.append(f"|{r['scenario'][:2]}|{name}|{cls}|{r['policy']}|{r['CIS_R_T']:.4f}|"
                     f"{r['R_T']:.4f}|{r['delta_R']:+.4f} [{r['lo']:+.4f}, {r['hi']:+.4f}]|"
                     f"{r['u_const']:.5f}|{r['const_R_T']:.4f}|")
    if question=="Q3":
        nested = [r for r in rows if r["family"]==NESTED]
        lines.extend(["", f"验证集嵌套检查 {sum(r['nested_validation_ok'] for r in nested)}/{len(nested)} 通过，"
                      f"其中 {sum(r['cis_selected'] for r in nested)} 项选中 CIS。"
                      f"独立测试中 {sum(not r['nested_test_ok'] for r in nested)} 项风险高于 CIS，保留原选择。"])
    return lines + [""]


def _collapsed(values):
    labels = set(values)
    if not labels:
        return "NO_CANDIDATE"
    if {"PASS","MISMATCH"} <= labels:
        return "UNIDENTIFIED"
    return labels.pop() if len(labels)==1 else "IMPRECISE"


def _envelope(rows, prefix, point):
    if not rows:
        return "NA"
    lo,hi = min(float(r[prefix+"_low"]) for r in rows),max(float(r[prefix+"_high"]) for r in rows)
    vals = [float(r[point]) for r in rows]
    return f"{min(vals):.5f}–{max(vals):.5f} [{lo:.5f}, {hi:.5f}]"


def _q1_tables(cells):
    active = CFG["Q1"]["active_diag"]["name"]
    old = historical("candidates.csv")
    audit = historical("audit_units.csv")
    refs = [(r, [v for v in old if v["arm"]==r["arm"] and v["scenario"]==S1])
            for r in audit if r["scenario"]==S1 and r["arm"] in (EXACT,active)]
    output = [dict(scenario="S0_ZeroCopyCost",arm="ALL",status=S0_STOP)]
    starts = []
    lines = ["## Q1 · 仅 S1", "",
             f"S0 保留 {S0_STOP}。前两行来自 Step A，活跃诊断仅并列描述。"
             "各区间为完整入集解与三政策的同时区间外包络。政策顺序为 Tight、Wide、Low。"
             "若优化未决，候选判定仅供描述。", "",
             "|核|收敛|入集|观测点范围 [区间]|风险绝对误差点范围 [区间]|观测与风险通过项|状态|",
             "|---|---:|---:|---|---|---|---|"]
    for c in cells:
        fit = c["fit"]
        for r in fit["all_starts"]:
            starts.append(dict(scenario=S1,arm=c["arm"],optimization=c["optimization"],
                               converged_count=sum(fit["converged"].values()),near_count=len(fit["near"]),
                               family_size=c["family_size"],candidate_id=r["id"],
                               boundary_fields=" ".join(r["boundary_fields"]),
                               **{k:r[k] for k in ("converged","failure","exhausted","train_nll",
                                                   "validation_nll","paired_delta_nll","paired_SE",
                                                   "near","evaluations","backend")}))
    for unit, rows in refs + [(c, list(_candidate_rows(c))) for c in cells]:
        ref = "fit" not in unit
        source = "Step A" if ref else "Step B"
        good = int(unit["converged"]) if ref else sum(unit["fit"]["converged"].values())
        near = int(unit["near"]) if ref else len(unit["fit"]["near"])
        quality = ("REFERENCE_ONLY" if ref else unit["optimization"])
        if not ref and not unit["supported"]:
            quality = "UNSUPPORTED"
        flags = []
        for policy in CFG["Q1"]["P_test"]:
            group = [r for r in rows if r["policy"]==policy]
            yr = [_collapsed(r[k+"_status"] for r in group) for k in ("Y","R")]
            flags.append("/".join(yr))
            extra = {} if ref else {k:unit["policies"][policy].get(k)
                                    for k in ("L_Y_iid_baseline","absolute_flux","copy_residual")}
            if not group:
                group = [dict(scenario=S1,arm=unit["arm"],policy=policy)]
            for r in group:
                output.append(dict(**r,source=source,status=quality,converged=good,near=near,
                                   family_size=3*near,policy_Y=yr[0],policy_R=yr[1],
                                   eps_Y=.03,eps_R=.08,**extra))
        counts = " / ".join(f"{sum(r[k+'_status']=='PASS' for r in rows)}/{len(rows)}"
                            for k in ("Y","R"))
        lines.append(f"|{unit['arm']}|{good}/36|{near}|{_envelope(rows,'Y','L_Y')}|"
                     f"{_envelope(rows,'R','absolute')}|{counts}|{quality}|")
        lines.append(f"|↳ 政策分项||||||{' · '.join(flags)}|")
    return table(output),table(starts),lines


def tables(folder, summary, w2):
    verify(folder,summary)
    wout, inputs = w2_tables(w2)
    if w2["rho_K2"] != UNKNOWN or w2["rho_asym"] != UNKNOWN:
        raise ValueError("W2 identification boundary")
    q1, starts, description = _q1_tables(summary["q1"])
    lines = ["# Track C · Stage-1 Step B 解耦探索", "",
             "探索性结果。保留 [Step A](../stage1_explore/SUMMARY.md) 的原全局停机。"
             "根据 2026-12-25 审计，在看到校准结果后收窄 Q1 范围。S0、S1 的政策比较完全独立于 EKF。",
             f"共核验 {summary['paths']:,} 条新轨迹，最大逐拍资源残差 {summary['max_residual']:.12g} RU。"
             "独立训练、验证、测试分别为 200、400、2000 条。每个入集解每政策预测 2000 条。"
             "95% 同时带用 10,000 次整轨迹重抽，条件于训练、验证和冻结选择。", "",
             "在原主比较族内，同约束可行且 Mendelian 下界高于 0.08、目标上界低于 −0.08 才计反转。"
             "两项 K2 情景分列。K3、K4 为消融，附与基线的描述性同时带。"
             "Exact 与 Uncoupled 分列，均不计入主族。零差或区间跨零不支持等效。",
             "完整 D、E、训练冻结的暴露对照、资源残差与非守恒净源汇及绝对通量见"
             "[Q2 表](q2_migration.csv)和 [Q3 表](q3_fair_search.csv)。", ""]
    out = {"q1_s1_metrics.csv":q1, "q1_s1_starts_summary.csv":starts,
           "w2_shibata_summary.csv":wout["key_metrics.csv"]}
    for question, name in (("Q2","q2_migration.csv"), ("Q3","q3_fair_search.csv")):
        rows = [r for g in summary["comparisons"] for r in g["rows"] if r["question"]==question]
        out[name] = table(rows)
        lines.extend(_policy_md(rows, question))
    lines.extend(description)
    lines.extend(["", "分项按观测 / 风险分别给出。有效区间上界不超过容差为 PASS，"
                  "下界严格超过为 MISMATCH，其余为 IMPRECISE。入集解通过与失配并存记 UNIDENTIFIED。"
                  "观测容差 0.030、风险容差 0.080。诊断不设新阈值，不扣除误差。"
                  "结论限于指定工作点、有限搜索及实际预测流程，不能排除整个二态类或单独归因于粗化。",
                  "[全部候选](q1_s1_metrics.csv) · [逐起点记录](q1_s1_starts_summary.csv)", "",
                  "## W2 · Shibata 2026", "",
                  f"MOESM13 的 {w2['records']} 对记录分属 {w2['folders']} 个表内文件夹和 {w2['images']} 个嵌套图像。"
                  f"可见数据 rho_mom = {w2['rho_mom']:.6f}，条件 rho_K2 投影包络为 {w2['conditional_envelope']}。"
                  f"rho_asym 与 rho_K2 保持 {UNKNOWN}。"
                  "包络允许内部空隙，不具备置信区间含义。混合干预与对照不能用于标定 K2 或成本。",
                  "", "|筛选假设|保留对数|rho_mom|条件 rho_K2|", "|---|---:|---:|---:|"])
    for record in w2["aggregate"]:
        lines.append(f"|{record['assumption']}|{record['n']}|{record['rho_mom']}|{record['rho_K2_conditional']}|")
    lines.extend(["", "[各工作表与条件摘要](w2_shibata_summary.csv) · [复现清单](repro_manifest.json)"])
    out["SUMMARY.md"] = "\n".join(lines)+"\n"
    return out, inputs
