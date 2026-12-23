"""One approved calibration pair or the entire registered exploration, never a partial grid."""
import json
from statistics import mean
from time import perf_counter
from types import SimpleNamespace

from .config import CFG
from .fitting import fit_registered
from .kernels import EXACT, MENDELIAN
from .policies import policy_by_name
from .policy_trials import run_comparisons, tune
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
    start = perf_counter()
    arm = arm_name(kernel,rho)
    budget = CFG["budget"]
    truth = Theta.true_two_type(init) if kernel=="true_two_type" else None
    params = dict(init=init, scenario=scenario, kernel=kernel, rho=rho)

    def generate(name, split, count, theta=truth, experiment="Q1_data"):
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
                               converged=fit["reliable"], supported=supported)
    return dict(**params,arm=arm,fit=fit,supported=supported,policies=policies,
                seconds=perf_counter()-start,boot_seconds=perf_counter()-before_bootstrap)


def planning(preflight, search_seconds, recorder):
    # Serial across source arms, same number of parallel starts as the measured fit.
    # A measured Q3 grid includes training and validation, never a policy verdict.
    conditions=len(CFG["initial"])*len(CFG["scenarios"])
    arms = sum(len(v.get("rho_K2",[None])) for v in CFG["kernels"].values()
               if v["role"] not in ("positive_calibration","diagnostic_only"))
    cells = conditions*(arms+2)
    budget=CFG["budget"]
    grids=conditions*(1+arms)
    per_path=search_seconds/((budget["M_train"]+budget["M_val"])*preflight["timing_grid_size"])
    # Q3 tests all unique candidates and non-CIS training-mean constants.
    # Q2 reuses its reference selections, with CIS plus up to two policy/constant pairs.
    tested_q3=arms*(2*preflight["timing_grid_size"]-1)
    n_test=budget["M_test"]
    q23=[conditions*(tested_q3+(arms+1)*n)*n_test for n in (3,5)]
    q1_times=[row["seconds"] for row in preflight["q1"]]
    nominal_q1=mean(q1_times)*cells
    return dict(full_q1_cells=cells, full_q23_searches=grids,
                grid_seconds=search_seconds,first_trajectory_seconds=recorder.first_path_seconds,
                mean_simulation_seconds=recorder.simulation_seconds/recorder.paths,
                grid_seconds_per_path_including_io=per_path,
                q1_minutes=nominal_q1/60,q23_search_minutes=grids*search_seconds/60,
                q23_test_path_range=q23,q23_test_minutes=[v*per_path/60 for v in q23],
                nominal_total_minutes=(nominal_q1+grids*search_seconds+mean(q23)*per_path)/60,
                scenario_extrapolation_minutes=[
                    (t*cells+grids*search_seconds+v*per_path)/60
                    for t,v in zip((min(q1_times),max(q1_times)),q23)],
                assumptions="Observed conditional times, not bounds. Serial cells and grids; same fit "
                            "workers. Assumes comparable convergence and near-set sizes. Q2/Q3 contrast "
                            "bootstrap, final hashing, distillation and sleep not included.")


def run_experiment(folder, submode, workers):
    if submode not in ("preflight_calib","full"):
        raise ValueError("explicit preflight_calib or full required")
    preliminary = submode == "preflight_calib"
    draw = Recorder(folder)
    result = dict(submode=submode,workers=workers,q1=[],comparisons=[])
    if preliminary:
        scenario=next(iter(CFG["scenarios"]))
        start=perf_counter()
        search=tune(draw,scenario,"init_fixed_det",MENDELIAN,None)
        elapsed=perf_counter()-start
        _save(folder/"timing_only.json",search)
        result.update(timing_grid_size=len(search["grid"]),timing_grid_seconds=elapsed,
                      timing_grid_paths=draw.paths)
        print("Timing only:",len(search["grid"]),"candidate grid",draw.paths,
              "paths in",elapsed,"s",flush=True)

    def evaluate(scenario, init, kernel, rho=None, calibrated=True):
        item=q1(draw,folder,scenario,init,kernel,rho,workers,calibrated)
        result["q1"].append(item)
        _save(folder/f"q1-{len(result['q1']):03}.json",item)
        print("Completed Q1",init,scenario,item["arm"],"fit s",item["fit"]["fit_seconds"],
              "near",len(item["fit"]["near"]),flush=True)
        return item

    for init in (["init_fixed_det"] if preliminary else CFG["initial"]):
        for scenario in CFG["scenarios"]:
            exact=evaluate(scenario,init,EXACT)
            if preliminary:
                continue
            truth=evaluate(scenario,init,"true_two_type")
            ok = {p:{end:all(row["policies"][p][end+"_status"]=="PASS"
                              for row in (exact,truth)) for end in ("Y","R")}
                  for p in CFG["Q1"]["P_test"]}
            for kernel, opts in CFG["kernels"].items():
                if opts["role"] in ("positive_calibration","diagnostic_only"):
                    continue
                for rho in opts.get("rho_K2",[None]):
                    evaluate(scenario,init,kernel,rho,ok)
            comparisons = run_comparisons(draw, scenario,init)
            _save(folder/f"policy-{len(result['comparisons']):02}.json", comparisons)
            result["comparisons"].append(dict(scenario=scenario,init=init,
                                              rows=comparisons["rows"],paths=comparisons["paths"]))
    if preliminary:
        result["planning"]=planning(result,elapsed,draw)
    result.update(paths=draw.paths,max_residual=draw.max_residual,batches=len(draw.addresses))
    return result
