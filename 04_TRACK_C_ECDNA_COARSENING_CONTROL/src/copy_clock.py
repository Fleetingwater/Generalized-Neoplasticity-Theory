"""WC11 individual-cell clock using the same NumPy draws as sim_engine.run.

The caller uses the scalar clock when copy_batch returns None. No policy
selection, model fitting or run authorization belongs to this backend.
"""
import ctypes as ct
from functools import lru_cache
from hashlib import sha256
import importlib.util
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory
import warnings

import numpy as np

from .config import CFG, P, TRACK, make_rng
from .kernels import EXACT, MENDELIAN, BINOMIAL, BETA, ZERO_FREE, EXTREME, UNCOUPLED, _parameter
from .policies import Constant, Periodic, Threshold
from .sim_engine import _prices


_ARMS = (EXACT, MENDELIAN, BINOMIAL, BETA, ZERO_FREE, EXTREME, UNCOUPLED)
_FIELDS = ("n", "total_copies", "max_k", "y", "requested", "spend", "deaths", "applicants",
           "divisions", "copies_removed", "copies_duplicated", "copy_residual", "absolute_flux")
_TICK = np.dtype([(name, np.int64) for name in _FIELDS] + [("u", np.float64)], align=True)


def _build_dir():
    path = TRACK.parent / "scripts" / "repo_setup.py"
    spec = importlib.util.spec_from_file_location("_copy_clock_setup", path)
    setup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup)
    work, _ = setup.read_config()
    folder = setup.external(work / "C" / "_build")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def _digest(path):
    if path.is_symlink():
        raise ValueError("refuse redirected cache or source")
    return sha256(path.read_bytes()).hexdigest()


@lru_cache(maxsize=1)
def _compiled():
    compiler = shutil.which("clang") or shutil.which("cc")
    rnglib = Path(np.__file__).parent / "random" / "lib" / "libnpyrandom.a"
    mathlib = Path(np.get_include()).parent / "lib" / "libnpymath.a"
    if not compiler or sys.platform == "win32" or not (rnglib.is_file() and mathlib.is_file()):
        return None
    import fcntl

    source = Path(__file__).with_suffix(".c")
    digest = _digest(source)
    base = _build_dir()
    name = f"clock-{sys.platform}-{platform.machine()}-{np.__version__}-{digest}"
    lock = base / (name + ".lock")
    lib = base / (name + (".dylib" if sys.platform == "darwin" else ".so"))
    checksum = base / (name + ".sha256")
    if any(p.is_symlink() for p in (lock, lib, checksum)):
        raise ValueError("unsafe cache path")
    try:
        with lock.open("a") as fd:
            fcntl.flock(fd, fcntl.LOCK_EX)
            if not (lib.is_file() and checksum.is_file()
                    and checksum.read_text().strip() == _digest(lib)):
                with TemporaryDirectory(dir=base) as tmp:
                    output = Path(tmp) / lib.name
                    options = (["-dynamiclib", "-undefined", "dynamic_lookup"]
                               if sys.platform == "darwin" else ["-shared", "-fPIC"])
                    command = [compiler, "-std=c11", "-O3", "-ffp-contract=off", *options,
                               f'-DGNT_SOURCE_SHA="{digest}"', "-I", sysconfig.get_path("include"),
                               "-I", np.get_include(), str(source), str(rnglib), str(mathlib),
                               "-lm", "-o", str(output)]
                    subprocess.run(command, check=True, cwd=tmp, timeout=60,
                                   env=dict(os.environ, TMPDIR=tmp, CLANG_MODULE_CACHE_PATH=tmp))
                    if digest != _digest(source):
                        raise ValueError("source changed while compiling")
                    output.replace(lib)
                    checksum.write_text(_digest(lib) + "\n")
            if checksum.read_text().strip() != _digest(lib) or digest != _digest(source):
                raise ValueError("copy clock checksum mismatch")
            loaded = ct.CDLL(str(lib))
            loaded.clock_sha.restype = ct.c_char_p
            if loaded.clock_sha() != digest.encode("ascii"):
                raise ValueError("copy clock source digest mismatch")
            loaded.clock_tick_size.restype = ct.c_size_t
            if loaded.clock_tick_size() != _TICK.itemsize:
                raise ValueError("incompatible copy clock record layout")
            fn = loaded.copy_clock
            fn.argtypes = [ct.c_void_p]*4 + [ct.c_int, ct.c_void_p]
            fn.restype = ct.c_int
            return fn
    except (OSError, subprocess.SubprocessError) as exc:
        warnings.warn(f"Native copy clock unavailable ({exc}), using scalar clock", RuntimeWarning)
        return None


