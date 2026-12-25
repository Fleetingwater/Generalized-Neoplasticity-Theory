"""Frozen Q1 held-out comparisons. No model selection or refitting on these data."""
from collections.abc import Mapping
import ctypes as ct

import numpy as np

from .assessment import absolute_risk_bands, judge_near, marginal_w1, simultaneous_bands
from .config import CFG, P, make_rng


def adjacent_cdf_sup(pred, truth):
    """Supremum over consecutive observation pairs and their joint ECDF grids."""
    a, b = np.asarray(pred), np.asarray(truth)
    if a.ndim != 2 or a.shape != b.shape or not a.size or a.shape[1] < 2:
        raise ValueError("expected equal complete samples with at least two observations")
    ranks = [np.unique(col, return_inverse=True)[1] for col in np.vstack((a, b)).T]
    maximum = 0
    n = len(a)
    for x, y in zip(ranks, ranks[1:]):
        diff = np.zeros((x.max()+1, y.max()+1), dtype=np.int64)
        np.add.at(diff, (x[:n], y[:n]), 1)
        np.add.at(diff, (x[n:], y[n:]), -1)
        maximum = max(maximum, int(np.abs(diff.cumsum(0).cumsum(1)).max()))
    return maximum / n


def classify(bands, epsilon, degeneracy, *, calibrated=True, converged=True, supported=True):
    """A constant resampling distribution cannot by itself certify either decision."""
    if len(bands) != len(degeneracy):
        raise ValueError("each interval needs a degeneracy flag")
    flags = dict(calibrated=calibrated, converged=converged, supported=supported)
    if not all(flags.values()) or not len(bands):
        return judge_near(bands, epsilon, **flags)
    reliable = [band for band, flat in zip(bands, degeneracy) if not flat]
    if not reliable:
        return "IMPRECISE"
    status = judge_near(reliable, epsilon, **flags)
    if status != "UNIDENTIFIED" and any(degeneracy):
        return "IMPRECISE"
    return status


def _sample(batch):
    y, r = np.asarray(batch.y), np.asarray(batch.R_T)
    if (r.shape != (len(y),) or not np.isin(r, (0, 1)).all() or
            not np.isfinite(y).all() or np.any(y < 0) or np.any(y != np.floor(y))):
        raise ValueError("invalid observation or exit indicator")
    dtype = np.int32 if y.max() <= np.iinfo(np.int32).max else np.float64
    return y.astype(dtype, copy=False), r.astype(np.int64, copy=False)


def _resample(sample, rng, size):
    """One sequence of row indices jointly for every observation and the risk."""
    y, r = sample
    idx = rng.integers(len(y), size=(size, len(y)))
    rows = np.ascontiguousarray(y[idx].swapaxes(1, 2))
    rows.sort(axis=-1)
    return rows, r[idx].sum(axis=1)


def _histogram_bootstrap(samples, draws):
    """Integer ECDF form of the sorted-sample distance, with identical PCG64 calls."""
    from .ekf import native_library
    (truth, _), _ = samples[0]
    rows, times = truth.shape
    bins = 1 + max(int(y.max()) for (y, _), _ in samples)
    # Workspace limits only. Wide support or a missing compiler uses NumPy,
    # with no clipping, coarsening, or change to any resampling stream.
    if rows > 65535 or times > 64 or bins > 4096:
        return False
    lib = native_library()
    if lib is None:
        return False
    cdf = lib.bootstrap_cdf
    cdf.argtypes = [ct.c_int] * 4 + [ct.c_void_p] * 4
    cdf.restype = ct.c_int
    panels = [(np.require(y.T, dtype=np.int32, requirements=["C", "A"]), r, rng)
              for (y, r), rng in samples]
    reps = draws.shape[1]
    test = np.empty((128, times, bins), dtype=np.int32)
    for start in range(0, reps, 128):
        stop = min(start + 128, reps)
        size = stop - start
        for j, (panel, risk, rng) in enumerate(panels):
            # Keep the default int64 draws in precisely the NumPy reference order.
            idx = rng.integers(rows, size=(size, rows))
            out = np.empty(size, dtype=np.int64)
            if cdf(rows, times, size, bins, panel.ctypes.data, idx.ctypes.data,
                   test.ctypes.data, out.ctypes.data if j else None):
                raise ValueError("invalid integer bootstrap input")
            count = risk[idx].sum(axis=1)
            if j == 0:
                baseline = count
            else:
                draws[0, start:stop, j-1] = out
                draws[1, start:stop, j-1] = count - baseline
    return True


