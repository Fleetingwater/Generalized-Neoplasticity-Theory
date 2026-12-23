"""Q1. Nested S/R alternatives and sequential likelihood with rounded observations."""
from collections import Counter
from dataclasses import dataclass
import math

import numpy as np

from .config import CFG, make_rng
from .sim_engine import initialize, run, step


FIT = CFG["fit"]
DEFAULT_SCENARIO = next(iter(CFG["scenarios"]))


@dataclass(frozen=True)
class Theta:
    """q consists of two directional blocks. Enhanced order is 00,10,01,11."""
    loads: tuple[float, float]
    r_fraction: float
    q: tuple[float, ...]
    eta: tuple[float, float] = (0.0, 0.0)

    def __post_init__(self):
        for key in ("loads", "q", "eta"):
            object.__setattr__(self, key, tuple(map(float, getattr(self, key))))
        if len(self.loads) != 2 or not 0 <= self.loads[0] <= self.loads[1] <= FIT["z_max"]:
            raise ValueError("invalid S/R effective loads")
        if len(self.q) not in (2, 4, 8) or not all(0 <= v <= 1 for v in (*self.q, self.r_fraction)):
            raise ValueError("invalid switching model or probability")
        if (len(self.eta) != 2 or any(not 0 <= v <= FIT["eta_max"] for v in self.eta)
                or (len(self.q) != 8 and any(self.eta))):
            raise ValueError("competition requires the enhanced family")

    @property
    def n_params(self):
        return 3 + len(self.q) + (2 if len(self.q) == 8 else 0)

    @classmethod
    def exact(cls, init="init_fixed_det"):
        law = CFG["initial"][init]
        r = law["N_R"] / CFG["process"]["N0"] if "N_R" in law else law["p_R"]
        return cls((law["k_S"], law["k_R"]), r, (0.0, 0.0))

    @classmethod
    def true_two_type(cls, init="init_fixed_det"):
        base = cls.exact(init)
        return cls(base.loads, base.r_fraction, tuple(CFG["Q1"]["true_two_type_q"]))

    def switch(self, i, a, x):
        """x and the cross-type competition counts are fixed before deaths."""
        i = np.asarray(i, dtype=np.intp)
        q = np.asarray(self.q).reshape(2, -1)
        if q.shape[1] == 1:
            return q[:, 0][i]
        z = (1-a)*q[:, 0] + a*q[:, 1]
        if q.shape[1] == 4:
            z = (1-x)*z + x*((1-a)*q[:, 2] + a*q[:, 3])
        return z[i]


def rollout_closed_loop(theta, policy, *, rng, scenario=DEFAULT_SCENARIO,
                        init="init_fixed_det", process=None):
    """The engine draws new observations and lets the policy react to those only."""
    return run(policy, kernel="surrogate", scenario=scenario, init=init, rng=rng,
               theta=theta, process=process)


def _log_cdf(z):
    tail = math.erfc(-z / math.sqrt(2)) / 2
    if tail:
        return math.log(tail)
    # Mills expansion beyond erfc underflow. Never floor an observation probability.
    inv = 1 / (z*z)
    return (-z*z/2 - math.log(-z) - math.log(2*math.pi)/2
            + math.log1p(inv*(-1 + inv*(3 + inv*(-15 + inv*105)))))


def observation_logpmf(y, n, process):
    """Zero includes the entire left tail. Reflect positive tails for stable subtraction."""
    if y < 0 or y != int(y):
        raise ValueError("expected a nonnegative integer observation")
    sd = max(process["sigma_floor"], process["sigma_rel"]*n)
    if y == 0:
        return _log_cdf((0.5-n)/sd)
    d = -abs(y-n)
    hi = _log_cdf((d+0.5)/sd)
    lo = _log_cdf((d-0.5)/sd)
    return hi + math.log(-math.expm1(lo-hi))


def _filter(theta, tr, scenario, init, rng, p, count):
    """Bootstrap filter. Score before conditioning, then propagate with past actions."""
    gap = p["delta_obs"]
    if not 1 <= len(tr.y) <= len(range(0, p["T"], gap)) or len(tr.u) < gap*(len(tr.y)-1):
        raise ValueError("observations must start at zero with complete action prefixes")
    states = [initialize(init, rng, process=p, theta=theta) for _ in range(count)]
    terms = []
    for j, y in enumerate(tr.y):
        if j:
            # No u at or after j*gap is conditioned on here.
            for t in range((j-1)*gap, j*gap):
                states = [step(s, tr.u[t], rng, kernel="surrogate", scenario=scenario,
                               theta=theta, process=p)[0] for s in states]
        logs = np.array([observation_logpmf(y, len(s), p) for s in states])
        peak = logs.max()
        weights = np.exp(logs-peak)
        total = weights.sum()
        terms.append(-float(peak + math.log(total/count)))
        if j+1 < len(tr.y):
            parents = rng.choice(count, count, replace=True, p=weights/total)
            states = [states[a].copy() for a in parents]
    return terms


