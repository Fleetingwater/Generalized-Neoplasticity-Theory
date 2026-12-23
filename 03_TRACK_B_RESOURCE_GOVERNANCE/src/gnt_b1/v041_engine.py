"""Signed B1 v0.4.1. Only the work order and the four-cell design change.

The seven formal steps, resumption at X*, stage-specific forks, and the two
functional readouts use the locked v0.3 engine. No v0.3 global is modified.
"""
from copy import deepcopy
from dataclasses import dataclass
from fractions import Fraction as F

from .config import (ALPHA_H, ARMS, BETA_H, Config, DELTA_H, HEALTHY, REGIONS,
                     TOTAL_RU, U_CAP)
from .ledger import Receipt
from .rng import Events, UNIT
from .simulator import Prelude, Simulator, coarse, facility

CELL = {"e00": "e0", "e01": "low_fast", "e10": "high_slow", "e11": "e1"}
ORDER = {"early": -22, "late": -2}
AMOUNT = F(32)


def config041(env="e11", **kwargs):
    """Return a v0.3 Config, using the original environment names internally."""
    if env not in CELL:
        raise ValueError("Expected a signed two-factor cell")
    return Config(environment=CELL[env], **kwargs)


def pulse_difference(kind):
    """Closed form at X* for the two permitted 32 RU orders only."""
    c = {"maintenance": AMOUNT / 160, "load": -AMOUNT / 640}[kind]
    a = 1 - DELTA_H
    return a * (1 - a**20) * c


@dataclass(frozen=True, slots=True)
class WorkOrderTick(Prelude):
    raw_h: tuple
    maintenance: tuple
    task: tuple


def _check_design(cfg, rng, control):
    if type(rng) is Events:
        if rng.pool != UNIT:
            raise PermissionError("Legacy exploration streams cannot enter v0.4.1")
    else:
        from .v041_rng import Events041
        if type(rng) is not Events041:
            raise PermissionError("Unregistered v0.4.1 event source")
    if (type(cfg) is not Config or cfg.L != 8 or cfg.scaling != "total"
            or (cfg.architecture, cfg.sampling) not in ARMS or cfg.clock != "continuous"
            or not cfg.monitoring or cfg.neutral or cfg.no_migration or cfg.free_communication
            or cfg.healthy_channel or cfg.fixed_h or cfg.no_maintenance_feedback or cfg.repair):
        raise ValueError("Outside the four signed arms and main layer")
    if rng.batch in ("exploration", "unit"):
        if not cfg.pulse and (cfg.mode != "I" or control is not None
                              or (cfg.stage == "I" and cfg.rho != 0)):
            raise ValueError("Outside the B design")
    elif cfg.stage != "II" or cfg.environment != CELL["e00"] or cfg.rho:
        raise ValueError("Sources require the stage II independent baseline")


class Simulator041(Simulator):
    """No implicit stream and no cost, interval or timing override."""

    def __init__(self, cfg, rng, control=None, *, pulse=None):
        _check_design(cfg, rng, control)
        if pulse is not None and (type(pulse) is not tuple or len(pulse) != 2):
            raise ValueError("Expected a work order and timing only")
        super().__init__(cfg, rng, control, pulse=pulse)

    def _prepare(self, kind, timing):
        if kind not in ("maintenance", "load") or timing not in ORDER:
            raise ValueError("Unregistered pulse history")
        state = self.state
        ledger = state.ledger
        if state.n or ledger.last is not None or ledger.S or ledger.J or ledger.Q:
            raise ValueError("A work order requires an unused ledger")
        # Ledger.prelude enforces exactly the old three-tick schedule. Reuse
        # Receipt for each posting, without weakening that v0.3 restriction.
        for n in range(-22, 0):
            cost = AMOUNT if n == ORDER[timing] else F(0)
            task, maintenance = (cost, F(0)) if kind == "load" else (F(0), cost)
            receipt = Receipt(n, F(TOTAL_RU), ledger.S, ledger.J, ledger.Q,
                              F(0), ledger.J + TOTAL_RU - cost, F(0), task, maintenance)
            receipt.assert_conservation()
            A = tuple(task if r == 2 else F(0) for r in REGIONS)
            M = tuple(maintenance if r == 2 else F(0) for r in REGIONS)
            U = tuple(work / U_CAP for work in A)
            decayed = tuple((1 - DELTA_H) * h for h in state.h)
            raw = tuple(h + ALPHA_H * m - BETA_H * u
                        for h, m, u in zip(decayed, M, U, strict=True))
            new_h = facility(decayed, M, U, ALPHA_H)
            if not all(0 < h < 1 for h in raw) or raw != new_h:
                raise ArithmeticError("Unexpected pulse clipping")
            self.prelude.append(WorkOrderTick(n, state.h, new_h, U, HEALTHY, receipt, raw, M, A))
            ledger.J, ledger.last = receipt.J, n
            state.pre_cost = state.pre_cost[0] + task, state.pre_cost[1] + maintenance
            state.h, state.previous_U = new_h, U
        if ledger.J != 6568 or sum(state.pre_cost) != AMOUNT or any(state.previous_U):
            raise ArithmeticError("Work order did not close at the washout boundary")

    def single_packet(self, early):
        """Clone the late X* and change only the next (0, 2, up) snapshot."""
        if type(early) is not Simulator041 or not self.state.cfg.pulse or not early.state.cfg.pulse:
            raise ValueError("Expected v0.4.1 pulse histories")
        left, right = early.checkpoint(), self.checkpoint()
        if (right.rescue or right.control is not None or right.substitute is not None
                or coarse(left) != coarse(right)):
            raise ValueError("Unmatched or intervened pulse histories")
        kind = "load" if right.pre_cost[0] else "maintenance"
        if right.h[2] - left.h[2] != pulse_difference(kind):
            raise ValueError("Expected early source and late recipient of the same order")
        other = deepcopy(self)
        if other.state != right:
            raise RuntimeError("Single-packet fork changed the complete late state")
        other.state.substitute = left.h
        return other
