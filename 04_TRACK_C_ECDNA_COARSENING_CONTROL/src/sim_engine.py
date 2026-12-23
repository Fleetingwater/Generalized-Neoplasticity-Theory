"""Shared five-stage clock for complementary inheritance and two-state controls."""
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
import math

import numpy as np

from .config import CFG, P
from .kernels import UNCOUPLED, sample


@dataclass(frozen=True)
class Ledger:
    E_maint: float
    E_rep: float
    B_unused: float
    requested: float
    phi_M: float
    deaths: int
    applicants: int
    divisions: int
    copies_removed: int | float
    copies_duplicated: int | float
    copy_residual: int | float
    absolute_flux: int | float

    def check(self, p):
        cost = math.fsum((self.E_maint, self.E_rep, self.B_unused))
        if (min(self.E_maint, self.E_rep, self.B_unused) < 0 or
                not abs(cost - p["B"]) < p["ledger_atol"]):
            raise ArithmeticError("resource ledger mismatch")


@dataclass(frozen=True)
class Trajectory:
    n: tuple
    y: tuple
    u: tuple
    obs_ticks: tuple
    max_k: tuple
    total_copies: tuple
    ledgers: tuple
    tau_exit: int | None
    R_T: int
    D_T: float
    E_T: float


def initialize(init, rng, process=None, theta=None):
    p = P if process is None else process
    spec = CFG["initial"][init]
    n = p["N0"]
    if init == "init_fixed_det":
        nr = spec["N_R"] if theta is None else round(n * theta.r_fraction)
    else:
        prob = spec["p_R"] if theta is None else theta.r_fraction
        nr = rng.binomial(n, prob)
    values = (spec["k_S"], spec["k_R"]) if theta is None else (0, 1)
    return np.repeat(np.array(values, dtype=np.int64), [n - nr, nr])


def sigma_obs(n, process=None):
    p = P if process is None else process
    return max(p["sigma_floor"], p["sigma_rel"] * n)


@lru_cache(maxsize=128)
def _prices(budget, c0, ck, rep, dup, levels):
    # Exact decimal units avoid order-dependent acceptance of the last request.
    b, a, h, r, d, *z = map(lambda x: Fraction(str(x)), (budget, c0, ck, rep, dup, *levels))
    costs = [b, a, h, r, d, *(a + h*t for t in z), *(r + d*t for t in z)]
    unit = math.lcm(*(x.denominator for x in costs))
    if min(costs) < 0:
        raise ValueError("negative cost or supply")
    return unit, tuple(int(x * unit) for x in costs)


def _loads(state, theta):
    return state if theta is None else np.asarray(theta.loads, dtype=float)[state]


def _total(loads, theta):
    # A population sum can exceed int64 even when every individual fits.
    return sum(map(int, loads)) if theta is None else math.fsum(loads)


