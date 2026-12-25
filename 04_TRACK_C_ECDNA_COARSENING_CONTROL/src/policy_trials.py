"""Q2 policy transport and Q3 independent retraining. No simulation at import."""
import numpy as np

from .assessment import reversal, simultaneous_bands
from .config import CFG, P, make_rng
from .policies import Constant, candidates, constant_from_training, policy_by_name
from .kernels import EXACT, UNCOUPLED

GRID = CFG["Q3"]
BUDGET = CFG["budget"]
FORCED, NESTED = GRID["forced_class"], GRID["nested_class"]
REFERENCE = CFG["Q2"]["transfer_from"]
ENDPOINTS = ("R_T", "D_T", "E_T")
CIS = policy_by_name("CIS")


def arm_name(kernel, rho):
    """Keep the registered kernel address, without importing the Q1 recorder."""
    return kernel if rho is None else f"{kernel}:rho={rho}"


def _label(policy):
    if policy == CIS:
        return "CIS"
    return f"AT_H{policy.theta_hi:04d}_L{policy.theta_lo:04d}_F{int(policy.forced)}"


def _domain():
    forced, nested = candidates(FORCED), candidates(NESTED)
    labels = {_label(p): p for p in nested}
    expected = sum(lo < hi for hi in GRID["theta_hi"] for lo in GRID["theta_lo"])
    if not (set(forced) < set(nested) and CIS in nested and CIS not in forced
            and len(set(forced)) == len(forced) == expected
            and len(labels) == len(nested) == 2 * expected + 1):
        raise ValueError("non-nested or duplicate policy grid")
    return labels


def select_grid(grid):
    """Select on validation only. The nesting inequality concerns this common grid."""
    by_name = {item["policy"]: item["val"] for item in grid}
    if set(by_name) != set(_domain()) or len(by_name) != len(grid):
        raise ValueError("incomplete or duplicate validation grid")
    if any(not (0 <= r["R_T"] <= 1 and 0 <= r["E_T"] <= P["T"] * P["u_max"])
           for r in by_name.values()):
        raise ValueError("invalid validation risk or exposure")

    def order(label):
        return by_name[label]["R_T"], by_name[label]["E_T"], label

    winners = {family: min(map(_label, candidates(family)), key=order)
               for family in (FORCED, NESTED)}
    if order(winners[NESTED])[0] > min(order("CIS")[0], order(winners[FORCED])[0]):
        raise ArithmeticError("nested validation risk exceeds its subset")
    return winners


def _summary(batch, n, diagnostic, *, decoupled=False):
    metrics = ENDPOINTS + (("absolute_flux", "copy_residual") if diagnostic else ())
    data = {k: np.asarray(getattr(batch, k), float) for k in metrics}
    if any(x.shape != (n,) or not np.isfinite(x).all() for x in data.values()):
        raise ValueError("missing or invalid complete trajectories")
    if not np.isin(data["R_T"], (0, 1)).all():
        raise ValueError("expected pathwise exit indicators")
    cap = GRID["cap_fraction_of_full"] * P["T"] * P["u_max"]
    summary = {k: float(x.mean()) for k, x in data.items()}
    summary["feasible"] = bool(np.all((0 <= data["E_T"]) & (data["E_T"] <= cap)))
    if decoupled:
        error = float(batch.max_residual)
        if not 0 <= error < P["ledger_atol"]:
            raise ArithmeticError("invalid policy batch resource residual")
        summary["max_residual"] = error
    summary["count"] = n
    return summary


def tune(draw, scenario, init, kernel, rho, *, experiment="Q3_timing", decoupled=False):
    """One search only. No test evaluations and no target optimization for Q2."""
    separate = decoupled and experiment == "Q3" and kernel in (EXACT, UNCOUPLED)
    ordinary = CFG["kernels"][kernel]["role"] in ("reference", "primary", "ablation")
    if not (ordinary or separate) or (experiment == "Q2" and kernel != REFERENCE):
        raise ValueError("ineligible search arm")
    grid = []
    for label, policy in _domain().items():
        row = {"policy": label}
        for split in ("train", "val"):
            count = BUDGET["M_" + split]
            sample = draw(experiment=experiment, scenario=scenario, init=init,
                          kernel=kernel, rho=rho, policy=policy, label=label,
                          split=split, count=count)
            row[split] = _summary(sample, count, kernel == UNCOUPLED, decoupled=decoupled)
            if split == "train":
                row["u_const"] = float(constant_from_training(sample.E_T, split=split).dose)
        grid.append(row)
    return dict(experiment=experiment, scenario=scenario, init=init, kernel=kernel,
                rho=rho, grid=grid, selected=select_grid(grid),
                paths=len(grid)*(BUDGET["M_train"] + BUDGET["M_val"]))


