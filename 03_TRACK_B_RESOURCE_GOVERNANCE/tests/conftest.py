"""Opt-in acceptance record. Ordinary pytest runs have no output-file side effects."""
from fractions import Fraction
import json
import os
import platform
from pathlib import Path
import sys
from weakref import WeakKeyDictionary

import pytest

# Also allow repository-root pytest invocation without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gnt_b1.rng import SEAL
from gnt_b1.simulator import Simulator

LOG = os.getenv("B1_AUDIT_LOG")
VALUES = []


def emit(**row):
    if LOG:
        with open(LOG, "a", encoding="utf-8") as f:
            print(json.dumps(row, default=str, ensure_ascii=False), file=f)


def pytest_sessionstart(session):
    if LOG:
        with open(LOG, "x", encoding="utf-8"):
            pass
        emit(python=platform.python_version(), pytest=pytest.__version__, rng_sha256=SEAL)


@pytest.fixture(autouse=True)
def audit_paths(request, monkeypatch):
    if not LOG:
        yield
        return
    finish = Simulator.finish
    paths = WeakKeyDictionary()
    records = []

    def record(sim):
        row = finish(sim)
        if sim not in paths:
            s = sim.state
            rec = dict(test=request.node.nodeid, config=repr(s.cfg), events=repr(s.rng),
                       pulse_costs=[(t.receipt.task, t.receipt.maintenance) for t in sim.prelude],
                       first_uplinks=[m.flight.origin for m in row.exchange.samples],
                       mapping=s.control.kind if s.control else row.exchange.commands[0].flight.origin,
                       first=row.n, last=row.n, supplied=0, spent=Fraction(0), waste=Fraction(0),
                       initial=[row.receipt.S0, row.receipt.J0, row.receipt.Q0])
            paths[sim] = rec
            records.append(rec)
        rec = paths[sim]
        b = row.receipt
        rec["last"] = row.n
        rec["supplied"] += b.B
        rec["spent"] += b.task + b.maintenance + b.replication + b.gov + b.move
        rec["waste"] += b.waste
        rec["ending_before_cancel"] = [b.S, b.J, b.Q]
        rec["cancelled"] = sim.cancelled
        return row

    monkeypatch.setattr(Simulator, "finish", record)
    yield
    for item in records:
        emit(**item)


@pytest.fixture
def evidence():
    def save(label, **values):
        VALUES.append((label, values))
        emit(witness=label, **values)
    return save


def pytest_terminal_summary(terminalreporter):
    terminalreporter.section("B1 v0.3 analytical witnesses")
    for label, values in VALUES:
        terminalreporter.write_line(label + " " + " ".join(f"{k}={v}" for k,v in values.items()))
