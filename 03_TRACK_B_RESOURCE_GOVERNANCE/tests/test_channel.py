"""Analytical packet fixtures. No calibration or exploration batch."""
from dataclasses import replace
from fractions import Fraction as F

import pytest

from gnt_b1.channel import (
    Calibration, Donor, Incomparable, baseline_config, calibration_id, donor_id,
    parameters, transmit,
)
from gnt_b1.config import CENTRAL, HEALTHY, REGIONS, Config
from gnt_b1.rng import Events

DARK = (F(0),) * 4
UP = CENTRAL[2]
DOWN = UP[::-1]


class HopCoins:
    """Deterministic packet innovations to isolate exact timing and loss."""
    def __init__(self, failing_hop=None):
        self.failing_hop = failing_hop
        self.calls = []

    def uniform(self, op, n, r, direction, hop):
        self.calls.append((op, n, r, direction, hop))
        return F(1, 100) if hop == self.failing_hop else F(1, 2)


def test_directional_snapshots_and_independent_repeated_hops():
    h = [1, 1, F(1, 2), 0]
    coins = HopCoins(failing_hop=1)
    up = transmit(coins, 0, 2, "up", UP, h, "continuous")
    assert coins.calls == [("hop_drop", 0, 2, "up", i) for i in range(3)]
    assert up.hop_lost == (False, True, False) and up.lost
    assert up.due is None and up.arrival is None
    h[2], h[3] = 1, 1
    down = transmit(HopCoins(), 3, 2, "down", DOWN, h, "continuous")
    assert up.sigma == F(1, 10) and up.hop_p == (F(3, 25), F(3, 25), F(11, 50))
    assert up.p == 1 - F(22, 25) ** 2 * F(39, 50)
    assert up.tau == F(9, 4) and up.k == 3
    assert down.sigma == 0 and down.hop_p == (F(1, 50),) * 3
    assert down.sent == F(13, 4) and down.arrival == down.due == 4
    with pytest.raises(Incomparable):
        parameters(2, "down", UP, h)


@pytest.mark.parametrize("direction,path", [("up", UP), ("down", DOWN)])
def test_channel_clocks(direction, path):
    def send(clock, h=HEALTHY):
        return transmit(HopCoins(), 7, 2, direction, path, h, clock)

    main = send("continuous")
    slots = send("slots")
    shifted = send("shifted")
    assert main.tau == F(3, 4) and main.k == 1
    assert slots.tau == 3 and slots.k == (3 if direction == "up" else 4)
    assert shifted.sent == 7 + (F(1, 2) if direction == "up" else F(1, 4))
    assert shifted.k == (2 if direction == "up" else 1)
    for h in (DARK, HEALTHY, (F(4, 5),) * 4):
        assert send("half_grid", h).due == send("continuous", h).due
        assert send("slots", h).tau == 3
        assert transmit(HopCoins(), 7, 2, "up", (2,), h, "continuous").k == 1
    if direction == "down":
        just_late = send("continuous", (1, 1, 1 - F(1, 10**60), 1))
        assert just_late.arrival > 8 and just_late.due == 9


def _fixture(target):
    cfg = baseline_config(target)
    events = Events(stage=cfg.stage, batch="unit_calibration", design=calibration_id(target))
    flights = [transmit(events, n, r, d, cfg.path(r, d), HEALTHY if n < 16 else DARK, cfg.clock)
               for n in range(cfg.T + 1) for r in REGIONS for d in ("up", "down")
               if (n, r, d) != (6, 1, "up")]
    return events, cfg, flights


