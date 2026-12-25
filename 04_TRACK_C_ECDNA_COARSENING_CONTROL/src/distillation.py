"""Recheck L2 accounting before projecting into compact public tables."""
import csv
import io
import json

import numpy as np

from .config import CFG, P
from .shibata import EXPECTED, FILENAME, SHA256


def table(rows):
    columns = list(dict.fromkeys(k for r in rows for k in r))
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


def w2_tables(summary):
    expected = sum(row[0] for row in EXPECTED.values())
    if summary["sha256"] != SHA256 or summary["records"] != expected:
        raise ValueError("wrong input source or pair count")
    rows = [dict(sheet="pooled",**r) for r in summary["aggregate"]] + summary["by_sheet"]
    audit = []
    for row in rows:
        sheet = row["sheet"]
        total = expected if sheet == "pooled" else EXPECTED[sheet][0]
        if not 0 <= row["n"] <= total or (row["assumption"]=="visible" and row["n"]!=total):
            raise ValueError("incorrect retention counts")
        audit.append(dict(sheet=sheet,screen=row["assumption"],input=total,
                          included=row["n"],excluded=total-row["n"]))
    md = ["# W2 conditional sensitivity", "",
          f"{expected} pairs in {summary['folders']} sheet-folders and {summary['images']} nested images.",
          f"rho_asym = {summary['rho_asym']}. rho_K2 = {summary['rho_K2']}.",
          f"Pooled visible rho_mom = {summary['rho_mom']}.",
          f"Conditional sensitivity envelope = {summary['conditional_envelope']}.",
          f"Frozen scenarios = {summary['frozen_range']}. Position = {summary['position']}.",
          "", *summary["notes"], "", "## Screens", ""]
    md.extend(f"- {k} = {v}" for k,v in summary["assumptions"].items())
    return {"SUMMARY.md":"\n\n".join(md)+"\n", "audit_units.csv":table(audit),
            "key_metrics.csv":table(rows)}, {FILENAME:SHA256}


def _effective(a, b):
    return np.allclose(a, b, rtol=1e-12, atol=1e-11)


def _verify_batch(path, count):
    with np.load(path,allow_pickle=False) as z:
        n, u, c = z["n"], z["u"], z["total_copies"]
        grid = np.arange(0,P["T"],P["delta_obs"])
        if (n.shape != (count,P["T"]+1) or u.shape != (count,P["T"])
                or z["y"].shape != (count,len(grid)) or not np.array_equal(z["obs_ticks"],grid)
                or not np.all(n[:,0]==P["N0"]) or not np.all((u>=0)&(u<=P["u_max"]))):
            raise ValueError("incomplete path")
        costs = np.stack([z[k] for k in ("E_maint","E_rep","B_unused")])
        error = np.max(np.abs(costs.sum(axis=0)-P["B"]))
        exits = n>P["N_fail"]
        if (not error < P["ledger_atol"] or costs.min()<0 or
                not np.array_equal(np.diff(n),z["divisions"]-z["deaths"]) or
                not np.array_equal(exits.any(axis=1),z["R_T"]) or
                not np.array_equal(np.where(exits.any(1),exits.argmax(1),-1),z["tau_exit"]) or
                not np.allclose(n.mean(1)/P["N_fail"],z["D_T"],rtol=0,atol=1e-12) or
                not np.allclose(u.sum(1),z["E_T"],rtol=0,atol=1e-12)):
            raise ArithmeticError("ledger or endpoint mismatch")
        delta = z["copies_duplicated"]-z["copies_removed"]+z["copy_residual"]
        check = np.array_equal if c.dtype.kind in "iu" else _effective
        if not check(np.diff(c),delta):
            raise ArithmeticError("copy mismatch")
    return float(error)


def _verify_paths(folder, summary, seen):
    root = folder/"paths"
    total, peak = 0, 0.0
    keys = set()
    with (root/"index.jsonl").open(encoding="utf8") as f:
        for i,line in enumerate(f,1):
            item = json.loads(line)
            key = tuple(sorted(item["address"].items()))
            if item["file"] != f"batch-{i:05d}.npz" or key in keys:
                raise ValueError("invalid batch index")
            if key in seen:
                raise ValueError("address reused across experimental units")
            keys.add(key)
            seen.add(key)
            count = item["count"]
            split = item["address"]["split"].removeprefix("iid_")
            if count != CFG["budget"]["M_"+split]:
                raise ValueError("sample budget mismatch")
            error = _verify_batch(root/item["file"],count)
            if error != item["max_residual"]:
                raise ArithmeticError("ledger summary mismatch")
            peak, total = max(peak,error), total+count
    if total != summary["paths"] or len(keys)!=summary["batches"] or peak!=summary["max_residual"]:
        raise ValueError("incomplete path inventory")


