"""B1 v0.3 §§2–10. RU, ordered slots, service items and seconds, Δ=1 s."""
from dataclasses import dataclass
from fractions import Fraction as F
from itertools import product
from typing import NamedTuple

K = 4
REGIONS = range(K)
CENTRAL = ((0,), (1, 1), (2, 2, 3), (3, 3))
ARMS = tuple(product(("central", "partitioned"), ("random", "adaptive")))
ENVIRONMENTS = {
    "e0": (F(3), F(1, 8)), "e1": (F(15, 4), F(1, 2)),
    "low_fast": (F(3), F(1, 2)), "high_slow": (F(15, 4), F(1, 8)),
}
H0, DELTA_H, ALPHA_H, BETA_H = F(4, 5), F(1, 20), F(1, 160), F(1, 10)
U_CAP = 64  # 1 RU equivalent per task / replication work unit or booked hop
THRESHOLD, COVERAGE, ANOMALY = F(3, 4), F(3, 5), F(1, 5)
HEALTHY = (F(1),) * K
TIMEOUT, LOOKAHEAD = 4, 5
TICK, CPU = F(1), F(1, 4)
SIGMA0, KAPPA_S, GAMMA = F(1, 20), 2, 1
P0, KAPPA_P = F(1, 50), F(1, 5)
TAU_BASE, KAPPA_L, ETA = F(1, 4), F(3, 4), 1
GOV_LIMIT, MOVE_LIMIT, Q_MAX, TOTAL_RU, PER_SLOT_RU = 10, 4, 8, 300, F(75, 8)
STAGE_END = {"I": 31, "II": 127}
FORK = {"I": 8, "II": 32}
RHOS = (F(3, 4), F(0), F(-3, 4))
# Design constants, no batch runner or test-target access.
CALIBRATION_SIZE, EXPLORATION_SIZE, CONFIRMATION_SIZE = 256, 32, 4096
ALPHA_FAMILY, H2_MARGIN = F(1, 20), F(1, 20)
FAMILY_SIZES = (6, 4, 7)
R07_SUCCESS, R08_GROUP = F(3, 4), 4


class Trait(NamedTuple):
    task: F
    maint: F
    rep: F


BASE = Trait(F(1, 2), F(1, 4), F(1, 4))
SIGNS = tuple(product((-1, 1), repeat=2))
ENDPOINTS = tuple(Trait(F(1, 2) - F(a + b, 8), F(1, 4) + F(b, 8), F(1, 4) + F(a, 8))
                  for a, b in SIGNS)


def kernel(rho):
    if rho not in RHOS:
        raise ValueError("Unregistered redraw kernel")
    return tuple((z, (F(1) + rho * a * b) / 4) for z, (a, b) in zip(ENDPOINTS, SIGNS))


@dataclass(frozen=True, slots=True)
class Config:
    stage: str = "II"
    entry: Trait = BASE  # stage I: BASE is the matched branch
    rho: F = F(0)
    L: int = 8
    scaling: str = "total"
    environment: str = "e0"
    architecture: str = "central"
    sampling: str = "adaptive"
    mode: str = "I"
    clock: str = "continuous"
    pulse: bool = False
    # Individually specified §10 limits.
    neutral: bool = False
    no_migration: bool = False
    free_communication: bool = False
    monitoring: bool = True
    healthy_channel: bool = False  # §5.4 same distances, healthy send parameters only
    fixed_h: bool = False
    no_maintenance_feedback: bool = False
    repair: str | None = None  # injury or intact

    def __post_init__(self):
        if (type(self.entry) is not Trait or any(type(v) is not F for v in self.entry)
                or type(self.rho) not in (int, F) or type(self.L) is not int):
            raise TypeError("Use exact registered traits, kernel and slot count")
        object.__setattr__(self, "rho", F(self.rho))
        for value, domain in (
            (self.stage, STAGE_END), (self.entry, (BASE,) + ENDPOINTS),
            (self.rho, RHOS), (self.L, (8, 16)), (self.scaling, ("total", "per_slot")),
            (self.environment, ENVIRONMENTS), (self.mode, ("I", "II")),
            (self.architecture, ("central", "partitioned", "emulator", "central_local")),
            (self.sampling, ("random", "adaptive")),
            (self.clock, ("continuous", "slots", "half_grid", "shifted")),
            (self.repair, (None, "injury", "intact")),
        ):
            if value not in domain:
                raise ValueError(f"Outside v0.3: {value!r}")
        if self.stage == "II" and self.entry != BASE:
            raise ValueError("Stage II starts entirely at baseline")
        if self.pulse and (self.stage != "II" or self.L != 8 or self.scaling != "total"
                           or self.environment != "e1" or self.rho != 0 or self.repair):
            raise ValueError("§8.4 requires stage II main scale and e1 after tick zero")
        if (self.repair or self.neutral) and self.entry != BASE:
            raise ValueError("Neutral controls start at baseline")

    @property
    def N(self):
        return K * self.L

    @property
    def B(self):
        return F(TOTAL_RU) if self.scaling == "total" else PER_SLOT_RU * self.N

    @property
    def T(self):
        return STAGE_END[self.stage]

    @property
    def fork_tick(self):
        return 0 if self.pulse else FORK[self.stage]

    @property
    def mu(self):
        return F(0) if self.stage == "I" or self.neutral or self.repair else F(1, 20)

    @property
    def death(self):
        return F(0) if self.repair else F(1, 8)

    @property
    def m(self):
        return F(0) if self.repair or self.no_migration else ENVIRONMENTS[self.environment][1]

    def demand(self, n):
        d = F(2) if self.repair or (self.pulse and n == 0) else ENVIRONMENTS[self.environment][0]
        return d * self.L

    def path(self, r, direction):
        path = (r,) if self.architecture in ("partitioned", "emulator") else CENTRAL[r]
        return path if direction == "up" else path[::-1]
