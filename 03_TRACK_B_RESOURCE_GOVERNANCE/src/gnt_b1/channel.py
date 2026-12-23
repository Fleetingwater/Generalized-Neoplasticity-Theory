"""B1 §§5, 8. Physical send-time kernel and independent channel controls.

Flight is a physical/audit record. Eligibility is not adoption. No part of
a Flight is supplied to a policy as a substitute for a delivered observation.
"""
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction as F
from math import ceil, prod, sqrt

from .config import (
    CALIBRATION_SIZE, CENTRAL, CPU, ETA, GAMMA, K, KAPPA_L, KAPPA_P, KAPPA_S,
    LOOKAHEAD, P0, REGIONS, SIGMA0, TAU_BASE, TICK, TIMEOUT, Config,
)
from .rng import UNIT, Events

Path = tuple[int, ...]
Layer = tuple[int, Path, str, F]  # q = (r, P, direction, phase)


class Incomparable(ValueError):
    """No supported match for this *whole* control, never impute a cell."""


def phase(direction, clock):
    if clock not in ("continuous", "slots", "half_grid", "shifted"):
        raise Incomparable("Unknown clock")
    if direction == "down":
        return CPU
    if direction == "up":
        return TICK / 2 if clock == "shifted" else F(0)
    raise Incomparable("Unknown direction")


def _layer(r, path, direction, clock):
    offset = phase(direction, clock)
    if not isinstance(path, tuple) or type(r) is not int:
        raise Incomparable("Missing route or region")
    forward = path if direction == "up" else path[::-1]
    if r not in REGIONS or forward not in ((r,), CENTRAL[r]):
        raise Incomparable("Missing or misoriented physical route")
    return r, path, direction, offset


def _due(t, clock):
    if clock == "half_grid":
        half = TICK / 2
        t = ceil(t / half) * half
    return ceil(t / TICK)


@dataclass(frozen=True, slots=True)
class Parameters:
    sigma: F | float  # RMS may be irrational. Only the Gaussian scale uses sqrt.
    p: F
    tau: F
    hop_p: tuple[F, ...]


def parameters(r, direction, path, h, clock="continuous"):
    """Freeze all repeated hops at the timestamp of this particular send."""
    _layer(r, path, direction, clock)
    if (not isinstance(h, (tuple, list)) or len(h) != K
            or any(not isinstance(x, (int, F)) or not 0 <= x <= 1 for x in h)):
        raise Incomparable("A complete rational facility snapshot is required")
    sigma = SIGMA0 * (1 + KAPPA_S * (1 - h[r]) ** GAMMA) if direction == "up" else F(0)
    hop_p = tuple(P0 + KAPPA_P * (1 - h[u]) for u in path)
    p = 1 - prod(1 - v for v in hop_p)
    times = tuple(TAU_BASE + KAPPA_L * (1 - h[u]) ** ETA for u in path)
    if clock == "slots":
        times = tuple(ceil(t / TICK) * TICK for t in times)
    return Parameters(sigma, p, sum(times), hop_p)


@dataclass(frozen=True, slots=True)
class Flight:
    n: int
    r: int
    direction: str
    path: Path
    clock: str
    sent: F
    arrival: F | None
    due: int | None
    sigma: F | float
    p: F
    tau: F
    hop_p: tuple[F, ...]
    hop_lost: tuple[bool, ...]
    lost: bool
    k: int  # counterfactual eligibility delay, even for losses
    origin: str


def transmit(rng, n, r, direction, path, h, clock, control=None):
    layer = _layer(r, path, direction, clock)
    sent = n * TICK + layer[3]
    if control is None:
        params = parameters(r, direction, path, h, clock)
        origin = "endo"
    else:
        control.validate_send(rng, n, clock)
        params = control.draw(rng, n, layer)
        origin = control.kind
    # Draw every physical hop including repeated facilities. Mean and RMS
    # instead use a single, separately keyed, path coin (§8.1).
    failures = tuple(rng.uniform("hop_drop", n, r, direction, hop) < p
                     for hop, p in enumerate(params.hop_p))
    lost = any(failures) if failures else rng.uniform("exo_drop", n, r, direction) < params.p
    arrival = sent + params.tau
    due = _due(arrival, clock)
    return Flight(n, r, direction, path, clock, sent,
                  None if lost else arrival, None if lost else due,
                  params.sigma, params.p, params.tau, params.hop_p, failures,
                  lost, due - n, origin)