def _q1_metrics(cell):
    fit = cell["fit"]
    if set(cell["policies"]) != set(CFG["Q1"]["P_test"]):
        raise ValueError("missing policy")
    for name,report in cell["policies"].items():
        candidates = report["candidates"]
        if set(candidates) != set(fit["near"]):
            raise ValueError("missing near solution")
        row = dict(init=cell["init"], scenario=cell["scenario"], arm=cell["arm"], policy=name,
                   selected=fit.get("selected"),near=len(candidates),supported=cell["supported"],
                   **{k:v for k,v in report.items() if k!="candidates"})
        if candidates:
            best = candidates[fit["selected"]]
            for metric in ("L_Y","abs_risk_diff","adjacent_cdf_sup"):
                row[metric] = best[metric]
                values = [c[metric] for c in candidates.values()]
                row[metric+"_min"],row[metric+"_max"] = min(values),max(values)
                band = "abs_risk_ci" if metric=="abs_risk_diff" else metric+"_ci"
                if band in best:
                    intervals = [c[band] for c in candidates.values()]
                    row[metric+"_lower"] = min(b[0] for b in intervals)
                    row[metric+"_upper"] = max(b[1] for b in intervals)
            for end in ("Y","R"):
                row[end+"_degenerate"] = sum(v[end+"_degenerate"] for v in candidates.values())
        yield row


def _verify_experiment(folder, summary):
    from .exploration import FIXED, check_starts, design, formal_gate
    cells, groups = summary["q1"], summary["comparisons"]
    gate, reasons = formal_gate(cells)
    passed = gate == "PASS"
    expected = design("A") + (design("B") if passed else [])
    if (gate != summary["K0_FORMAL_GATE"] or reasons != summary["gate_reasons"]
            or summary["step_b"] != ("COMPLETE" if passed else "BLOCKED")
            or [(c["scenario"], c["kernel"], c["rho"]) for c in cells] != expected
            or [c["scenario"] for c in groups] != (list(CFG["scenarios"]) if passed else [])):
        raise ValueError("gate or registered design mismatch")
    seen = set()
    for prefix, units in (("cell", cells), ("policy", groups)):
        for number, c in enumerate(units, 1):
            if c["init"] != FIXED or c["folder"] != f"{prefix}-{number:02}":
                raise ValueError("wrong initial law or unit folder")
            root = folder/c["folder"]
            if prefix == "cell":
                check_starts(c["fit"])
                if c != json.loads((root/"cell.json").read_bytes()):
                    raise ValueError("cell summary mismatch")
                n = len(c["fit"]["near"])
                if c["family_size"] != 3*n or c["batches"] != 6+3*(3+n):
                    raise ValueError("incomplete Q1 sample")
            else:
                detail = json.loads((root/"comparisons.json").read_bytes())
                if c["rows"] != detail["rows"] or c["paths"] != detail["paths"]:
                    raise ValueError("policy summary mismatch")
            _verify_paths(root, c, seen)
    units = cells+groups
    if (len(seen) != summary["batches"] or summary["paths"] != sum(c["paths"] for c in units)
            or summary["max_residual"] != max(c["max_residual"] for c in units)):
        raise ValueError("incorrect aggregate inventory")


def _candidate_rows(c):
    for name, report in c["policies"].items():
        for key, row in report["candidates"].items():
            yield dict(scenario=c["scenario"], arm=c["arm"], policy=name, candidate_id=key,
                       R_T_true=report["R_T_true"], R_T_surr=row["R_T_surr"],
                       L_Y=row["L_Y"], Y_low=row["L_Y_ci"][0], Y_high=row["L_Y_ci"][1],
                       signed_risk_diff=row["signed_risk_diff"], absolute=row["abs_risk_diff"],
                       R_low=row["abs_risk_ci"][0], R_high=row["abs_risk_ci"][1],
                       adjacent_cdf_sup=row["adjacent_cdf_sup"],
                       Y_degenerate=row["Y_degenerate"], R_degenerate=row["R_degenerate"],
                       Y_status=row["Y_status"], R_status=row["R_status"])


