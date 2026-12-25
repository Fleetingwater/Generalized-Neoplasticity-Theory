"""Count-state bootstrap likelihood. No observation or outcome from the future.

Exchangeability permits binomial counts instead of one Bernoulli call per cell.
Each training path owns its own PCG64; the other axis indexes filter particles.
"""
from collections import Counter
from functools import lru_cache

import numpy as np

from .config import CFG, P, make_rng
from .sim_engine import _prices
from .surrogate import observation_logpmf


@lru_cache(maxsize=4096)
def _emission(y, bound):
    return np.array([observation_logpmf(y, n, P) for n in range(bound+1)])


REP = int(P["c_rep"] / P["c0"])


def credit_limits(theta, scenario):
    """A division costs REP times the mother's maintenance in both registered scenarios.

    After i S-equivalents, cap[i] is the largest affordable R-equivalent count.
    Use the exact integer price schedule even for nonintegral effective loads.
    """
    c = CFG["scenarios"][scenario]
    _, (b, _, _, _, _, s, r, ds, dr) = _prices(
        P["B"], P["c0"], c["c_k"], P["c_rep"], c["c_dup"], theta.loads)
    if not (ds == REP*s and dr == REP*r and 0 < s <= r < 2*s):
        raise ValueError("count lottery outside its proved price regime")
    bound = max(P["N0"], int(P["B"] / P["c0"]))
    return np.fromiter(((b-i*s)//r for i in range((REP+1)*bound+1)), np.int64)


def accept_counts(counts, applications, cap, streams):
    """Uniform permutation without replacement. Return S and R winner counts."""
    s, r = counts[..., 0], counts[..., 1]
    a, b = applications[..., 0], applications[..., 1]
    full = r + REP*b <= cap[s + REP*a]
    none = (r > cap[s+REP]) | ((a == 0) & (r+REP > cap[s]))
    out = np.where(full[..., None], applications, 0)
    partial = ~full & ~none
    if not partial.any():
        return out
    # Batch the prefix accounting, but keep EXACTLY the original shuffle width per
    # trajectory. Padding to the global width during the shuffle would advance PCG64.
    row, col = np.nonzero(partial)
    na, total = a[row, col], (a + b)[row, col]
    starts = np.r_[0, np.flatnonzero(np.diff(row)) + 1]
    ends = np.r_[starts[1:], row.size]
    widths = np.maximum.reduceat(total, starts)
    j = np.arange(widths.max())
    order = (j < na[:, None]).astype(np.int8) - ((j >= na[:, None]) & (j < total[:, None]))
    for i, start, end, width in zip(row[starts], starts, ends, widths):
        block = order[start:end, :width]
        block[:] = streams[i].permuted(block, axis=1)

    # At most 580 applicants under the registered budget. The cumulative
    # counts include the first rejected application, which we subtract below.
    left = np.cumsum(order == 1, axis=1, dtype=np.int32)
    right = np.cumsum(order == -1, axis=1, dtype=np.int32)
    ss, rr = s[row, col], r[row, col]
    rejected = rr[:, None] + REP*right > cap[ss[:, None] + REP*left]
    ix = np.arange(row.size), rejected.argmax(axis=1)
    ns = left[ix] - (order[ix] == 1)
    nr = right[ix] - (order[ix] == -1)
    # A rejected R costs less than two S, so at most one further S can win.
    ns += (ns < na) & (rr + REP*nr <= cap[ss + REP*ns + REP])
    out[row, col, 0], out[row, col, 1] = ns, nr
    return out


def _binomial(streams, trials, probabilities):
    return np.array([g.binomial(n,p) for g,n,p in zip(streams,trials,probabilities)])


def _parents(cdf, tickets):
    """Row-wise searchsorted(side='right') without adding floating point offsets."""
    width = cdf.shape[1]
    if width & (width - 1):
        return np.array([a.searchsorted(u, side="right") for a, u in zip(cdf, tickets)])
    # The last normalized cumulative weight is 1, every ticket is < 1.
    step = width // 2
    rows = np.arange(len(cdf))[:, None]
    indices = np.zeros(tickets.shape, dtype=np.intp)
    while step:
        indices += (cdf[rows, indices + step - 1] <= tickets) * step
        step //= 2
    return indices


def switching(theta, dose, n):
    a = dose[:, None] / P["u_max"]
    x = n / (n + P["N_fail"])
    values = []
    for block in np.asarray(theta.q).reshape(2, -1):
        q = block[0]
        if len(block) > 1:
            q = (1-a)*block[0] + a*block[1]
        if len(block) == 4:
            q = (1-x)*q + x*((1-a)*block[2] + a*block[3])
        values.append(np.broadcast_to(q, n.shape))
    return np.stack(values, axis=-1)


def transition(states, theta, scenario, dose, streams, cap):
    """Vectorized implementation of steps 2–5 on a batch of filtered S/R counts."""
    c = CFG["scenarios"][scenario]
    z = np.asarray(theta.loads)
    n = states[..., 0] + states[..., 1]
    requested = states @ (P["c0"] + c["c_k"] * z)
    phi = P["B"] / np.maximum(P["B"], requested)
    survival = (1-P["d0"]) * (1-P["lambda_starve"]*(1-phi))
    kill = P["d_max"] * dose[:,None,None] / (1+(z/P["K50"])**P["hill_n"])
    alive = _binomial(streams, states, survival[...,None]*(1-kill))
    rate = P["p0"] / (1 + c["gamma_burden"]*z)
    competition = 1 + np.asarray(theta.eta)*states[...,::-1]/P["N_fail"]
    applicants = _binomial(streams, alive, rate/competition)
    wins = accept_counts(states, applicants, cap, streams)
    new = alive + wins
    if any(theta.q):
        prob = switching(theta, dose, n)
        # Zero probabilities or zero trials consume no NumPy PCG64 draws.
        active = ((prob != 0) & (wins != 0)).any(axis=(1, 2))
        if active.all():
            changes = _binomial(streams, 2*wins, prob)
        else:
            changes = np.zeros_like(wins)
            if active.any():
                indices = np.flatnonzero(active)
                changes[indices] = _binomial([streams[i] for i in indices],
                                              2*wins[indices], prob[indices])
        new += changes[...,::-1] - changes
    return new


class Panel:
    """Hold only Y,u. A fixed panel can be re-used for every parameter poll."""
    def __init__(self, rows, labels, scenario, init, source_arm, split):
        self.y = np.asarray([row.y for row in rows], dtype=int)
        self.u = np.asarray([row.u for row in rows], dtype=float)
        self.init, self.scenario = init, scenario
        self.size = CFG["fit"]["particles"]
        self.bound = max(P["N0"], int(P["B"]/P["c0"]))
        self.seeds = []
        seen = Counter()
        for label in labels:
            g = make_rng(experiment="Q1_filter:"+init, scenario=scenario, kernel=source_arm,
                         policy=label, split=split, traj_idx=seen[label])
            self.seeds.append(g.bit_generator.state)
            seen[label] += 1
        if len(self.seeds) != len(rows) or self.u.shape != (len(rows),P["T"]):
            raise ValueError("invalid trajectory labels or action history")
        if self.y.shape != (len(rows),len(range(0,P["T"],P["delta_obs"]))):
            raise ValueError("expected complete training observations")
        self.logpmf = np.stack([_emission(i,self.bound) for i in range(int(self.y.max())+1)])

    def __call__(self, theta, *, start_row=0):
        cap = credit_limits(theta,self.scenario)
        streams = []
        for seed in self.seeds[start_row:]:
            bit = np.random.PCG64(0)
            bit.state = seed
            streams.append(np.random.Generator(bit))
        m = self.size
        states = np.empty((len(streams),m,2),dtype=np.int64)
        if self.init == "init_fixed_det":
            states[...,1] = round(P["N0"]*theta.r_fraction)
        else:
            states[...,1] = [g.binomial(P["N0"],theta.r_fraction,size=m) for g in streams]
        states[...,0] = P["N0"] - states[...,1]
        # Pre-draw independent multinomial resampling tickets, never future observations.
        tickets = np.array([g.random((self.y.shape[1]-1,m)) for g in streams])
        losses = np.zeros(len(streams))
        row = np.arange(len(streams))[:,None]
        gap = P["delta_obs"]
        for j, observed in enumerate(self.y[start_row:].T):
            if j:
                for t in range((j-1)*gap, j*gap):
                    states = transition(states, theta, self.scenario, self.u[start_row:, t], streams, cap)
            logs = self.logpmf[observed[:,None],states[..., 0] + states[..., 1]]
            peak = logs.max(axis=1)
            weights = np.exp(logs-peak[:,None])
            cdf = np.cumsum(weights,axis=1)
            losses -= peak + np.log(cdf[:,-1]/m)
            if j+1 < self.y.shape[1]:
                cdf /= cdf[:, -1:]
                parents = _parents(cdf, tickets[:, j])
                states = states[row,parents]
        if not np.isfinite(losses).all():
            raise ArithmeticError("filter produced a nonfinite score")
        return losses
