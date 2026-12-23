"""§§4.3, 5.1–2. Resolve requests and protection on separate clocks."""
from dataclasses import replace
from fractions import Fraction as F
from math import ceil

import pytest

from gnt_b1.channel import transmit
from gnt_b1.config import CENTRAL, HEALTHY, REGIONS, Config
from gnt_b1.governance import Decision, Memory
from gnt_b1.ledger import Ledger
from gnt_b1.simulator import Simulator
from gnt_b1.transport import Command, Disposition, Transport, timestamps


class Innovations:
    """Scripted unit fixture. Only region 0's first positive command is lost."""

    def uniform(self, op, n, r, direction=None, hop=None):
        if op == "sample_request":
            return F(1, 10) if n == 1 and r < 3 else F(9, 10)
        assert op == "hop_drop"
        return F(1, 100) if (n, r, direction) == (1, 0, "down") else F(9, 10)

    def normal(self, n, r):
        return 0.0


@pytest.mark.parametrize("newer", [False, True])
def test_downlink_deadline_and_noop_supersession(newer):
    wire = Transport(Memory(True))
    ledger = Ledger()
    # Three legal snapshots yield due ticks 4, 3 and 3. Sequence 2 is a
    # heartbeat. It can supersede both actions but neither sampling bit.
    for seq, level in enumerate((F(0), F(4, 5), F(1))):
        if seq and not newer:
            continue
        f = transmit(Innovations(), seq, 2, "down", (3, 2, 2), (level,) * 4, "continuous")
        assert f.due == (4, 3, 3)[seq]
        action = Decision(seq != 2, seq != 2, F(0) if seq == 2 else F(1))
        wire.down[2, seq] = Command(f, action, (), None)
        if action.protect:
            ledger.pending[2, seq] = F(1)

    def resolve(n):
        book = ledger.begin(n, 300, 32)
        for r in REGIONS:
            book.send(r, len(CENTRAL[r]), 1)
        due = wire.arrivals(n)[1]
        resolved, accepted, protected = wire.arbitrate(n, due[::-1], book)
        return resolved, accepted[2], protected[2], book.close(ledger)

    results, accepted, protected, row = resolve(3)
    assert row.outstanding == ((2, 0),) and not protected
    if newer:
        assert accepted == 2 and row.released == ((2, 1),)
        assert set(results) == {Disposition(2, 1, None, "superseded"),
                                Disposition(2, 2, 3, "accepted")}
        assert 6 in wire.plans[2] and 7 not in wire.plans[2]
    results, accepted, protected, row = resolve(4)
    assert row.Q == 0 and 5 in wire.plans[2]
    if newer:
        assert results == (Disposition(2, 0, None, "superseded"),)
        assert accepted == -1 and wire.watermark[2] == wire.sampling_seq[2] == 2
        assert not protected and row.released == ((2, 0),) and 6 in wire.plans[2]
    else:
        assert results == (Disposition(2, 0, 4, "accepted"),)
        assert accepted == 0 and protected and row.response == 1 and not row.released


def _delay(queue, key, arrival):
    # Inject an out-of-support arrival solely to exercise the late packet rule.
    msg = queue[key]
    f = msg.flight
    queue[key] = replace(msg, flight=replace(f, arrival=arrival, due=ceil(arrival),
                                            tau=arrival - f.sent, k=ceil(arrival) - f.n))


def test_exchange_expiry_missing_permits_and_late_arrivals():
    cfg = Config(architecture="partitioned", sampling="random")
    wire, ledger = Transport(Memory(True)), Ledger()
    eps = F(1, 10**30)
    for n in range(11):
        book = ledger.begin(n, cfg.B, cfg.N)
        x = tuple(F(1, 2) if n == 0 and r < 3 else F(0) for r in REGIONS)
        exchange = wire.exchange(cfg, Innovations(), n, HEALTHY, x, book, wire.arrivals(n),
                                 None, False, None)
        row = book.close(ledger)
        assert row.response == 0 and row.residual == 0
        if n == 0:
            _delay(wire.up, (3, 0), F(4) + eps)
        if n == 1:
            _delay(wire.up, (3, 1), F(5))
            assert wire.lost == {(0, 1)}
            _delay(wire.down, (1, 1), F(5) + eps)
            _delay(wire.down, (2, 1), F(5))
            assert row.committed == ((0, 1), (1, 1), (2, 1))
        if 1 <= n < 5:
            assert row.Q == 3 and not row.released
            assert all(6 in wire.memory.expected[r] and 6 not in wire.plans[r] for r in range(3))
        if n == 4:
            assert exchange.update.timeouts[3] == (0,)
        if n == 5:
            assert exchange.update.late[3] == (0,)
            assert 1 in exchange.update.inputs[3] and not exchange.update.timeouts[3]
            assert row.released == ((0, 1), (1, 1), (2, 1)) and row.Q == 0
            assert Disposition(0, 1, None, "expired") in exchange.resolved
            assert Disposition(1, 1, None, "expired") in exchange.resolved
            assert Disposition(2, 1, None, "superseded") in exchange.resolved
            assert 6 in wire.plans[2]
        if n == 6:
            assert Disposition(1, 1, None, "late") in exchange.resolved
            assert not row.released and row.sense == 1
            assert tuple(msg.flight.r for msg in exchange.samples) == (2,)
        if n == 10:
            assert exchange.update.timeouts == ((6,), (6,), (), ())


def test_six_timestamps_reconstructed_from_simulator_receipts():
    sim = Simulator()
    for _ in range(12):
        sim.step()
    fresh_executions = 0
    for n, row in enumerate(sim.rows):
        for r, cmd in enumerate(row.exchange.commands):
            t = timestamps(sim.rows, n, r)
            assert t.inputs == tuple((i, seq) for i, ids in enumerate(row.exchange.update.inputs)
                                     for seq in ids)
            assert t.process == n and t.command == n + F(1, 4)
            if cmd.latest is None:
                assert t.sample is t.send is t.arrive is None
            else:
                k = cmd.latest
                h = sim.rows[k].h
                tau = sum(F(1, 4) + F(3, 4) * (1 - h[u]) for u in CENTRAL[r])
                assert t.sample == t.send == k and t.arrive == k + tau
                assert ceil(t.arrive) <= n
                if row.exchange.update.updated[r] is not None:
                    assert ceil(t.arrive) == n and (r, k) in t.inputs
            if cmd.flight.lost:
                assert t.down_arrive is t.due is t.execute is None
                continue
            tau = sum(F(1, 4) + F(3, 4) * (1 - row.h[u]) for u in CENTRAL[r][::-1])
            assert t.due == ceil(t.command + tau)
            assert t.down_arrive == (t.command + tau if t.due < len(sim.rows) else None)
            if t.due >= len(sim.rows):
                assert t.reason == "censored" and t.execute is None
            elif sim.rows[t.due].accepted[r] == n:
                assert t.reason == "accepted" and t.execute == t.due
                fresh_executions += int(row.exchange.update.updated[r] is not None)
            else:
                assert t.reason == "superseded" and t.execute is None
    assert fresh_executions > 0