def experiment_tables(folder, summary):
    if summary["submode"] != "full":
        raise ValueError("preflight is L2 only")
    _verify_experiment(folder,summary)
    cells, groups = summary["q1"], summary["comparisons"]
    audit, candidates, starts = [], [], []
    gate = summary["K0_FORMAL_GATE"]
    md = ["# Track C · WC11 条件探索", "", f"**K0_FORMAL_GATE = {gate}** · Step B {summary['step_b']}",
          "", "原风险带筛查 FAIL。一次性探索例外 APPROVED。固定初态，结论限于已选择的工作点。",
          f"已复核 {summary['paths']:,} 条轨迹、{summary['batches']} 个批次，最大资源残差 {summary['max_residual']:.12g} RU。",
          "每政策训练 200 条、独立验证 400 条。每个留出政策独立测试 2000 条，每个入集起点预测 2000 条。",
          "每格两端点分别按实际入集数 × 3 做一万次整轨迹重抽。区间条件于训练和验证，未计入重新拟合与选点。",
          "K0 两项同时上界限为 0.030 和 0.080。活跃真二态为独立诊断，不参与准入。",
          "", "|情景|源臂|收敛|触边|入集|每端点比较数|最差观测上界|最差风险上界|",
          "|---|---|---:|---:|---:|---:|---:|---:|"]
    for c in cells:
        fit = c["fit"]
        good = sum(fit["converged"].values())
        boundary = sum(bool(r["boundary"]) for r in fit["all_starts"])
        audit.append(dict(init=c["init"], scenario=c["scenario"], arm=c["arm"],
                          starts=len(fit["all_starts"]), converged=good, boundary=boundary,
                          failed_or_unconverged=36-good, exhausted=sum(r["exhausted"] for r in fit["all_starts"]),
                          numeric_failures=sum(bool(r["failure"]) and not r["exhausted"] for r in fit["all_starts"]),
                          near=len(fit["near"]), near_ids=" ".join(fit["near"]), reliable=fit["reliable"],
                          family_size=c["family_size"], paths=c["paths"], seconds=c["seconds"],
                          truth_validation_nll=fit.get("truth_validation_nll")))
        for r in fit["all_starts"]:
            starts.append(dict(scenario=c["scenario"], arm=c["arm"], candidate_id=r["id"],
                               boundary_fields=" ".join(r["boundary_fields"]),
                               **{k:r[k] for k in ("converged","failure","exhausted","train_nll",
                                                   "validation_nll","paired_delta_nll","paired_SE","near",
                                                   "evaluations","backend")}))
        rows = list(_candidate_rows(c))
        candidates.extend(rows)
        y, r = [f"{max(x[k] for x in rows):.6f}" if rows else "NA" for k in ("Y_high","R_high")]
        md.append(f"|{c['scenario'][:2]}|{c['arm']}|{good}/36|{boundary}|{len(fit['near'])}|"
                  f"{c['family_size']}|{y}|{r}|")
    if groups:
        md.extend(["", "## 固定迁移与独立调优", "",
                   "Q2 冻结迁移，Q3 逐核独立调优。Δ 为 CIS 减所选政策的风险。另列训练冻结的等暴露对照。",
                   "按同一情景、问题、比较族及端点给出条件同时区间。测试集的嵌套反向不触发重选。",
                   "非守恒诊断和消融臂单列，不能替代主反转判据。详见 [政策表](policy_metrics.csv)。"])
    else:
        md.extend(["", "## 停机依据", "", *["- "+r for r in summary["gate_reasons"]],
                   "", "止于算法校准。未运行后续核、Q2/Q3 或正式 W2。当前结果不足以判定整个二态模型类的表达能力。"])
    md.extend(["", "[起点与入集](audit_units.csv) · [逐起点拟合](starts.csv) · [留出政策](key_metrics.csv)",
               "", "留出表点估计为验证第一名，范围覆盖完整近等优集。逐候选区间与退化标志按起点保留。",
               "拟合目标为因果矩/EKF 近似预测 NLL。触边、未收敛、精度不足与不可辨分别记录。"])
    out = {"SUMMARY.md":"\n".join(md)+"\n", "audit_units.csv":table(audit),
           "key_metrics.csv":table([r for c in cells for r in _q1_metrics(c)]),
           "starts.csv":table(starts)}
    if candidates:
        for i in range(0, len(candidates), 400):
            name = "candidates.csv" if len(candidates)<=400 else f"candidates_{1+i//400}.csv"
            out[name] = table(candidates[i:i+400])
    if groups:
        out["policy_metrics.csv"] = table([row for group in groups for row in group["rows"]])
    return out, {}
