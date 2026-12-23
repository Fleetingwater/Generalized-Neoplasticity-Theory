"""§§5.2–5.4. Synthetic arrivals exercise deadline ties and information limits."""
from copy import deepcopy
from dataclasses import FrozenInstanceError, fields
from fractions import Fraction as F
from types import SimpleNamespace

import pytest

from gnt_b1 import governance as gov
from gnt_b1.governance import Memory, Observation


def test_information_isolation(monkeypatch):
    seen = []
    policy = gov.decide

    def inspect(view):
        seen.append(view)
        return policy(view)

    monkeypatch.setattr(gov, "decide", inspect)
    assert policy.__closure__ is None
    assert {f.name for f in fields(Observation)} == {"r", "seq", "y", "arrival"}
    transport = SimpleNamespace(r=2, seq=0, y=0, arrival=1, h=1, trait="z", harmful=True)
    memory = Memory(True)
    with pytest.raises(TypeError):
        memory.update(1, [transport], "I", False)
    with pytest.raises(TypeError):
        Observation(2, 0, transport, 1)
    memory.update(1, [Observation(2, 0, F(1, 5), 1)], "I", False)
    for architecture in ("central", "partitioned", "emulator", "central_local"):
        for sampling in ("random", "adaptive"):
            local = deepcopy(memory)
            local.decisions(1, architecture, sampling, (F(1, 3),) * 4)
            for r, view in enumerate(seen[-4:]):
                assert type(view) is gov.View and not hasattr(view, "__dict__")
                assert {f.name for f in fields(view)} == {
                    "tick", "region", "estimates", "sampling", "monitoring", "uniform"}
                assert (view.tick, view.region, view.sampling, view.monitoring, view.uniform) == (
                    1, r, sampling, True, F(1, 3))
                assert type(view.estimates) is tuple
                allowed = (0, 1, 2, 3) if architecture == "central" else (r,)
                assert tuple(row.r for row in view.estimates) == allowed
                for row in view.estimates:
                    assert type(row) is gov.Estimate and not hasattr(row, "__dict__")
                    assert {f.name for f in fields(row)} == {"r", "e", "k"}
                    assert (type(row.r), type(row.e), type(row.k)) == (int, F, int)
                    with pytest.raises(FrozenInstanceError):
                        row.k = 99
    assert len(seen) == 32
    memory.e[2] = F(1)
    assert seen[0].estimates[2].e == F(1, 5)


@pytest.mark.parametrize("mode", ("I", "II"))
def test_arrive_then_timeout_and_no_estimate_rollback(mode):
    memory = Memory(True)
    memory.update(3, [Observation(3, 2, F(1, 3), 3)], mode, False)
    report = memory.update(4, [
        Observation(0, 0, F(6, 5), 4),         # exact boundary
        Observation(1, 1, F(1), F(15, 4)),     # older sample arrives last
        Observation(1, 2, F(1, 2), F(7, 2)),
        Observation(2, 3, F(-1, 2), 4),
        Observation(3, 0, 1, 4),               # prior tick already used sequence 2
    ], mode, False)
    assert report.inputs == ((0,), (2, 1), (3,), (0,))
    assert report.updated == (0, 2, 3, None)
    assert report.latest == (0, 2, 3, 2)
    assert report.stale == ((), (1,), (), (0,))
    assert report.timeouts == ((), (0,), (0,), ())
    assert memory.k == [0, 2, 3, 2]
    middle = [F(1, 2), F(0)] if mode == "I" else [F(5, 8), F(1, 4)]
    assert memory.e == [F(1), *middle, F(1, 3)]
    assert memory.expected[1] == {3, 4}
    late = memory.update(5, [Observation(1, 0, 1, F(17, 4))], mode, False)
    assert late.late[1] == (0,) and not late.timeouts[1]
    assert memory.e[1] == middle[0]


def test_shifted_sampling_exact_physical_cutoff():
    memory = Memory(True)
    assert memory.update(4, [], "II", True).timeouts == ((),) * 4
    report = memory.update(5, [Observation(0, 0, 1, F(9, 2)),
                               Observation(1, 0, 1, F(9, 2) + F(1, 10**40))], "II", True)
    assert report.updated == (0, None, None, None)
    assert report.timeouts == ((), (0,), (0,), (0,))
    assert report.late[1] == (0,)
    assert memory.e == [1, F(1, 4), F(1, 4), F(1, 4)]
    assert memory.k == [0, -1, -1, -1]


def test_score_threshold_sampling_and_positive_requests_only():
    memory = Memory(True)
    memory.update(1, [Observation(0, 0, F(1, 5), 1)], "I", False)
    draws = (F(7, 20), F(1, 8), F(1, 4), F(1, 2))
    central = deepcopy(memory).decisions(1, "central", "adaptive", draws)
    assert tuple(a.score for a in central) == (F(13, 80),) + (F(1, 80),) * 3
    assert not any(a.protect for a in central)
    random = deepcopy(memory).decisions(1, "partitioned", "random", draws)
    assert tuple(a.request for a in random) == (True, True, True, False)
    local = memory.decisions(1, "partitioned", "adaptive", draws)
    assert tuple(a.protect for a in local) == (True, False, False, False)
    assert tuple(a.request for a in local) == (False, True, False, False)
    assert [6 in table for table in memory.expected] == [False, True, False, False]
    for n in range(2, 10):
        memory.update(n, [], "I", False)
    assert memory.update(10, [], "I", False).timeouts == ((), (6,), (), ())
    assert memory.expected == [set() for _ in range(4)]


def test_no_monitoring_has_no_expectations_or_timeout_signal():
    memory = Memory(False)
    for n in range(12):
        report = memory.update(n, [], "II", False)
        assert report.timeouts == ((),) * 4 and report.latest == (None,) * 4
        actions = memory.decisions(n, "central", "adaptive", (F(1, 8),) * 4)
        assert len(actions) == 4
        assert all(not a.protect and not a.request and a.score == 0 for a in actions)
        assert not any(memory.expected)
