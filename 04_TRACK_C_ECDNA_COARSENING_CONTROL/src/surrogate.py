"""Nested S/R alternatives. WC11 uses an approximate causal moment/EKF score."""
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

    @classmethod
    def active_diag(cls, init="init_fixed_det"):
        base = cls.exact(init)
        spec = CFG["Q1"]["active_diag"]
        return cls(base.loads, base.r_fraction, tuple(spec["q"]), tuple(spec["eta"]))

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


class _OrderedTransition:
    """Likelihood-only step with the scalar engine's exact order of random draws.

    Precompute two-type rates in batches across particles. Do not construct unused
    ledgers. Keep the ragged per-particle lotteries on their original stream.
    """
    def __init__(self, theta, scenario, p):
        from .sim_engine import _prices
        self.theta, self.p = theta, p
        c = CFG["scenarios"][scenario]
        _, cost = _prices(p["B"], p["c0"], c["c_k"], p["c_rep"], c["c_dup"], theta.loads)
        self.b, _, _, _, _, self.cs, self.cr, ds, dr = cost
        self.prices = (ds, dr)
        z = np.asarray(theta.loads)
        self.rate = p["p0"] / (1 + c["gamma_burden"] * z)
        self.den = 1 + (z / p["K50"]) ** p["hill_n"]
        self.eta = np.asarray(theta.eta)

    def __call__(self, states, u, rng):
        from .particle import switching
        p = self.p
        if not 0 <= u <= p["u_max"]:
            raise ValueError("invalid action")
        n = np.fromiter(map(len, states), np.int64, len(states))
        r = np.fromiter(map(np.count_nonzero, states), np.int64, len(states))
        # Python integers keep the same exact decimal price arithmetic as step().
        requested = [a*self.cs + b*self.cr for a, b in zip((n-r).tolist(), r.tolist())]
        phi = np.array([self.b / value if value > self.b else 1.0 for value in requested])
        drug = p["d_max"] * u / self.den
        survive = (1-p["d0"]) * (1-p["lambda_starve"] * (1-phi[:, None])) * (1-drug)
        rate = self.rate / (1 + self.eta * np.column_stack((r, n-r)) / p["N_fail"])
        q = switching(self.theta, np.asarray([u]), n[None, :])[0]
        result = []
        for i, state in enumerate(states):
            living = state[rng.random(len(state)) < survive[i, state]]
            applicants = np.flatnonzero(rng.random(len(living)) < rate[i, living])
            # Permuting survivor offsets or their original indices uses the same
            # permutation. Remaining cells must still precede both daughter blocks.
            order = rng.permutation(applicants)
            balance = max(self.b - requested[i], 0)
            if len(order) * self.prices[1] > balance:
                accepted = []
                for j in order:
                    cost = self.prices[living[j]]
                    if cost <= balance:
                        accepted.append(j)
                        balance -= cost
                order = np.asarray(accepted, dtype=np.intp)
            mothers = living[order]
            keep = np.ones(len(living), dtype=bool)
            keep[order] = False
            prob = q[i, mothers]
            if prob.any():
                left, right = mothers ^ (rng.random((2, len(order))) < prob)
            else:
                left = right = mothers
            result.append(np.concatenate((living[keep], left, right)))
        return result


class TrainingLikelihood:
    """Legacy particle diagnostic, scoped to one start.

    On CIS the zero-dose coefficients have zero weight. Reuse only that exact
    subvector of the objective, preserving the original row order and fsum.
    Validation is always scored on its separate panel.
    """
    def __init__(self, panel, names):
        self.panel = panel
        self.cis = names.count("CIS")
        self.cache = {}
        self.hits = 0
        if (not 0 < self.cis < len(names) or any(k != "CIS" for k in names[:self.cis])
                or not np.all(panel.u[:self.cis] == CFG["process"]["u_max"])):
            self.cis = 0

    def __call__(self, theta):
        if not self.cis or len(theta.q) == 2:
            return math.fsum(self.panel(theta))
        key = theta.loads, theta.r_fraction, theta.eta, theta.q[1::2], any(theta.q)
        if key in self.cache:
            self.hits += 1
            rest = self.panel(theta, start_row=self.cis)
            return math.fsum(np.concatenate((self.cache[key], rest)))
        losses = self.panel(theta)
        self.cache[key] = losses[:self.cis].copy()
        return math.fsum(losses)


