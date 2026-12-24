"""Deterministic parallelism across F3 starts. Data supplied here contain Y,u only."""
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict
from functools import lru_cache
import math
import multiprocessing
from time import perf_counter

import numpy as np

from .config import CFG, make_rng
from .particle import Panel
from .surrogate import FIT, FitResult, Theta, TrainingLikelihood, _search, theta_near

FAMILIES = (5, 7, 13)


def ident(fit):
    return f"p{fit.theta.n_params}-s{fit.start}"


def _job(dim, start, scenario, init, arm, train, validation, names, val_names):
    begin = perf_counter()
    panel = Panel(train, names, scenario, init, arm, "train")
    valid = Panel(validation, val_names, scenario, init, arm, "val")
    anchor = Theta.exact(init)
    if start:
        generator = make_rng(experiment=f"Q1_fit:{init}",scenario=scenario,
                             kernel=f"{arm}:{dim}",policy="pooled",split="train",traj_idx=start)
        x = generator.random(dim)
    else:
        x = np.zeros(dim)
        x[:2] = np.asarray(anchor.loads)/FIT["z_max"]
        x[2] = anchor.r_fraction

    likelihood = TrainingLikelihood(panel, names)

    @lru_cache(maxsize=None)
    def objective(theta):
        return likelihood(theta)

    # The same unit-cube poll and stopping rule as the scalar reference implementation.
    try:
        theta, training, converged = _search(x, objective)
        losses = tuple(map(float, valid(theta)))
        if not all(map(math.isfinite, (training, *losses))):
            raise ArithmeticError("nonfinite likelihood")
    except ArithmeticError as exc:
        return None, dict(seconds=perf_counter()-begin, failure=type(exc).__name__,
                          distinct_training_evaluations=objective.cache_info().misses)
    result = FitResult(theta, bool(converged), losses, training, start)
    diagnostics = dict(seconds=perf_counter()-begin, cis_cache_hits=likelihood.hits,
                       nfev=objective.cache_info().hits+objective.cache_info().misses,
                       distinct_training_evaluations=objective.cache_info().misses)
    if dim == FAMILIES[0] and start == 0 and arm == "K0_ExactTwoType":
        # Same evaluation budget, no use for selection. Compare the known embedded
        # model's training loss to the optimizer's output to isolate search failures.
        diagnostics["initial_exact_training_nll"] = objective(anchor)
        diagnostics["initial_exact_validation_nll"] = math.fsum(valid(anchor))
    return result, diagnostics


def fit_registered(train, validation, *, names, val_names, scenario, init, arm, workers, save):
    starts = FIT["n_starts"]
    for rows, labels, split in [(train,names,"train"),(validation,val_names,"val")]:
        expected = CFG["budget"]["M_"+split]
        if (len(rows) != len(labels) or set(labels)!=set(CFG["Q1"]["P_train"]) or
                any(labels.count(name)!=expected for name in set(labels))):
            raise ValueError("invalid training/validation split")
    fits, log, clocks = [], [], {}
    all_start = perf_counter()
    # Starts have independent addresses. Queue larger families first so that
    # their long-running polls can overlap subsequent smaller jobs.
    completed = {}
    with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        jobs = {pool.submit(_job,dim,i,scenario,init,arm,train,validation,names,val_names):(dim,i)
                for dim in reversed(FAMILIES) for i in range(starts)}
        for job in as_completed(jobs):
            dim, i = jobs[job]
            result, stats = job.result()
            elapsed = perf_counter()-all_start
            if result is not None:
                record = dict(id=ident(result), **asdict(result), **stats)
            else:
                record = dict(id=f"p{dim}-s{i}", start=i, converged=False,
                              validation_nll=None, train_nll=None, **stats)
            completed[dim, i] = result, record, elapsed
            save(record)
            print(scenario,arm,record["id"],"converged",record["converged"],
                  "evaluations",stats["distinct_training_evaluations"],
                  "elapsed",round(elapsed,2),flush=True)
    elapsed = perf_counter()-all_start
    for dim in FAMILIES:
        family = [completed[dim,i] for i in range(starts)]
        # Wall spans overlap. Only fit_seconds measures time for all starts.
        clocks[str(dim)] = max(t for _,_,t in family) - min(t-r["seconds"] for _,r,t in family)
        fits.extend(f for f,_,_ in family if f is not None)
        log.extend(r for _,r,_ in family)
    near = theta_near(fits, val_policies=val_names)
    counts = {str(d):sum(f.converged for f in fits if f.theta.n_params==d) for d in FAMILIES}
    summary = dict(family_seconds=clocks, family_spans_overlap=True,
                   fit_seconds=elapsed, converged=counts,
                   near=[ident(r) for r in near], reliable=all(counts.values()),
                   all_starts=[dict(id=r["id"],converged=r["converged"],train_nll=r["train_nll"],
                                    validation_nll=math.fsum(r["validation_nll"]) if r["validation_nll"] else None,
                                    failure=r.get("failure"),
                                    evaluations=r["distinct_training_evaluations"]) for r in log])
    if near:
        summary["selected"] = ident(near[0])
        summary["selected_theta"] = asdict(near[0].theta)
    if "initial_exact_training_nll" in log[0]:
        for key in ("initial_exact_training_nll", "initial_exact_validation_nll"):
            summary[key] = log[0][key]
    return summary, {ident(f):f.theta for f in near}
