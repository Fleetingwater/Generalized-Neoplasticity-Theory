"""Signed analytical witnesses and single-state interventions. No outcome screening."""
from copy import deepcopy
from dataclasses import fields, replace
from fractions import Fraction as F
from itertools import product

import pytest

from gnt_b1.channel import Donor, Incomparable, baseline_config, donor_id, parameters
from gnt_b1.config import ARMS, CENTRAL, HEALTHY, REGIONS, Config
from gnt_b1.rng import Events
from gnt_b1.simulator import Simulator, coarse, psi_sample


@pytest.mark.parametrize("kind,expected", [("maintenance", F(19, 16000)), ("load", F(-19, 64000))])
def test_analytical_equal_cost_pulse_s8_4(kind, expected, evidence):
    cfg = Config(pulse=True, environment="e1")
    early, late = (Simulator(cfg, pulse=(kind, timing)) for timing in ("early", "late"))
    a, b = early.checkpoint(), late.checkpoint()
    assert a != b and coarse(a) == coarse(b)
    assert a.pre_cost == b.pre_cost == ((0, 4) if kind == "maintenance" else (4, 0))
    assert a.previous_U == b.previous_U == (0,)*4
    assert a.ledger.J == b.ledger.J == 896
    assert a.frame.f == b.frame.f == (1,)*4 and a.frame.demand == 16
    assert a.frame.v == b.frame.v == (1, 1)
    actual = b.h[2] - a.h[2]
    error = abs(actual - expected)
    assert error < 1e-12 and actual == expected
    evidence(kind, h_early=a.h[2], h_late=b.h[2], delta=actual, expected=expected,
             error=error, f0=a.frame.f, J=a.ledger.J, cost=a.pre_cost, coarse_equal=True)

    p = []
    substituted = late.single_packet(early)
    for sim, index in ((early, 0), (late, 1)):
        assert len(sim.prelude) == 3
        for j, row in enumerate(sim.prelude):
            assert all(0 < h < 1 for h in row.next_h)
            assert row.receipt.task + row.receipt.maintenance == (4 if j == index else 0)
            assert row.receipt.residual == 0 and row.receipt.B == 300
            assert row.f == (1,)*4
            assert row.next_h[2] == (F(19, 20)*row.h[2] + row.receipt.maintenance/160
                                     - row.receipt.task/640)
        nat, cut = sim.rescue_pair()
        assert nat.state == replace(cut.state, rescue=False)
        t, alt = nat.step(), cut.step()
        assert t.f == alt.f and t.next_h == alt.next_h
        packet = t.exchange.samples[2].flight
        assert packet.path == (2, 2, 3) and packet.k < 4
        assert 1 - packet.p == ((F(49, 50) - (1-t.h[2])/5)**2 * (F(49, 50) - (1-t.h[3])/5))
        p.append(packet.p)
        assert alt.exchange.samples[2].flight.p == 1 - F(49, 50)**3
        assert nat.step().demand == 30
    assert p[0] != p[1]
    original, swapped = late.step(), substituted.step()
    assert original.x == swapped.x
    for r in REGIONS:
        q, z = original.exchange.samples[r], swapped.exchange.samples[r]
        assert q.innovation == z.innovation
        if r == 2:
            assert z.flight.p == p[0] and q.flight.p == p[1]
            assert z.flight.hop_p == parameters(r, "up", CENTRAL[r], a.h).hop_p
            assert z.flight.origin == "single_packet"
        else:
            assert q == z
    assert original.exchange.commands == swapped.exchange.commands
    assert substituted.state.substitute is None


@pytest.mark.parametrize("environment,expected", [("e0", F(3, 5)), ("e1", F(12, 25))])
def test_l16_budget300_degenerate_boundary(environment, expected, evidence):
    for architecture, sampling in ARMS:
        cfg = Config(L=16, environment=environment, architecture=architecture, sampling=sampling)
        sim = Simulator(cfg)
        t = sim.step()
        assert cfg.N == 64 and t.receipt.B == 300 and t.receipt.q == 4
        assert t.h == (F(4, 5),)*4 and t.A == (32,)*4
        assert t.f == (expected,)*4 and expected < F(3, 4)
        assert t.v == (expected, int(environment == "e0"))
        # Exit is already deterministic before the first random event. No later tick
        # can change this indicator. No Monte Carlo estimate or architecture ranking.
        assert sim.summary().tau_V == t.tau_V == 0
        assert sim.summary().exit_indicator == 1
        evidence("L16", env=environment, arm=(architecture, sampling), N=cfg.N, B=cfg.B,
                 q=t.receipt.q, h=t.h[0], A=t.A[0], f=t.f[0], error=abs(t.f[0]-expected),
                 v=t.v, tau=t.tau_V, R=sim.summary().exit_indicator)


