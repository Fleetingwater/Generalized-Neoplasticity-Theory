"""Single-trajectory B1 v0.3 engine. No batch entry point."""
from copy import deepcopy
from dataclasses import dataclass
from fractions import Fraction as F
from math import inf

from .channel import baseline_config
from .config import (ALPHA_H, BASE, BETA_H, Config, DELTA_H, H0, HEALTHY, K,
                     REGIONS, U_CAP)
from .governance import Memory
from .ledger import Book, Ledger, Receipt
from .metrics import function, summarize
from .population import Allocation, Competition, Slot, Unit, compete, founders, migrate
from .rng import Events, UNIT
from .transport import Exchange, Transport

ZERO = (F(0),) * K


def service(h, A, demand):
    return F(1) if not demand else min(F(1), (1 + h) * A / (2 * demand))


def facility(decayed, M, U, alpha):
    return tuple(min(F(1), max(F(0), old + alpha * m - BETA_H * u))
                 for old, m, u in zip(decayed, M, U, strict=True))


@dataclass(slots=True)
class Frame:
    """Exactly the unfinished journal and deterministic buffer at X*."""
    book: Book
    arrivals: tuple
    original: dict[Slot, Unit]
    costs: dict[Slot, Allocation]
    A: tuple
    base_M: tuple
    decayed: tuple
    demand: F
    f: tuple
    x: tuple
    v: tuple
    loss: tuple
    exchange: Exchange | None = None
    transfer: tuple = ZERO
    replication: tuple = ZERO
    competition: Competition | None = None


@dataclass(slots=True)
class State:
    cfg: Config
    rng: Events
    control: object
    slots: dict[Slot, Unit]
    h: tuple
    ledger: Ledger
    transport: Transport
    n: int = 0
    previous_f: tuple = HEALTHY
    previous_U: tuple = ZERO
    frame: Frame | None = None
    rescue: bool = False
    substitute: tuple | None = None
    first_change: tuple | None = None
    pre_cost: tuple = (F(0), F(0))


@dataclass(frozen=True, slots=True)
class Prelude:
    n: int
    h: tuple
    next_h: tuple
    U: tuple
    f: tuple
    receipt: Receipt


@dataclass(frozen=True, slots=True)
class Tick:
    n: int
    h: tuple
    next_h: tuple
    original: dict[Slot, Unit]
    costs: dict[Slot, Allocation]
    demand: F
    A: tuple
    M: tuple
    U: tuple
    f: tuple
    x: tuple
    v: tuple
    loss: tuple
    tau_V: float | int
    D_T: F
    exchange: Exchange
    estimates: tuple
    squared_error: tuple
    age: tuple
    never: tuple
    accepted: tuple
    transfer: tuple
    competition: Competition
    migration: tuple
    slots: dict[Slot, Unit]
    occupancy: tuple
    remaining: tuple
    receipt: Receipt


