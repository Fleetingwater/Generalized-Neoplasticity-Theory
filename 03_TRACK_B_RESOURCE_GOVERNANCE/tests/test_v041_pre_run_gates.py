"""§7.1–7.7. Exact arithmetic, unit fixtures, event addresses and plan metadata only."""
from collections import Counter
from copy import deepcopy
from dataclasses import fields, replace
from fractions import Fraction as F
from importlib.util import module_from_spec, spec_from_file_location
import json
from math import ceil, comb, inf
from time import monotonic

import pytest

from gnt_b1 import governance
from gnt_b1.channel import (Calibration, Donor, Incomparable, baseline_config, calibration_id,
                            donor_id, parameters, transmit)
from gnt_b1.config import ARMS, ENDPOINTS, HEALTHY, REGIONS, kernel
from gnt_b1.metrics import function
from gnt_b1.population import founders, migrate
from gnt_b1.rng import Events, EXPLORE, RESERVED, UNIT
from gnt_b1.simulator import coarse, facility, service
from gnt_b1.v041_batch import channel_laws, check_projections, clone
from gnt_b1.v041_engine import Simulator041, config041, pulse_difference
from gnt_b1.v041_gate import BOUND, CONTRACT, ROOT, contract_check, verify_bindings
from gnt_b1.v041_plan import (Admission, CapHit, MAX_PATHS, MAX_PROCESSES, WALL_SECONDS,
                              check_job, jobs, partition, seats)
from gnt_b1.v041_rng import Events041, POOL, SPEC, registry
from test_v041_stats import assert_single_cell_risk_8_passing_tuples


A_DECAY = F(19, 20)
B_COMMON = F(13569980418174090907801371961, 52428800000000000000000000000)
G_DIFF = F(1278084904306626794326243581, 2097152000000000000000000000)
ORDERS = [("maintenance", 32, F(1, 5)), ("load", 32, F(-1, 20)),
          ("load", 128, F(-1, 5))]  # This third case is pure algebra only.


@pytest.mark.parametrize("kind,amount,c", ORDERS)
def test_v041_exact_history_closed_forms_and_no_clipping(kind, amount, c):
    a, b = A_DECAY, B_COMMON
    assert b == F(4, 5) * a**22 and G_DIFF == a * (1 - a**20)
    E, L = b + a**21*c, b + a*c
    assert L - E == G_DIFF*c
    if amount == 32:
        assert L - E == pulse_difference(kind)
    for j, at_zero in ((-22, E), (-2, L)):
        previous = (F(4, 5),) * 4
        for n in range(-22, 0):
            base = F(4, 5)*a**(n + 22)
            assert previous == tuple(base + (c*a**(n-1-j) if j < n and r == 2 else 0)
                                     for r in REGIONS)
            decay = tuple(a*h for h in previous)
            order = tuple(F(amount if n == j and r == 2 else 0) for r in REGIONS)
            M = order if kind == "maintenance" else (F(0),)*4
            U = tuple(x/64 for x in order) if kind == "load" else (F(0),)*4
            raw = tuple(decay[r] + M[r]/160 - U[r]/10 for r in REGIONS)
            assert all(0 < h < 1 for h in raw)
            previous = facility(decay, M, U, F(1, 160))
            assert raw == previous
        assert previous == (b, b, at_zero, b)
        assert 22*300 - amount == (6568 if amount == 32 else 6472)
        assert all((1+h)*32/32 > 1 and service(h, 32, 16) == 1 for h in previous)
        for traffic in ((2, 4, 4, 6), (2, 2, 2, 2)):
            h1 = tuple(a*h + F(1, 40) - F(H, 640) for h, H in zip(previous, traffic))
            assert all(0 < h < 1 for h in h1)
            assert h1 == facility(tuple(a*h for h in previous), (16,)*4,
                                  tuple(F(48 + H, 64) for H in traffic), F(1, 160))