def _bootstrap_metrics(batch, question, scenario, init, kernel, rho, label):
    """Share whole-trajectory indices across endpoints and every use of this arm."""
    arm = arm_name(kernel, rho)
    rng = make_rng(experiment=f"{question}:{init}", scenario=scenario, kernel=arm,
                   policy=label, split="bootstrap", traj_idx=0)
    samples = [np.asarray(getattr(batch, key), float) for key in ENDPOINTS]
    n, reps = len(samples[0]), CFG["inference"]["bootstrap_reps"]
    out = np.empty((reps, len(samples)))
    for start in range(0, reps, 64):
        block = out[start:start + 64]
        indices = rng.integers(n, size=(len(block), n))
        for j, sample in enumerate(samples):
            block[:, j] = sample[indices].mean(axis=1)
    return out


def _endpoint_bands(family):
    """Descriptive simultaneous bands, separate by endpoint from the reversal family."""
    for j, key in enumerate(ENDPOINTS):
        columns = [(row, prefix + key, draws[:, j])
                   for row, arms in family for prefix, draws in arms.items()]
        points = [row[name] for row, name, _ in columns]
        samples = np.column_stack([draws for _, _, draws in columns])
        bands = simultaneous_bands(points, samples)
        for (row, name, draws), (lo, hi) in zip(columns, bands):
            row[name + "_lo"], row[name + "_hi"] = float(lo), float(hi)
            row[name + "_degenerate"] = bool(np.ptp(draws) == 0)


def _evaluate(draw, selection, kernel, rho, *, decoupled=False):
    """Apply the frozen labels and exposure constants, never select on these paths."""
    question = selection["experiment"]
    scenario, init = selection["scenario"], selection["init"]
    role = CFG["kernels"][kernel]["role"]
    if decoupled and kernel == EXACT:
        role = "additional_control"
    args = dict(experiment=question, scenario=scenario, init=init, kernel=kernel, rho=rho)
    chosen = selection["selected"]
    if chosen != select_grid(selection["grid"]):
        raise ValueError("frozen winners disagree with the validation grid")
    domain = _domain()
    n = BUDGET["M_test"]
    val = {x["policy"]: x["val"]["R_T"] for x in selection["grid"]}
    frozen = {x["policy"]: x["u_const"] for x in selection["grid"]}
    needed = set(chosen.values()) | {"CIS"}
    # Q3 tests every candidate once. Q2 transfers only the winners and their controls.
    results, bootstrap = {}, {}
    for label, policy in domain.items():
        if question == "Q2" and label not in needed:
            continue
        batch = draw(**args, policy=policy, label=label, split="test", count=n)
        results[label] = _summary(batch, n, kernel == UNCOUPLED, decoupled=decoupled)
        if label in needed:
            bootstrap[label] = _bootstrap_metrics(batch, question, scenario, init, kernel, rho, label)
        if label != "CIS":
            match = "constant:" + label
            control = draw(**args, policy=Constant(frozen[label]), label=match, split="test", count=n)
            results[match] = _summary(control, n, kernel == UNCOUPLED, decoupled=decoupled)
            if label in needed:
                bootstrap[match] = _bootstrap_metrics(control, question, scenario, init,
                                                       kernel, rho, match)
    rows = []
    for family, label in chosen.items():
        at, cis = results[label], results["CIS"]
        constant = "constant:" + label if label != "CIS" else "CIS"
        const = results[constant]
        # Independent test noise can reverse a validation inequality. Never reselect.
        monitor = family == NESTED and question == "Q3"
        row = dict(question=question, family=family, scenario=scenario, init=init,
                   kernel=kernel, rho=rho, role=role, policy=label, u_const=frozen[label],
                   delta_R=cis["R_T"]-at["R_T"], feasible=at["feasible"] and cis["feasible"],
                   cis_selected=label == "CIS",
                   nested_validation_ok=(val[label] <= val["CIS"]) if monitor else None,
                   nested_test_ok=(at["R_T"] <= cis["R_T"]) if monitor else None)
        extras = ("max_residual",) if decoupled else ()
        for key in ENDPOINTS + ("absolute_flux", "copy_residual") + extras:
            row[key] = at.get(key)
            row["CIS_" + key] = cis.get(key)
            row["const_" + key] = const.get(key)
        for key in ENDPOINTS:
            row["gap_" + key] = at[key] - const[key]
        rows.append((row, {"": bootstrap[label], "CIS_": bootstrap["CIS"],
                           "const_": bootstrap[constant]}))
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


