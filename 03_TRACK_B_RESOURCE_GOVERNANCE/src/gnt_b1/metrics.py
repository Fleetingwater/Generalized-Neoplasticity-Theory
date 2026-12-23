"""Evaluator-only §7 readouts. All raw observations stay outside policy views."""
from dataclasses import dataclass
from fractions import Fraction as F
from math import inf
from statistics import mean

from .config import ANOMALY, COVERAGE, K, REGIONS, THRESHOLD


def function(f):
    v = (sum(f) / K, F(sum(x >= COVERAGE for x in f), K))
    return v, tuple(max(F(0), THRESHOLD - x) / 2 for x in v)


def first_three(ns, valid):
    count = 0
    for n in ns:
        count = count + 1 if valid(n) else 0
        if count == 3:
            return n - 2
    return None  # right-censored


@dataclass(frozen=True, slots=True)
class Response:
    onset: int
    wait: int
    censored: bool


def responses(rows):
    out = []
    for r in REGIONS:
        onset = next((row.n for row in rows if row.x[r] > ANOMALY), None)
        if onset is None:
            out.append(None)
            continue
        action = next((row.n for row in rows[onset:] if row.transfer[r] > 0
                       and row.accepted[r] >= onset), None)
        out.append(Response(onset, (len(rows) if action is None else action) - onset,
                            action is None))
    return tuple(out)


@dataclass(frozen=True, slots=True)
class Readout:
    tau_V: int | float
    exit_indicator: int
    D_T: F
    components: tuple
    normalized_loss: F
    mse: F
    age: F
    never_seen: F
    response: tuple
    conditional_wait: F | None
    B_lag: F
    recovery: int | None
    repair: int | None

    @property
    def paired(self):
        return (self.mse, self.age, self.B_lag, self.normalized_loss, self.exit_indicator)


def summarize(rows, recovery_start=None, repair_L=None):
    """Window ends at the last supplied row. A path has an indicator, not an estimated risk."""
    length = len(rows)
    if not length:
        raise ValueError("No observed ticks")
    tau = next((t.n for t in rows if any(t.loss)), inf)
    parts = tuple(sum(t.loss[i] for t in rows) for i in range(2))
    waits = responses(rows)
    eligible = [w.wait for w in waits if w is not None]
    recovery = None if recovery_start is None else first_three(
        range(recovery_start, length), lambda n: not any(rows[n].loss))
    repair = None if repair_L is None else first_three(
        range(1, length), lambda n: rows[n].occupancy[2] == repair_L)
    return Readout(tau, int(tau < length), sum(parts), parts, sum(parts) / length,
                   mean(x for row in rows for x in row.squared_error),
                   F(sum(sum(row.age) for row in rows), K * length),
                   F(sum(sum(row.never) for row in rows), K * length),
                   waits, F(sum(eligible), len(eligible)) if eligible else None,
                   F(sum(eligible), K * length), recovery, repair)


def paired_moments(paths):
    """§7.2 within a prespecified cell. No filtering, population covariance denominator."""
    columns = tuple(zip(*(p.paired for p in paths)))
    if not columns:
        raise ValueError("Empty cell")
    means = tuple(sum(c, F(0)) / len(c) for c in columns)
    cov = tuple(tuple(sum((a - mi) * (b - mj) for a, b in zip(ci, cj)) / len(ci)
                      for cj, mj in zip(columns, means)) for ci, mi in zip(columns, means))
    return means, cov


def instability(*, expansion, conditional_advantage, independent_harm, matched_H):
    """Evidence is supplied externally. A single simulated path cannot certify H_C."""
    return bool(expansion and conditional_advantage and independent_harm
                and matched_H is not None and matched_H > 0)
