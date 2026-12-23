"""Controllers receive only the observation history and already applied actions."""
from dataclasses import dataclass
from itertools import product
from statistics import mean

from .config import CFG, P


@dataclass(frozen=True)
class Constant:
    dose: float

    def select_action(self, t, Y_history, u_history) -> float:
        return float(self.dose)


@dataclass(frozen=True)
class Periodic:
    on: int
    off: int

    def select_action(self, t, Y_history, u_history) -> float:
        return P["u_max"] if t % (self.on + self.off) < self.on else 0.0


@dataclass(frozen=True)
class Threshold:
    theta_hi: int
    theta_lo: int
    forced: bool = False

    def __post_init__(self):
        if not 0 <= self.theta_lo < self.theta_hi:
            raise ValueError("invalid threshold pair")

    def select_action(self, t, Y_history, u_history) -> float:
        # Decisions are held for delta_obs ticks. Forced pauses override even high Y.
        if self.forced:
            q = CFG["Q3"]
            for elapsed in range(0, q["m"], P["delta_obs"]):
                end = t - elapsed
                if end >= q["max_on"] and all(u_history[end-q["max_on"]:end]):
                    return 0.0
        if Y_history[-1] <= self.theta_lo:
            return 0.0
        if Y_history[-1] >= self.theta_hi or not u_history:
            return P["u_max"]
        return u_history[-1]


def policy_by_name(name):
    p = CFG["policies"][name]
    if p["kind"] == "continuous":
        return Constant(P["u_max"])
    if p["kind"] == "periodic":
        return Periodic(p["on"], p["off"])
    if p["kind"] == "threshold":
        return Threshold(p["theta_hi"], p["theta_lo"])
    raise ValueError("unknown policy family")


def candidates(family):
    q = CFG["Q3"]
    if family not in (q["forced_class"], q["nested_class"]):
        raise ValueError("unknown search class")
    grid = [(hi, lo) for hi, lo in product(q["theta_hi"], q["theta_lo"]) if lo < hi]
    forced = [Threshold(h, l, True) for h, l in grid]
    if family == q["forced_class"]:
        return tuple(forced)
    return (*forced, *(Threshold(h, l) for h, l in grid), policy_by_name("CIS"))


def constant_from_training(exposures, *, split):
    if split != "train" or len(exposures) != CFG["budget"]["M_train"]:
        raise ValueError("expected one training exposure per complete trajectory")
    if any(not 0 <= e <= P["u_max"] * P["T"] for e in exposures):
        raise ValueError("invalid exposure")
    return Constant(mean(exposures) / P["T"])