def _ablation_comparison(families):
    """Separate descriptive family: K3, K4 and their shared Mendelian reference.

    Use the very same resamples to build an additional joint band. Neither
    the main family nor the original K3/K4 intervals or verdicts are altered.
    """
    for (question, role, group), rows in families.items():
        if role != "ablation":
            continue
        reference = [(row, arms) for row, arms in families[question, "main", group]
                     if row["role"] == "reference"]
        joint = reference + rows
        points = [row["delta_R"] for row, _ in joint]
        draws = np.column_stack([arms["CIS_"][:, 0] - arms[""][:, 0] for _, arms in joint])
        intervals = simultaneous_bands(points, draws)
        refs = {row["family"]: (row, interval)
                for (row, _), interval in zip(reference, intervals)}
        for (row, _), interval in zip(rows, intervals[len(reference):]):
            ref, base = refs[row["family"]]
            if not (ref["feasible"] and row["feasible"]):
                label = "INFEASIBLE"
            elif row["degenerate"] or ref["degenerate"]:
                label = "IMPRECISE"
            elif reversal(base, interval, both_feasible=True) == "REVERSAL":
                label = "BOTH_MARGINS_MET"
            else:
                label = "MARGINS_NOT_ESTABLISHED"
            row.update(ablation_ref_lo=float(base[0]), ablation_ref_hi=float(base[1]),
                       ablation_lo=float(interval[0]), ablation_hi=float(interval[1]),
                       ablation_verdict="DESCRIPTIVE_" + label)


def run_comparisons(draw, scenario, init, *, decoupled=False):
    """One full initial-law × environment stratum, with disjoint Q2/Q3 experiments."""
    arms = [(kernel, rho) for kernel, cfg in CFG["kernels"].items()
            if cfg["role"] in ("reference", "primary", "ablation")
            for rho in cfg.get("rho_K2", [None])]
    diagnostics = [(k, None) for k,v in CFG["kernels"].items() if v["role"] == "diagnostic_only"]
    if decoupled:
        if init != CFG["stage1"]["initial_law"] or scenario not in CFG["scenarios"]:
            raise ValueError("Step B policies require a registered fixed-initial-law stratum")
        # These two arms are reported separately from all fair comparisons.
        arms = [(EXACT, None), *arms, *diagnostics]
        diagnostics = []
        if len(arms) != len(set(arms)) or len(arms) != 8 or (UNCOUPLED, None) not in arms:
            raise ValueError("incomplete or duplicate Step B policy arms")
    transfer = tune(draw, scenario, init, REFERENCE, None, experiment="Q2", decoupled=decoupled)
    retrained = [tune(draw, scenario, init, *arm, experiment="Q3", decoupled=decoupled)
                 for arm in arms]
    searches = [transfer, *retrained]
    tests, rows, families = [], [], {}
    for (kernel, rho), frozen in ([(arm,transfer) for arm in arms+diagnostics]
                                 + list(zip(arms,retrained))):
        test, contrasts = _evaluate(draw, frozen, kernel, rho, decoupled=decoupled)
        tests.append(test)
        for row, draws in contrasts:
            rows.append(row)
            role = "main" if row["role"] in ("reference","primary") else row["role"]
            # Fixed transfer covers both frozen rules. The Q3 nested class is descriptive.
            group = (row["question"], role, row["family"] if row["question"] == "Q3" else "fixed")
            families.setdefault(group, []).append((row, draws))
    for family in families.values():
        _endpoint_bands(family)
        _judge([(row, arms["CIS_"][:, 0] - arms[""][:, 0]) for row, arms in family])
    if decoupled:
        for row in rows:
            row.update(ablation_ref_lo=None, ablation_ref_hi=None, ablation_lo=None,
                       ablation_hi=None, ablation_verdict=None)
        _ablation_comparison(families)
    return dict(scenario=scenario, init=init, searches=searches, tests=tests, rows=rows,
                paths=sum(x["paths"] for x in searches + tests))
