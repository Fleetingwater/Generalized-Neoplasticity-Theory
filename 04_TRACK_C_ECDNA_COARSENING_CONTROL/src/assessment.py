"""F2/F3/F6 scoring of supplied trajectory summaries. Does not launch experiments."""
import numpy as np

from .config import CFG, P


def marginal_w1(pred, truth):
    """One row per whole trajectory, columns are the registered observation times."""
    a, b = (np.asarray(rows, dtype=float) for rows in (pred, truth))
    n_obs = len(range(0, P["T"], P["delta_obs"]))
    if (a.shape != (CFG["budget"]["M_pred"], n_obs)
            or b.shape != (CFG["budget"]["M_test"], n_obs) or a.shape != b.shape
            or not np.isfinite(a).all() or not np.isfinite(b).all()):
        raise ValueError("expected complete, equally sized frozen observation samples")
    return float(np.mean(np.abs(np.sort(a, axis=0) - np.sort(b, axis=0))) / P["N_fail"])


def epsilon_y(iid_pred, iid_test):
    q = CFG["Q1"]
    return max(q["eps_Y_floor"], q["iid_multiplier"] * marginal_w1(iid_pred, iid_test))


def simultaneous_bands(estimates, bootstrap):
    """Common maximum absolute centered quantile, one column per frozen contrast."""
    point, draws = np.asarray(estimates, float), np.asarray(bootstrap, float)
    rule = CFG["inference"]
    if (point.ndim != 1 or not point.size or draws.shape != (rule["bootstrap_reps"], point.size)
            or not np.isfinite(draws).all() or not np.isfinite(point).all()):
        raise ValueError("incomplete simultaneous family")
    radius = np.quantile(np.max(np.abs(draws - point), axis=1), rule["confidence"], method="higher")
    return np.column_stack((point - radius, point + radius))


def judge_near(bands, epsilon, *, calibrated, converged, supported):
    """Run separately for each endpoint/policy. Pass bands of nonnegative errors."""
    if not calibrated or not converged or not len(bands):
        return "CALIBRATION_OR_FIT_FAILED"
    if not supported:
        return "UNSUPPORTED"
    if any(not np.isfinite([lo, hi]).all() or lo > hi for lo, hi in bands):
        raise ValueError("invalid error band")
    labels = {"PASS" if hi <= epsilon else "MISMATCH" if lo > epsilon else "IMPRECISE"
              for lo, hi in bands}
    if {"PASS", "MISMATCH"} <= labels:
        return "UNIDENTIFIED"
    return labels.pop() if len(labels) == 1 else "IMPRECISE"


def reversal(reference, arm, *, both_feasible):
    """Intervals concern signed CIS minus forced-AT risk, with common constraints."""
    if not both_feasible:
        return "INFEASIBLE"
    if any(not np.isfinite([a, b]).all() or a > b for a, b in (reference, arm)):
        raise ValueError("invalid contrast band")
    d = CFG["Q3"]["delta_R"]
    return "REVERSAL" if reference[0] > d and arm[1] < -d else "NO_REVERSAL_ESTABLISHED"


def absolute_risk_bands(contrasts, bootstrap):
    """Construct simultaneous intervals on signed differences before taking absolute values."""
    lo, hi = simultaneous_bands(contrasts, bootstrap).T
    return np.column_stack((np.maximum(0, np.maximum(lo, -hi)), np.maximum(np.abs(lo), np.abs(hi))))
