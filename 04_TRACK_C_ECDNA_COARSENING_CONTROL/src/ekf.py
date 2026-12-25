"""Deterministic causal moment/EKF objective for WC11.

The fixed-count generator uses exact discrete actions and an integer ledger.
Here only the fitted predictive score is approximated. At a budget boundary
we use the clipped first normal moment and a separate binding projection for
the allocation covariance. The half-division rounding correction is fixed.
"""
import ctypes as ct
from functools import lru_cache
from hashlib import sha256
import math
import os
from pathlib import Path
import platform
import runpy
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import warnings

import numpy as np

from .config import CFG, P, TRACK


def _build_dir():
    # Use the repository's layout checks without adding import search paths.
    setup = runpy.run_path(str(TRACK.parent / "scripts" / "repo_setup.py"))
    work, _ = setup["read_config"]()
    folder = setup["external"](work / "C" / "_build")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return folder


def _digest(path):
    if path.is_symlink():
        raise ValueError("source or build artifact redirected")
    return sha256(path.read_bytes()).hexdigest()


def _load(path, digest):
    lib = ct.CDLL(str(path))
    lib.moment_sha.restype = ct.c_char_p
    if lib.moment_sha() != digest.encode("ascii"):
        raise ValueError("cached library does not match the moment source")
    lib.batch.argtypes = [ct.c_int] + [ct.c_void_p] * 5 + [ct.c_int]
    lib.batch.restype = None
    return lib


@lru_cache(maxsize=1)
def native_library():
    """Build on first use outside Git. A portable reference remains available."""
    compiler = shutil.which("clang") or shutil.which("cc")
    if compiler is None or sys.platform == "win32":
        return None
    source = Path(__file__).with_name("moment.c")
    digest = _digest(source)
    mac = sys.platform == "darwin"
    suffix = ".dylib" if mac else ".so"
    name = f"moment-{sys.platform}-{platform.machine()}-{digest}"
    options = (["-dynamiclib", "-framework", "Accelerate"] if mac
               else ["-shared", "-fPIC", "-lm"])
    try:
        import fcntl

        folder = _build_dir()
        library = folder / (name + suffix)
        check = folder / (name + ".sha256")
        lock = folder / (name + ".lock")
        if any(p.is_symlink() for p in (library, check, lock)):
            raise ValueError("unsafe cache path")
        with lock.open("a") as fd:
            fcntl.flock(fd, fcntl.LOCK_EX)
            if not (library.is_file() and check.is_file()
                    and _digest(library) == check.read_text(encoding="ascii").strip()):
                with TemporaryDirectory(dir=folder) as temporary:
                    binary = Path(temporary) / library.name
                    command = [compiler, "-std=c11", "-O3", "-ffp-contract=off",
                               "-fno-math-errno", f'-DGNT_SOURCE_SHA="{digest}"',
                               str(source), *options, "-o", str(binary)]
                    subprocess.run(command, cwd=temporary, check=True, timeout=60,
                                   env=dict(os.environ, TMPDIR=temporary,
                                            CLANG_MODULE_CACHE_PATH=temporary))
                    if _digest(source) != digest:
                        raise ValueError("moment source changed during build")
                    output = _digest(binary)
                    binary.replace(library)
                    check.write_text(output + "\n", encoding="ascii")
            return _load(library, digest)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        warnings.warn(f"Native EKF unavailable ({exc}), using the NumPy objective",
                      RuntimeWarning, stacklevel=2)
        return None


def _settings(scenario):
    # Guard every constant specialized by moment.c and the NumPy reference.
    fixed = dict(T=60, delta_obs=2, N0=280, N_fail=340, B=580, c0=1, c_rep=12,
                 d0=.03, lambda_starve=.5, u_max=1, sigma_floor=2, sigma_rel=.03,
                 K50=2, hill_n=3, d_max=.22)
    env = CFG["scenarios"][scenario]
    c = env["c_k"]
    if (any(P[k] != v for k, v in fixed.items()) or env["gamma_burden"] != c
            or env["c_dup"] != P["c_rep"] * c):
        raise ValueError("incompatible WC11 moment model")
    return P["B"], c


def _inputs(Y, U):
    y, u = np.asarray(Y), np.asarray(U)
    if (y.ndim != 2 or not len(y) or y.shape[1] != 30 or u.shape != (len(y), 60)
            or not np.isfinite(y).all() or np.any(y < 0)
            or np.any(y > np.iinfo(np.int32).max) or np.any(y != np.floor(y))
            or not np.isfinite(u).all() or np.any(u < 0) or np.any(u > 1)):
        raise ValueError("expected complete observation and action panels")
    return np.ascontiguousarray(y, dtype=np.int32), np.ascontiguousarray(u, dtype=float)


