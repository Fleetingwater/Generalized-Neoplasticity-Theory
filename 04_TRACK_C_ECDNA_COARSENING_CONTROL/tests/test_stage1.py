"""Stage-1 contract checks on fixtures only. No formal addresses or holdout access."""
import copy
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src import ekf, exploration as ex, prediction
from src.config import CFG, P, make_rng
from src.count_clock import lottery
from src.surrogate import Theta, causal_ekf_nll, paired_validation

S0, S1 = CFG["scenarios"]


def test_wc11_registration():
    assert CFG["stage1"]["original_screen"] == "FAIL"
    assert CFG["stage1"]["exploratory_exception"] == "APPROVED"
    assert P == dict(B=580, T=60, delta_obs=2, N0=280, N_fail=340, c0=1,
                     c_rep=12, d0=.03, lambda_starve=.5, p0=.125, u_max=1,
                     d_max=.22, K50=2, hill_n=3, sigma_floor=2, sigma_rel=.03, ledger_atol=1e-12)
    assert CFG["initial"][ex.FIXED] == dict(N_S=271, N_R=9, k_S=0, k_R=6)
    assert CFG["scenarios"][S0] == dict(c_k=0, c_dup=0, gamma_burden=0)
    assert CFG["scenarios"][S1] == dict(c_k=.01, c_dup=.12, gamma_burden=.01)
    assert CFG["budget"] == dict(M_train=200, M_val=400, M_pred=2000, M_test=2000)
    assert CFG["inference"]["bootstrap_reps"] == 10000
    assert CFG["Q1"]["P_train"] == ["CIS", "Intermittent_8on_6off", "AT_Ref"]
    assert CFG["Q1"]["P_test"] == ["AT_Tight", "AT_Wide", "AT_Low"]
    assert CFG["fit"]["families"] == [5,7,13] and CFG["fit"]["n_starts"] == 12
    assert CFG["Q3"]["theta_hi"] == [260,285,310,330]
    assert CFG["Q3"]["theta_lo"] == [190,215,240,265]
    assert len(ex.design("A")) == 3 and len(ex.design("B")) == 14
    assert len(set(ex.design("B"))) == 14
    assert all(Theta.active_diag().q) and all(Theta.active_diag().eta)


@pytest.mark.parametrize("scenario", [S0, S1])
@pytest.mark.parametrize("theta", [Theta.exact(), Theta.true_two_type(), Theta.active_diag()])
def test_innovation_terms_and_prefix(theta, scenario):
    y = 288 + np.arange(330).reshape(11, 30) % 33
    u = (np.arange(660).reshape(11, 60) % 14 < 8).astype(float)
    audit = []
    terms = causal_ekf_nll(theta, y, u, scenario, terms=True, audit=audit)
    ref = causal_ekf_nll(theta, y, u, scenario, terms=True, reference=True)
    assert terms.shape == y.shape and np.max(abs(terms-ref)) < 1e-12
    assert sum(n for n, _ in audit) > 0 and max(e for _, e in audit) < 1e-11
    u[:, 20:] = 1-u[:, 20:]
    changed = causal_ekf_nll(theta, y, u, scenario, terms=True)
    assert np.array_equal(terms[:, :11], changed[:, :11])
    assert not np.array_equal(terms[:, 11:], changed[:, 11:])


def test_numpy_fallback(monkeypatch):
    monkeypatch.setattr(ekf, "native_library", lambda: None)
    args = Theta.active_diag(), np.full((2,30), 295), np.zeros((2,60)), S1
    assert causal_ekf_nll(*args) == causal_ekf_nll(*args, reference=True)


def test_joint_resample_equals_reference():
    def batch(i):
        a = np.arange(57).reshape(19,3)
        return SimpleNamespace(y=(a*i) % 23, R_T=(a[:,0]*i)%5 < 3)
    args = (batch(1), {"a":batch(2), "b":batch(3)})
    opts = dict(scenario=S1, init="fixture", source_arm="unit", policy="unit")
    assert np.array_equal(prediction._bootstrap(*args, **opts),
                          prediction._bootstrap(*args, reference=True, **opts))


def test_paired_se_is_stratified():
    delta, se = paired_validation([4,6,20,24], [1,1,2,2], ["a","a","b","b"])
    assert delta == 48 and se == pytest.approx(np.sqrt(20))


def _exact(scenario):
    starts = [dict(id=f"p{d}-s{i}", converged=True, failure=None, paired_SE=0.,
                   paired_delta_nll=0. if i == 0 else 3.) for d in (5,7,13) for i in range(12)]
    near = [r["id"] for r in starts if r["paired_delta_nll"] == 0]
    fit = dict(near=near, selected=near[0], reliable=True, all_starts=starts)
    def policy():
        return dict(Y_status="PASS", R_status="PASS", candidates={
            key:dict(Y_degenerate=False, R_degenerate=False,
                     abs_risk_ci=[0,.08], L_Y_ci=[0,.03]) for key in near})
    return dict(scenario=scenario, init=ex.FIXED, kernel=ex.EXACT, rho=None, fit=fit,
                supported=True, family_size=9, policies={k:policy() for k in CFG["Q1"]["P_test"]})


def test_gate_rechecks_every_member_and_never_promotes_diagnostic():
    cells = [_exact(S0), _exact(S1), {"kernel":ex.ACTIVE["name"]}]
    assert ex.formal_gate(cells) == ("PASS", [])
    for case in ("risk", "observation", "missing", "conflict", "nonconvergence", "flat"):
        fixture = copy.deepcopy(cells)
        policy = fixture[1]["policies"]["AT_Low"]
        row = policy["candidates"]["p13-s0"]
        if case == "risk":
            row["abs_risk_ci"][1] += 1e-10
        if case == "observation":
            row["L_Y_ci"][1] += 1e-10
        if case == "missing":
            del policy["candidates"]["p13-s0"]
        if case == "conflict":
            policy["R_status"] = "UNIDENTIFIED"
        if case == "nonconvergence":
            fixture[0]["fit"]["all_starts"][-1]["converged"] = False
        if case == "flat":
            row["R_degenerate"] = True
        with pytest.raises(PermissionError):
            ex._step_b(None, dict(q1=fixture, K0_FORMAL_GATE="PASS"), 1)


def test_full_dispatch_stops_before_step_b(monkeypatch):
    def fixture(folder, index, task, workers):
        assert task in ex.design("A")
        cell = _exact(task[0])
        cell.update(kernel=task[1], paths=1, batches=1, max_residual=0.)
        cell["policies"]["AT_Wide"]["Y_status"] = "IMPRECISE"
        return cell
    monkeypatch.setattr(ex, "_cell", fixture)
    monkeypatch.setattr(ex, "_save", lambda *args: None)
    monkeypatch.setattr(ex, "_step_b", lambda *args: pytest.fail("gate bypass"))
    result = ex.run_experiment(Path("."), "full", 2)
    assert result["K0_FORMAL_GATE"] == ex.STOP and not result["comparisons"]


def test_count_lottery_and_namespace():
    address = dict(experiment="unit", scenario=S1, kernel=ex.EXACT,
                   policy="fixture", split="unit", traj_idx=0)
    with pytest.raises(PermissionError):
        make_rng(**address, pool="explore_pool")
    rng = make_rng(**address)
    assert lottery(4, 3, 1252, 1200, 1272, rng) == (1, 0)
    assert lottery(1, 2, 3744, 1200, 1272, rng) == (1, 2)
    for _ in range(20):
        a,b = lottery(10, 10, 12720, 1200, 1272, rng)
        assert a+b == 10 and a*1200 + b*1272 <= 12720
