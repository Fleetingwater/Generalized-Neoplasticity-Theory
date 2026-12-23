"""Independent, addressed closed-loop paths with one compressed L2 record per batch."""
from dataclasses import fields
import json
import math
from time import perf_counter
from types import SimpleNamespace

import numpy as np

from .config import make_rng, P
from .sim_engine import Ledger, run
from .surrogate import rollout_closed_loop


def arm_name(kernel, rho):
    return kernel if rho is None else f"{kernel}:rho={rho}"


class Recorder:
    def __init__(self, folder):
        self.root = folder / "paths"
        self.root.mkdir()
        self.addresses = set()
        self.paths = 0
        self.max_residual = 0.0
        self.first_path_seconds = None
        self.simulation_seconds = 0.0

    def __call__(self, *, experiment, scenario, init, kernel, rho, policy, label,
                 split, count, theta=None):
        address = dict(experiment=f"{experiment}:{init}", scenario=scenario,
                       kernel=arm_name(kernel,rho), policy=label, split=split)
        key = tuple(address.values())
        if key in self.addresses:
            raise ValueError(f"duplicate batch address {key}")
        self.addresses.add(key)
        start = perf_counter()
        paths = []
        for i in range(count):
            rng = make_rng(**address, traj_idx=i)
            opts = dict(rng=rng, scenario=scenario, init=init)
            if theta is None:
                path = run(policy, kernel=kernel, rho=rho, **opts)
            else:
                path = rollout_closed_loop(theta,policy,**opts)
            if self.first_path_seconds is None:
                self.first_path_seconds = perf_counter()-start
            paths.append(path)
        self.simulation_seconds += perf_counter()-start
        data = {k: np.array([getattr(t,k) for t in paths])
                for k in ("n","u","y","total_copies","R_T","E_T","D_T")}
        data["obs_ticks"] = np.array(paths[0].obs_ticks)
        data["max_k"] = np.array([[(-1 if v is None else v) for v in t.max_k] for t in paths])
        data["tau_exit"] = np.array([(-1 if t.tau_exit is None else t.tau_exit) for t in paths])
        for field in fields(Ledger):
            data[field.name] = np.array([[getattr(e,field.name) for e in t.ledgers] for t in paths])
        if any(v.dtype.hasobject for v in data.values()):
            raise OverflowError("cannot archive numeric columns losslessly")
        error = np.abs(data["E_maint"]+data["E_rep"]+data["B_unused"]-P["B"]).max()
        if not error < P["ledger_atol"] or data["B_unused"].min() < 0:
            raise ArithmeticError("batch ledger failed")
        self.max_residual = max(self.max_residual,float(error))
        name = f"batch-{len(self.addresses):05d}.npz"
        np.savez_compressed(self.root/name,**data)
        with (self.root/"index.jsonl").open("a", encoding="utf8") as f:
            print(json.dumps(dict(address=address,count=count,file=name,
                                  max_residual=float(error)),allow_nan=False),file=f)
        self.paths += count
        return SimpleNamespace(**{k:data[k] for k in ("y","u","R_T","D_T","E_T")},
                               absolute_flux=data["absolute_flux"].sum(axis=1),
                               copy_residual=data["copy_residual"].sum(axis=1))