def _names(trajectories, labels):
    labels = ("pooled",)*len(trajectories) if labels is None else tuple(labels)
    if not labels or len(labels) != len(trajectories):
        raise ValueError("supply one policy label per path")
    return labels


def causal_predictive_nll(theta, trajectories, *, scenario=DEFAULT_SCENARIO,
                          init="init_fixed_det", split="train", policy_names=None,
                          particles=None, process=None, return_terms=False,
                          source_arm="surrogate"):
    """Sum path NLLs, or return [trajectory, observation] NLL terms. Only y,u are read."""
    count = FIT["particles"] if particles is None else particles
    if not isinstance(count, int) or count <= 0:
        raise ValueError("positive particle count required")
    p = CFG["process"] if process is None else process
    rows = tuple(trajectories)
    labels = _names(rows, policy_names)
    seen = Counter()
    terms = []
    for tr, label in zip(rows, labels):
        # Common random numbers across candidate parameters on the same data.
        rng = make_rng(experiment=f"Q1_filter:{init}", scenario=scenario, kernel=source_arm,
                       policy=label, split=split, traj_idx=seen[label])
        seen[label] += 1
        terms.append(_filter(theta, tr, scenario, init, rng, p, count))
    return np.asarray(terms) if return_terms else math.fsum(map(math.fsum, terms))


@dataclass(frozen=True)
class FitResult:
    theta: Theta
    converged: bool
    validation_nll: tuple[float, ...]  # one total per trajectory
    train_nll: float
    start: int


def theta_near(results, *, val_policies=None):
    """Rank by total validation NLL, then simplicity. Empty means no reliable fit."""
    valid = [v for v in results if v.converged and math.isfinite(v.train_nll)
             and len(v.validation_nll) and all(map(math.isfinite, v.validation_nll))]
    if not valid:
        return ()
    valid.sort(key=lambda v: (math.fsum(v.validation_nll), v.theta.n_params, v.start))
    best = np.asarray(valid[0].validation_nll)
    names = np.asarray(_names(best, val_policies))
    strata = [names == s for s in np.unique(names)]
    selected = []
    for candidate in valid:
        if len(candidate.validation_nll) != len(best):
            raise ValueError("candidates need the same validation paths")
        d = np.asarray(candidate.validation_nll) - best
        # Paired SE for a *sum*, stratified by fixed training policies.
        se = math.sqrt(sum(mask.sum()*d[mask].var(ddof=1) for mask in strata if mask.sum() > 1))
        if math.fsum(d) <= max(FIT["near_nll"], FIT["near_se"]*se):
            selected.append(candidate)
    return tuple(selected)


def _unpack(x):
    loads = tuple(sorted(x[:2]*FIT["z_max"]))
    if len(x) == 13:
        return Theta(loads, x[2], tuple(x[3:-2]), tuple(x[-2:]*FIT["eta_max"]))
    return Theta(loads, x[2], tuple(x[3:]))


def _search(x, objective):
    """Bounded coordinate poll on the unit cube with a fixed evaluation ceiling."""
    scale = FIT["initial_step"]
    best = objective(_unpack(x))
    for _ in range(FIT["max_iterations"]):
        value, point = best, x
        for j in range(len(x)):
            for sign in (-1, 1):
                trial = x.copy()
                trial[j] = min(1, max(0, x[j] + sign*scale))
                if trial[j] == x[j]:
                    continue
                score = objective(_unpack(trial))
                if score < value:
                    value, point = score, trial
        if point is x:
            scale /= 2
            if scale < FIT["step_tolerance"]:
                return _unpack(x), best, math.isfinite(best)
        x, best = point, value
    return _unpack(x), best, False


def fit_multistart(train, validation, *, scenario=DEFAULT_SCENARIO, init="init_fixed_det",
                   train_policies=None, val_policies=None, source_arm="surrogate"):
    """Return every restart, including incomplete ones. No held-out test inputs."""
    train, validation = tuple(train), tuple(validation)
    train_names = _names(train, train_policies)
    val_names = _names(validation, val_policies)
    anchor = Theta.exact(init)

    def objective(theta):
        return causal_predictive_nll(theta, train, scenario=scenario, init=init,
                                     split="train", policy_names=train_names, source_arm=source_arm)

    fits = []
    for dim in (5, 7, 13):
        for i in range(FIT["n_starts"]):
            if i:
                rng = make_rng(experiment=f"Q1_fit:{init}", scenario=scenario,
                               kernel=f"{source_arm}:{dim}", policy="pooled", split="train", traj_idx=i)
                x = rng.random(dim)
            else:
                x = np.zeros(dim)
                x[:2] = np.asarray(anchor.loads) / FIT["z_max"]
                x[2] = anchor.r_fraction
            theta, score, converged = _search(x, objective)
            terms = causal_predictive_nll(theta, validation, scenario=scenario, init=init,
                                          split="val", policy_names=val_names, return_terms=True,
                                          source_arm=source_arm)
            fits.append(FitResult(theta, converged, tuple(terms.sum(axis=1)), score, i))
    return tuple(fits)
