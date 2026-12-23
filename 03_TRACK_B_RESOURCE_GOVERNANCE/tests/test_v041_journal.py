"""Short unit-only protocol fixtures, no exploratory source, target or donor."""
from dataclasses import replace
from fractions import Fraction
import gzip
from hashlib import sha256
import json
import pickle

import pytest

from gnt_b1.config import Config
from gnt_b1.ledger import AccountingError
from gnt_b1.rng import Events, UNIT
from gnt_b1.simulator import Simulator
from gnt_b1.v041_journal import Journal


class _ShortUnitConfig(Config):
    """A non-exploration horizon covering the initial timeouts and renewals."""

    @property
    def T(self):
        return 7

    @property
    def fork_tick(self):
        return 2


@pytest.fixture
def unit_record(tmp_path):
    (tmp_path / "raw").mkdir()
    (tmp_path / "ticks").mkdir()
    sim = Simulator(_ShortUnitConfig(stage="I", environment="low_fast"), Events(stage="I"))
    assert sim.state.rng.pool == UNIT
    snapshot = sim.checkpoint()
    while sim.state.n <= 7:
        sim.step()
    return sim, {"step3": snapshot}


def test_v041_lossless_record_and_terminal_accounting(tmp_path, unit_record):
    sim, snapshots = unit_record
    with Journal(tmp_path, "unit") as journal:
        row = journal.record(sim, "B", "endo", snapshots=snapshots, seconds=0.)
    assert json.loads((tmp_path / "raw/unit.jsonl").read_text()) == row
    assert row["env"] == "e01" and row["residual"] == 0
    assert row["samples"] == row["sense"]
    assert row["actions"] == row["response"]
    assert row["committed"] == row["released"] + row["actions"] + row["Q_cancel"]
    assert row["positive_transfers"] == sum(a > 0 for t in sim.rows for a in t.transfer)
    assert row["A_plus"] == row["positive_transfers"]/32
    assert row["D_pre32"] == row["D"]
    assert row["D_pre_exit"] + row["D_at_exit"] + row["D_post_exit"] == pytest.approx(row["D"])
    assert list(map(Fraction, row["exact"].split("|")))[1] == sim.summary().normalized_loss
    blob = (tmp_path / "ticks/unit.gz").read_bytes()
    assert len(blob) == row["raw_bytes"] and row["raw_offset"] == 0
    assert sha256(blob).hexdigest() == row["raw_sha256"]
    original = pickle.loads(gzip.decompress(blob))  # fixture created above
    assert original["pool"] == UNIT
    assert original["snapshots"] == snapshots
    assert original["rows"] == sim.rows
    assert original["ledger"] == sim.state.ledger
    assert original["cancelled"] == sim.cancelled
    with pytest.raises(FileExistsError), Journal(tmp_path, "unit"):
        pytest.fail("Reopened a sealed journal")
    assert (tmp_path / "ticks/unit.gz").read_bytes() == blob


@pytest.mark.parametrize("error", ("broken_ru", "packet_due", "bad_action", "late_input"))
def test_v041_audit_blocks_and_retains_failed_raw(tmp_path, unit_record, error):
    sim, snapshots = unit_record
    t = sim.rows[0]
    x = t.exchange
    if error == "broken_ru":
        t = replace(t, receipt=replace(t.receipt, J=t.receipt.J + 1))
    elif error == "packet_due":
        msg = x.samples[0]
        bad = replace(msg, flight=replace(msg.flight, k=0))
        t = replace(t, exchange=replace(x, samples=(bad,) + x.samples[1:]))
    elif error == "bad_action":
        t = replace(t, transfer=(1, 0, 0, 0))
    else:
        t = replace(t, exchange=replace(x, update=replace(x.update, inputs=((0,), (), (), ()))))
    sim.rows[0] = t
    with pytest.raises((AccountingError, ValueError)), Journal(tmp_path, "bad") as journal:
        journal.record(sim, "B", "endo", snapshots=snapshots, seconds=0.)
    assert (tmp_path / "raw/bad.jsonl").read_bytes() == b""
    assert gzip.decompress((tmp_path / "ticks/bad.gz").read_bytes())
