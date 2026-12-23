"""§§3–7, 10. Coupled unit paths only, no exploration or hypothesis decisions."""
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction as F
from hashlib import sha256
from itertools import product
import pickle

import pytest

from gnt_b1.config import BASE, ENDPOINTS, HEALTHY, REGIONS, RHOS, Config, kernel
from gnt_b1.metrics import first_three, instability, paired_moments
from gnt_b1.population import compete, migrate, redraw
from gnt_b1.rng import EXPLORE, REGISTRY, RESERVED, UNIT, Events
from gnt_b1.simulator import Simulator, service


@pytest.mark.parametrize("L,scaling,replicate", [(8, "total", 0), (8, "per_slot", 1),
                                                (16, "total", 2), (16, "per_slot", 3)])
def test_ledger_conservation(L, scaling, replicate):
    cfg = Config(L=L, scaling=scaling, environment="e1", mode="II")
    sim = Simulator(cfg, Events(replicate=replicate))
    # Only the first 16 ticks needed for posting and overflow tests.
    for n in range(16):
        t = sim.step()
        b = t.receipt
        b.assert_conservation()
        assert b.residual == 0 and abs(b.residual) < 1e-12
        assert min(b.S, b.Q, b.J, b.waste) >= 0
        assert b.Q == len(sim.state.ledger.pending) == b.Q0 + len(b.committed) - len(
            b.executed) - len(b.released)
        assert b.q == min(8, (cfg.B + b.S0 - 44) / cfg.N)
        assert sum(t.A) + sum(t.M) + b.replication == b.q * len(t.original)
        assert sum(t.competition.opportunities.values()) * 4 == b.replication
        assert b.comm == sum(t.exchange.traffic)
        assert b.occupied == len(t.original)
        traffic = tuple(sum(msg.flight.path.count(r) for msg in
                            t.exchange.samples + t.exchange.commands) for r in REGIONS)
        assert t.exchange.traffic == traffic
        for r in REGIONS:
            rep = sum(cost.rep for (i, _), cost in t.costs.items() if i == r)
            assert t.transfer[r] == (rep / 2 if t.exchange.protected[r] else 0)
            assert 64 * t.U[r] == t.A[r] + rep - t.transfer[r] + traffic[r]
            assert t.next_h[r] == min(1, max(0, F(19, 20) * t.h[r] + t.M[r]/160 - t.U[r]/10))
        if n:
            last = sim.rows[-2]
            assert (b.S0, b.J0, b.Q0, t.h) == (last.receipt.S, last.receipt.J,
                                               last.receipt.Q, last.next_h)
    if cfg.B == 600:
        assert b.S == 512 and b.waste == 44


@pytest.mark.parametrize("sampling,mode", [("adaptive", "II"), ("random", "I")])
def test_central_inclusion_property(sampling, mode):
    cfg = Config(architecture="partitioned", sampling=sampling, mode=mode)
    local = Simulator(cfg)
    central = Simulator(replace(cfg, architecture="emulator"))
    for n in range(cfg.T + 1):
        a, b = local.step(), central.step()
        assert a == b  # Includes both directions, decisions, ledger, slots, raw outputs and loss
        assert replace(central.state, cfg=cfg) == local.state
        assert all(msg.flight.path == (msg.flight.r,) for msg in a.exchange.commands)
    assert local.summary() == central.summary()
    assert local.state.ledger.Q == 0
    assert local.cancelled == local.rows[-1].receipt.Q
    assert local.state.ledger.J == local.rows[-1].receipt.J + local.cancelled
    assert len(local.rows) == 128


