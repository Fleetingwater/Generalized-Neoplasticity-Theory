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
        if c.dtype.kind in "iu" and not np.array_equal(
                np.diff(c),z["copies_duplicated"]-z["copies_removed"]+z["copy_residual"]):
            raise ArithmeticError("copy mismatch")
    return float(error)


def _verify_paths(folder, summary):
    root = folder/"paths"
    total, peak = 0, 0.0
    keys = set()
    with (root/"index.jsonl").open(encoding="utf8") as f:
        for i,line in enumerate(f,1):
            item = json.loads(line)
            key = tuple(sorted(item["address"].items()))
            if item["file"] != f"batch-{i:05d}.npz" or key in keys:
                raise ValueError("invalid batch index")
            keys.add(key)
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
                if metric+"_ci" in best:
                    intervals = [c[metric+"_ci"] for c in candidates.values()]
                    row[metric+"_lower"] = min(b[0] for b in intervals)
                    row[metric+"_upper"] = max(b[1] for b in intervals)
            for end in ("Y","R"):
                row[end+"_degenerate"] = sum(v[end+"_degenerate"] for v in candidates.values())
        yield row


def experiment_tables(folder, summary):
    if summary["submode"]!="full":
        raise ValueError("preflight is L2 only")
    _verify_paths(folder,summary)
    cells, groups = summary["q1"], summary["comparisons"]
    arms = [(k,r) for k,v in CFG["kernels"].items() if v["role"]!="diagnostic_only"
            for r in v.get("rho_K2",[None])] + [("true_two_type",None)]
    design = {(i,s) for i in CFG["initial"] for s in CFG["scenarios"]}
    if (len(cells)!=len(arms)*len(design) or len(groups)!=len(design)
            or {(g["init"],g["scenario"]) for g in groups}!=design
            or {(c["init"],c["scenario"],c["kernel"],c["rho"]) for c in cells}
            != {(i,s,k,r) for i,s in design for k,r in arms}):
        raise ValueError("incomplete experimental design")
    audit = []
    for c in cells:
        fit = c["fit"]
        good = sum(fit["converged"].values())
        total = len(fit["all_starts"])
        if total != 3*CFG["fit"]["n_starts"]:
            raise ValueError("missing start")
        audit.append(dict(init=c["init"],scenario=c["scenario"],arm=c["arm"],
                          starts=total,converged=good,failed_or_unconverged=total-good,
                          numeric_failures=sum(bool(r["failure"]) for r in fit["all_starts"]),
                          near=len(fit["near"]),reliable=fit["reliable"]))
    md = ("# Track C exploratory comparisons\n\n"
          f"Rechecked {summary['paths']} paths. Maximum resource residual {summary['max_residual']} RU.\n\n"
          "Q1 point estimates use the validation winner. Minima, maxima and outer limits cover every "
          "near solution. Endpoint decisions use conditional simultaneous bands across policies and "
          "solutions. A degenerate resample cannot certify a pass. See audit_units for fit counts.\n\n"
          "Q2 transports fixed choices. Q3 retrains independently. Positive delta_R favors the selected "
          "policy over CIS. Gaps compare it with the training-mean constant on independent test paths. "
          "The uncoupled diagnostic and ablations do not enter primary reversal decisions.\n")
    return {"SUMMARY.md":md, "audit_units.csv":table(audit),
            "key_metrics.csv":table([row for c in cells for row in _q1_metrics(c)]),
            "policy_metrics.csv":table([row for group in groups for row in group["rows"]])}, {}
