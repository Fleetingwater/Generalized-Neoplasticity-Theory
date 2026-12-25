"""One approved calibration pair or the entire registered exploration, never a partial grid."""
import json
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from types import SimpleNamespace

from .config import CFG
from .fitting import fit_registered
from .kernels import EXACT, UNCOUPLED
from .policies import policy_by_name
from .policy_trials import run_comparisons
from .prediction import score_holdouts
from .surrogate import Theta
from .trials import Recorder, arm_name


def _save(path, data):
    with path.open("x", encoding="utf8") as f:
        json.dump(data,f,ensure_ascii=False,allow_nan=False,indent=1)
        f.write("\n")


def _training(draw, names, count, split):
    rows, labels = [], []
    for name in names:
        batch = draw(name,split,count)
        for y,u in zip(batch.y,batch.u):
            # Restricted projections, no total, risk or microstate attached.
            rows.append(SimpleNamespace(y=y,u=u))
            labels.append(name)
    return rows,labels


def _support(training):
    histories = [tr.u for tr in training]
    return (any((u==0).any() for u in histories) and
            any((u>0).any() for u in histories) and
            any(((u[:-1]==0) & (u[1:]>0)).any() for u in histories))


def q1(draw, folder, scenario, init, kernel, rho, workers, calibrated=True):
    from .routing import targets
    if (scenario, kernel, rho) not in targets() or init != FIXED:
        raise PermissionError("Step B covers only new S1 targets")
    start = perf_counter()
    arm = arm_name(kernel,rho)
    budget = CFG["budget"]
    params = dict(init=init, scenario=scenario, kernel=kernel, rho=rho)

    def generate(name, split, count, theta=None, experiment="Q1_data"):
        return draw(**params,experiment=experiment,policy=policy_by_name(name),
                    label=name,split=split,count=count,theta=theta)

    def log(record):
        with (folder/"fits.jsonl").open("a",encoding="utf8") as f:
            print(json.dumps(dict(**params,**record),allow_nan=False),file=f)

    training = CFG["Q1"]["P_train"]
    train,names = _training(generate,training,budget["M_train"],"train")
    validation,val_names = _training(generate,training,budget["M_val"],"val")
    supported = _support(train)
    fit,near = fit_registered(train,validation,names=names,val_names=val_names,scenario=scenario,
                              init=init,arm=arm,workers=workers,save=log)
    # Nothing from the holdouts enters the optimizer, validation or policy selection.
    cells = {}
    for policy in CFG["Q1"]["P_test"]:
        cells[policy] = dict(
            iid_pred=generate(policy,"iid_pred",budget["M_pred"]),
            iid_test=generate(policy,"iid_test",budget["M_test"]),
            test=generate(policy,"test",budget["M_test"]),
            predictions={key:generate(policy,"pred",budget["M_pred"],theta,"Q1_pred:"+key)
                         for key,theta in near.items()})
    before_bootstrap = perf_counter()
    policies = score_holdouts(cells, scenario=scenario, init=init, source_arm=arm, calibrated=calibrated,
                               converged=fit["reliable"], supported=supported, step_b=True)
    for name, report in policies.items():
        report["decision"] = decision(report["Y_status"], report["R_status"])
        if kernel == UNCOUPLED:
            batch = cells[name]["test"]
            report["absolute_flux"] = float(batch.absolute_flux.mean())
            report["copy_residual"] = float(batch.copy_residual.mean())
    return dict(**params,arm=arm,fit=fit,supported=supported,policies=policies,
                family_size=len(near)*len(policies),
                seconds=perf_counter()-start,boot_seconds=perf_counter()-before_bootstrap)


ACTIVE = CFG["Q1"]["active_diag"]
FIXED = CFG["stage1"]["initial_law"]
STOP = "FAIL_OR_UNIDENTIFIED"


def decision(y, r):
    for flag in ("OPTIMIZATION_UNRELIABLE", "CALIBRATION_OR_FIT_FAILED", "UNSUPPORTED", "UNIDENTIFIED"):
        if flag in (y, r):
            return flag
    if y == r == "MISMATCH":
        return "BOTH_MISMATCH"
    if y == "MISMATCH":
        return "OBSERVATION_MISMATCH"
    if r == "MISMATCH":
        return "RISK_MISMATCH"
    return "PASS" if y == r == "PASS" else "IMPRECISE"


def check_starts(fit):
    cfg = CFG["fit"]
    ids = {f"p{d}-s{i}" for d in cfg["families"] for i in range(cfg["n_starts"])}
    rows, near = fit["all_starts"], fit["near"]
    if len(rows) != len(ids) or {r["id"] for r in rows} != ids:
        raise ValueError("incomplete registered start grid")
    accepted = {r["id"] for r in rows if r["converged"] and
                r["paired_delta_nll"] <= max(cfg["near_nll"], cfg["near_se"]*r["paired_SE"])}
    if (len(near) != len(accepted) or set(near) != accepted
            or (near and fit["selected"] != near[0])):
        raise ValueError("near set differs from the paired validation rule")
    return bool(near and fit["reliable"] and
                all(r["converged"] and not r["failure"] for r in rows))