class Simulator:
    def __init__(self, cfg=Config(), rng=None, control=None, *, pulse=None):
        rng = rng or Events(stage=cfg.stage)
        if rng.stage != cfg.stage:
            raise ValueError("Wrong RNG stage")
        if cfg.pulse != (pulse is not None):
            raise ValueError("Explicit prelude required for a pulse configuration")
        if rng.batch not in ("unit", "exploration"):
            if cfg != baseline_config(cfg) or control is not None:
                raise ValueError("Source windows require standard e0 Endo")
        if control is not None:
            if cfg.healthy_channel or cfg.fixed_h:
                raise ValueError("Conflicting channel controls")
            control.validate(cfg, rng)
        if rng.pool != UNIT and (cfg.neutral or cfg.no_migration or cfg.free_communication
                                 or not cfg.monitoring or cfg.fixed_h or cfg.no_maintenance_feedback
                                 or cfg.repair or cfg.architecture == "emulator"):
            raise PermissionError("Diagnostic limits require a unit stream")
        self.state = State(cfg, rng, control, founders(cfg), HEALTHY if cfg.fixed_h else (H0,) * K,
                           Ledger(), Transport(Memory(cfg.monitoring)))
        # Evaluator-only output. No reference to this list is given to the controller.
        self.rows: list[Tick] = []
        self.prelude: list[Prelude] = []
        self.cancelled = None
        self._tau = inf
        self._loss = F(0)
        if pulse is not None:
            self._prepare(*pulse)

    def _prepare(self, kind, timing):
        s = self.state
        if kind not in ("maintenance", "load") or timing not in ("early", "late"):
            raise ValueError("Unknown §8.4 work order")
        if s.cfg.fixed_h or s.cfg.no_maintenance_feedback:
            raise ValueError("Pulse requires the physical facility recurrence")
        for n in (-3, -2, -1):
            cost = F(4 if n == (-3 if timing == "early" else -2) else 0)
            task, maintenance = (cost, F(0)) if kind == "load" else (F(0), cost)
            receipt = s.ledger.prelude(n, task, maintenance)
            M = tuple(maintenance if r == 2 else F(0) for r in REGIONS)
            U = tuple(task / U_CAP if r == 2 else F(0) for r in REGIONS)
            decayed = tuple((1 - DELTA_H) * h for h in s.h)
            new_h = facility(decayed, M, U, ALPHA_H)
            self.prelude.append(Prelude(n, s.h, new_h, U, HEALTHY, receipt))
            s.pre_cost = (s.pre_cost[0] + task, s.pre_cost[1] + maintenance)
            s.h, s.previous_U = new_h, U

    def start(self):
        """§3.1–3, stop before any sampling, late receipts or decisions."""
        s = self.state
        c, n = s.cfg, s.n
        if n > c.T or s.frame is not None:
            raise RuntimeError("Not at a legal tick boundary")
        if c.repair == "injury" and n == 1:
            for j in range(c.L // 2, c.L):
                del s.slots[2, j]
        book = s.ledger.begin(n, c.B, c.N)
        arrivals = s.transport.arrivals(n)
        A, base = list(ZERO), list(ZERO)
        costs = {}
        for (r, j), unit in sorted(s.slots.items()):
            cost = Allocation(*(book.q * fraction for fraction in unit.z))
            costs[r, j] = cost
            book.allocate(r, j, *cost)
            A[r] += cost.task
            base[r] += cost.maint
        demand = c.demand(n)
        f = tuple(service(s.h[r], A[r], demand) for r in REGIONS)
        v, loss = function(f)
        s.frame = Frame(book, arrivals, s.slots.copy(), costs, tuple(A), tuple(base),
                        tuple((1 - DELTA_H) * h for h in s.h), demand, f,
                        tuple(1 - a for a in f), v, loss)
        return s.frame

    def before_migration(self):
        """§3.4–6 through birth assignment. Also the §7.1 lineage intervention point."""
        s = self.state
        t = s.frame
        if t is None or t.exchange is not None:
            raise RuntimeError("Expected step-3 snapshot")
        t.exchange = s.transport.exchange(s.cfg, s.rng, s.n, s.h, t.x, t.book, t.arrivals,
                                          s.control, s.rescue, s.substitute)
        s.substitute = None
        diverted, replication, by_slot = list(ZERO), list(ZERO), {}
        for (r, j), cost in t.costs.items():
            amount = cost.rep / 2 if t.exchange.protected[r] else F(0)
            if amount:
                t.book.transfer(r, j, amount)
            diverted[r] += amount
            by_slot[r, j] = cost.rep - amount
            replication[r] += cost.rep - amount
        t.transfer, t.replication = tuple(diverted), tuple(replication)
        t.competition = compete(s.cfg, s.rng, s.n, s.slots, by_slot)
        if s.first_change is None:
            s.first_change = min((b.child.uid for b in t.competition.births if b.changed),
                                 default=None)

    def finish(self):
        """§3.6 migration and §3.7, with exactly one clip and one closure."""
        s = self.state
        t, n, c = s.frame, s.n, s.cfg
        if t is None or t.competition is None:
            raise RuntimeError("Expected completed competition")
        selected = migrate(c, s.rng, n, s.slots, t.book)
        M = tuple(t.base_M[r] + t.transfer[r] for r in REGIONS)
        U = tuple((t.A[r] + t.replication[r] + t.exchange.traffic[r]) / U_CAP for r in REGIONS)
        new_h = HEALTHY if c.fixed_h else facility(t.decayed, M, U,
                                                   F(0) if c.no_maintenance_feedback else ALPHA_H)
        receipt = t.book.close(s.ledger)
        if (receipt.task, receipt.maintenance, receipt.replication) != (
                sum(t.A), sum(M), sum(t.replication)):
            raise ArithmeticError("Physical work differs from ledger")
        memory = s.transport.memory
        if any(t.loss):
            self._tau = min(n, self._tau)
        self._loss += sum(t.loss)
        row = Tick(n, s.h, new_h, t.original, t.costs, t.demand, t.A, M, U, t.f, t.x,
                   t.v, t.loss, self._tau, self._loss, t.exchange, tuple(memory.e),
                   tuple((e - x) ** 2 for e, x in zip(memory.e, t.x)),
                   tuple(n - k for k in memory.k), tuple(k == -1 for k in memory.k),
                   t.exchange.accepted, t.transfer, t.competition, selected, s.slots.copy(),
                   tuple(sum(i == r for i, j in s.slots) for r in REGIONS),
                   s.transport.remaining(), receipt)
        self.rows.append(row)
        s.previous_f, s.previous_U, s.h, s.frame, s.n = t.f, U, new_h, None, n + 1
        if n == c.T:
            # Receipt and remaining queues above describe pre-cancellation balances.
            self.cancelled = s.ledger.cancel()
            s.transport.cancel()
            if s.ledger.Q or s.ledger.J != receipt.J + receipt.Q:
                raise ArithmeticError("Terminal balance mismatch")
        return row

    def step(self):
        if self.state.frame is None:
            self.start()
        if self.state.frame.competition is None:
            self.before_migration()
        return self.finish()

    def run(self):
        while self.state.n <= self.state.cfg.T:
            self.step()
        return self.summary()

    def summary(self):
        cfg = self.state.cfg
        return summarize(self.rows, 1 if cfg.repair or cfg.pulse else None,
                         cfg.L if cfg.repair == "injury" else None)

    def checkpoint(self):
        """Advance to the sole prespecified step-3 fork and return an independent X*."""
        tick = self.state.cfg.fork_tick
        while self.state.n < tick:
            self.step()
        if self.state.n != tick:
            raise ValueError("Past the fork")
        if self.state.frame is None:
            self.start()
        if self.state.frame.exchange is not None:
            raise ValueError("Past step 3")
        return deepcopy(self.state)

    def rescue_pair(self):
        x = self.state
        if (x.rng.batch not in ("unit", "exploration") or x.control is not None
                or x.rescue or x.substitute is not None or x.cfg.healthy_channel or x.cfg.fixed_h):
            raise ValueError("§8.3 requires Endo")
        x = self.checkpoint()
        natural, rescue = deepcopy(self), deepcopy(self)
        if natural.state != x or rescue.state != x:
            raise RuntimeError("Unequal fork states")
        rescue.state.rescue = True
        return natural, rescue

    def single_packet(self, early):
        """From the late history, substitute only the first region-2 uplink."""
        late_x, early_x = self.checkpoint(), early.checkpoint()
        if not late_x.cfg.pulse or not early_x.cfg.pulse or coarse(late_x) != coarse(early_x):
            raise ValueError("Unmatched pulse histories")
        if (late_x.rescue or late_x.control is not None or late_x.substitute is not None
                or late_x.cfg.healthy_channel):
            raise ValueError("Single packet substitution requires Endo")
        if self.prelude[0].receipt.task + self.prelude[0].receipt.maintenance != 0 or (
                early.prelude[0].receipt.task + early.prelude[0].receipt.maintenance != 4):
            raise ValueError("Expected late recipient and early source")
        other = deepcopy(self)
        other.state.substitute = early_x.h
        return other

    def lineage_pair(self):
        """§7.1. None denotes no eligible founder. The final birth may have an empty window."""
        s = self.state
        if (s.n or s.frame is not None or s.control is not None
                or s.rng.batch not in ("unit", "exploration")):
            raise ValueError("Start from the unmodified initial state")
        if s.cfg.stage == "I":
            slot = (2, 0)
        else:
            while s.n <= s.cfg.T:
                self.start()
                self.before_migration()
                if s.first_change is not None:
                    slot = s.first_change[1:]
                    break
                self.finish()
            else:
                return None
        observed, baseline = deepcopy(self), deepcopy(self)
        baseline.state.slots[slot] = s.slots[slot]._replace(z=BASE)
        return observed, baseline


def coarse(x):
    """§8.4 projection, deleting only h2 and its deterministic partial update."""
    if not x.cfg.pulse or x.n != 0 or x.frame is None or x.frame.exchange is not None:
        raise ValueError("Expected §8.4 X*")
    y = deepcopy(x)
    y.h = y.h[:2] + y.h[3:]
    y.frame.decayed = y.frame.decayed[:2] + y.frame.decayed[3:]
    return y


def psi_sample(sim):
    """One paired L_natural − L_rescue contribution, never a pointwise expectation."""
    natural, rescue = sim.rescue_pair()
    start = natural.state.n
    for branch in (natural, rescue):
        branch.run()
    return sum(sum(row.loss) for row in natural.rows[start:]) - sum(
        sum(row.loss) for row in rescue.rows[start:])