def _pack(theta, c):
    z, w = theta.loads
    q = theta.q
    if len(q) == 2:
        q = (q[0], q[0], q[1], q[1])
    if len(q) == 4:
        q = 2*q[:2] + 2*q[2:]
    return np.array([1+c*z, 1+c*w, P["p0"]/(1+c*z), P["p0"]/(1+c*w),
                     .22/(1+(z/2)**3), .22/(1+(w/2)**3),
                     round(P["N0"]*theta.r_fraction), *q, *theta.eta], dtype=float)


def evaluate(theta, Y, U, scenario, *, terms=False, reference=False, audit=None):
    """Return the total score or the M by 30 matrix, before each correction."""
    _, c = _settings(scenario)
    y, u = _inputs(Y, U)
    lib = None if reference else native_library()
    if lib is None:
        values = _reference(theta, y, u, scenario, audit=audit)
    else:
        packed = _pack(theta, c)
        values = np.empty((len(y), 30))
        for first in range(0, len(y), 1200):
            stop = min(first + 1200, len(y))
            out = np.empty((30, stop-first))
            stats = np.empty(2)
            lib.batch(stop-first, y[first:stop].ctypes.data, u[first:stop].ctypes.data,
                      packed.ctypes.data, out.ctypes.data, stats.ctypes.data,
                      int(audit is not None))
            values[first:stop] = out.T
            if audit is not None:
                audit.append((int(stats[0]), float(stats[1])))
    if not np.isfinite(values).all():
        raise ArithmeticError("nonfinite moment likelihood")
    return values if terms else float(values.T.copy().sum())