def test_v041_no_clip_boundaries_and_no_alternate_orders():
    a = A_DECAY
    assert 38 < 160*(1-F(4, 5)*a) < 39
    assert 174 < 640*F(4, 5)*a**21 < 175
    for amount in (38, 39):
        assert (F(4, 5)*a + F(amount, 160) < 1) == (amount == 38)
    for amount in (174, 175):
        assert (F(4, 5)*a**21 - F(amount, 640) > 0) == (amount == 174)
    assert a*(1-a)*F(4, 160) == F(19, 16000)
    assert -a*(1-a)*F(4, 640) == F(-19, 64000)
    for order in (("load", "late", 128), ("maintenance", -3), ("other", "early")):
        with pytest.raises(ValueError):
            Simulator041(config041(pulse=True), Events(), pulse=order)


@pytest.mark.parametrize("kind,amount,c", ORDERS[:2])
def test_v041_preparation_ledger_zero_events_and_complete_projection(monkeypatch, kind, amount, c):
    def forbidden(*args):
        pytest.fail("Random event before X*")
    monkeypatch.setattr(Events, "_word", forbidden)
    cfg, rng = config041(pulse=True), Events()
    early, late = [Simulator041(cfg, rng, pulse=(kind, when)) for when in ("early", "late")]
    left, right = early.checkpoint(), late.checkpoint()
    check_projections(left, right, kind)
    with pytest.raises(RuntimeError):
        check_projections(right, left, kind)
    assert coarse(left) == coarse(right) and left != right
    assert left.h[2] == B_COMMON + A_DECAY**21*c
    assert right.h[2] == B_COMMON + A_DECAY*c
    for sim, x, j in ((early, left, -22), (late, right, -2)):
        assert len(sim.prelude) == 22 and not sim.rows
        assert [t.n for t in sim.prelude if -22 < t.n < -2] == list(range(-21, -2))
        J = 0
        for n, t in enumerate(sim.prelude, -22):
            b = t.receipt
            assert t.n == b.n == n and t.f == HEALTHY
            b.assert_conservation()
            assert b.residual == b.S0 == b.S == b.Q0 == b.Q == b.gov == b.move == 0
            assert b.J0 == J and b.B == 300 and b.task + b.maintenance == (amount if n == j else 0)
            assert not b.committed and not b.executed and not b.outstanding
            J += 300 - b.task - b.maintenance
            assert b.J == J
            base = F(4, 5)*A_DECAY**(n+22)
            assert t.h == tuple(base + (c*A_DECAY**(n-1-j) if j < n and r == 2 else 0)
                                for r in REGIONS)
            assert t.task == (0, 0, b.task, 0) and t.maintenance == (0, 0, b.maintenance, 0)
            assert t.U == (0, 0, b.task/64, 0)
            assert t.next_h == t.raw_h and all(0 < h < 1 for h in t.raw_h)
            assert t.next_h == (x.h if n == -1 else sim.prelude[n+23].h)
        assert J == x.ledger.J == 6568 and x.ledger.last == -1 and x.n == 0
        assert x.pre_cost == ((0, 32) if kind == "maintenance" else (32, 0))
        assert x.ledger.S == x.ledger.Q == 0 and x.frame.book.incoming == ()
        assert x.rng == rng and x.slots == founders(cfg) and x.previous_U == (0,)*4
        assert x.previous_f == HEALTHY and x.frame.arrivals == ((), ())
        assert not x.transport.up and not x.transport.down and not x.transport.lost
        assert x.transport.plans == x.transport.memory.expected == [set(range(5))]*4
        assert x.transport.memory.k == x.transport.watermark == [-1]*4
        assert x.frame.demand == 16 and cfg.demand(1) == 30 and x.frame.A == (32,)*4
        assert x.frame.f == HEALTHY and x.frame.v == (1, 1) and x.frame.x == (0,)*4
        assert all((1+h)*A/(2*x.frame.demand) > 1 for h, A in zip(x.h, x.frame.A))
        nat, cut = sim.rescue_pair()
        assert nat.state == replace(cut.state, rescue=False) == x
        assert nat.state.frame.book is not cut.state.frame.book
        assert nat.state.transport.memory is not cut.state.transport.memory
        assert nat.state.slots is not cut.state.slots
    swapped = late.single_packet(early)
    assert swapped.state.substitute == left.h
    for attr in fields(right):
        if attr.name != "substitute":
            assert getattr(swapped.state, attr.name) == getattr(right, attr.name)
    with pytest.raises(ValueError):
        early.single_packet(late)