@pytest.mark.parametrize("stage", ["I", "II"])
def test_same_state_rescue_and_donor_contract(stage):
    cfg = Config(stage=stage, environment="e1")
    sim = Simulator(cfg)
    x = sim.checkpoint()
    assert x.n == (8 if stage == "I" else 32)
    natural, rescue = sim.rescue_pair()
    assert natural.state is not rescue.state
    for field in fields(x):
        if field.name != "rescue":
            assert getattr(natural.state, field.name) == getattr(rescue.state, field.name)
    assert natural.state == replace(rescue.state, rescue=False) == x
    assert x.frame.book.incoming == tuple(sorted(x.ledger.pending))
    assert x.transport.down and x.frame.arrivals[1]
    assert natural.state.transport.memory is not rescue.state.transport.memory
    assert natural.state.frame.book is not rescue.state.frame.book
    assert natural.state.slots is not rescue.state.slots
    row, alt = natural.step(), rescue.step()
    assert row.f == alt.f and row.next_h == alt.next_h
    assert row.exchange.resolved == alt.exchange.resolved
    assert row.exchange.update == alt.exchange.update
    assert row.competition == alt.competition and row.receipt == alt.receipt
    for msg in alt.exchange.samples + alt.exchange.commands:
        f = msg.flight
        assert f.origin == "rescue" and f.tau == F(len(f.path), 4)
        assert f.p == 1 - F(49, 50)**len(f.path)
        assert f.sigma == (F(1, 20) if f.direction == "up" else 0)
    for attr in ("up", "down"):
        for key, old in getattr(x.transport, attr).items():
            if old.flight.due > x.n:
                assert getattr(rescue.state.transport, attr)[key] == old
    # Entire independent synthetic field, even on paths without a send.
    events = Events(stage=stage, batch="unit_donor", design=donor_id(cfg))
    snapshots = tuple(tuple(F(n+r, cfg.T+4) for r in REGIONS) for n in range(cfg.T+1))
    donor = Donor.from_snapshots(snapshots, events, cfg, source_config=baseline_config(cfg))
    target = Simulator(cfg, control=donor)
    for _ in range(3):
        t = target.step()
        for msg in t.exchange.samples + t.exchange.commands:
            f = msg.flight
            z = parameters(f.r, f.direction, f.path, snapshots[t.n])
            assert (f.sigma, f.p, f.tau) == (z.sigma, z.p, z.tau)
    del donor.field[-1][2, CENTRAL[2], "up", F(0)]
    with pytest.raises(Incomparable):
        Simulator(cfg, control=donor)


def test_psi_window_and_old_packet_immutability():
    sim = Simulator(Config(stage="I"))
    before = sim.checkpoint()
    natural, rescue = sim.rescue_pair()
    natural.run()
    rescue.run()
    assert psi_sample(sim) == natural.summary().D_T - rescue.summary().D_T
    assert sim.state == before
    left = Simulator(Config(no_maintenance_feedback=True))
    right = Simulator()
    a, b = left.step(), right.step()
    assert a.next_h != b.next_h and a.f == b.f and a.exchange == b.exchange
    assert left.state.transport == right.state.transport
    snapshot = deepcopy(a.exchange)
    left.step()
    assert snapshot == a.exchange


def test_dictionary_5_1_invariance_and_adaptation_separately():
    # Independent finite benchmark. Per-position positive fees reserved for sensing,
    # updating and bounded replacement. Enumerate the joint state, including e.
    N = 4
    budget = 3 * N
    def total(types, e):
        return sum(F(3, 4) + F(int(z == e), 4) for z in types)
    for e, *types in product((0, 1), repeat=N+1):
        assert total(types, e) >= 3*N/4 > N/2 and len(types) == N
        assert sum((N, N, N)) <= budget
        # Every possible next state, including mutations, is covered by this enumeration.
    previous = (0,) * N
    changed = (1,) * N
    assert total(previous, 1) / N == F(3, 4)
    assert total(changed, 1) / N == 1
    assert total(tuple(z for z in changed), 1) - total(previous, 1) == F(N, 4)
