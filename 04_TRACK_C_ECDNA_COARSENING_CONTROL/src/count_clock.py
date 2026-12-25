"""Count-state replay of the same five-stage clock for exchangeable S/R cells."""
from functools import partial

import numpy as np

from .config import CFG, P, make_rng
from .kernels import EXACT
from .sim_engine import _prices, sigma_obs
from .surrogate import Theta


def lottery(a, b, balance, ds, dr, rng):
    """Counts from a single uniform permutation, skipping unaffordable entries.

    When both types can be paid, the prefix of length floor(balance / dr)
    must fit. Draw its S count without replacement. The remaining order is
    still uniformly random. Once R is too dear only S can ever be accepted.
    """
    if not 0 < ds <= dr:
        raise ValueError("division prices must be positive and ordered")
    if a * ds + b * dr <= balance:
        return a, b
    x = y = 0
    while balance >= dr and a and b:
        length = min(a + b, balance // dr)
        left = int(rng.hypergeometric(a, b, length))
        right = length - left
        x += left
        y += right
        a -= left
        b -= right
        balance -= left * ds + right * dr
    if a:
        x += min(a, balance // ds)
    elif b:
        y += min(b, balance // dr)
    return x, y


def _switch(q, direction, action, population):
    half = len(q) // 2
    i = direction * half
    if half == 1:
        return q[i]
    value = (1 - action) * q[i] + action * q[i + 1]
    if half == 4:
        density = population / (population + P["N_fail"])
        high = (1 - action) * q[i + 2] + action * q[i + 3]
        value = (1 - density) * value + density * high
    return value


def count_batch(indices, address, scenario, init, policy, theta):
    """Run K0, active two-type truth or fitted alternatives. No hidden state reaches a policy."""
    integer = theta is None
    if integer:
        if address["kernel"] != EXACT:
            raise ValueError("multicopy generator cannot use the two-state clock")
        theta = Theta.exact(init)
        levels = (CFG["initial"][init]["k_S"], CFG["initial"][init]["k_R"])
    else:
        levels = theta.loads
    zs, zr = levels
    c = CFG["scenarios"][scenario]
    unit, (budget, _, _, _, _, cs, cr, ds, dr) = _prices(
        P["B"], P["c0"], c["c_k"], P["c_rep"], c["c_dup"], levels)
    keep = 1 - P["d0"]
    kill_s, kill_r = (P["d_max"] / (1 + (z / P["K50"]) ** P["hill_n"]) for z in levels)
    rate_s, rate_r = (P["p0"] / (1 + c["gamma_burden"] * z) for z in levels)
    eta_s, eta_r = theta.eta
    switch = any(theta.q)
    tmax, gap, n0 = P["T"], P["delta_obs"], P["N0"]
    start = partial(make_rng, **address)
    trajectories, ledgers, observations, actions = [], [], [], []
    for i in indices:
        rng = start(traj_idx=i)
        bino = rng.binomial
        r = (round(n0 * theta.r_fraction) if init == "init_fixed_det"
             else bino(n0, theta.r_fraction))
        s = n0 - r
        y, u, states, entries = [], [], [], []
        for t in range(tmax + 1):
            n = s + r
            states.append((n, s * zs + r * zr, zr if r else zs if s else -1))
            if t == tmax:
                break
            if t % gap == 0:
                y.append(max(0, round(n + rng.normal(0, sigma_obs(n)))))
                dose = float(policy.select_action(t, tuple(y), tuple(u)))
                if not 0 <= dose <= P["u_max"]:
                    raise ValueError("invalid action")
            u.append(dose)
            requested = s * cs + r * cr
            paid = min(requested, budget)
            phi = paid / requested if requested else 1.
            base = keep * (1 - P["lambda_starve"] * (1 - phi))
            alive_s = bino(s, base * (1 - dose * kill_s))
            alive_r = bino(r, base * (1 - dose * kill_r))
            # Competition counts are the pre-death counts.
            applicants_s = bino(alive_s, rate_s / (1 + eta_s * r / P["N_fail"]))
            applicants_r = bino(alive_r, rate_r / (1 + eta_r * s / P["N_fail"]))
            x, z = lottery(applicants_s, applicants_r, budget - paid, ds, dr, rng)
            spend = x * ds + z * dr
            balance = budget - paid - spend
            if balance < 0 or paid + spend + balance != budget:
                raise ArithmeticError("integer budget mismatch")
            sr = rs = 0
            if switch:
                a = dose / P["u_max"]
                sr = bino(2 * x, _switch(theta.q, 0, a, n))
                rs = bino(2 * z, _switch(theta.q, 1, a, n))
            # For surrogates this records movements in effective load, not molecules.
            entries.append((paid / unit, spend / unit, balance / unit, requested / unit,
                            phi, n - alive_s - alive_r, applicants_s + applicants_r, x + z,
                            (s - alive_s) * zs + (r - alive_r) * zr, x * zs + z * zr,
                            (sr - rs) * (zr - zs), (sr + rs) * (zr - zs)))
            s, r = alive_s + x - sr + rs, alive_r + z + sr - rs
            if s < 0 or r < 0:
                raise ArithmeticError("negative population")
        trajectories.append(states)
        ledgers.append(entries)
        observations.append(y)
        actions.append(u)
    state = np.asarray(trajectories)
    book = np.asarray(ledgers)
    load = np.int64 if integer else np.float64
    return dict(n=state[:, :, 0].astype(np.int32), total_copies=state[:, :, 1].astype(load),
                max_k=state[:, :, 2].astype(load), y=np.asarray(observations, dtype=np.int32),
                u=np.asarray(actions), E_maint=book[:, :, 0], E_rep=book[:, :, 1],
                B_unused=book[:, :, 2], requested=book[:, :, 3], phi_M=book[:, :, 4],
                deaths=book[:, :, 5].astype(np.int32), applicants=book[:, :, 6].astype(np.int32),
                divisions=book[:, :, 7].astype(np.int32),
                copies_removed=book[:, :, 8].astype(load), copies_duplicated=book[:, :, 9].astype(load),
                copy_residual=book[:, :, 10].astype(load), absolute_flux=book[:, :, 11].astype(load))