@pytest.mark.parametrize("kind,amount,c", ORDERS)
def test_v041_exact_both_routes_quadratic_drop_and_eligibility(kind, amount, c):
    a, b = A_DECAY, B_COMMON
    E, L = b + a**21*c, b + a*c
    d = L-E
    qb = F(39, 50) + b/5
    factor = qb*(2*qb + (a+a**21)*c/5)/5
    for central, path in ((True, (2, 2, 3)), (False, (2,))):
        up, down = [], []
        for x in (E, L):
            h = b, b, x, b
            up.append(parameters(2, "up", path, h))
            down.append(parameters(2, "down", path[::-1], h))
            q = F(39, 50) + x/5
            assert up[-1].sigma == F(3, 20) - x/10
            assert up[-1].p == 1 - (q**2 * qb if central else q)
            assert up[-1].tau == (3 - 3*(2*x+b)/4 if central else 1 - 3*x/4)
            assert down[-1].hop_p == up[-1].hop_p[::-1] and down[-1].sigma == 0
        assert up[1].sigma - up[0].sigma == -d/10
        assert up[1].tau - up[0].tau == (-3*d/2 if central else -3*d/4)
        delta = up[1].p - up[0].p
        assert delta == (-d*factor if central else -d/5)
        assert 32*abs(delta) == 32*abs(G_DIFF*c)*(factor if central else F(1, 5))
        assert all((p_late-p_early)*d <= 0 for p_early, p_late in
                   zip(up[0].hop_p, up[1].hop_p, strict=True))
        assert [ceil(f.tau) for f in up] == ([3, 3] if central else [1, 1])
        expected = [2, 1] if kind == "maintenance" else [2, 2]
        assert [ceil(F(1, 4)+f.tau) for f in down] == ([3, 3] if central else expected)


@pytest.mark.parametrize("architecture", ["central", "partitioned"])
@pytest.mark.parametrize("kind", ["maintenance", "load"])
def test_v041_one_unit_tick_uplink_only_and_new_send_rescue(architecture, kind):
    cfg = config041(architecture=architecture, pulse=True)
    early, late = [Simulator041(cfg, Events(), pulse=(kind, when)) for when in ("early", "late")]
    nat, cut = late.rescue_pair()
    swap = late.single_packet(early)
    a, b, q, z = [s.step() for s in (early, nat, cut, swap)]
    traffic = (2, 4, 4, 6) if architecture == "central" else (2,)*4
    for t in (a, b, q, z):
        assert t.receipt.residual == 0 and t.receipt.J0 == 6568
        assert t.M == (16,)*4 and t.receipt.replication == 64 and t.transfer == (0,)*4
        assert t.exchange.traffic == traffic
        assert t.next_h == tuple(A_DECAY*h + F(1, 40) - F(H, 640) for h, H in zip(t.h, traffic))
        assert all(0 < h < 1 for h in t.next_h)
        assert t.loss == (0, 0) and t.tau_V == inf
    assert b.x == z.x and b.next_h == q.next_h == z.next_h
    assert b.exchange.commands == z.exchange.commands
    for cmd in z.exchange.commands:
        f = cmd.flight
        assert f.origin == "endo" and f.sent == F(1, 4)
        assert f.hop_p == parameters(f.r, "down", f.path, b.h).hop_p
    for msg in q.exchange.samples + q.exchange.commands:
        f = msg.flight
        assert f.origin == "rescue" and f.hop_p == (F(1, 50),)*len(f.path)
    for r in REGIONS:
        e, l, s = (t.exchange.samples[r] for t in (a, b, z))
        assert e.innovation == l.innovation == s.innovation
        if r == 2:
            assert s.flight.origin == "single_packet"
            assert replace(s.flight, origin="endo") == e.flight
            for msg, h in ((e, a.h), (l, b.h)):
                assert msg.flight.hop_lost == tuple(
                    Events().uniform("hop_drop", 0, 2, "up", hop) < p
                    for hop, p in enumerate(parameters(2, "up", msg.flight.path, h).hop_p))
            assert (l.flight.lost <= e.flight.lost if kind == "maintenance"
                    else e.flight.lost <= l.flight.lost)
        else:
            assert s == l
    assert swap.state.substitute is None


