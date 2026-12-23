"""Boundary checks using only the sealed unit namespace."""
from dataclasses import replace
from fractions import Fraction as F
from math import log, sqrt
from statistics import NormalDist

import pytest

from gnt_b1 import governance
from gnt_b1.channel import Calibration, baseline_config, calibration_id, donor_id
from gnt_b1.config import CENTRAL, Config, HEALTHY, REGIONS
from gnt_b1.rng import Events
from gnt_b1.simulator import Simulator


def test_healthy_channel_only_and_half_grid():
    standard = Simulator()
    nested = Simulator(Config(clock="half_grid"))
    healthy = Simulator(Config(healthy_channel=True))
    for _ in range(8):
        a, b, c = standard.step(), nested.step(), healthy.step()
        assert a.receipt == b.receipt and a.slots == b.slots and a.next_h == b.next_h
        assert a.estimates == b.estimates and a.accepted == b.accepted
        for q, z in zip(a.exchange.samples + a.exchange.commands,
                        b.exchange.samples + b.exchange.commands, strict=True):
            assert q.flight == replace(z.flight, clock="continuous")
        for msg in c.exchange.samples + c.exchange.commands:
            f = msg.flight
            assert f.origin == "healthy_channel"
            assert f.tau == F(len(CENTRAL[f.r]), 4)
            assert f.p == 1 - F(49, 50) ** len(CENTRAL[f.r])
        assert c.next_h == tuple(min(1, max(0, F(19, 20)*c.h[r] + c.M[r]/160 - c.U[r]/10))
                                 for r in REGIONS)
    assert standard.rows[0].next_h == healthy.rows[0].next_h != HEALTHY


def test_empty_system_continues_clock_and_censors_response():
    sim = Simulator(Config(stage="I", monitoring=False))
    sim.state.slots.clear()
    summary = sim.run()
    assert len(sim.rows) == 32
    assert summary.B_lag == 1 and summary.conditional_wait == 32
    assert all(w.censored and w.onset == 0 for w in summary.response)
    assert summary.tau_V == 0 and summary.D_T == 24
    for t in sim.rows:
        assert not t.slots and not t.competition.births and t.v == (0, 0)
        assert t.receipt.replication == t.receipt.maintenance == t.receipt.task == 0
        assert t.receipt.decision == t.receipt.upkeep == 4
        assert t.receipt.J - t.receipt.J0 >= 256
        assert t.receipt.move == (4 if t.migration else 0)
    with pytest.raises(RuntimeError):
        sim.step()


def test_live_policy_receives_only_detached_scalar_views(monkeypatch):
    views = []
    actual = governance.decide
    def spy(view):
        views.append(view)
        return actual(view)
    monkeypatch.setattr(governance, "decide", spy)
    sim = Simulator(Config(architecture="central_local", mode="II", clock="shifted"))
    for _ in range(8):
        t = sim.step()
        for r, view in enumerate(views[-4:]):
            assert view.estimates == (governance.Estimate(r, t.estimates[r], t.n - t.age[r]),)
            assert type(view.uniform) is F and type(view.estimates[0].e) is F
        for msg in t.exchange.samples:
            assert msg.flight.sent == t.n + F(1, 2)
            assert msg.flight.path == CENTRAL[msg.flight.r]
            assert msg.y == t.x[msg.flight.r] + msg.flight.sigma * msg.innovation
        assert all(msg.flight.sent == t.n + F(1, 4) for msg in t.exchange.commands)
    assert len(views) == 32


def test_calibration_isolated_from_interventions():
    cfg = Config(stage="I", environment="e1")
    source = Events(stage="I", design=calibration_id(cfg), batch="unit_calibration")
    with pytest.raises(ValueError):
        Simulator(cfg, source)
    base = Simulator(baseline_config(cfg), source)
    with pytest.raises(ValueError):
        base.rescue_pair()
    base.run()
    sends = [m.flight for t in base.rows for m in t.exchange.samples + t.exchange.commands]
    cal = Calibration.from_runs([(source, base.state.cfg, sends)], cfg)
    assert sum(len(layer.rows) for layer in cal.layers.values()) == len(sends)
    assert len(sends) + len(cal.unsent) == 2 * 4 * 32
    for control in (cal.mean(), cal.rms()):
        target = Simulator(cfg, control=control)
        row = target.step()
        assert row.receipt == base.rows[0].receipt
        assert row.next_h == base.rows[0].next_h
        assert all(msg.flight.origin == control.kind for msg in row.exchange.commands)
    donor = Events(stage="I", design=donor_id(cfg), batch="unit_donor")
    with pytest.raises(ValueError):
        Simulator(baseline_config(cfg), donor).lineage_pair()


def test_event_distributions_on_unit_draws():
    # No trajectories. Check the Bernoulli and discrete-uniform transforms against
    # a two-sided Hoeffding bound, simultaneous over these nine fixed categories.
    rng = Events()
    count = 2048
    radius = sqrt(log(2 * 9 / 1e-8) / (2 * count))
    deaths = [rng.uniform("death", 0, 1, 2, draw=i) < F(1, 8) for i in range(count)]
    indices = [rng.index(8, "movement_slot", 0, 1, draw=i) for i in range(count)]
    for hits in [sum(deaths)] + [indices.count(j) for j in range(8)]:
        assert abs(hits / count - 1/8) <= radius
    for r in REGIONS:
        u = rng.uniform("sense_noise", 0, r, "up")
        assert abs(NormalDist().cdf(rng.normal(0, r)) - float(u)) < 1e-14