def _reference(theta, Y, U, scenario, audit=None):
    """Independent batched NumPy recursion. Work in units of 12 RU."""
    B, c = _settings(scenario)
    N0, REP, FAIL = P["N0"], P["c_rep"], P["N_fail"]
    z, w = theta.loads
    m1, m2 = 1+c*z, 1+c*w
    a, b = P["p0"]/m1, P["p0"]/m2
    d, e = .22/(1+(z/2)**3), .22/(1+(w/2)**3)
    h, j = (v/FAIL for v in theta.eta)
    q = theta.q
    nq = len(q)
    nrows = len(Y)
    y = Y.T
    u = U.T.astype(float, copy=False)
    r = np.full(nrows, round(N0*theta.r_fraction), float)
    s = N0-r
    V = W = C = 0.
    ls = np.empty((30, nrows))
    for t in range(59):
        n = s+r
        if not t % 2:
            # Score before conditioning. Unit rounding approximated by added variance.
            h1 = V+C
            h2 = C+W
            F = np.maximum(2., .03*n)**2+1/12+h1+h2
            error = y[t//2]-n
            ls[t//2] = .5*(np.log(2*np.pi*F)+error*error/F)
            if t == 58:
                break
            l1 = h1/F
            l2 = h2/F
            s = np.maximum(0., s+l1*error)
            r = np.maximum(0., r+l2*error)
            V = V-l1*h1
            W = W-l2*h2
            C = C-l1*h2
            n = s+r
        dose = u[t]
        m = m1*s+m2*r
        denom = np.maximum(B, m)
        phi = B/denom
        surv = .485*(1.+phi)
        sg = -.485*phi/denom*(m>B)
        v1 = 1-d*dose
        v2 = 1-e*dose
        p1 = surv*v1
        p2 = surv*v2
        S = s*p1
        R = r*p2
        # Jacobian of survival with pre-death competition.
        t1 = s*v1*sg
        t2 = r*v2*sg
        a11 = p1+t1*m1
        a12 = t1*m2
        a21 = t2*m1
        a22 = p2+t2*m2
        if nq == 8:
            f1 = 1/(1+h*r)
            f2 = 1/(1+j*s)
            k1 = a*f1
            k2 = b*f2
            x = S*k1
            z0 = R*k2
            b12 = k1*a12-x*h*f1
            b21 = k2*a21-z0*j*f2
        else:
            k1 = a
            k2 = b
            x = S*a
            z0 = R*b
            b12 = a*a12
            b21 = b*a21
        b11 = k1*a11
        b22 = k2*a22
        # Proportional funding of expected applications, one-sided derivative at kinks.
        request = np.maximum(1e-12, m1*x+m2*z0)
        # Independent NumPy check of the normal limited first moment.
        sd = np.sqrt(m1*m1*x*(1-p1*k1)+m2*m2*z0*(1-p2*k2))
        # Work in price-equivalent units. avg is 1/12 of the mean request price.
        apps = np.maximum(1e-12, x+z0)
        avg = request/apps
        limit = np.maximum((B-m)/REP-.5*avg, 0.)
        db1 = -m1/REP-.5*((m1-avg)*b11+(m2-avg)*b21)/apps
        db2 = -m2/REP-.5*((m1-avg)*b12+(m2-avg)*b22)/apps
        tnorm = (limit-request)/np.maximum(sd, 1e-100)
        cdf = np.array([.5*math.erfc(-v/math.sqrt(2)) for v in tnorm])
        pdf = np.exp(-.5*tnorm**2)/math.sqrt(2*math.pi)
        f = np.clip((request*cdf+limit*(1-cdf)-sd*pdf)/request, 0, 1)
        scale = -((limit>0)&(limit<request)).astype(float)/request
        ds1 = (m1**2*((1-2*p1*k1)*b11+(p1*k1)**2)+m2**2*(1-2*p2*k2)*b21)/(2*np.maximum(sd, 1e-100))
        ds2 = (m1**2*(1-2*p1*k1)*b12+m2**2*((1-2*p2*k2)*b22+(p2*k2)**2))/(2*np.maximum(sd, 1e-100))
        df1 = np.where(f>0, ((cdf-f)*(m1*b11+m2*b21)+(1-cdf)*db1-pdf*ds1)/request, 0)
        df2 = np.where(f>0, ((cdf-f)*(m1*b12+m2*b22)+(1-cdf)*db2-pdf*ds2)/request, 0)
        b11 = b11*f+x*df1
        b12 = b12*f+x*df2
        b21 = b21*f+z0*df1
        b22 = b22*f+z0*df2
        x = x*f
        z0 = z0*f
        corr = 0.
        if nq == 2:
            q1, q2 = q
        elif nq == 4:
            q1 = q[0]+dose*(q[1]-q[0])
            q2 = q[2]+dose*(q[3]-q[2])
        else:
            q1 = q[0]+dose*(q[1]-q[0])
            q2 = q[4]+dose*(q[5]-q[4])
            dq1 = q[2]+dose*(q[3]-q[2])-q1
            dq2 = q[6]+dose*(q[7]-q[6])-q2
            inv = 1/(FAIL+n)
            corr = 2*FAIL*inv*inv*(dq2*z0-dq1*x)
            q1 = q1+dq1*n*inv
            q2 = q2+dq2*n*inv
        L = 1-2*q1
        M = 2*q2
        i11 = a11+L*b11+M*b21+corr
        i12 = a12+L*b12+M*b22+corr
        i21 = a11+a21+b11+b21-i11
        i22 = a12+a22+b12+b22-i12
        # First-order random-application projection to the binding budget.
        # J = f(I - a m^T/(m^T a)) there, I when slack. Includes survival cross terms.
        vs = S*(1-p1)
        vr = R*(1-p2)
        ax = S*k1
        az = R*k2
        xx = ax*(1-p1*k1)
        zz = az*(1-p2*k2)
        fb = np.clip(limit/request, 0, 1)
        j11 = fb+scale*fb*ax*m1
        j12 = scale*fb*ax*m2
        j21 = scale*fb*az*m1
        j22 = fb+scale*fb*az*m2
        g11 = L*j11+M*j21
        g12 = L*j12+M*j22
        g21 = j11+j21-g11
        g22 = j12+j22-g12
        # S/R sampling without replacement projected along (m2,-m1)/mean(m).
        # H = f(1-f) ax az/(n-1); below one expected applicant set H=0.
        napps = ax+az
        H = fb*(1-fb)*ax*az/np.where(napps>1, napps-1, 1.)*(napps>1)
        invbar = napps/request
        h1 = (L*m2-M*m1)*invbar
        h2 = (m2-m1)*invbar-h1
        switch = 2*(x*q1*(1-q1)+z0*q2*(1-q2))
        q11 = vs+2*vs*k1*g11+xx*g11*g11+zz*g12*g12+H*h1*h1+switch
        q22 = vr+2*vr*k2*g22+xx*g21*g21+zz*g22*g22+H*h2*h2+switch
        q12 = vs*k1*g21+vr*k2*g12+xx*g11*g21+zz*g12*g22+H*h1*h2-switch
        if audit is not None:
            bind = (limit>0)&(limit<request)
            if bind.any():
                w11 = xx*j11**2+zz*j12**2+H*(m2*invbar)**2
                w22 = xx*j21**2+zz*j22**2+H*(m1*invbar)**2
                w12 = xx*j11*j21+zz*j12*j22-H*m1*m2*invbar**2
                rem = REP**2*(m1*m1*w11+2*m1*m2*w12+m2*m2*w22)
                audit.append((int(bind.sum()), float(max(abs(rem[bind])))))
        g = i11*V+i12*C
        k = i11*C+i12*W
        V, W, C = (i11*g+i12*k+q11, i21*i21*V+2*i21*i22*C+i22*i22*W+q22,
               i21*g+i22*k+q12)
        s, r = S+L*x+M*z0, R+(1-L)*x+(1-M)*z0
    return ls.T