def _filter(theta, tr, scenario, init, rng, p, count, advance=None):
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
                if advance is None:
                    states = [step(s, tr.u[t], rng, kernel="surrogate", scenario=scenario,
                                   theta=theta, process=p)[0] for s in states]
                else:
                    states = advance(states, tr.u[t], rng)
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
                          source_arm="surrogate", reference=False):
    """Legacy SMC diagnostic. reference=True retains the full ledger oracle."""
    count = FIT["particles"] if particles is None else particles
    if not isinstance(count, int) or count <= 0:
        raise ValueError("positive particle count required")
    p = CFG["process"] if process is None else process
    rows = tuple(trajectories)
    labels = _names(rows, policy_names)
    advance = None if reference or process is not None else _OrderedTransition(theta, scenario, p)
    seen = Counter()
    terms = []
    for tr, label in zip(rows, labels):
        # Common random numbers across candidate parameters on the same data.
        rng = make_rng(experiment=f"Q1_filter:{init}", scenario=scenario, kernel=source_arm,
                       policy=label, split=split, traj_idx=seen[label])
        seen[label] += 1
        terms.append(_filter(theta, tr, scenario, init, rng, p, count, advance))
    return np.asarray(terms) if return_terms else math.fsum(map(math.fsum, terms))


def causal_ekf_nll(theta, Y, U, scenario=DEFAULT_SCENARIO, *, terms=False,
                   reference=False, audit=None):
    """Score the fixed-count WC11 panel with the causal moment/EKF approximation.

    With terms=True, return each trajectory's 30 pre-update innovation scores.
    reference=True forces the NumPy recursion. The default attempts a verified
    native implementation, then falls back to the same NumPy objective.
    """
    from .ekf import evaluate
    return evaluate(theta, Y, U, scenario, terms=terms, reference=reference, audit=audit)


@dataclass(frozen=True)
class FitResult:
    theta: Theta
    converged: bool
    validation_nll: tuple[float, ...]  # one total per trajectory
    train_nll: float
    start: int


def paired_validation(losses, best, labels):
    """Difference and SE for sums of paired losses, stratified by policy."""
    if len(losses) != len(best):
        raise ValueError("candidates need the same validation paths")
    d = np.asarray(losses) - np.asarray(best)
    names = np.asarray(_names(d, labels))
    strata = [d[names == s] for s in np.unique(names)]
    se = math.sqrt(sum(len(a)*a.var(ddof=1) for a in strata if len(a) > 1))
    return math.fsum(d), se


def theta_near(results, *, val_policies=None):
    """Rank by total validation NLL, then simplicity. Empty means no reliable fit."""
    valid = [v for v in results if v.converged and math.isfinite(v.train_nll)
             and len(v.validation_nll) and all(map(math.isfinite, v.validation_nll))]
    if not valid:
        return ()
    valid.sort(key=lambda v: (math.fsum(v.validation_nll), v.theta.n_params, v.start))
    best = valid[0].validation_nll
    selected = []
    for candidate in valid:
        delta, se = paired_validation(candidate.validation_nll, best, val_policies)
        if delta <= max(FIT["near_nll"], FIT["near_se"]*se):
            selected.append(candidate)
    return tuple(selected)


def _unpack(x):
    loads = tuple(sorted(x[:2]*FIT["z_max"]))
    if len(x) == 13:
        return Theta(loads, x[2], tuple(x[3:-2]), tuple(x[-2:]*FIT["eta_max"]))
    return Theta(loads, x[2], tuple(x[3:]))


def _search(x, objective, *, trace=None):
    """Bounded coordinate poll on the unit cube with a fixed evaluation ceiling."""
    scale = FIT["initial_step"]
    best = objective(_unpack(x))
    for iteration in range(1, FIT["max_iterations"]+1):
        value, point = best, x
        # After the original poll, refine only the two loads through 24/512.
        width = len(x) if scale >= FIT["step_tolerance"] else 2
        if trace is not None:
            trace.update(iterations=iteration, last_load_step=scale*FIT["z_max"])
        for j in range(width):
            for sign in (-1, 1):
                trial = x.copy()
                trial[j] = min(1, max(0, x[j] + sign*scale))
                if trial[j] == x[j]:
                    continue
                score = objective(_unpack(trial))
                if score < value:
                    value, point = score, trial
        if point is x:
            if scale*FIT["z_max"] <= FIT["load_step_max"]:
                return _unpack(x), best, math.isfinite(best)
            scale /= 2
        x, best = point, value
    return _unpack(x), best, False


def fit_multistart(train, validation, *, scenario=DEFAULT_SCENARIO, init="init_fixed_det",
                   train_policies=None, val_policies=None, source_arm="surrogate"):
    """Return every restart, including incomplete ones. No held-out test inputs."""
    train, validation = tuple(train), tuple(validation)
    if init != "init_fixed_det":
        raise ValueError("Stage-1 EKF requires the fixed initial law")
    _names(train, train_policies)
    _names(validation, val_policies)
    train_y, train_u = (np.asarray([getattr(t, k) for t in train]) for k in ("y", "u"))
    val_y, val_u = (np.asarray([getattr(t, k) for t in validation]) for k in ("y", "u"))
    anchor = Theta.exact(init)

    def objective(theta):
        return causal_ekf_nll(theta, train_y, train_u, scenario)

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
            terms = causal_ekf_nll(theta, val_y, val_u, scenario, terms=True)
            fits.append(FitResult(theta, converged, tuple(terms.sum(axis=1)), score, i))
    return tuple(fits)
