"""Decoupled execution. Finish both policy strata before loading any Q1 code."""
import json
import sys
from time import perf_counter

from .config import CFG
from .routing import INIT, S0_STOP, targets, verify_step_a
from .trials import Recorder
from .policy_trials import run_comparisons


def _save(file, obj):
    with file.open("x", encoding="utf8") as out:
        json.dump(obj, out, indent=1, ensure_ascii=False, allow_nan=False)
        out.write("\n")


def _counts(folder, draw):
    return dict(folder=folder.name, paths=draw.paths, batches=len(draw.addresses),
                max_residual=draw.max_residual)


def _independent():
    blocked = {"src.surrogate", "src.ekf", "src.fitting", "src.particle", "src.exploration",
               "src.count_clock"}
    if blocked.intersection(sys.modules):
        raise RuntimeError("the policy phase must start in an isolated process")


def policy_phase(root, workers):
    _independent()
    groups = []
    for i, scenario in enumerate(CFG["scenarios"], 1):
        start = perf_counter()
        folder = root/f"policy-{i:02}"
        folder.mkdir()
        with Recorder(folder, workers, route="policies") as draw:
            detail = run_comparisons(draw, scenario, INIT, decoupled=True)
            if detail["paths"] != draw.paths:
                raise ArithmeticError("policy path count mismatch")
            item = dict(scenario=scenario, init=INIT, rows=detail["rows"], **_counts(folder,draw))
        _independent()
        _save(folder/"comparisons.json", detail)
        item["seconds"] = perf_counter() - start
        groups.append(item)
        print("Q2/Q3", scenario, "complete", item["paths"], "paths", item["seconds"], "s", flush=True)
    _save(root/"policy_phase.json", groups)
    return groups


def q1_phase(root, workers):
    gate = verify_step_a()
    from .count_clock import count_batch
    from .exploration import q1, check_starts
    cells = []
    for i, (scenario, kernel, rho) in enumerate(targets(), 1):
        folder = root/f"target-{i:02}"
        folder.mkdir()
        with Recorder(folder, workers, route="s1_prediction", predictor=count_batch) as draw:
            item = q1(draw, folder, scenario, INIT, kernel, rho, workers)
            item.update(_counts(folder,draw))
        item["optimization"] = "RELIABLE" if check_starts(item["fit"]) else "OPTIMIZATION_UNRELIABLE"
        _save(folder/"cell.json", item)
        cells.append(item)
        print("S1 Q1", item["arm"], item["optimization"], item["fit"]["converged"],
              item["fit"]["near"], item["seconds"], "s", flush=True)
    return cells, gate


def compute(root, workers):
    from .copy_clock import _compiled
    backend = "native" if _compiled() is not None else "scalar"
    print("Discrete engine", backend, flush=True)
    start = perf_counter()
    groups = policy_phase(root, workers)
    mid = perf_counter()
    cells, gate = q1_phase(root, workers)
    units = groups + cells
    return dict(route="stage1_step_b", policy_seconds=mid-start, q1_seconds=perf_counter()-mid,
                backend=backend, step_a=gate, S0_Q1=S0_STOP, comparisons=groups, q1=cells,
                paths=sum(r["paths"] for r in units), batches=sum(r["batches"] for r in units),
                max_residual=max(r["max_residual"] for r in units))