def test_mean_and_rms_exo_variance_and_effective_joint_law():
    target = Config(stage="I", environment="e1")
    events = Events(stage="I")
    run = _fixture(target)
    cal = Calibration.from_runs([run], target)
    assert cal.unsent == ((0, 6, 1),)
    p0, p1 = 1 - F(49, 50) ** 3, 1 - F(39, 50) ** 3
    for d, path, phase, last, middle in (("up", UP, 0, 3, 2), ("down", DOWN, F(1, 4), 4, 3)):
        frame = cal.layers[2, path, d, phase]
        assert len(frame.rows) == 32  # every send including losses
        assert frame.second_minus_first == (F(1, 10) if d == "up" else 0, p1 - p0, F(9, 4))
        assert frame.sigma2 - frame.mean.sigma**2 == (F(1, 400) if d == "up" else 0)
        mean, rms = cal.mean(), cal.rms()
        mean.validate(target, events)
        rms.validate(target, events)
        assert rms.effective_law(2, d) == {
            (1, "success"): (1-p0)/2, (1, "lost"): p0/2,
            (last, "success"): (1-p1)/2, (last, "lost"): p1/2,
        }
        p = (p0 + p1) / 2
        assert mean.effective_law(2, d) == {(middle, "success"): 1-p, (middle, "lost"): p}
        for control in (mean, rms):
            packet = transmit(events, 3, 2, d, path, HEALTHY, target.clock, control)
            assert packet == transmit(events, 3, 2, d, path, DARK, target.clock, control)
            assert not packet.hop_p
            assert packet.lost == (events.uniform("exo_drop", 3, 2, d) < packet.p)
            if control == mean:
                assert (packet.p, packet.tau) == (p, F(15, 8))
                assert packet.sigma == (F(1, 10) if d == "up" else 0)
            else:
                row = frame.rows[events.index(32, "exo_row", 3, 2, d)]
                assert (packet.p, packet.tau, packet.k) == (row.p, row.tau, row.k)
                assert abs(packet.sigma**2 - frame.sigma2) < 1e-15
    with pytest.raises(Incomparable):
        cal.rms().validate(replace(target, clock="shifted"), events)
    with pytest.raises(Incomparable):
        transmit(events, 1, 2, "up", (2,), DARK, target.clock, cal.mean())
    with pytest.raises(Incomparable):
        Calibration.from_runs([(run[0], run[1], run[2][:-1])], target)


def test_donor_replay_covers_unsent_routes_and_rejects_missing_history():
    target = Config(stage="I", environment="e1")
    events = Events(stage="I")
    source = replace(events, batch="unit_donor", design=donor_id(target))
    snapshots = [tuple(F(n + r, 36) for r in REGIONS) for n in range(32)]

    def build(rows, src=source):
        return Donor.from_snapshots(rows, src, target, source_config=baseline_config(target))

    donor = build(snapshots)
    donor.validate(target, events)
    for n in (0, 15, 31):
        for direction, path in (("up", UP), ("down", DOWN), ("up", (2,))):
            expected = parameters(2, direction, path, snapshots[n])
            f = transmit(events, n, 2, direction, path, HEALTHY, target.clock, donor)
            assert (f.sigma, f.p, f.tau) == (expected.sigma, expected.p, expected.tau)
            assert f.hop_lost == tuple(events.uniform("hop_drop", n, 2, direction, i) < p
                                       for i, p in enumerate(expected.hop_p))
            assert f == transmit(events, n, 2, direction, path, DARK, target.clock, donor)
    for rows in (snapshots[:-1], snapshots + snapshots[:1], snapshots[:31] + [(1, 1)]):
        with pytest.raises(Incomparable):
            build(rows)
    with pytest.raises(Incomparable):
        build(snapshots, events)
    with pytest.raises(Incomparable):
        donor.validate(target, replace(events, replicate=1))
    with pytest.raises(Incomparable):
        transmit(events, 32, 2, "up", UP, DARK, target.clock, donor)
    with pytest.raises(Incomparable):
        transmit(events, 0, 2, "up", UP, DARK, "shifted", donor)
    del donor.field[-1][2, UP, "up", F(0)]
    with pytest.raises(Incomparable):
        donor.validate(target, events)
    with pytest.raises(Incomparable):
        transmit(events, 31, 2, "up", UP, HEALTHY, target.clock, donor)