def step(state, u, rng, *, kernel, scenario, theta=None, rho=None, process=None):
    """Settle one tick after the action has been selected. State contains copies or S/R indices."""
    p = P if process is None else process
    c = CFG["scenarios"][scenario]
    if (kernel == "surrogate") != (theta is not None) or not 0 <= u <= p["u_max"]:
        raise ValueError("invalid model or action")
    n = len(state)
    if state.ndim != 1 or state.dtype.kind not in "iu" or np.any(state < 0):
        raise ValueError("invalid population")
    loads = _loads(state, theta)
    levels = () if theta is None else tuple(theta.loads)
    unit, prices = _prices(p["B"], p["c0"], c["c_k"], p["c_rep"], c["c_dup"], levels)
    b, base, ck, rep, dup, *by_type = prices

    # 2. Pay everybody before any death. Keep pre-death counts for competition.
    if theta is None:
        requested = n*base + ck*_total(loads, theta)
    else:
        counts = np.bincount(state, minlength=2)
        requested = sum(int(counts[i])*by_type[i] for i in range(2))
    paid = min(requested, b)
    phi = paid / requested if requested else 1.0

    # 3. Independent survival conditional on the common maintenance fraction.
    drug = p["d_max"] * u / (1 + (loads / p["K50"]) ** p["hill_n"])
    survival = (1 - p["d0"]) * (1 - p["lambda_starve"] * (1 - phi)) * (1 - drug)
    alive = rng.random(n) < survival
    survivors = np.flatnonzero(alive)

    # 4. Permute applicants once. Unfunded survivors stay and the lottery continues.
    rate = p["p0"] / (1 + c["gamma_burden"] * loads[survivors])
    if theta is not None:
        types = state[survivors]
        rate /= 1 + np.asarray(theta.eta)[types] * counts[1-types] / p["N_fail"]
    applicants = survivors[rng.random(len(survivors)) < rate]
    balance = b - paid
    winners = []
    for i in rng.permutation(applicants):
        cost = rep + dup*int(state[i]) if theta is None else by_type[2 + int(state[i])]
        if cost <= balance:
            balance -= cost
            winners.append(i)
    idx = np.array(winners, dtype=np.intp)
    mothers = state[idx]
    remain = alive.copy()
    remain[idx] = False

    # 5. Replace funded mothers simultaneously. Do not feed new daughters back into this tick.
    if theta is None:
        left, right = sample(kernel, mothers, rng, rho)
        flux = [int(a)+int(b2)-2*int(m) for a,b2,m in zip(left,right,mothers)]
        if kernel != UNCOUPLED and any(flux):
            raise ArithmeticError("noncomplementary division")
    else:
        prob = theta.switch(mothers, u/p["u_max"], n/(n+p["N_fail"]))
        if np.any(prob):
            left, right = mothers ^ (rng.random((2, len(idx))) < prob)
        else:
            left = right = mothers
        # Effective loads are labels. Their changes do not represent molecules.
        flux = [float(theta.loads[a]+theta.loads[b2]-2*theta.loads[m])
                for a,b2,m in zip(left,right,mothers)]
    new = np.concatenate((state[remain], left, right))
    ledger = Ledger(paid/unit, (b-paid-balance)/unit, balance/unit, requested/unit, phi,
                    n-len(survivors), len(applicants), len(idx),
                    _total(loads[~alive], theta), _total(loads[idx], theta), sum(flux), sum(map(abs,flux)))
    ledger.check(p)
    if len(new) != n - ledger.deaths + ledger.divisions or not 0 <= len(new) <= 2*n:
        raise ArithmeticError("population mismatch")
    if theta is None:
        before, after = _total(state, None), _total(new, None)
        if after != before-ledger.copies_removed+ledger.copies_duplicated+ledger.copy_residual:
            raise ArithmeticError("copy ledger mismatch")
        if kernel != UNCOUPLED and not 0 <= after <= 2*before:
            raise ArithmeticError("copy bound")
    return new, ledger


def run(policy, *, kernel, scenario, init, rng, theta=None, rho=None, process=None):
    p = P if process is None else process
    state = initialize(init, rng, p, theta)
    ns, totals, maxima, ys, actions, times, ledgers = [], [], [], [], [], [], []
    for t in range(p["T"] + 1):
        loads = _loads(state, theta)
        ns.append(len(state))
        totals.append(_total(loads, theta))
        maxima.append(loads.max().item() if state.size else None)
        if t == p["T"]:
            break
        # 1. Observe only on grid points. Tuples contain native numbers, no state references.
        if t % p["delta_obs"] == 0:
            times.append(t)
            ys.append(max(0, round(len(state) + float(rng.normal(0, sigma_obs(len(state), p))))))
            action = float(policy.select_action(t, tuple(ys), tuple(actions)))
        actions.append(action)
        state, entry = step(state, action, rng, kernel=kernel, scenario=scenario,
                            theta=theta, rho=rho, process=p)
        ledgers.append(entry)
    exit_time = next((i for i,n in enumerate(ns) if n > p["N_fail"]), None)
    return Trajectory(tuple(ns), tuple(ys), tuple(actions), tuple(times), tuple(maxima),
                      tuple(totals), tuple(ledgers), exit_time, int(exit_time is not None),
                      sum(ns)/((p["T"]+1)*p["N_fail"]), math.fsum(actions))