def test_zero_model_limits():
    neutral = Config(neutral=True, no_migration=True)
    ref, permuted = Simulator(neutral), Simulator(neutral)
    for pos, unit in permuted.state.slots.items():
        _, r, j = unit.founder
        permuted.state.slots[pos] = unit._replace(founder=(-1, r, 7-j))
    for _ in range(12):
        a, b = ref.step(), permuted.step()
        assert a.competition.opportunities == b.competition.opportunities
        assert a.competition.attempts == b.competition.attempts
        assert a.competition.deaths == b.competition.deaths
        assert a.migration == b.migration == () and a.receipt.move == 0
        assert a.slots.keys() == b.slots.keys()
        for (r, j), unit in a.slots.items():
            assert unit.z == BASE and r == unit.founder[1]
            assert unit._replace(founder=(-1, r, 7-unit.founder[2])) == b.slots[r, j]
        for r in REGIONS:
            assert len({p for (i, j), p in a.competition.opportunities.items() if r == i}) <= 1

    normal = Simulator()
    free = Simulator(Config(free_communication=True))
    fixed = Simulator(Config(fixed_h=True))
    no_feedback = Simulator(Config(no_maintenance_feedback=True))
    blind = Simulator(Config(monitoring=False, mode="II"))
    for n in range(12):
        a, b, h, d, u = (s.step() for s in (normal, free, fixed, no_feedback, blind))
        assert replace(b, receipt=a.receipt) == a
        assert b.receipt.comm == 0 and a.receipt.comm > 0
        assert b.receipt.J - b.receipt.J0 == a.receipt.J - a.receipt.J0 + a.receipt.comm
        assert h.h == h.next_h == HEALTHY and h.receipt.maintenance > 0
        for msg in h.exchange.samples + h.exchange.commands:
            f = msg.flight
            assert f.p == 1 - F(49, 50)**len(f.path) and f.tau == F(len(f.path), 4)
        assert d.next_h == tuple(max(0, F(19, 20) * d.h[r] - d.U[r]/10) for r in REGIONS)
        assert u.receipt.sense == 0 and len(u.exchange.commands) == 4
        assert u.exchange.samples == () and u.exchange.update.timeouts == ((),)*4
        assert all(not cmd.decision.request for cmd in u.exchange.commands)
        assert u.estimates == (0,)*4 and u.age == (n+1,)*4
    assert free.rows[0].exchange.commands[2].flight.path == (3, 2, 2)
    assert service(F(0), F(0), F(0)) == 1


@pytest.mark.parametrize("entry", ENDPOINTS)
def test_stage_i_no_mutation_and_baseline_fork(entry):
    sim = Simulator(Config(stage="I", entry=entry))
    observed, baseline = sim.lineage_pair()
    assert observed.state.slots[2, 0].z == entry
    assert all(unit.z == BASE for unit in baseline.state.slots.values())
    assert observed.state.rng == baseline.state.rng
    observed.run()
    assert len(observed.rows) == 32
    for t in observed.rows:
        for b in t.competition.births:
            parent = t.original[b.source]
            assert not b.redrawn and not b.changed and b.child.z == parent.z
            assert b.child.parent == parent.uid and b.child.founder == parent.founder
            assert b.child.uid == (t.n, *b.slot)


def test_stage_ii_first_changed_birth_and_null_window():
    pair = Simulator().lineage_pair()
    assert pair is not None
    a, b = pair
    s = a.state
    uid = min(birth.child.uid for birth in s.frame.competition.births if birth.changed)
    assert s.first_change == uid and not any(x.changed for row in a.rows for x in row.competition.births)
    assert b.state.slots[uid[1:]].z == BASE
    b_slots = b.state.slots.copy()
    b_slots[uid[1:]] = s.slots[uid[1:]]
    assert replace(b.state, slots=b_slots) == s
    assert a.finish().migration == b.finish().migration
    assert Simulator(Config(neutral=True)).lineage_pair() is None


def test_repair_positive_control_and_matched_baseline():
    sim = Simulator(Config(repair="injury"))
    intact = Simulator(Config(repair="intact"))
    sim.step()
    sim.start()
    assert [j for i, j in sim.state.slots if i == 2] == [0, 1, 2, 3]
    matched = deepcopy(sim)
    cell = matched.state.slots[2, 0]
    matched.state.slots[2, 0] = cell._replace(z=BASE)
    repair, counterfactual, control = sim.run(), matched.run(), intact.run()
    assert sim.rows == matched.rows
    assert repair.repair is not None and repair.repair >= 1
    assert all(t.occupancy[2] == 8 for t in sim.rows[repair.repair:repair.repair + 3])
    assert repair.repair == next(n for n in range(1, 126)
                                 if all(t.occupancy[2] == 8 for t in sim.rows[n:n+3]))
    assert sum(b.slot[0] == 2 for t in sim.rows for b in t.competition.births) == 4
    assert all(not t.competition.deaths and not t.migration for t in sim.rows)
    assert all(t.occupancy == (8,)*4 for t in intact.rows) and control.repair is None
    assert repair.D_T - counterfactual.D_T == 0
    assert not instability(expansion=True, conditional_advantage=False,
                           independent_harm=bool(repair.exit_indicator), matched_H=F(0))
    assert first_three(range(3), lambda n: n > 0) is None


