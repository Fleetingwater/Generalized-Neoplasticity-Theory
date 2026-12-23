"""Steps 4–5. The transport owns latent outcomes. Memory receives projected arrivals only."""
from dataclasses import dataclass, field, replace
from fractions import Fraction as F

from .channel import Flight, transmit
from .config import HEALTHY, K, LOOKAHEAD, REGIONS, TIMEOUT
from .governance import Decision, Memory, Observation, Update


@dataclass(frozen=True, slots=True)
class Sample:
    flight: Flight
    innovation: float
    y: float


@dataclass(frozen=True, slots=True)
class Command:
    flight: Flight
    decision: Decision
    inputs: tuple[tuple[int, int], ...]
    latest: int | None


@dataclass(frozen=True, slots=True)
class Disposition:
    r: int
    seq: int
    execute: int | None
    reason: str


@dataclass(frozen=True, slots=True)
class Exchange:
    samples: tuple[Sample, ...]
    commands: tuple[Command, ...]
    update: Update
    traffic: tuple[int, ...]
    resolved: tuple[Disposition, ...]
    accepted: tuple[int, ...]  # -1 when no action was accepted this tick
    protected: tuple[bool, ...]


@dataclass(slots=True)
class Transport:
    memory: Memory
    plans: list[set[int]] = field(init=False)
    watermark: list[int] = field(default_factory=lambda: [-1] * K)
    sampling_seq: list[int] = field(default_factory=lambda: [-1] * K)
    up: dict[tuple[int, int], Sample] = field(default_factory=dict)
    down: dict[tuple[int, int], Command] = field(default_factory=dict)
    # Lost commands remain in the expiry book even though physically undeliverable.
    lost: set[tuple[int, int]] = field(default_factory=set)

    def __post_init__(self):
        self.plans = [set(row) for row in self.memory.expected]

    def arrivals(self, n):
        return tuple(tuple(key for key, msg in queue.items() if msg.flight.due == n)
                     for queue in (self.up, self.down))

    def arbitrate(self, n, due, book):
        """Sample requests take effect independently of the action watermark."""
        arrived = [[] for _ in REGIONS]
        resolved = []
        for r, seq in due:
            cmd = self.down.pop((r, seq))
            if n > seq + TIMEOUT:
                resolved.append(Disposition(r, seq, None, "late"))
                continue
            self.sampling_seq[r] = max(self.sampling_seq[r], seq)
            if cmd.decision.request:
                self.plans[r].add(seq + LOOKAHEAD)
            arrived[r].append((seq, cmd.decision.protect))

        accepted, protected = [-1] * K, [False] * K
        for r in REGIONS:
            newest = max((seq for seq, _ in arrived[r]), default=-1)
            if newest > self.watermark[r]:
                self.watermark[r] = accepted[r] = newest
            for seq, protect in arrived[r]:
                winner = seq == accepted[r]
                if protect:
                    book.settle(r, seq, winner)
                if winner:
                    protected[r] = protect
                resolved.append(Disposition(r, seq, n if winner else None,
                                             "accepted" if winner else "superseded"))

        # Settle only at the command's own deadline. A late arrival has no new charge.
        for r, seq in sorted(self.lost | self.down.keys()):
            if n == seq + TIMEOUT:
                self.lost.discard((r, seq))
                if (r, seq) in book.incoming:
                    book.settle(r, seq, False)
                resolved.append(Disposition(r, seq, None, "expired"))
        return tuple(resolved), tuple(accepted), tuple(protected)

    def exchange(self, cfg, rng, n, h, x, book, arrivals, control, rescue, substitute):
        samples, commands, traffic = [], [], [0] * K
        shifted = cfg.clock == "shifted"
        scheduled = [r for r in REGIONS if n in self.plans[r]]
        for r in scheduled:
            self.plans[r].remove(n)
            book.sense(r)

        def send(r, direction):
            path = cfg.path(r, direction)
            snapshot = HEALTHY if rescue or cfg.healthy_channel else h
            if substitute is not None and (n, r, direction) == (0, 2, "up"):
                snapshot = substitute
            packet = transmit(rng, n, r, direction, path, snapshot, cfg.clock, control)
            if rescue or cfg.healthy_channel:
                packet = replace(packet, origin="rescue" if rescue else "healthy_channel")
            elif substitute is not None and (n, r, direction) == (0, 2, "up"):
                packet = replace(packet, origin="single_packet")
            book.send(r, len(path), int(not cfg.free_communication))
            for owner in path:
                traffic[owner] += 1
            return packet

        def sample():
            for r in scheduled:
                f = send(r, "up")
                noise = rng.normal(n, r)
                msg = Sample(f, noise, x[r] + f.sigma * noise)
                samples.append(msg)
                if not f.lost:
                    self.up[r, n] = msg

        if not shifted:
            sample()
        deliveries = []
        for r, seq in arrivals[0]:
            msg = self.up.pop((r, seq))
            deliveries.append(Observation(r, seq, msg.y, msg.flight.arrival))
        update = self.memory.update(n, deliveries, cfg.mode, shifted)
        draws = tuple(rng.uniform("sample_request", n, r) for r in REGIONS)
        actions = self.memory.decisions(n, cfg.architecture, cfg.sampling, draws)
        for r, action in enumerate(actions):
            if action.protect:
                book.commit(r, n)
            f = send(r, "down")
            visible = REGIONS if cfg.architecture == "central" else (r,)
            ids = tuple((i, seq) for i in visible for seq in update.inputs[i])
            cmd = Command(f, action, ids, update.latest[r])
            commands.append(cmd)
            if f.lost:
                self.lost.add((r, n))
            else:
                self.down[r, n] = cmd
        if shifted:
            sample()  # §5.4 same locked x and h, after n+1/4 commands
        return Exchange(tuple(samples), tuple(commands), update, tuple(traffic),
                        *self.arbitrate(n, arrivals[1], book))

    def remaining(self):
        return (tuple(self.up), tuple(self.down), tuple(sorted(self.lost)),
                tuple(tuple(sorted(p)) for p in self.plans),
                tuple(tuple(sorted(e)) for e in self.memory.expected))

    def cancel(self):
        self.up.clear()
        self.down.clear()
        self.lost.clear()
        for table in self.plans + self.memory.expected:
            table.clear()


@dataclass(frozen=True, slots=True)
class Timestamps:
    sample: F | None
    send: F | None
    arrive: F | None
    process: int
    command: F
    down_arrive: F | None
    due: int | None
    execute: int | None
    reason: str
    inputs: tuple


def timestamps(rows, n, r):
    """Reconstruct from evaluator records only. Never infer adoption from eligibility."""
    cmd = rows[n].exchange.commands[r]
    f = cmd.flight
    source = None
    if cmd.latest is not None:
        source = next(msg.flight for msg in rows[cmd.latest].exchange.samples if msg.flight.r == r)
    result = next((z for row in rows[n:n + TIMEOUT + 1] for z in row.exchange.resolved
                   if (z.r, z.seq) == (r, n)), None)
    sent = source.sent if source else None
    observed = f.arrival if f.due is not None and f.due < len(rows) else None
    return Timestamps(sent, sent, source.arrival if source else None, n, f.sent, observed,
                      f.due, result.execute if result else None,
                      result.reason if result else ("lost" if f.lost else "censored"), cmd.inputs)