def baseline_config(target):
    """Same registered stratum, standard e0 Endo entry, no target interventions."""
    return Config(stage=target.stage, entry=target.entry, rho=target.rho,
                  L=target.L, scaling=target.scaling, mode=target.mode,
                  architecture=target.architecture, sampling=target.sampling,
                  clock=target.clock)


def calibration_id(target):
    return "calibration/" + repr(baseline_config(target))


def donor_id(target):
    # The target cell, including its environment, identifies the dedicated donor.
    return "donor/" + repr(target)


def _check_source(source, config, target, role, design):
    batch = "unit_" + role if source.pool == UNIT else role
    if (source.batch != batch or source.design != design or source.stage != target.stage
            or config != baseline_config(target)):
        raise Incomparable("Wrong stratum or non-independent source")


def _check_target(rng, n, target, pool, clock):
    if (rng.stage != target.stage or rng.pool != pool or clock != target.clock
            or not 0 <= n <= target.T or rng.batch not in ("unit", "exploration")):
        raise Incomparable("Mismatched clock, pool, target batch, stage or time")


@dataclass(frozen=True, slots=True)
class Donor:
    """A full potential field. Each entry stores parameters only, no source outcomes."""
    source: Events
    target: Config
    field: tuple[dict[Layer, Parameters], ...]
    kind = "donor"

    @classmethod
    def from_snapshots(cls, snapshots, source, target, *, source_config):
        _check_source(source, source_config, target, "donor", donor_id(target))
        snapshots = tuple(snapshots)
        if len(snapshots) != target.T + 1:
            raise Incomparable("Donor must cover exactly 0:T")
        field = []
        for h in snapshots:
            row = {}
            for r in REGIONS:
                for forward in dict.fromkeys(((r,), CENTRAL[r])):
                    for direction, path in (("up", forward), ("down", forward[::-1])):
                        key = _layer(r, path, direction, target.clock)
                        row[key] = parameters(r, direction, path, h, target.clock)
            field.append(row)
        return cls(source, target, tuple(field))

    def validate(self, config, rng):
        if config != self.target or len(self.field) != config.T + 1:
            raise Incomparable("Donor cell or horizon mismatch")
        self.validate_send(rng, 0, config.clock)
        paths = {_layer(r, p, direction, config.clock)
                 for r in REGIONS for forward in ((r,), CENTRAL[r])
                 for direction, p in (("up", forward), ("down", forward[::-1]))}
        if any(not isinstance(row, dict) or row.keys() != paths for row in self.field):
            raise Incomparable("Incomplete donor field")

    def validate_send(self, rng, n, clock):
        _check_target(rng, n, self.target, self.source.pool, clock)
        if rng.replicate != self.source.replicate:
            raise Incomparable("Donor and target must have the same replicate index")

    def draw(self, rng, n, layer):
        try:
            return self.field[n][layer]
        except (KeyError, IndexError) as err:
            raise Incomparable("Incomplete donor field") from err


def _means(rows):
    count = len(rows)
    return tuple(sum(getattr(row, field) for row in rows) / count
                 for field in ("sigma", "p", "tau"))