def test_kernels_and_candidate_before_death():
    for rho in RHOS:
        table = kernel(rho)
        assert sum(p for _, p in table) == 1
        assert sum(z.rep * p for z, p in table) == F(1, 4)
        assert sum(z.maint * p for z, p in table) == F(1, 4)
        assert sum((z.rep-F(1, 4)) * (z.maint-F(1, 4)) * p for z, p in table) == rho/64
        left = F(0)
        for z, p in table:
            assert sum(z) == 1 and redraw(rho, left) == z
            left += p
    class Coins:
        def uniform(self, op, *args):
            return F(1, 100)
        def index(self, size, *args):
            return 0
    sim = Simulator()
    parent = sim.state.slots[0, 0]._replace(z=ENDPOINTS[0])
    slots = {(0, 0): parent}
    result = compete(sim.state.cfg, Coins(), 0, slots, {(0, 0): F(1)})
    assert result.attempts == result.deaths == ((0, 0),)
    assert result.births[0].redrawn and not result.births[0].changed
    assert slots[0, 0].parent == parent.uid
    book = sim.state.ledger.begin(0, 300, 32)
    assert migrate(sim.state.cfg, Coins(), 0, slots, book) == tuple((r, 0) for r in REGIONS)
    assert book.moved and tuple(slots) == ((1, 0),)


def test_reproducibility_and_seed_guard():
    def trial():
        s = Simulator(Config(stage="I", entry=ENDPOINTS[1]), Events("I", 4))
        s.run()
        return pickle.dumps((s.rows, s.state, s.summary()), protocol=5)
    assert trial() == trial()
    rng = Events()
    u = rng.uniform("hop_drop", 5, 2, "up", 0)
    rng.uniform("sample_request", 0, 1)
    assert 0 < u < 1 and rng.uniform("hop_drop", 5, 2, "up", 0) == u
    assert len({rng.uniform("hop_drop", 5, 2, d, hop)
                for d, hop in product(("up", "down"), range(3))}) == 6
    assert REGISTRY["pools"][RESERVED]["batches"] == {}
    assert "master_seed_hex" not in REGISTRY["pools"][RESERVED]
    for pool, spec in REGISTRY["pools"].items():
        assert spec["domain_sha256"] == sha256(("B1/v0.3/" + pool).encode()).hexdigest()
    with pytest.raises(PermissionError):
        Events(pool=RESERVED, mode="exploration")
    with pytest.raises(PermissionError):
        Events(pool=EXPLORE, mode="exploration", batch=RESERVED)
    with pytest.raises(PermissionError):
        Events(pool=UNIT, mode="exploration")
    with pytest.raises(ValueError):
        Events(replicate=16)
    with pytest.raises(KeyError):
        rng.uniform("unregistered", 1)


def test_evaluator_separation_and_readouts():
    a = Simulator(Config(stage="I", entry=ENDPOINTS[3], environment="e1"))
    a.step()
    other = deepcopy(a)
    other.rows[0] = replace(other.rows[0], x=(F(1),)*4, tau_V=0, D_T=F(200))
    assert a.step() == other.step()
    y = a.run()
    assert a.rows[-1].D_T == y.D_T == sum(y.components)
    assert y.normalized_loss == y.D_T / 32 and a.rows[-1].tau_V == y.tau_V
    assert y.B_lag == F(sum(w.wait for w in y.response if w), 128)
    assert y.mse == sum(sum(row.squared_error) for row in a.rows)/128
    for r, w in enumerate(y.response):
        onset = next((t.n for t in a.rows if t.x[r] > F(1, 5)), None)
        if onset is None:
            assert w is None
        else:
            response = next((t.n for t in a.rows if t.accepted[r] >= onset
                             and t.transfer[r] > 0), 32)
            assert (w.onset, w.wait, w.censored) == (onset, response-onset, response == 32)
    means, cov = paired_moments([y, y])
    assert means == y.paired and all(x == 0 for row in cov for x in row)