def formal_gate(cells):
    """Only the two exact cells vote. Recompute the conjunction from each interval."""
    exact = [c for c in cells if c["kernel"] == EXACT]
    if len(exact) != 2 or {c["scenario"] for c in exact} != set(CFG["scenarios"]):
        return STOP, ["missing or duplicate exact scenario"]
    reasons = []
    for c in exact:
        label = c["scenario"]
        near = c["fit"]["near"]
        if not check_starts(c["fit"]):
            reasons.append(label + " incomplete convergence or empty near set")
        if not c["supported"] or c["init"] != FIXED or c["rho"] is not None:
            reasons.append(label + " unsupported design")
        if (set(c["policies"]) != set(CFG["Q1"]["P_test"]) or
                c["family_size"] != len(near)*len(CFG["Q1"]["P_test"])):
            reasons.append(label + " incomplete holdout family")
        for name, report in c["policies"].items():
            candidates = report["candidates"]
            if set(candidates) != set(near):
                reasons.append(f"{label} {name} missing candidate")
            for endpoint, interval, eps in (("Y", "L_Y_ci", CFG["Q1"]["eps_Y_floor"]),
                                             ("R", "abs_risk_ci", CFG["Q1"]["eps_R"])):
                status = report[endpoint + "_status"]
                failed = [key for key, row in candidates.items()
                          if row[endpoint + "_degenerate"] or not 0 <= row[interval][0] <= row[interval][1] <= eps]
                if failed or status != "PASS":
                    reasons.append(f"{label} {name} {endpoint} {status} " + ",".join(failed))
    return (STOP if reasons else "PASS"), reasons


def require_step_b(cells):
    verdict, _ = formal_gate(cells)
    if verdict != "PASS":
        raise PermissionError("Step B blocked by K0 formal gate")


def design(step):
    if step == "A":
        return [(s, EXACT, None) for s in CFG["scenarios"]] + [(ACTIVE["scenario"], ACTIVE["name"], None)]
    if step != "B":
        raise ValueError("unknown stage")
    return [(s, k, rho) for s in CFG["scenarios"] for k, spec in CFG["kernels"].items()
            if k != EXACT for rho in spec.get("rho_K2", [None])]


def _counts(draw, folder):
    return dict(folder=folder.name, paths=draw.paths, max_residual=draw.max_residual,
                batches=len(draw.addresses))


def _cell(root, number, condition, workers, gate_cells=None):
    scenario, kernel, rho = condition
    if condition not in design("A"):
        require_step_b(gate_cells or [])
    folder = root / f"cell-{number:02}"
    folder.mkdir()
    with Recorder(folder, workers, gate_cells=gate_cells) as draw:
        item = q1(draw, folder, scenario, FIXED, kernel, rho, workers)
        item.update(_counts(draw, folder))
    _save(folder/"cell.json", item)
    print("Completed", scenario, item["arm"], "converged", item["fit"]["converged"],
          "near", item["fit"]["near"], flush=True)
    return item


def _step_b(folder, result, workers):
    gate_cells = result["q1"][:3]
    require_step_b(gate_cells)
    for condition in design("B"):
        result["q1"].append(_cell(folder, len(result["q1"])+1, condition, workers, gate_cells))
    for i, scenario in enumerate(CFG["scenarios"], 1):
        path = folder / f"policy-{i:02}"
        path.mkdir()
        with Recorder(path, workers, gate_cells=gate_cells) as draw:
            rows = run_comparisons(draw, scenario, FIXED)
            if rows["paths"] != draw.paths:
                raise ValueError("policy path inventory mismatch")
            _save(path/"comparisons.json", rows)
            result["comparisons"].append(dict(scenario=scenario, init=FIXED, rows=rows["rows"],
                                              **_counts(draw, path)))
    result["step_b"] = "COMPLETE"


def run_experiment(folder, submode, workers):
    if submode != "full":
        raise ValueError("retired development stream, use the formal gate")
    from .ekf import native_library
    native_library()  # Initialize the verified external cache before starting threads.
    tasks = design("A")
    streams = min(workers, len(tasks))
    with ThreadPoolExecutor(max_workers=streams) as executor:
        jobs = [executor.submit(_cell, folder, i+1, task,
                                workers//streams + int(i < workers % streams))
                for i, task in enumerate(tasks)]
        cells = [job.result() for job in jobs]
    verdict, reasons = formal_gate(cells)
    result = dict(submode=submode, workers=workers, q1=cells, comparisons=[],
                  K0_FORMAL_GATE=verdict, gate_reasons=reasons, step_b="BLOCKED")
    _save(folder/"gate.json", dict(K0_FORMAL_GATE=verdict, reasons=reasons))
    print("K0_FORMAL_GATE", verdict, *reasons, sep="\n", flush=True)
    if verdict == "PASS":
        _step_b(folder, result, workers)
    all_units = cells + result["comparisons"]
    result.update(paths=sum(c["paths"] for c in all_units),
                  batches=sum(c["batches"] for c in all_units),
                  max_residual=max(c["max_residual"] for c in all_units))
    return result
