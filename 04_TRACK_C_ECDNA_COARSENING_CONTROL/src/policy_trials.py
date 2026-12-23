"""Q2 policy transport and Q3 independent retraining. No simulation at import."""
import numpy as np

from .assessment import reversal, simultaneous_bands
from .config import CFG, P, make_rng
from .policies import Constant, candidates, constant_from_training, policy_by_name
from .trials import arm_name

GRID = CFG["Q3"]
BUDGET = CFG["budget"]
FORCED, NESTED = GRID["forced_class"], GRID["nested_class"]
REFERENCE = CFG["Q2"]["transfer_from"]
ENDPOINTS = ("R_T", "D_T", "E_T")
CIS = policy_by_name("CIS")


def _label(policy):
    if policy == CIS:
        return "CIS"
    return f"AT_H{policy.theta_hi:04d}_L{policy.theta_lo:04d}_F{int(policy.forced)}"


def _domain():
    forced = set(candidates(FORCED))
    nested = candidates(NESTED)
    labels = {_label(p): p for p in nested}
    if not (forced < set(nested) and CIS in nested and CIS not in forced
            and len(labels) == len(nested)):
        raise ValueError("non-nested or duplicate policy grid")
    return labels


def select_grid(grid):
    """Select on validation only. The nesting inequality concerns this common grid."""
    by_name = {item["policy"]: item["val"] for item in grid}
    if set(by_name) != set(_domain()) or len(by_name) != len(grid):
        raise ValueError("incomplete or duplicate validation grid")

    def order(label):
        return by_name[label]["R_T"], by_name[label]["E_T"], label

    winners = {family: min(map(_label, candidates(family)), key=order)
               for family in (FORCED, NESTED)}
    if order(winners[NESTED])[0] > min(order("CIS")[0], order(winners[FORCED])[0]):
        raise ArithmeticError("nested validation risk exceeds its subset")
    return winners


def _summary(batch, n, diagnostic):
    metrics = ENDPOINTS + (("absolute_flux", "copy_residual") if diagnostic else ())
    data = {k: np.asarray(getattr(batch, k), float) for k in metrics}
    if any(x.shape != (n,) or not np.isfinite(x).all() for x in data.values()):
        raise ValueError("missing or invalid complete trajectories")
    if not np.isin(data["R_T"], (0, 1)).all():
        raise ValueError("expected pathwise exit indicators")
    cap = GRID["cap_fraction_of_full"] * P["T"] * P["u_max"]
    summary = {k: float(x.mean()) for k, x in data.items()}
    summary["feasible"] = bool(np.all((0 <= data["E_T"]) & (data["E_T"] <= cap)))
    summary["count"] = n
    return summary


def tune(draw, scenario, init, kernel, rho, *, experiment="Q3_timing"):
    """One search only. No test evaluations and no target optimization for Q2."""
    if (CFG["kernels"][kernel]["role"] not in ("reference", "primary", "ablation")
            or (experiment == "Q2" and kernel != REFERENCE)):
        raise ValueError("ineligible search arm")
    grid = []
    for label, policy in _domain().items():
        row = {"policy": label}
        for split in ("train", "val"):
            count = BUDGET["M_" + split]
            sample = draw(experiment=experiment, scenario=scenario, init=init,
                          kernel=kernel, rho=rho, policy=policy, label=label,
                          split=split, count=count)
            row[split] = _summary(sample, count, False)
            if split == "train":
                row["u_const"] = float(constant_from_training(sample.E_T, split=split).dose)
        grid.append(row)
    return dict(experiment=experiment, scenario=scenario, init=init, kernel=kernel,
                rho=rho, grid=grid, selected=select_grid(grid),
                paths=len(grid)*(BUDGET["M_train"] + BUDGET["M_val"]))


def _bootstrap_risk(risk, question, scenario, init, kernel, rho, label):
    """Resample entire independent paths once per stratum, not once per contrast."""
    arm = arm_name(kernel, rho)
    rng = make_rng(experiment=f"{question}:{init}", scenario=scenario, kernel=arm,
                   policy=label, split="bootstrap", traj_idx=0)
    n = len(risk)
    indices = rng.integers(n, size=(CFG["inference"]["bootstrap_reps"], n))
    return np.asarray(risk)[indices].mean(axis=1)