def _bootstrap(truth, predictions, *, scenario, init, source_arm, policy, reference=False):
    """Keep contrasts in count units until interval construction to avoid threshold drift."""
    def stream(split):
        return make_rng(experiment="Q1_bootstrap:"+init, scenario=scenario, kernel=source_arm,
                        policy=policy, split=split, traj_idx=0)

    test, test_rng = _sample(truth), stream("bootstrap:test")
    pred = [(_sample(batch), stream("bootstrap:pred:"+key)) for key, batch in predictions.items()]
    reps = CFG["inference"]["bootstrap_reps"]
    draws = np.empty((2, reps, len(pred)), dtype=float)
    if test[0].ndim != 2 or not test[0].size or any(y.shape != test[0].shape for (y, _), _ in pred):
        raise ValueError("bootstrap requires equal nonempty observation panels")
    if not reference and _histogram_bootstrap([(test, test_rng), *pred], draws):
        return draws
    block = 128  # memory chunk only, does not change the resampling budget
    for start in range(0, reps, block):
        chunk = slice(start, min(start+block, reps))
        size = chunk.stop - start
        # All candidates use exactly this test resample within the given replicate.
        y0, r0 = _resample(test, test_rng, size)
        for i, (sample, rng) in enumerate(pred):
            y, r = _resample(sample, rng, size)
            draws[0, chunk, i] = np.abs(y - y0).sum(axis=(1, 2))
            draws[1, chunk, i] = r - r0
    return draws


def _control(calibrated, policy, endpoint):
    if isinstance(calibrated, Mapping):
        calibrated = calibrated.get(policy, calibrated)
    if isinstance(calibrated, Mapping):
        calibrated = calibrated[endpoint]
    if not isinstance(calibrated, (bool, np.bool_)):
        raise ValueError("expected calibration pass flags")
    return bool(calibrated)


def score_holdouts(cells, *, scenario, init, source_arm, calibrated, converged, supported, step_b=False):
    """Score all policies and near solutions together. Calibration flags can be per endpoint."""
    policies = CFG["Q1"]["P_test"]
    if set(cells) != set(policies):
        raise ValueError("incomplete held-out policy family")
    ids = list(cells[policies[0]]["predictions"])
    n = CFG["budget"]["M_test"]
    scale = n * len(range(0, P["T"], P["delta_obs"])) * P["N_fail"]
    reports, records, draws = {}, [], []
    for policy in policies:
        cell = cells[policy]
        if set(cell["predictions"]) != set(ids):
            raise ValueError("the same near set must be scored under every policy")
        pred = {key: cell["predictions"][key] for key in ids}
        test = cell["test"]
        a, b = cell["iid_pred"].y, cell["iid_test"].y
        if any(np.shares_memory(i, j) for i, j in ((a,b), (a,test.y), (b,test.y))):
            raise ValueError("independent iid reference samples must not reuse each other or test")
        baseline = marginal_w1(a, b)
        eps = max(CFG["Q1"]["eps_Y_floor"], CFG["Q1"]["iid_multiplier"] * baseline)
        if step_b or source_arm == CFG["stage1"]["gate"]:
            eps = CFG["Q1"]["eps_Y_floor"]
        _, true_r = _sample(test)
        report = dict(L_Y_iid_baseline=baseline, eps_Y=eps, eps_R=CFG["Q1"]["eps_R"],
                      R_T_true=float(true_r.mean()), candidates={})
        reports[policy] = report
        for key, sample in pred.items():
            w1 = marginal_w1(sample.y, test.y)
            _, pred_r = _sample(sample)
            signed = int(pred_r.sum() - true_r.sum())
            row = dict(L_Y=w1, R_T_surr=float(pred_r.mean()), signed_risk_diff=signed/n,
                       abs_risk_diff=abs(signed)/n, adjacent_cdf_sup=adjacent_cdf_sup(sample.y, test.y))
            report["candidates"][key] = row
            records.append((row, round(w1 * scale), signed))
        if pred:
            draws.append(_bootstrap(test, pred, scenario=scenario, init=init,
                                    source_arm=source_arm, policy=policy))

    if records:
        # Columns span ALL holdouts and solutions. Each endpoint gets one family radius.
        by, br = np.concatenate(draws, axis=2)
        yp, rp = np.asarray([(y, r) for _, y, r in records]).T
        y_ci = np.maximum(0, simultaneous_bands(yp, by)) / scale
        signed_ci = simultaneous_bands(rp, br) / n
        risk_ci = absolute_risk_bands(rp, br) / n
        for i, (row, _, _) in enumerate(records):
            row.update(L_Y_ci=y_ci[i].tolist(), signed_risk_ci=signed_ci[i].tolist(),
                       abs_risk_ci=risk_ci[i].tolist(), Y_degenerate=bool(np.ptp(by[:,i]) == 0),
                       R_degenerate=bool(np.ptp(br[:,i]) == 0))
    for policy, report in reports.items():
        candidates = list(report["candidates"].values())
        for endpoint, interval in (("Y","L_Y_ci"), ("R","abs_risk_ci")):
            eps = report["eps_"+endpoint]
            flag = endpoint+"_degenerate"
            key = endpoint+"_status"
            for row in candidates:
                row[key] = classify([row[interval]], eps, [row[flag]])
            if step_b:
                report[key+"_descriptive"] = classify(
                    [row[interval] for row in candidates], eps, [row[flag] for row in candidates])
                if not converged:
                    report[key] = "OPTIMIZATION_UNRELIABLE"
                    continue
            report[key] = classify([row[interval] for row in candidates], eps,
                                   [row[flag] for row in candidates],
                                   calibrated=_control(calibrated, policy, endpoint),
                                   converged=converged, supported=supported)
    return reports