def _policy(policy):
    # A subclass could implement an entirely different decision rule.
    if type(policy) is Constant:
        return [0, policy.dose]
    if type(policy) is Periodic and policy.on > 0 and policy.off > 0:
        return [1, policy.on, policy.off]
    if type(policy) is Threshold:
        return [3 if policy.forced else 2, policy.theta_hi, policy.theta_lo, CFG["Q3"]["max_on"]]
    return None


def copy_batch(indices, address, scenario, init, kernel, rho, policy):
    """Preserve the complete trajectory address, all tick columns and their order."""
    law = CFG["initial"][init]
    fixed = dict(N0=280, B=580, c0=1, c_rep=12, T=60, delta_obs=2, sigma_floor=2,
                 sigma_rel=.03, K50=2, hill_n=3, u_max=1)
    rule = _policy(policy)
    if (rule is None or kernel not in _ARMS or init != "init_fixed_det"
            or (law["k_S"], law["k_R"]) != (0, 6) or CFG["Q3"]["m"] != P["delta_obs"]
            or not 0 <= law["N_R"] <= P["N0"]
            or any(P[k] != value for k, value in fixed.items())):
        return None
    fn = _compiled()
    if fn is None:
        return None
    env = CFG["scenarios"][scenario]
    unit, prices = _prices(P["B"], P["c0"], env["c_k"], P["c_rep"], env["c_dup"], ())
    param = _parameter(kernel, rho)
    num, denom = (param.numerator, 2 * param.denominator) if kernel == MENDELIAN else (0, 1)
    costs = np.array([*prices, num, denom, P["N0"], law["N_R"]], np.int64)
    params = np.array([P["p0"], P["d0"], P["d_max"], P["lambda_starve"],
                       env["gamma_burden"], float(param or 0)], np.float64)
    action = np.array(rule, np.float64)
    bits = ct.pythonapi.PyCapsule_GetPointer
    bits.argtypes = [ct.py_object, ct.c_char_p]
    bits.restype = ct.c_void_p
    raw = np.zeros((len(indices), P["T"] + 1), _TICK)
    arm = _ARMS.index(kernel)
    args = (costs.ctypes.data, params.ctypes.data, action.ctypes.data, arm)
    for idx, row in zip(indices, raw):
        rng = make_rng(**address, traj_idx=idx)
        handle = bits(rng.bit_generator.capsule, b"BitGenerator")
        status = fn(handle, *args, row.ctypes.data)
        if status:
            raise ArithmeticError(f"integer clock invariant failed ({status})")
    book = raw[:, :-1]
    need, spend = book["requested"], book["spend"]
    paid = np.minimum(need, costs[0])
    phi = np.divide(paid, need, out=np.ones(need.shape), where=need > 0)
    return dict(n=raw["n"], total_copies=raw["total_copies"], max_k=raw["max_k"],
                y=book["y"][:, ::P["delta_obs"]], u=book["u"], requested=need / unit,
                E_maint=paid / unit, E_rep=spend / unit,
                B_unused=(costs[0] - paid - spend) / unit, phi_M=phi,
                **{name: book[name] for name in _FIELDS[6:]})