def test_v041_first_tick_functional_and_five_tuple_bounds():
    a, b = A_DECAY, B_COMMON
    H = a*(b+a/5) + F(1, 40) - F(2, 640)
    G = a*(b+a/20) + F(1, 40) - F(2, 640)
    for _, _, c in ORDERS:
        for x in (b+a*c, b+a**21*c):
            for hops in ((2, 4, 4, 6), (2,)*4):
                h = tuple(a*v + F(1, 40) - F(j, 640) for j, v in zip(hops, (b, b, x, b)))
                assert max(h) <= H and sum(h)/4 <= G
    z = [trait for trait in ENDPOINTS if trait.task > F(1, 2)]
    assert z == [ENDPOINTS[0]] and z[0].task == F(3, 4)
    cfg = config041(pulse=True)
    assert (128*(1+G) + 8*(1+H))/240 <= F(748480947, 10**9) < F(3, 4)
    probability = cfg.mu * dict(kernel(cfg.rho))[z[0]]
    assert probability == F(1, 80)
    assert comb(cfg.N, 5)*(cfg.death*probability)**5 == F(6293, 3355443200000)


def test_v041_four_cells_both_stages_and_closed_thresholds():
    for env, demand, m in (("e00", 24, F(1, 8)), ("e01", 24, F(1, 2)),
                           ("e10", 30, F(1, 8)), ("e11", 30, F(1, 2))):
        for arch, sampling in ARMS:
            for stage, horizon, fork in (("I", 32, 8), ("II", 128, 32)):
                cfg = config041(env, architecture=arch, sampling=sampling, stage=stage)
                assert cfg.demand(0) == cfg.demand(1) == demand
                assert cfg.m == m and cfg.m/cfg.L == m/8
                assert (cfg.T+1, cfg.fork_tick) == (horizon, fork)
                sim = Simulator041(cfg, Events(stage=stage))
                assert not sim.prelude and sim.state.h == (F(4, 5),)*4
                frame = sim.start()
                assert frame.demand == demand
                slots = sim.state.slots.copy()
                events = sim.state.rng
                rotation = migrate(cfg, events, 0, slots, frame.book)
                assert bool(rotation) == (events.uniform("migration", 0) < m)
                if rotation:
                    assert rotation == tuple((r, events.index(8, "movement_slot", 0, r))
                                             for r in REGIONS)
                    assert all(slots[rotation[(r+1) % 4]] == sim.state.slots[rotation[r]]
                               for r in REGIONS)
    assert function((F(1), F(1), F(3, 5), F(2, 5))) == ((F(3, 4), F(3, 4)), (0, 0))
    assert function((F(1), F(1), F(3, 5), F(39, 100)))[1] == (F(1, 800), 0)
    assert function((F(1), F(1), F(1, 2), F(1, 2)))[1] == (0, F(1, 8))


def test_v04_single_cell_risk_8_passing_tuples():
    assert_single_cell_risk_8_passing_tuples()


def test_v041_signed_bytes_fields_and_order(tmp_path):
    assert verify_bindings() == BOUND and len(BOUND) == 3
    text = (ROOT / CONTRACT).read_text()
    assert contract_check(text) == ("1", "2a", "4")
    for phrase in ("### Row 2b", "旧状态及映射", "有效性优先", "只有 Row 1、2a、4 可裁决"):
        with pytest.raises(RuntimeError):
            contract_check(text.replace(phrase, "omitted", 1))
    for name in BOUND:
        (tmp_path/name).write_bytes((ROOT/name).read_bytes())
    with (tmp_path/CONTRACT).open("ab") as f:
        f.write(b" ")
    with pytest.raises(RuntimeError, match="SHA256"):
        verify_bindings(tmp_path)