def _evaluate(draw, selection, kernel, rho):
    """Apply the frozen labels and exposure constants, never select on these paths."""
    question = selection["experiment"]
    scenario, init = selection["scenario"], selection["init"]
    role = CFG["kernels"][kernel]["role"]
    args = dict(experiment=question, scenario=scenario, init=init, kernel=kernel, rho=rho)
    chosen = selection["selected"]
    domain = _domain()
    n = BUDGET["M_test"]
    frozen = {x["policy"]: x["u_const"] for x in selection["grid"]}
    needed = set(chosen.values()) | {"CIS"}
    # Q3 tests every candidate once. Q2 transfers only the winners and their controls.
    results, bootstrap = {}, {}
    for label, policy in domain.items():
        if question == "Q2" and label not in needed:
            continue
        batch = draw(**args, policy=policy, label=label, split="test", count=n)
        results[label] = _summary(batch, n, role == "diagnostic_only")
        if label in needed:
            bootstrap[label] = _bootstrap_risk(batch.R_T, question, scenario, init, kernel, rho, label)
        if label != "CIS":
            match = "constant:" + label
            control = draw(**args, policy=Constant(frozen[label]), label=match, split="test", count=n)
            results[match] = _summary(control, n, role == "diagnostic_only")
    rows = []
    for family, label in chosen.items():
        at, cis = results[label], results["CIS"]
        const = results["constant:" + label] if label != "CIS" else cis
        row = dict(question=question, family=family, scenario=scenario, init=init,
                   kernel=kernel, rho=rho, role=role, policy=label, u_const=frozen[label],
                   delta_R=cis["R_T"]-at["R_T"], feasible=at["feasible"] and cis["feasible"],
                   cis_selected=label == "CIS")
        for key in ENDPOINTS + ("absolute_flux", "copy_residual"):
            row[key] = at.get(key)
            row["CIS_" + key] = cis.get(key)
            row["const_" + key] = const.get(key)
        for key in ENDPOINTS:
            row["gap_" + key] = at[key] - const[key]
        rows.append((row, bootstrap["CIS"]-bootstrap[label]))
    return dict(**args, paths=n*len(results), metrics=results), rows


def _judge(family):
    """Separate simultaneous bands by question and diagnostic/ablation status."""
    points = [r["delta_R"] for r, _ in family]
    bands = simultaneous_bands(points, np.column_stack([b for _, b in family]))
    references = {}
    for (row, draws), (lo, hi) in zip(family, bands):
        row.update(lo=float(lo), hi=float(hi), degenerate=bool(np.ptp(draws) == 0))
        if row["role"] == "reference":
            references[row["family"]] = row
    for row, _ in family:
        if row["role"] != "primary":
            row["verdict"] = row["role"].upper()
        elif row["question"] == "Q3" and row["family"] == NESTED:
            row["verdict"] = "CIS_SELECTED" if row["cis_selected"] else "NESTED_DESCRIPTIVE"
        else:
            ref = references[row["family"]]
            if not (ref["feasible"] and row["feasible"]):
                row["verdict"] = "INFEASIBLE"
            elif row["degenerate"] or ref["degenerate"]:
                row["verdict"] = "IMPRECISE"
            else:
                row["verdict"] = reversal((ref["lo"],ref["hi"]), (row["lo"],row["hi"]),
                                          both_feasible=True)


def run_comparisons(draw, scenario, init):
    """One full initial-law × environment stratum, with disjoint Q2/Q3 experiments."""
    arms = [(kernel, rho) for kernel, cfg in CFG["kernels"].items()
            if cfg["role"] in ("reference", "primary", "ablation")
            for rho in cfg.get("rho_K2", [None])]
    diagnostics = [(k, None) for k,v in CFG["kernels"].items() if v["role"] == "diagnostic_only"]
    transfer = tune(draw, scenario, init, REFERENCE, None, experiment="Q2")
    retrained = [tune(draw, scenario, init, *arm, experiment="Q3") for arm in arms]
    searches = [transfer, *retrained]
    tests, rows, families = [], [], {}
    for (kernel, rho), frozen in ([(arm,transfer) for arm in arms+diagnostics]
                                 + list(zip(arms,retrained))):
        test, contrasts = _evaluate(draw, frozen, kernel, rho)
        tests.append(test)
        for row, draws in contrasts:
            rows.append(row)
            role = "main" if row["role"] in ("reference","primary") else row["role"]
            # Fixed transfer covers both frozen rules. The Q3 nested class is descriptive.
            group = (row["question"], role, row["family"] if row["question"] == "Q3" else "fixed")
            families.setdefault(group, []).append((row, draws))
    for family in families.values():
        _judge(family)
    return dict(scenario=scenario, init=init, searches=searches, tests=tests, rows=rows,
                paths=sum(x["paths"] for x in searches + tests))
