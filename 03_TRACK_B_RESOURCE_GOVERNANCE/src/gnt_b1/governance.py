"""B1 v0.3 §§5.2–5.4. The policy accepts only detached, legal values."""
from dataclasses import dataclass, field
from fractions import Fraction as F

from .config import ANOMALY, K, LOOKAHEAD, REGIONS, TICK, TIMEOUT


@dataclass(frozen=True, slots=True)
class Observation:
    """Delivered measurement plus its receive time, never a transport object."""

    r: int
    seq: int
    y: float | F | int
    arrival: F

    def __post_init__(self):
        if type(self.r) is not int or self.r not in REGIONS:
            raise ValueError("Invalid sensor")
        if type(self.seq) is not int or self.seq < 0:
            raise ValueError("Invalid sample number")
        if type(self.arrival) not in (int, F) or type(self.y) not in (int, F, float):
            raise TypeError("Only a scalar measurement and an exact timestamp are legal")


@dataclass(frozen=True, slots=True)
class Estimate:
    r: int
    e: F
    k: int

    def __post_init__(self):
        if type(self.e) is not F or type(self.k) is not int:
            raise TypeError("Estimates must be scalars")


@dataclass(frozen=True, slots=True)
class View:
    tick: int
    region: int
    estimates: tuple[Estimate, ...]
    sampling: str
    monitoring: bool
    uniform: F


@dataclass(frozen=True, slots=True)
class Decision:
    protect: bool
    request: bool
    score: F


def decide(view: View) -> Decision:
    """Pure policy. No queues, RNG handle, acknowledgements or evaluation data."""
    own = next(row.e for row in view.estimates if row.r == view.region)
    score = F(3, 4) * own + sum(row.e for row in view.estimates) / (4 * len(view.estimates))
    probability = F(1, 2) if view.sampling == "random" else F(1, 4) + score / 2
    return Decision(score >= ANOMALY, view.monitoring and view.uniform < probability, score)


def emulate(n, rows, sampling, monitoring, uniforms):
    """§10 ideal center receives every local legal state for free.

    Reconstruct the four singleton policies at the center, never pooling
    estimates. Each copy uses the corresponding region's own randomization.
    """
    return tuple(decide(View(n, row.r, (row,), sampling, monitoring, uniforms[row.r]))
                 for row in rows)


Seqs = tuple[tuple[int, ...], ...]


@dataclass(frozen=True, slots=True)
class Update:
    """Audit trail. Inputs include superseded receipts in physical arrival order."""

    inputs: Seqs
    timeouts: Seqs
    stale: Seqs
    late: Seqs
    updated: tuple[int | None, ...]
    latest: tuple[int | None, ...]


@dataclass(slots=True)
class Memory:
    """Four separate expectation tables, driven solely by requests and receipts."""

    monitoring: bool
    e: list[F] = field(init=False, default_factory=lambda: [F(0)] * K)
    k: list[int] = field(init=False, default_factory=lambda: [-1] * K)
    expected: list[set[int]] = field(init=False)

    def __post_init__(self):
        if type(self.monitoring) is not bool:
            raise TypeError("Monitoring must be a flag")
        self.expected = [set(range(LOOKAHEAD)) if self.monitoring else set() for _ in REGIONS]

    def update(self, n: int, deliveries: list[Observation], mode: str, shifted: bool) -> Update:
        if mode not in ("I", "II"):
            raise ValueError("Unknown information mode")
        phase = TICK / 2 if shifted else F(0)
        now = n * TICK
        received = [[] for _ in REGIONS]
        late = [[] for _ in REGIONS]
        deliveries = tuple(deliveries)
        if any(type(obs) is not Observation for obs in deliveries):
            raise TypeError("Project deliveries to Observation first")
        for obs in sorted(deliveries, key=lambda o: (o.arrival, o.r, o.seq)):
            r, seq = obs.r, obs.seq
            if not seq * TICK + phase <= obs.arrival <= now:
                raise ValueError("Inconsistent sample/receive/process times")
            if obs.arrival > (seq + TIMEOUT) * TICK + phase or seq not in self.expected[r]:
                late[r].append(seq)
                continue
            self.expected[r].remove(seq)
            received[r].append(obs)

        # A later physical arrival can carry an older sample. Update once per
        # region with the newest fresh sample, before any timeout corrections.
        updated = [None] * K
        for r in REGIONS:
            newest = max(received[r], key=lambda o: o.seq, default=None)
            if newest is not None and newest.seq > self.k[r]:
                self.k[r] = updated[r] = newest.seq
                self.e[r] = min(F(1), max(F(0), F(newest.y)))

        expired = []
        for r in REGIONS:
            due = tuple(sorted(seq for seq in self.expected[r]
                               if (seq + TIMEOUT) * TICK + phase <= now))
            self.expected[r].difference_update(due)
            if mode == "II":
                for _ in due:
                    self.e[r] = (3 * self.e[r] + 1) / 4
            expired.append(due)

        inputs = tuple(tuple(o.seq for o in row) for row in received)
        return Update(inputs, tuple(expired),
                      tuple(tuple(seq for seq in inputs[r] if seq != updated[r]) for r in REGIONS),
                      tuple(map(tuple, late)), tuple(updated),
                      tuple(k if k >= 0 else None for k in self.k))

    def decisions(self, n: int, architecture: str, sampling: str,
                  uniforms: tuple[F, ...]) -> tuple[Decision, ...]:
        if architecture not in ("central", "partitioned", "emulator", "central_local"):
            raise ValueError("Unknown controller")
        if sampling not in ("random", "adaptive") or type(sampling) is not str:
            raise ValueError("Unknown sampling rule")
        if type(n) is not int or len(uniforms) != K or any(
                type(u) is not F or not 0 <= u < 1 for u in uniforms):
            raise ValueError("Expected a public tick and one uniform per region")

        # The free emulator replicates each local policy at the center. The
        # central_local control has the same restrictions but keeps long paths.
        rows = tuple(Estimate(r, self.e[r], self.k[r]) for r in REGIONS)
        if architecture == "emulator":
            result = emulate(n, rows, sampling, self.monitoring, uniforms)
        else:
            result = tuple(decide(View(n, r, rows if architecture == "central" else (rows[r],),
                                       sampling, self.monitoring, uniforms[r])) for r in REGIONS)
        for r, action in enumerate(result):
            if action.request:
                self.expected[r].add(n + LOOKAHEAD)
        return result