def test_v041_registry_address_isolation_without_draws(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("No production innovations in acceptance")
    monkeypatch.setattr(Events041, "_word", deny)
    doc = registry()
    assert list(doc["pools"]) == [POOL]
    assert set(doc["deny_pools"]) == {RESERVED, EXPLORE, UNIT}
    assert SPEC["batches"] == {"exploration":128, "calibration":256, "donor":128}
    assert set(SPEC["seed_ids"]["exploration"]).isdisjoint(range(32))
    ids = set()
    for job, cfg in jobs():
        if not cfg.pulse:
            continue
        for role, design, count in (("calibration", calibration_id(cfg), 256),
                                    ("donor", donor_id(cfg), 128)):
            for i in range(count):
                source = Events041("II", i, role, design)
                address = source.address("sample_request", 0, 2)
                assert address not in ids
                ids.add(address)
                assert not source.trace
            with pytest.raises(ValueError):
                Events041("II", count, role, design)
    assert len(ids) == 3072
    for stage in ("I", "II"):
        for i in range(128):
            x = Events041(stage, i)
            key = x.address("sample_request", 0, 2)
            assert key not in ids
            ids.add(key)
            assert json.loads(key) == [SPEC["domain_sha256"], stage, "exploration", "paired",
                                       256+i, 0, 2, -1, "sample_request", -1, 0]
            copy = deepcopy(x)
            assert copy == x and copy.trace is not x.trace and key == copy.address("sample_request", 0, 2)
            assert len({x.address("hop_drop", 0, 2, direction, hop)
                        for direction in ("up", "down") for hop in range(3)}) == 6
    assert len(ids) == 3328
    for name in (RESERVED, EXPLORE, UNIT):
        for field in ("pool", "batch", "design", "mode"):
            with pytest.raises(PermissionError):
                Events041("II", 0, **{field: name})
    with pytest.raises(ValueError):
        Events041("II", 128)
    with pytest.raises(PermissionError):
        Events041("II", 0, "donor", "paired")
    with pytest.raises(PermissionError):
        Events041("II", 0, design="chosen_afterwards")
    with pytest.raises(KeyError):
        Events041("II", 0).address("new_key", 0)


def test_v041_legal_view_and_full_fork_on_unit_events(monkeypatch):
    old = governance.decide
    seen = []
    def restricted(view):
        assert type(view) is governance.View
        assert {f.name for f in fields(view)} == {
            "tick", "region", "estimates", "sampling", "monitoring", "uniform"}
        for item in view.estimates:
            assert type(item) is governance.Estimate
            assert tuple(f.name for f in fields(item)) == ("r", "e", "k")
            assert type(item.e) is F and type(item.k) is int
        seen.append(len(view.estimates))
        return old(view)
    monkeypatch.setattr(governance, "decide", restricted)
    for arch in ("central", "partitioned"):
        sim = Simulator041(config041("e01", stage="I", architecture=arch), Events(stage="I"))
        x = sim.checkpoint()
        alt = clone(sim)
        assert x == sim.state == alt.state and x.frame.exchange is None
        assert x.n == 8 and x.rng.pool == UNIT and x.transport.down
        assert alt.state.transport.down is not sim.state.transport.down
        assert alt.state.ledger is not sim.state.ledger
        assert alt.state.frame.book is not sim.state.frame.book
        alt.state.rescue = True
        a, b = sim.step(), alt.step()
        assert a.v == b.v == x.frame.v and a.loss == b.loss == x.frame.loss
        assert a.exchange.resolved == b.exchange.resolved
        assert a.receipt.residual == b.receipt.residual == 0
        assert all(m.flight.origin == "rescue" for m in b.exchange.commands + b.exchange.samples)
    assert Counter(seen) == {4:40, 1:40}


def test_v041_synthetic_joint_law_and_missing_potential_routes():
    target = config041(pulse=True)
    source = baseline_config(target)
    cal_id = Events(batch="unit_calibration", design=calibration_id(target))
    # Construct a static analytical fixture, not a simulated source window.
    constant = [(F(0),)*4, HEALTHY]
    flights = [transmit(cal_id, n, r, d, source.path(r, d), constant[n//64], source.clock)
               for r in REGIONS for n in range(128) for d in ("up", "down")
               if (n, r, d) != (12, 1, "up")]
    cal = Calibration.from_runs([(cal_id, source, flights)], target)
    assert cal.unsent == ((0,12,1),)
    laws = channel_laws(cal, target)
    assert len(laws) == 8
    for layer in laws:
        assert layer["phase"] == ("0" if layer["direction"] == "up" else "1/4")
        assert sum(map(F, layer["rms_law"].values())) == 1
    with pytest.raises(RuntimeError, match="stratum"):
        channel_laws(replace(cal, layers={}), target)
    source_id = Events(batch="unit_donor", design=donor_id(target))
    donor = Donor.from_snapshots(constant*64, source_id, target, source_config=source)
    donor.validate(target, Events())
    for n in (0, 1, 127):
        for (r, path, d, phase), field in donor.field[n].items():
            assert field == parameters(r, d, path, constant[n % 2])
    del donor.field[96][2, (2,), "up", F(0)]
    with pytest.raises(Incomparable):
        donor.validate(target, Events())


def _runner():
    spec = spec_from_file_location("runner041", ROOT / "scripts/run_w4_v041_exploration.py")
    runner = module_from_spec(spec)
    spec.loader.exec_module(runner)
    return runner


def test_v041_caps_plan_unique_seats():
    bundles = partition()
    assert (MAX_PATHS, MAX_PROCESSES, WALL_SECONDS) == (60416, 6, 2700)
    assert len(bundles) == 6 and sum(map(len, bundles)) == len(dict(jobs())) == 136
    assert dict(j for group in bundles for j in group) == dict(jobs())
    tally = Counter()
    for group in bundles:
        for job, cfg in group:
            seen = set()
            for key in seats(cfg):
                assert key not in seen
                seen.add(key)
                exp = key[0]
                tally[exp+cfg.stage if exp == "B" else exp] += 1
    assert tally == {"calibration":2048, "donor":1024, "A":22528, "BI":20480, "BII":14336}
    assert sum(tally.values()) == 60416


def test_v041_cap_hit_and_failure_logs(tmp_path, monkeypatch):
    runner = _runner()
    cfg = config041("e00", stage="I")
    budget = Admission(cfg, inf)
    for key in seats(cfg):
        budget.claim(key)
    assert not budget.open and budget.count == 256
    with pytest.raises(CapHit):
        budget.claim(key)
    with pytest.raises(CapHit):
        Admission(cfg, monotonic()-1).claim(key)
    with pytest.raises(CapHit) as err:
        runner._work(tmp_path, [], monotonic()-1)
    with pytest.raises(RuntimeError, match="Process cap"):
        runner._workers(tmp_path, [()]*7, inf)
    runner._record_failure(tmp_path, err.value)
    data = json.loads((tmp_path/"failure.json").read_bytes())
    assert data["status"] == "INCOMPLETE_CAP_HIT" and not data["complete"] and not data["retry"]
    with pytest.raises(FileExistsError):
        runner._record_failure(tmp_path, RuntimeError("cannot replace evidence"))
    monkeypatch.setattr(runner, "verify_seal", lambda: (_ for _ in ()).throw(RuntimeError("bad SHA")))
    monkeypatch.setattr(runner, "OUT", tmp_path/"forbidden")
    assert runner.main(["--execute"]) == runner.main(["--retry"]) == 1
    assert not runner.OUT.exists()


def test_v041_no_event_slots_and_zero_residual_required():
    # Only seat metadata. No observed or simulated outcomes.
    cfg = config041("e00")
    rows = [dict(exp=exp, rep=i, pulse=p, timing=t, branch=b, stage="II", L=8,
                 env="e00", mode="I", arch="central", sampling="adaptive", entry="z0",
                 rho="0", ticks=128, residual=0, first_change="", fork=32, pool=POOL,
                 seed_id=256+i, batch="exploration", design="paired", run_id=f"{b}-{i}",
                 source_id=f"endo-{i}" if b == "rescue" else "")
            for exp,i,p,t,b in seats(cfg) if b != "matched"]
    assert check_job(cfg, rows) == 128
    with pytest.raises(RuntimeError):
        check_job(cfg, rows + rows[:1])
    with pytest.raises((KeyError, RuntimeError)):
        check_job(cfg, rows[1:])
    with pytest.raises(RuntimeError):
        check_job(cfg, [dict(rows[0], residual=F(1,10**100)), *rows[1:]])



def test_v041_a_manifest_rejects_wrong_source_permutation():
    """Pure slot labels. No source, outcome, or seed draws."""
    cfg = config041(pulse=True)
    labels = []
    def rid(key):
        return "/".join(map(str, key))
    for key in seats(cfg):
        exp, i, pulse, timing, branch = key
        batch = "exploration" if exp == "A" else exp
        address = {"exploration":"paired", "calibration":calibration_id(cfg),
                   "donor":donor_id(cfg)}[batch]
        ref = ""
        if branch == "donor":
            ref = rid(("donor", i, "none", "none", "endo"))
        elif branch in ("packet", "rescue"):
            ref = rid(key[:-1] + ("endo",))
        labels.append(dict(exp=exp, rep=i, pulse=pulse, timing=timing, branch=branch, stage="II",
                           L=8, env="e11" if exp=="A" else "e00", mode="I", arch="central",
                           sampling="adaptive", entry="z0", rho="0", ticks=128, residual=0,
                           pool=POOL, seed_id=SPEC["seed_ids"][batch][i], batch=batch, design=address,
                           fork=0, source_id=ref, run_id=rid(key)))
    assert len(labels) == 256 + 128 + 2*11*128 and not check_job(cfg, labels)
    for branch in ("packet", "rescue", "donor"):
        row = next(x for x in labels if x["branch"] == branch)
        previous = row["source_id"]
        row["source_id"] = "unrelated"
        with pytest.raises(RuntimeError):
            check_job(cfg, labels)
        row["source_id"] = previous
    labels[0]["seed_id"] = labels[1]["seed_id"]
    with pytest.raises(RuntimeError, match="address prefix"):
        check_job(cfg, labels)


def test_v041_no_trial_or_extra_path_api(tmp_path, monkeypatch):
    runner = _runner()
    def no_run(*args):
        pytest.fail("No exploration work during pre-run verification")
    monkeypatch.setattr(runner, "perform", no_run)
    monkeypatch.setattr(runner, "adjudicate", no_run)
    monkeypatch.setattr(runner, "verify_seal", lambda: {})
    assert runner.main([]) == 0
    for option in ("--dry-run", "--trials", "--seed", "--resume", "--workers", "--force"):
        assert runner.main([option]) == 1
    for name in ("ticks", "raw"):
        (tmp_path/name).mkdir()
    with pytest.raises(RuntimeError, match="job file"):
        runner._reconcile(tmp_path)
    with pytest.raises(CapHit):
        runner._timeout()


def test_v041_full_window_loss_no_exit_and_observed():
    from types import SimpleNamespace
    from gnt_b1.metrics import summarize

    def fixture(n, cost):
        return SimpleNamespace(n=n, loss=(cost, F(0)), x=(F(0),)*4,
                               squared_error=(F(0),)*4, age=(n+1,)*4, never=(True,)*4)
    for length in (32,128):
        rows = [fixture(n, F(0)) for n in range(length)]
        ok = summarize(rows)
        assert ok.tau_V == inf and ok.exit_indicator == ok.normalized_loss == 0
        rows[-1] = fixture(length-1, F(1,8))
        hit = summarize(rows)
        assert hit.tau_V == length-1 and hit.exit_indicator == 1
        assert hit.D_T == F(1,8) and hit.normalized_loss == F(1,8*length)

