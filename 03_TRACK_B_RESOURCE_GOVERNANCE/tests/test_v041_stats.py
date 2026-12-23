"""Deterministic endpoint arrays only. No simulation, trajectories or draws."""
from fractions import Fraction
from itertools import product
import json
from math import isclose, sqrt

import pytest

from gnt_b1 import v041_stats as stats


def assert_single_cell_risk_8_passing_tuples():
    """Collected as test_v04_single_cell_risk_8_passing_tuples by the pre-run module."""
    all_counts = {}
    for p in range(129):
        for q in range(129-p):
            z = 128-p-q
            result = stats.risk_cell(p, q, z)
            assert (p, q, z) not in all_counts
            all_counts[p, q, z] = result
            assert result["mean"] == (p-q)/128
            assert result["variance"] == (p+q-(p-q)**2/128)/127
    assert len(all_counts) == 8385
    passed = {key for key, r in all_counts.items() if r["passed"]}
    expected = {(r, 0, 128-r) for r in (124, 125, 126, 127)}
    assert passed == expected | {(q, p, z) for p, q, z in expected}
    for (p, q, z), r in all_counts.items():
        reflected = all_counts[q, p, z]
        assert r["mean"] == -reflected["mean"] and r["status"] == reflected["status"]
        assert r["width"] == reflected["width"]
    assert min(abs(all_counts[key]["mean"]) for key in passed) == .96875
    for i, w in enumerate((.0998216071, .0867959284, .0711514884, .0505109550)):
        r = all_counts[124+i, 0, 4-i]
        assert round(r["width"], 10) == w
        assert r["upper"] > 1  # No clipping.
    for key in ((127, 1, 0), (1, 127, 0)):
        assert all_counts[key]["half_width"] > .05
        assert all_counts[key]["status"] == "imprecise"
    for key in ((128, 0, 0), (0, 128, 0), (0, 0, 128)):
        assert all_counts[key]["status"] == "zero_variance"
        assert all_counts[key]["width"] is None


def test_family_intervals_and_blocked_inputs():
    xs = [1/128, 1/128+1/512]*64
    for j, t in [(12, 2.91808908142508), (32, 3.23270111985989)]:
        r = stats.reference(xs, j, "loss")
        h = t / (1024 * sqrt(127))
        assert r["mean"] == 9/1024
        assert isclose(r["half_width"], h, rel_tol=1e-13)
        assert r["lower"] == pytest.approx(r["mean"]-h)
        assert r["upper"] == pytest.approx(r["mean"]+h)
        assert r["passed"]
        assert stats.reference([-x for x in xs], j, "loss")["passed"]
        assert stats.reference([1]*128, j, "loss")["status"] == "zero_variance"
        assert stats.reference([-1, 1]*64, j, "loss")["status"] == "imprecise"
        assert stats.reference([-1e-6, 1e-6]*64, j, "loss")["status"] == "small_at_this_scale"
        assert stats.reference([0, 2/1024]*64, j, "loss")["status"] == "unresolved"
    with pytest.raises(ValueError, match="Incomplete"):
        stats.reference(xs[1:], 12, "loss")
    with pytest.raises(ValueError, match="Incomplete"):
        stats.reference(xs[1:]+[None], 12, "loss")
    with pytest.raises(ValueError, match="ternary"):
        stats.reference(xs, 32, "loss", single_cell=True)
    with pytest.raises(ValueError):
        stats.risk_cell(-1, 128, 1)


def _a_cells():
    # Algebraic fixtures target order and signs, independent of model reachability.
    fixtures = {}
    for pulse, scale in (("maintenance", 1), ("load", -1)):
        for branch, base in (("endo", 7), ("rescue", 4), ("donor", 3), ("packet", 2)):
            for timing in ("early", "late"):
                if (pulse == "load" and branch in ("packet", "donor")) or (
                        timing == "early" and branch == "packet"):
                    continue
                key = stats.Cell("A", "II", "e11", "I", "central", "adaptive", "z0", "0",
                                 pulse, timing, branch)
                fixtures[key] = {}
                for i in reversed(range(128)):
                    weight = base + (i%2 if branch == "endo" else 0)
                    signed = scale*weight if timing == "late" else scale
                    fixtures[key][i] = dict(mse=(20+signed)/1024, lag=(20+signed)/512,
                                            loss=(20+signed)/256, A_plus=(30+signed)/512)
    return fixtures


def test_h1_sign_indices_chain_and_shared_conjunction():
    h = stats._h1(_a_cells())
    assert len(h) == 12
    for metric, denom in (("mse", 1024), ("lag", 512), ("loss", 256)):
        for pulse, sign in (("M32", 1), ("U32", -1)):
            r = h[f"I:{pulse}:{metric}"]
            assert r["J"] == 12 and r["passed"]
            assert r["by_rep"] == [sign*3/denom, sign*4/denom]*64
        assert h[f"G:M32:{metric}"]["by_rep"] == [4/denom, 5/denom]*64
        packet = "A_plus" if metric == "lag" else metric
        assert h[f"P:M32:{packet}"]["by_rep"] == [5/denom, 6/denom]*64
    assert h["P:M32:A_plus"]["mde"] == h["G:M32:lag"]["mde"] == 1/512
    assert h["P:M32:mse"]["mde"] == 1/2560
    assert h["G:M32:loss"]["mde"] == 1/1024
    assert stats._decision(h, [])["outcome"] == "STOP_B1_NEGATIVE_BOUNDARY"
    witness = [{"rep": 0}]
    h["I:U32:lag"] = stats.reference([0]*128, 12, "lag")
    approved = stats._decision(h, witness)
    assert approved["outcome"] == "LIMITED_INDEPENDENT_REVIEW_ONLY"
    assert list(approved["rows"]) == ["1", "2a", "4"]
    for key in h:
        if ":M32:" in key:
            modified = {**h, key: stats.reference([0]*128, 12, key.split(":")[-1])}
            failure = stats._decision(modified, witness)
            assert failure["outcome"] == "STOP_B1_NEGATIVE_BOUNDARY"
            assert failure["failed_maintenance"] == [key]
    with pytest.raises(ValueError):
        stats._decision(h, [{"rep": -1}])


