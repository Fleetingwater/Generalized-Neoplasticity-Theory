"""Independent addressed paths. One lossless indexed archive per complete batch."""
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import fields
import json
import math
import multiprocessing
from time import perf_counter
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np

from .config import CFG, P, make_rng
from .kernels import EXACT, UNCOUPLED
from .sim_engine import Ledger, run


def arm_name(kernel, rho):
    return kernel if rho is None else f"{kernel}:rho={rho}"


def _batch(indices, address, scenario, init, kernel, rho, policy, theta, predictor):
    if theta is not None:
        if predictor is None:
            raise PermissionError("no prediction engine on the discrete policy route")
        return predictor(indices, address, scenario, init, policy, theta)
    if address["experiment"].split(":")[0] in ("Q2", "Q3", "Q1_data"):
        from .copy_clock import copy_batch
        panel = copy_batch(indices, address, scenario, init, kernel, rho, policy)
        if panel is not None:
            return panel
    paths = [run(policy, kernel=kernel, rho=rho, scenario=scenario, init=init,
                 rng=make_rng(**address, traj_idx=i)) for i in indices]
    data = {k: np.array([getattr(t, k) for t in paths])
            for k in ("n", "u", "y", "total_copies")}
    data["max_k"] = np.array([[(-1 if v is None else v) for v in t.max_k] for t in paths])
    for field in fields(Ledger):
        data[field.name] = np.array([[getattr(e, field.name) for e in t.ledgers] for t in paths])
    return data


def _check(data, kernel, surrogate):
    if any(v.dtype.hasobject or not np.isfinite(v).all() for v in data.values()):
        raise OverflowError("cannot archive numeric columns losslessly")
    costs = [data[k] for k in ("E_maint", "E_rep", "B_unused")]
    error = np.abs(sum(costs) - P["B"]).max()
    if not error < P["ledger_atol"] or any(v.min() < 0 for v in costs):
        raise ArithmeticError("batch ledger failed")
    n = data["n"]
    if (np.any(n < 0) or np.any(n[:, 1:] > 2 * n[:, :-1])
            or not np.array_equal(np.diff(n), data["divisions"] - data["deaths"])
            or np.any(data["divisions"] > data["applicants"])):
        raise ArithmeticError("population ledger failed")
    change = data["copies_duplicated"] - data["copies_removed"] + data["copy_residual"]
    actual = np.diff(data["total_copies"])
    if surrogate:
        # Effective loads, summed in binary64.
        if not np.allclose(change, actual, rtol=1e-12, atol=1e-11):
            raise ArithmeticError("effective load ledger failed")
    elif not np.array_equal(actual, change):
        raise ArithmeticError("copy ledger mismatch")
    elif kernel != UNCOUPLED and np.any(data["absolute_flux"]):
        raise ArithmeticError("complementary arm has a copy imbalance")
    return float(error)


def _archive(path, data):
    # Level 1 compresses repeated zero and constant fields without losing precision.
    with ZipFile(path, "x", ZIP_DEFLATED, compresslevel=1) as archive:
        for field, values in data.items():
            # Integer population sizes never exceed B/c0. Do not narrow copy counts.
            if field in ("n", "deaths", "applicants", "divisions") and (
                    values.min() >= 0 and values.max() < 32768):
                values = values.astype(np.int16)
            with archive.open(field + ".npy", "w") as member:
                np.lib.format.write_array(member, values, allow_pickle=False)


class Recorder:
    def __init__(self, folder, workers=1, *, gate_cells=None, route=None, predictor=None):
        if route != "s1_prediction" and predictor is not None:
            raise PermissionError("the discrete policy route has no predictor")
        self.predictor = predictor
        self.route = route
        self.writing = ThreadPoolExecutor(max_workers=2)
        self.pending = []
        if gate_cells is not None:
            raise PermissionError('legacy joint gate closed')
        self.root = folder / "paths"
        self.root.mkdir()
        self.addresses = set()
        self.paths = 0
        self.max_residual = 0.0
        self.first_path_seconds = None
        self.simulation_seconds = 0.0
        self.workers = workers
        self.pool = None
        if workers > 1:
            self.pool = ProcessPoolExecutor(
                max_workers=workers, mp_context=multiprocessing.get_context("spawn"))

    def close(self):
        if self.pool is not None:
            self.pool.shutdown()
            self.pool = None
        self.writing.shutdown()
        for job in self.pending:
            job.result()
        self.pending.clear()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def __call__(self, *, experiment, scenario, init, kernel, rho, policy, label,
                 split, count, theta=None):
        if self.route is not None:
            from .routing import authorize
            authorize(self.route, experiment, scenario, init, kernel, rho, split, theta)
            if count != CFG["budget"]["M_" + split.removeprefix("iid_")]:
                raise ValueError("unregistered sample budget")
        else:
            raise PermissionError("legacy joint run closed after Step A")
        address = dict(experiment=f"{experiment}:{init}", scenario=scenario,
                       kernel=arm_name(kernel, rho), policy=label, split=split)
        key = tuple(address.values())
        if key in self.addresses:
            raise ValueError(f"duplicate batch address {key}")
        self.addresses.add(key)
        start = perf_counter()
        args = (address, scenario, init, kernel, rho, policy, theta, self.predictor)
        if self.pool is None:
            data = _batch(range(count), *args)
        else:
            step = math.ceil(count / self.workers)
            tasks = [self.pool.submit(_batch, range(i, min(count, i + step)), *args)
                     for i in range(0, count, step)]
            # Order by trajectory address, never by completion time.
            pieces = [task.result() for task in tasks]
            data = {k: np.concatenate([piece[k] for piece in pieces]) for k in pieces[0]}
        elapsed = perf_counter() - start
        if self.first_path_seconds is None:
            self.first_path_seconds = elapsed / count
        self.simulation_seconds += elapsed
        error = _check(data, kernel, theta is not None)
        self.max_residual = max(self.max_residual, error)
        exits = data["n"] > P["N_fail"]
        data["R_T"] = exits.any(1).astype(np.int8)
        data["tau_exit"] = np.where(data["R_T"], exits.argmax(1), -1)
        data["E_T"] = np.array([math.fsum(row) for row in data["u"]])
        data["D_T"] = data["n"].sum(1) / ((P["T"] + 1) * P["N_fail"])
        data["obs_ticks"] = np.arange(0, P["T"], P["delta_obs"])
        name = f"batch-{len(self.addresses):05d}.npz"
        if len(self.pending) >= 3:
            self.pending.pop(0).result()
        self.pending.append(self.writing.submit(_archive, self.root / name, data))
        if len(self.addresses) % 100 == 0:
            print(self.root.parent.name, len(self.addresses), "batches", self.paths+count,
                  "paths", round(self.simulation_seconds, 2), "simulation s", flush=True)
        with (self.root / "index.jsonl").open("a", encoding="utf8") as f:
            print(json.dumps(dict(address=address, count=count, file=name, max_residual=error),
                             allow_nan=False), file=f)
        self.paths += count
        return SimpleNamespace(**{k: data[k] for k in ("y", "u", "R_T", "D_T", "E_T")},
                               max_residual=error, absolute_flux=data["absolute_flux"].sum(axis=1),
                               copy_residual=data["copy_residual"].sum(axis=1))