@dataclass(frozen=True, slots=True)
class Stratum:
    rows: tuple[Flight, ...]
    mean: Parameters
    sigma2: F
    second_minus_first: tuple[F, F, F] | None

    @classmethod
    def from_rows(cls, rows, T):
        if not rows:
            raise Incomparable("Empty send stratum")
        early = [x for x in rows if x.n < (T + 1) // 2]
        late = [x for x in rows if x.n >= (T + 1) // 2]
        change = None
        if early and late:
            change = tuple(b - a for a, b in zip(_means(early), _means(late)))
        return cls(tuple(rows), Parameters(*_means(rows), ()),
                   sum(x.sigma ** 2 for x in rows) / len(rows), change)


@dataclass(frozen=True, slots=True)
class Calibration:
    config: Config
    pool: str
    layers: dict[Layer, Stratum]
    unsent: tuple[tuple[int, int, int], ...]  # replicate, n, r

    @classmethod
    def from_runs(cls, runs, target):
        """Import (source events, e0 config, all flights) triples, losses included.

        Small synthetic fixtures are admitted only in the isolated unit pool.
        No calibration simulation is run by this importer.
        """
        runs = sorted(runs, key=lambda item: item[0].replicate)
        if not runs:
            raise Incomparable("Empty calibration set")
        pool = runs[0][0].pool
        ids = [source.replicate for source, _, _ in runs]
        if len(set(ids)) != len(ids) or (pool != UNIT and ids != list(range(CALIBRATION_SIZE))):
            raise Incomparable("Missing or repeated calibration ID")
        layers = defaultdict(list)
        unsent = []
        for source, config, flights in runs:
            _check_source(source, config, target, "calibration", calibration_id(target))
            if source.pool != pool:
                raise Incomparable("Mixed source pools")
            seen = set()
            for f in flights:
                key = _layer(f.r, f.path, f.direction, f.clock)
                packet = f.n, f.r, f.direction
                if (f.origin != "endo" or packet in seen or f.clock != config.clock
                        or f.path != config.path(f.r, f.direction) or not 0 <= f.n <= config.T
                        or f.sent != f.n * TICK + key[3] or f.k != _due(key[3] + f.tau, f.clock)):
                    raise Incomparable("Invalid Endo calibration flight")
                seen.add(packet)
                layers[key].append(f)
            for n in range(config.T + 1):
                for r in REGIONS:
                    if (n, r, "down") not in seen or (n < LOOKAHEAD and (n, r, "up") not in seen):
                        raise Incomparable("Incomplete calibration window")
                    if (n, r, "up") not in seen:
                        unsent.append((source.replicate, n, r))
        return cls(baseline_config(target), pool,
                   {q: Stratum.from_rows(rows, target.T) for q, rows in layers.items()},
                   tuple(unsent))

    def mean(self):
        return Exo(self, "mean")

    def rms(self):
        return Exo(self, "rms")


@dataclass(frozen=True, slots=True)
class Exo:
    calibration: Calibration
    kind: str

    def __post_init__(self):
        if self.kind not in ("mean", "rms"):
            raise Incomparable("Unknown Exo control")

    def validate(self, config, rng):
        if baseline_config(config) != self.calibration.config:
            raise Incomparable("Calibration stratum mismatch")
        self.validate_send(rng, 0, config.clock)
        for r in REGIONS:
            for direction in ("up", "down"):
                self._stratum(_layer(r, config.path(r, direction), direction, config.clock))

    def validate_send(self, rng, n, clock):
        _check_target(rng, n, self.calibration.config, self.calibration.pool, clock)

    def _stratum(self, layer):
        if layer not in self.calibration.layers:
            raise Incomparable("Missing calibration layer")
        return self.calibration.layers[layer]

    def draw(self, rng, n, layer):
        frame = self._stratum(layer)
        if self.kind == "mean":
            return frame.mean
        r, _, direction, _ = layer
        i = rng.index(len(frame.rows), "exo_row", n, r, direction)
        row = frame.rows[i]
        return Parameters(sqrt(frame.sigma2), row.p, row.tau, ())

    def effective_law(self, r, direction):
        """Exact (potential k, outcome) mass before action arbitration (§8.1)."""
        config = self.calibration.config
        layer = _layer(r, config.path(r, direction), direction, config.clock)
        frame = self._stratum(layer)
        rows = frame.rows if self.kind == "rms" else (frame.mean,)
        mass = defaultdict(F)
        for row in rows:
            k = _due(layer[3] + row.tau, config.clock)
            late = row.tau > TIMEOUT * TICK if direction == "up" else k > TIMEOUT
            mass[k, "timeout" if late else "success"] += (1 - row.p) / len(rows)
            mass[k, "lost"] += row.p / len(rows)
        return dict(mass)
