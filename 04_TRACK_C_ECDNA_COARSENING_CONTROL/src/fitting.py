"""Stage-1 deterministic causal moment/EKF fitting, before any held-out rollout."""
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict
from functools import lru_cache
import math
import multiprocessing
from time import perf_counter

import numpy as np

from .config import CFG, make_rng
from .ekf import native_library
from .kernels import EXACT
from .surrogate import (FIT, FitResult, Theta, _search, causal_ekf_nll,
                        paired_validation, theta_near)

FAMILIES = (5, 7, 13)


def ident(fit):
    return f"p{fit.theta.n_params}-s{fit.start}"


def _boundary(theta):
    """Report the boxes hit by the final coordinates, including fixed starts."""
    params = [("zS", theta.loads[0], FIT["z_max"]),
              ("zR", theta.loads[1], FIT["z_max"]),
              ("r_fraction", theta.r_fraction, 1.)]
    params.extend((f"q{i}", value, 1.) for i, value in enumerate(theta.q))
    if theta.n_params == 13:
        params.extend((f"eta{i}", v, FIT["eta_max"]) for i, v in enumerate(theta.eta))
    fields = [name for name, v, high in params if v in (0., high)]
    if theta.loads[0] == theta.loads[1]:
        fields.append("zS=zR")
    return fields


def _job(dim, start, scenario, init, arm, train, validation):
    begin = perf_counter()
    anchor = Theta.exact(init)
    if start:
        generator = make_rng(experiment=f"Q1_fit:{init}", scenario=scenario,
                             kernel=f"{arm}:{dim}", policy="pooled", split="train", traj_idx=start)
        x = generator.random(dim)
    else:
        x = np.zeros(dim)
        x[:2] = np.asarray(anchor.loads)/FIT["z_max"]
        x[2] = anchor.r_fraction

    @lru_cache(maxsize=None)
    def objective(theta):
        return causal_ekf_nll(theta, *train, scenario)

    stats = dict(backend="C" if native_library() is not None else "NumPy")
    result = None
    try:
        theta, training, converged = _search(x, objective, trace=stats)
        losses = causal_ekf_nll(theta, *validation, scenario, terms=True).sum(axis=1)
        if not math.isfinite(training) or not np.isfinite(losses).all():
            raise ArithmeticError("nonfinite likelihood")
        result = FitResult(theta, bool(converged), tuple(map(float, losses)), training, start)
        stats["boundary_fields"] = _boundary(theta)
        stats["boundary"] = bool(stats["boundary_fields"])
        if not converged:
            stats["failure"] = "ITERATION_LIMIT"
    except ArithmeticError as exc:
        stats.update(failure=type(exc).__name__, boundary_fields=[], boundary=None)
    info = objective.cache_info()
    stats.update(seconds=perf_counter()-begin, nfev=info.hits+info.misses,
                 distinct_training_evaluations=info.misses,
                 exhausted=stats.get("failure") == "ITERATION_LIMIT")
    return result, stats


def _matrix(rows, labels, split):
    expected = CFG["budget"]["M_"+split]
    if (len(rows) != len(labels) or set(labels) != set(CFG["Q1"]["P_train"]) or
            any(labels.count(name) != expected for name in set(labels))):
        raise ValueError("invalid training/validation split")
    return tuple(np.asarray([getattr(row, key) for row in rows]) for key in ("y", "u"))


def fit_registered(train, validation, *, names, val_names, scenario, init, arm, workers, save):
    """Preserve every start and every near solution, including parameter ties."""
    if init != "init_fixed_det":
        raise ValueError("Stage-1 EKF requires the fixed initial law")
    train = _matrix(train, names, "train")
    validation = _matrix(validation, val_names, "val")
    starts = FIT["n_starts"]
    fits, log, clocks = [], [], {}
    all_start = perf_counter()
    # Prepare the external cache once, before parallel jobs request a library.
    native_library()
    completed = {}
    with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        jobs = {pool.submit(_job, d, i, scenario, init, arm, train, validation): (d, i)
                for d in reversed(FAMILIES) for i in range(starts)}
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
            print(scenario, arm, record["id"], "converged", record["converged"],
                  "evaluations", stats["distinct_training_evaluations"],
                  "elapsed", round(elapsed, 2), flush=True)
    elapsed = perf_counter()-all_start
    for dim in FAMILIES:
        family = [completed[dim, i] for i in range(starts)]
        clocks[str(dim)] = max(t for _, _, t in family) - min(t-r["seconds"] for _, r, t in family)
        fits.extend(f for f, _, _ in family if f is not None)
        log.extend(r for _, r, _ in family)
    near = theta_near(fits, val_policies=val_names)
    ids = [ident(f) for f in near]
    counts = {str(d): sum(f.converged for f in fits if f.theta.n_params == d) for d in FAMILIES}
    summary = dict(family_seconds=clocks, family_spans_overlap=True, objective="~L_EKF",
                   fit_seconds=elapsed, converged=counts, near=ids, all_starts=[],
                   reliable=all(n == starts for n in counts.values()) and bool(near))
    for r in log:
        losses = r["validation_nll"]
        delta, se = (paired_validation(losses, near[0].validation_nll, val_names)
                     if near and losses else (None, None))
        r.update(paired_delta_nll=delta, paired_SE=se, near=r["id"] in ids)
        save(r)
        row = {k: v for k, v in r.items() if k not in ("theta", "validation_nll")}
        row.update(validation_nll=math.fsum(losses) if losses else None,
                   failure=r.get("failure"), evaluations=r["distinct_training_evaluations"])
        summary["all_starts"].append(row)
    if near:
        summary["selected"] = ids[0]
        summary["selected_theta"] = asdict(near[0].theta)
    # Truth is scored separately and is never inserted into the near set.
    if arm in (EXACT, CFG["Q1"]["active_diag"]["name"]):
        truth = Theta.exact(init) if arm == EXACT else Theta.active_diag(init)
        summary["truth_training_nll"] = causal_ekf_nll(truth, *train, scenario)
        summary["truth_validation_nll"] = causal_ekf_nll(truth, *validation, scenario)
        if arm == EXACT:
            summary["initial_exact_training_nll"] = summary["truth_training_nll"]
            summary["initial_exact_validation_nll"] = summary["truth_validation_nll"]
    return summary, {ident(f): f.theta for f in near}
