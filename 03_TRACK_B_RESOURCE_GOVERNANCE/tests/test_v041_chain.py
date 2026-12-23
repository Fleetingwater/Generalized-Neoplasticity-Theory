"""Short synthetic event records, no simulator, generator or exploratory path."""
from fractions import Fraction as F
from types import SimpleNamespace as Record

import pytest

from gnt_b1.v041_chain import _trace, packet_chain
from gnt_b1.v041_engine import config041
from gnt_b1.v041_rng import POOL


def _events(indirect=False):
    """Only relevant message IDs are populated. Region 2 drives the CA decision."""
    left, right = [], []
    req = 11 if indirect else 3
    k = req + 3
    for side, rows in enumerate((left, right)):
        for n in range(k+2):
            e = F(0) if side or n < 3 else F(1, 8) if n < req else F(1, 4)
            estimates = (0, 0, e, 0)
            fresh = not side and (n == 3 or n == req)
            seq = n-3 if fresh else None
            update = Record(updated=(None, None, seq, None), latest=(None, None, seq, None),
                            inputs=((), (), (seq,) if fresh else (), ()))
            commands = []
            for r in range(4):
                score = 3*F(estimates[r])/4 + e/16
                request = r == 2 and not side and indirect and n == 3
                delivered = r == 2 and (n == req or request)
                flight = Record(n=n, r=r, direction="down", lost=not delivered,
                                due=n+3 if delivered else None)
                commands.append(Record(flight=flight, decision=Record(
                    score=score, request=request, protect=score >= F(1, 5))))
            received = not side and (n == k or (indirect and n == 6))
            adopted = not side and n == k
            resolutions = [Record(r=2, seq=n-3, execute=n, reason="accepted")] if received else []
            exchange = Record(commands=commands, update=update, samples=[],
                              protected=(False, False, adopted, False), resolved=resolutions)
            receipt = Record(committed=((2, req),) if n == req and not side else (),
                             executed=((2, req),) if adopted else ())
            rows.append(Record(estimates=estimates, exchange=exchange, receipt=receipt,
                               accepted=(-1, -1, req if adopted else -1, -1),
                               costs={(2, 1): Record(rep=F(4))},
                               transfer=(0, 0, 2 if adopted else 0, 0),
                               loss=(F(1, 16) if n > k and not side else 0, 0)))
            if fresh:
                rows[seq].exchange.samples.append(Record(flight=Record(r=2, due=n, lost=False),
                                                         y=e))
    return left, right


@pytest.mark.parametrize("indirect", (False, True))
def test_v041_legal_packet_chain_ids_and_directions(indirect):
    rows = _events(indirect)
    result = _trace(rows)
    assert result["links"][0]["uplink"] == (2, 0)
    assert result["links"][0]["used_at"] == 3
    if indirect:
        assert result["links"][1]["command"] == (2, 3)
        assert result["links"][1]["permit_at"] == 6
        assert result["links"][2]["uplink"] == (2, 8)
    assert result["command"] == (2, 11 if indirect else 3)
    assert result["executed_at"] == result["command"][1] + 3
    assert result["loss_at"] == result["executed_at"] + 1
    assert result["loss_delta"] == "1/16" and result["transfer_delta"] == "2"
    reverse = _trace(rows[::-1])
    assert reverse["protecting_branch"] == 1 and reverse["loss_delta"] == "-1/16"


def test_v041_packet_chain_no_supersession_no_pre_execution_loss():
    left, right = _events()
    left[6].exchange.resolved[0].reason = "superseded"
    assert _trace((left, right)) is None
    left, right = _events()
    left[6].loss, left[7].loss = left[7].loss, (0, 0)
    assert _trace((left, right)) is None
    left, right = _events()
    left[6].transfer = (0,)*4
    left[6].costs = {}
    assert _trace((left, right)) is None
    left, right = _events(True)
    left[3].exchange.commands[2].flight.lost = True
    assert _trace((left, right)) is None


def test_v041_packet_chain_rejects_stale_or_unfunded_actions():
    left, right = _events()
    left[6].receipt.executed = ((2, 2),)
    with pytest.raises(RuntimeError, match="execution"):
        _trace((left, right))
    left, right = _events()
    left[0].exchange.samples[0].flight.due = 4
    with pytest.raises(RuntimeError, match="Unreceived"):
        _trace((left, right))


def test_v041_packet_chain_rejects_cross_rep_before_reading_rows():
    def header(rep):
        rng = Record(pool=POOL, mode="exploration", stage="II", batch="exploration",
                     design="paired", replicate=rep)
        state = Record(cfg=config041(pulse=True), rng=rng, rescue=False, control=None,
                       substitute=None, n=128, pre_cost=(0, 32))
        return Record(state=state, rows=[None]*128,
                      prelude=[Record(receipt=Record(maintenance=32))]*22)
    with pytest.raises(RuntimeError, match="Different repeats"):
        packet_chain(header(0), header(1))