def _b_cells():
    fixtures = {}
    for env, base in zip(("e00", "e01", "e10", "e11"), (1, 2, 4, 8)):
        for arch, sample in product(("central", "partitioned"), ("random", "adaptive")):
            c = stats.Cell("B", "II", env, "I", arch, sample, "z0", "0", "none", "none", "endo")
            fixtures[c] = {}
            for i in reversed(range(128)):
                # Risk contrast uses both signs in different cells, loss is a separate array.
                active = i < 124 and sample == "random"
                target = env == "e00" and arch == "central" or env == "e11" and arch == "partitioned"
                shift = 2 if sample == "adaptive" else 1
                value = Fraction(base*shift+(i%2), 128) if arch == "central" else Fraction()
                fixtures[c][i] = dict(exit=int(active and target), loss=value)
    return fixtures


def test_h2_sign_denominators_and_ternary_scope():
    cells = _b_cells()
    h, reversal = stats._h2(cells)
    assert len(h) == 32
    assert all(x["J"] == 32 for x in h.values())
    assert reversal == {"adaptive": False, "random": True}
    assert h["random:exit:e00"]["counts"] == [124, 0, 4]
    assert h["random:exit:e11"]["counts"] == [0, 124, 4]
    assert {k for k, v in h.items() if "counts" in v} == {
        f"{s}:exit:{env}" for s, env in product(("random", "adaptive"), ("e00", "e01", "e10", "e11"))}
    for s, k in (("random", 1), ("adaptive", 2)):
        for z in ("exit", "loss"):
            assert h[f"{s}:{z}:A"]["mde"] == (.05 if z == "exit" else 1/1024)
        assert h[f"{s}:loss:A"]["by_rep"] == [k*15/512, (k*15+4)/512]*64
        assert h[f"{s}:loss:A_d"]["by_rep"] == [k*9/256]*128
        assert h[f"{s}:loss:A_m"]["by_rep"] == [k*5/256]*128
        assert h[f"{s}:loss:A_dm"]["by_rep"] == [k*3/128]*128
    extra = stats._factor_tables(cells)
    assert extra["loss:e10:adaptive_minus_random"]["mean"] == 4/256
    assert extra["loss:e10:central_minus_partitioned"]["mean"] == 13/256
    assert extra["loss:e10:architecture_by_sampling"]["mean"] == 4/128
    assert extra["loss:central:random:e11-e01"]["mean"] == 6/128
    assert extra["loss:central:adaptive:e11-e10"]["mean"] == 8/128
    # A continuous difference cannot substitute for a failed risk cell.
    cells[stats._b("e00", "central", "random")][0]["exit"] = 0
    assert not stats._h2(cells)[1]["random"]


def test_matched_observed_missing_and_last_birth():
    base = stats._b("e10", "central", "adaptive")
    observed, matched = {}, {}
    for i in range(128):
        change = "" if i < 126 else ("127|0|0" if i == 126 else "13|2|1")
        observed[i] = dict(first_change=change, D=Fraction(3, 4), loss=3/512)
        if change:
            matched[i] = dict(D=Fraction(3, 4) if i == 126 else Fraction(1, 2))
    cells = {base: observed, base._replace(branch="matched"): matched,
             base._replace(branch="rescue"): observed}
    psi, result = stats._pairs(cells)
    assert psi["contrast"] == "Psi" and psi["metrics"]["D"]["zero"] == 128
    assert result["window_counts"] == {"missing": 126, "empty": 1, "observed": 1}
    assert result["metrics"]["D"]["by_rep"] == [None]*126 + [0, .25]
    assert result["D_nonempty"]["mean"] == .25
    json.dumps(result, allow_nan=False)
    matched[126]["D"] = 0
    with pytest.raises(ValueError, match="last-birth"):
        stats._pairs(cells)
    del matched[126]
    with pytest.raises(ValueError, match="matched slot"):
        stats._pairs(cells)


def test_schema_exact_values_and_duplicate_rep_guard():
    sample = dict(**stats._a("maintenance", "early", "endo")._asdict(), L=8,
                  D=.5, loss=1/256, mse=1/32, age=1., lag=1/512, positive=2, A_plus=2/512,
                  exit=1, exact="1/2|1/256|1/32|1|1/512", tau=8, residual=0)
    cells = stats._index(dict(sample, rep=i) for i in range(128))
    group, = stats._groups(cells)
    assert group["covariance"]["exit,exit"] == 0
    assert group["R_T"] == 1 and group["loss"] == 1/256
    assert group["crossings"] == dict(no_exit=0, before_32=128, at_32=0, after_32=0)
    with pytest.raises(ValueError, match="ledger"):
        stats.adjudicate([dict(sample, rep=0, residual=Fraction(1, 10**100))], [])
    with pytest.raises(ValueError, match="duplicate"):
        stats._index([dict(sample, rep=0)]*2)
    with pytest.raises(ValueError, match="denominator"):
        stats._index([dict(sample, rep=0, positive=3)])
    with pytest.raises(ValueError, match="Exact"):
        stats._index([dict(sample, rep=0, loss=.1)])
