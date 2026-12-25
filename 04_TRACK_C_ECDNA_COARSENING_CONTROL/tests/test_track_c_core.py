"""Acceptance checks only. No batch runner, policy optimization or real data access."""
from dataclasses import asdict
from fractions import Fraction as F
from hashlib import sha256
import inspect
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import pytest

TRACK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TRACK))

from src import assessment, kernels as k, policies, sim_engine as engine, surrogate as s
from src.config import CFG, P, SPEC, make_rng

DET = "init_fixed_det"
RAND = "init_fixed_N_binom"
S0, S1 = CFG["scenarios"]
ARMS = [(name, r) for name, spec in CFG["kernels"].items()
        if spec["role"] != "diagnostic_only" for r in spec.get("rho_K2", [None])]


def _released():
    path = TRACK / "results" / "stage1_explore" / "repro_manifest.json"
    if not path.is_file():
        return False
    manifest = json.loads(path.read_text(encoding="utf-8"))
    return (manifest.get("K0_FORMAL_GATE") == "PASS"
            and manifest.get("source_dirty") is False)


RELEASED = _released()
POLICY_KERNEL = k.BINOMIAL if RELEASED else k.EXACT
BOOK_CASES = [
    pytest.param(kernel, rho, id=f"{kernel}-{rho}-" + (
        "trajectory" if RELEASED or kernel == k.EXACT else "analytic"))
    for kernel, rho in ARMS
]


def stream(kernel, *, idx=0, scenario=S0, split="unit", pool="explore_stage1_v2"):
    return make_rng(experiment="acceptance", scenario=scenario, kernel=kernel,
                    policy="fixture", split=split, traj_idx=idx, pool=pool)


def test_frozen_source_and_address():
    assert list(SPEC.parent.glob("*.json")) == [SPEC]
    assert sha256(SPEC.read_bytes()).hexdigest() == "c6b39d21d281659cc9c1968881d3e11d40bf2646c13aeaca217c0b927903d26a"
    assert len(ARMS) == 7 and all(name != k.UNCOUPLED for name, _ in ARMS)
    assert set(CFG["Q1"]["P_test"]).isdisjoint(CFG["Q1"]["P_train"])
    base = CFG["rng"]["explore_stage1_v2"]["seed_base"]
    raw = f"{base}|acceptance|{S0}|{k.EXACT}|fixture|unit|0"
    ref = np.random.PCG64(int(sha256(raw.encode()).hexdigest(), 16))
    assert stream(k.EXACT).bit_generator.random_raw() == ref.random_raw()


def test_exact_kernels():
    for copies in range(1, 51):
        zeros = []
        for name in (k.BINOMIAL, k.ZERO_FREE, k.EXTREME):
            pmf = k.exact_pmf(name, copies)
            assert all(isinstance(p, F) and p >= 0 for p in pmf.values())
            assert sum(pmf.values()) == 1
            a = sum(x*p for x,p in pmf.items())
            b = sum((2*copies-x)*p for x,p in pmf.items())
            var = sum((x-a)**2*p for x,p in pmf.items())
            cov = sum((x-a)*(2*copies-x-b)*p for x,p in pmf.items())
            assert a == b == copies and var == -cov == F(copies,2)
            assert k.exact_moments(name,copies) == (a,var,cov)
            zeros.append(pmf.get(0, F(0)))
        if copies >= 2:
            assert zeros[0] == F(1,4**copies) < zeros[2] == F(1,4*copies)
            assert zeros[1] == 0
        else:
            assert zeros == [F(1,4)]*3


def test_counterexample_and_mutation():
    for name,expected in [(k.BINOMIAL,(4,F(15,8),F(1,8))), (k.ZERO_FREE,(4,2,0))]:
        for f, target in zip((lambda x:x, lambda x:int(x>0), lambda x:int(x>=4)), expected):
            assert sum((f(x)+f(4-x))*p for x,p in k.exact_pmf(name,2).items()) == target
    assert k.exact_pmf(k.MENDELIAN,1) == {0:F(1,200),1:F(99,100),2:F(1,200)}
    assert k.exact_moments(k.UNCOUPLED, 2).covariance == 0
    for name, rho in ARMS + [(k.UNCOUPLED,None)]:
        assert k.exact_pmf(name,0,rho) == {0:1}
        if name == k.BETA:
            assert k.exact_moments(name,6,rho).variance == 3*(1+11*F(str(rho)))
    with pytest.raises(ValueError):
        k.exact_pmf(k.BETA, 1, rho=0)


@pytest.mark.parametrize("scenario", (S0,S1))
@pytest.mark.parametrize("kernel,rho", BOOK_CASES)
def test_full_clock_and_books(scenario,kernel,rho):
    if not RELEASED and kernel != k.EXACT:
        # Verify one division for every possible pair without sampling a path.
        prices = CFG["scenarios"][scenario]
        for mother in (0, 1, 6):
            pmf = k.exact_pmf(kernel, mother, rho)
            assert sum(pmf.values()) == 1
            for left, weight in pmf.items():
                right = 2*mother - left
                assert weight >= 0 and pmf[right] == weight
                assert min(left, right) >= 0
                maint = P["c0"] + prices["c_k"] * mother
                rep = P["c_rep"] + prices["c_dup"] * mother
                assert 0 < rep <= P["B"] - maint
                assert rep == pytest.approx(12 * maint)
                assert 2*P["c0"] + prices["c_k"]*(left+right) == pytest.approx(2*maint)
        return
    for rep in range(2):
        tr = engine.run(policies.policy_by_name("AT_Ref"), kernel=kernel, rho=rho,
                        scenario=scenario, init=DET,
                        rng=stream(f"{kernel}:{rho}",idx=rep,scenario=scenario))
        assert len(tr.n)==len(tr.total_copies)==len(tr.max_k)==61
        assert len(tr.ledgers)==len(tr.u)==60
        assert tr.obs_ticks==tuple(range(0,60,2)) and len(tr.y)==30
        assert tr.u[::2] == tr.u[1::2]
        assert tr.E_T == sum(tr.u)
        assert tr.D_T == sum(tr.n)/(61*P["N_fail"])
        assert tr.tau_exit == next((t for t,n in enumerate(tr.n) if n>P["N_fail"]),None)
        assert tr.R_T == int(max(tr.n)>P["N_fail"])
        for t,entry in enumerate(tr.ledgers):
            assert abs(entry.E_maint + entry.E_rep + entry.B_unused - P["B"]) < 1e-12
            assert min(entry.E_maint,entry.E_rep,entry.B_unused) >= 0
            n,c = tr.n[t],tr.total_copies[t]
            assert 0 <= tr.n[t+1] == n-entry.deaths+entry.divisions <= 2*n
            assert 0 <= tr.total_copies[t+1] == c-entry.copies_removed+entry.copies_duplicated <= 2*c
            assert entry.copy_residual == entry.absolute_flux == 0
            prices = CFG["scenarios"][scenario]
            assert entry.E_maint == pytest.approx(min(P["B"],P["c0"]*n + prices["c_k"]*c))
            assert entry.E_rep == pytest.approx(P["c_rep"]*entry.divisions +
                                                prices["c_dup"]*entry.copies_duplicated)


@pytest.mark.parametrize("kernel,rho", BOOK_CASES)
def test_synchronous_linear_baseline(kernel,rho,monkeypatch):
    # Isolated linear limit with positive copy prices and no application penalty.
    c = dict(CFG["scenarios"][S1], gamma_burden=0)
    monkeypatch.setitem(CFG["scenarios"], "linear_fixture", c)
    if not RELEASED and kernel != k.EXACT:
        # Verify the linear identity on the whole support, with no transitions.
        base, price = F(str(P["c0"])), F(str(c["c_k"]))
        for m in (0, 1, 6, 12):
            law = k.exact_pmf(kernel, m, rho)
            assert sum((j + (2*m-j))*mass for j,mass in law.items()) == 2*m
            assert sum((base + price*j)*mass for j,mass in law.items()) == base + price*m
        return
    # Set a fixture threshold equal to first-division size to check strict exit.
    p = dict(P,T=4,p0=1,d0=0,d_max=0,B=10**6,N_fail=2*P["N0"])
    tr = engine.run(policies.Constant(0),kernel=kernel,scenario="linear_fixture",init=DET,rho=rho,
                    rng=stream(f"{kernel}:{rho}",split="linear"),process=p)
    for g,n in enumerate(tr.n):
        assert n==2**g*P["N0"] and tr.total_copies[g]==2**g*tr.total_copies[0]
        if g:
            price = F(str(CFG["scenarios"][S1]["c_k"]))
            # Reprice the coupled daughters at a nonzero copy cost independently.
            assert (2*P["c0"]*tr.n[g-1] + price*tr.total_copies[g]
                    == 2**g*(P["c0"]*tr.n[0] + price*tr.total_copies[0]))
        if g < p["T"]:
            assert tr.ledgers[g].E_maint == P["c0"]*n+c["c_k"]*tr.total_copies[g]
    assert tr.n[1]==p["N_fail"] and tr.tau_exit==2


def test_extinction_and_uncoupled_flux():
    p=dict(P,T=4,d0=1)
    tr=engine.run(policies.policy_by_name("CIS"),kernel=k.EXACT,scenario=S1,init=DET,
                  rng=stream(k.EXACT,split="extinction"),process=p)
    assert tr.n[1:]==(0,)*4 and tr.max_k[1:]==(None,)*4
    assert tr.E_T==p["T"] and tr.ledgers[0].E_maint>0 and tr.ledgers[1].phi_M==1
    if not RELEASED:
        law = k.exact_pmf(k.UNCOUPLED,6)
        flux = [(a+b-12, x*y) for a,x in law.items() for b,y in law.items()]
        assert sum(d*w for d,w in flux) == 0
        assert sum(abs(d)*w for d,w in flux) > 0
        assert sum(d*d*w for d,w in flux) == 6
        return
    start=np.full(128,6)
    end,entry=engine.step(start,0,stream(k.UNCOUPLED),kernel=k.UNCOUPLED,
                          scenario=S0,process=dict(P,d0=0,p0=1,B=2000))
    assert entry.absolute_flux>0
    assert int(end.sum()-2*start.sum())==entry.copy_residual


def test_no_clip_and_overflow_is_explicit():
    big = 2**54 + 11
    law = k.exact_pmf(k.ZERO_FREE,big)
    assert min(law)>2**53 and min(law)+max(law)==2*big
    arm = k.ZERO_FREE if RELEASED else k.EXACT
    a,b=k.sample(arm,[big],stream(arm))
    assert int(a[0])+int(b[0])==2*big and min(a[0],b[0])>2**53
    with pytest.raises(OverflowError):
        k.sample(k.EXTREME if RELEASED else k.EXACT,[2**62],stream(arm))


class InOrder:
    def random(self,n):
        return np.zeros(n)

    def permutation(self,values):
        return values


def test_lottery_skips_expensive_survivor_and_accepts_exact_balance():
    # Maintenance costs 3 in S1. Skip the 24-RU request and spend exactly 12 RU.
    state,entry=engine.step(np.array([100,0]),0,InOrder(),kernel=k.EXACT,scenario=S1,
                            process=dict(P,B=15,d0=0,p0=1))
    assert entry.applicants==2 and entry.divisions==1 and entry.B_unused==0
    assert state.tolist()==[100,0,0]
    _,entry=engine.step(np.array([100,0]),0,InOrder(),kernel=k.EXACT,scenario=S1,
                        process=dict(P,B=1.5,d0=0,p0=1))
    assert entry.phi_M==0.5 and entry.E_rep==0 and entry.E_maint==1.5


def test_observation_only_information_and_history():
    seen=[]
    class Spy:
        def select_action(self,t,Y_history,u_history):
            assert type(t) is int and type(Y_history) is type(u_history) is tuple
            assert all(type(y) is int for y in Y_history)
            assert all(type(u) is float for u in u_history)
            assert len(Y_history)==1+t//P["delta_obs"] and len(u_history)==t
            seen.append((t,Y_history,u_history))
            return policies.policy_by_name("AT_Tight").select_action(t,Y_history,u_history)

    for law in (DET,RAND):
        engine.run(Spy(),kernel=k.EXACT,scenario=S0,init=law,
                   rng=stream(k.EXACT,split=law),process=dict(P,T=4))
    assert len(seen)==4
    assert tuple(inspect.signature(policies.Threshold.select_action).parameters)==(
        "self","t","Y_history","u_history")


def test_different_hidden_compositions_identical_views(monkeypatch):
    calls=[]
    class Recorder:
        def select_action(self,t,Y_history,u_history):
            calls.append((t,Y_history,u_history))
            return policies.policy_by_name("AT_Ref").select_action(t,Y_history,u_history)
    paths=[]
    for load in (0,100):
        monkeypatch.setattr(engine,"initialize",lambda *args: np.full(P["N0"],load))
        paths.append(engine.run(Recorder(),kernel=k.EXACT,scenario=S0,init=DET,
                                rng=stream(k.EXACT,split="hidden"),
                                process=dict(P,T=6,d0=0,p0=0,d_max=0)))
    assert paths[0].total_copies != paths[1].total_copies
    assert calls[:3]==calls[3:] and paths[0].u==paths[1].u


@pytest.mark.parametrize("init",[DET,RAND])
def test_positive_joint_law_and_closed_loop(init):
    theta = s.Theta.exact(init)
    def rng():
        return stream(k.EXACT, split="control:"+init)
    actual=engine.initialize(init,rng())
    types=engine.initialize(init,rng(),theta=theta)
    assert np.array_equal(actual,np.array(theta.loads)[types])
    nr=int(types.sum())
    if init==DET:
        assert (len(types)-nr,nr)==(271,9)
    else:
        assert nr==rng().binomial(280,9/280)
    policy=policies.policy_by_name("AT_Ref")
    tr=engine.run(policy,kernel=k.EXACT,scenario=S1,init=init,rng=rng())
    ref=s.rollout_closed_loop(theta,policy,rng=rng(),scenario=S1,init=init)
    assert asdict(tr)==asdict(ref)


def test_binomial_initial_variance_exact():
    class RequireBinomial:
        def binomial(self,n,p):
            assert (n,p)==(280,9/280)
            return 37
    for theta in (None,s.Theta.exact(RAND)):
        assert np.count_nonzero(engine.initialize(RAND,RequireBinomial(),theta=theta))==37
    n=P["N0"]
    q=F(9,280)
    assert CFG["initial"][RAND]["p_R"] == float(q)
    masses=[math.comb(n,j)*q**j*(1-q)**(n-j) for j in range(n+1)]
    assert sum(masses)==1 and sum((j-n*q)**2*m for j,m in enumerate(masses))==F(9*271,280)


def test_policies_exposure_and_negative_boundary():
    q=CFG["Q3"]
    forced=policies.candidates(q["forced_class"])
    nested=policies.candidates(q["nested_class"])
    cis=policies.policy_by_name("CIS")
    assert len(forced)==15 and len(nested)==31
    assert set(forced)<set(nested) and cis in nested and cis not in forced
    for pi in forced:
        u=()
        for t in range(0,P["T"],P["delta_obs"]):
            u+=(pi.select_action(t,(1000,)*(t//P["delta_obs"]+1),u),)*P["delta_obs"]
        assert u.count(0)>=q["m"] and not any(u[q["max_on"]:q["max_on"]+q["m"]])
    def path(policy):
        return engine.run(policy,kernel=POLICY_KERNEL,scenario=S1,init=DET,
                          rng=stream(POLICY_KERNEL,split="identical"))
    assert path(cis)==path(policies.Periodic(P["T"],1))
    exp=[P["T"]/2]*CFG["budget"]["M_train"]
    assert policies.constant_from_training(exp,split="train").dose==0.5
    with pytest.raises(ValueError):
        policies.constant_from_training(exp,split="test")


def test_seed_guard_and_replay():
    with pytest.raises(PermissionError):
        stream(k.EXACT,pool="unallocated_test_namespace")
    with pytest.raises(ValueError):
        stream(k.EXACT,split="a|b")
    assert len({stream(k.EXACT,split=spl).bit_generator.random_raw()
                for spl in ("train","val","test","iid_pred","iid_test")})==5
    def replay():
        tr=engine.run(policies.policy_by_name("Intermittent_8on_6off"),kernel=POLICY_KERNEL,
                      scenario=S0,init=DET,rng=stream(POLICY_KERNEL,split="replay"))
        return json.dumps(asdict(tr)).encode()
    assert replay()==replay()


def test_causal_filter_no_future_action_or_state_leak():
    theta=s.Theta.true_two_type()
    def terms(u,ys=(200,210,200,190)):
        return s.causal_predictive_nll(theta,[SimpleNamespace(y=ys,u=u)],
                particles=4,return_terms=True,split="causality")[0]
    a=terms([0.]*8)
    b=terms([0.]*4+[1.]*4)
    assert np.array_equal(a[:3],b[:3]) and a[3]!=b[3]
    assert np.array_equal(a[:3],terms([0.]*4,ys=(200,210,200)))
    assert np.array_equal(a,terms([0.]*6+[1.,1.]))
    assert a[0]==pytest.approx(-s.observation_logpmf(200,P["N0"],P))
    assert math.exp(s.observation_logpmf(0,0,P))==pytest.approx(0.5*math.erfc(-.5/(2*math.sqrt(2))))
    assert math.isfinite(s.observation_logpmf(5000,1,P))


def test_competition_and_switch_see_predeath_population():
    # One R cell dies. With its pre-death competition the S request is denied.
    theta=s.Theta((0,6),0.5,(0,0,1,1,0,0,0,0),(4,0))
    class Events(InOrder):
        def random(self,n):
            if n==2:
                return np.array([0.,.9999])
            if n==1:
                return np.array([.75])
            return np.full(n,.4)
    p=dict(P,p0=1,N_fail=2)
    state,book=engine.step(np.array([0,1]),0,Events(),kernel="surrogate",scenario=S0,theta=theta,process=p)
    assert state.tolist()==[0] and book.applicants==0
    # For x=1/2 both daughters switch. At postdeath x=1/3 neither would.
    theta=s.Theta(theta.loads,theta.r_fraction,theta.q)
    state,_=engine.step(np.array([0,1]),0,Events(),kernel="surrogate",scenario=S0,theta=theta,process=p)
    assert state.tolist()==[1,1]


def test_near_set_and_endpoint_classification():
    fixed=s.Theta.exact()
    results=[s.FitResult(fixed,ok,v,1,i) for i,(ok,v) in enumerate(
        [(True,(5,5)),(True,(6,6)),(True,(15,1)),(True,(8,8)),(False,(0,0))])]
    assert {r.start for r in s.theta_near(results)}=={0,1,2}
    flags=dict(calibrated=True,converged=True,supported=True)
    assert assessment.judge_near([(0,.05),(.12,.14)],.08,**flags)=="UNIDENTIFIED"
    assert assessment.judge_near([(.07,.09)],.08,**flags)=="IMPRECISE"
    assert assessment.judge_near([], .08, **flags)=="CALIBRATION_OR_FIT_FAILED"
    assert assessment.reversal((.09,.1),(-.1,-.09),both_feasible=True)=="REVERSAL"
    assert assessment.reversal((.08,.1),(-.1,-.09),both_feasible=True)!="REVERSAL"


def test_frozen_wasserstein_and_companion_baseline():
    n=CFG["budget"]["M_test"]
    a=np.arange(n)[:,None]+np.zeros((n,30))
    b=a[::-1]+17
    assert assessment.marginal_w1(a,b)==pytest.approx(.05)
    assert assessment.epsilon_y(a,b)==pytest.approx(.1)
    assert assessment.epsilon_y(a,a.copy())==.03
    with pytest.raises(ValueError):
        assessment.epsilon_y(a[:100],b)
    bands=assessment.simultaneous_bands([0,.1],np.tile([.01,.12],(10000,1)))
    assert np.allclose(bands,[[-.02,.02],[.08,.12]])
    unsigned=assessment.absolute_risk_bands([0,-.1],np.tile([.01,-.12],(10000,1)))
    assert np.allclose(unsigned,[[0,.02],[.08,.12]])


def test_identical_marginals_can_double_exit_risk():
    from src.prediction import adjacent_cdf_sup
    n = CFG["budget"]["M_test"]
    a = np.full((n, P["T"]//P["delta_obs"]), P["N0"])
    a[:n//2,1:3] = P["N_fail"]+1
    b = a.copy()
    b[:,2] = b[::-1,2].copy()
    assert assessment.marginal_w1(a,b) == 0
    assert adjacent_cdf_sup(a,b) == 0.5
    assert [np.mean((y>P["N_fail"]).any(axis=1)) for y in (a,b)] == [0.5,1.0]


def test_validation_near_conflict_has_priority():
    from src.prediction import classify
    results = [s.FitResult(s.Theta.exact(),ok,(1.,loss),3.,i)
               for i,(ok,loss) in enumerate([(True,1.),(True,3.),(False,0.)])]
    assert [r.start for r in s.theta_near(results)] == [0,1]
    assert classify([(0,.02),(.04,.05)],.03,[False]*2) == "UNIDENTIFIED"
    assert classify([(0,.02)],.03,[True]) == "IMPRECISE"
    assert classify([(0,.02)],.03,[False],calibrated=False) == "CALIBRATION_OR_FIT_FAILED"


def test_nested_validation_and_training_only_exposure():
    from src import policy_trials as pt
    labels = list(pt._domain())
    grid = [dict(policy=k,val=dict(R_T=float(k!="CIS"),E_T=60)) for k in labels]
    selected = pt.select_grid(grid)
    assert len(grid)==31 and selected[pt.NESTED]=="CIS" and selected[pt.FORCED]!="CIS"
    with pytest.raises(ValueError):
        pt.select_grid([r for r in grid if r["policy"]!="CIS"])
    exposures = [12.]*CFG["budget"]["M_train"]
    frozen = policies.constant_from_training(exposures,split="train")
    exposures[:] = [60.]*len(exposures)
    assert frozen.dose==.2
    with pytest.raises(ValueError):
        policies.constant_from_training(exposures,split="test")


def test_unlabelled_mirror_and_relabelled_moments():
    from src.shibata import folded_pmf, rho_mom
    for a in (F(1,2),F(1),F(3)):
        mu = a/(2*a+1)
        assert rho_mom(mu,1/(2*a+2)) == 1/(2*a+1)
        for n in (7,8,17):
            assert folded_pmf(n,a,a+1)==folded_pmf(n,a+1,a)==folded_pmf(n,a,a)
    for a,b in ((2,7),(1,4),(3,3)):
        law = folded_pmf(13,a,b)
        observed = (sum((2*j-13)**2*p for j,p in law.items())-13)/(13*12)
        assert rho_mom(F(a,a+b),F(1,a+b+1))==observed


def test_uniform_folded_truncation_projection():
    from src.shibata import Pair, _projection
    rows = [Pair("sheet","folder","image",x,8-x,.7,.7) for x in range(1,8)]
    assert _projection(rows,[1]*len(rows),0)==pytest.approx(1/3)


@pytest.mark.parametrize("size",[2,4,8])
def test_panel_matches_directional_switch_and_causal_cutoff(size):
    from src.particle import Panel, switching
    theta = s.Theta((1.,6.),.2,tuple(np.arange(size)/10))
    dose = np.array([0.,.4,1.])
    counts = np.arange(15).reshape(3,5)*20
    expected = np.array([[[theta.switch(i,u,n/(n+P["N_fail"])) for i in (0,1)]
                          for n in ns] for u,ns in zip(dose,counts)])
    np.testing.assert_array_equal(switching(theta,dose,counts),expected)
    y = np.full(P["T"]//P["delta_obs"],P["N0"])
    rows = [SimpleNamespace(y=y,u=np.full(P["T"],u)) for u in dose]
    def score():
        return Panel(rows,["fixture"]*3,S1,DET,"fixture","unit")(theta)
    before = score()
    for r in rows:
        r.u[-P["delta_obs"]:] = 1-r.u[-P["delta_obs"]:]
    assert np.isfinite(before).all()
    np.testing.assert_array_equal(score(),before)


def test_lottery_skips_unaffordable_application_before_last_cheap_one():
    from src.particle import accept_counts, credit_limits
    # Check zero, partial and full funding at the same prices.
    class ExpensiveFirst:
        def permuted(self,labels,axis):
            return np.sort(labels,axis=axis)
    cap = credit_limits(s.Theta.exact(),S1)
    counts = np.array([[[567,1],[566,1],[100,1]]])
    apps = np.array([[[1,1],[2,1],[2,1]]])
    actual = accept_counts(counts,apps,cap,[ExpensiveFirst()])
    np.testing.assert_array_equal(actual,[[[0,0],[0,1],[2,1]]])
    # 559 S and 8 R cost 567.48 RU. The remaining 12.52 RU covers S but
    # falls short of 12.72 RU for R, which is first in the permutation.
    actual = accept_counts(np.array([[[559,8]]]),np.array([[[1,1]]]),cap,[ExpensiveFirst()])
    np.testing.assert_array_equal(actual,[[[1,0]]])


def test_q1_frozen_iid_and_joint_bands_with_synthetic_arrays(monkeypatch):
    from src import prediction
    n = CFG["budget"]["M_test"]
    ticks = P["T"] // P["delta_obs"]
    def batch(value,exits):
        return SimpleNamespace(y=np.full((n,ticks),value), R_T=np.arange(n)<exits)
    def resamples(truth,predictions,**kwargs):
        # Deterministic bootstrap fixture with two symmetric values, no generated paths.
        unit = n*ticks
        return np.array([[[2*unit,5*unit],[0,100]],
                         [[0,3*unit],[-20,80]]]*5000).transpose(1,0,2)
    monkeypatch.setattr(prediction,"_bootstrap",resamples)
    cells = {p:dict(iid_pred=batch(1,0),iid_test=batch(9,0),test=batch(2,10),
                    predictions={"a":batch(3,0),"b":batch(6,100)}) for p in CFG["Q1"]["P_test"]}
    scored = prediction.score_holdouts(cells,scenario=S0,init=DET,source_arm="fixture",
                                       calibrated=True,converged=True,supported=True)
    for row in scored.values():
        assert row["L_Y_iid_baseline"]==8/340 and row["eps_Y"]==16/340
        assert row["Y_status"]==row["R_status"]=="PASS"
        assert row["candidates"]["a"]["abs_risk_ci"]==[0,.01]
        assert row["candidates"]["b"]["L_Y_ci"]==[3/340,5/340]


def test_q3_simultaneous_reversal_requires_strict_margin():
    from src import policy_trials as pt
    def judge(value):
        family = []
        for role,d in (("reference",.12),("primary",value)):
            row = dict(question="Q3",family=pt.FORCED,role=role,delta_R=d,feasible=True)
            family.append((row,np.resize([d-.01,d+.01],10000)))
        pt._judge(family)
        return row["verdict"]
    assert judge(-.12)=="REVERSAL"
    assert judge(-.085)=="NO_REVERSAL_ESTABLISHED"


def test_distill_rejects_preflight_before_opening_files():
    from src.distillation import experiment_tables
    with pytest.raises(ValueError,match="L2 only"):
        experiment_tables(None,dict(submode="preflight_calib"))


def test_causal_predictive_nll_matches_ordered_reference():
    from src.particle import Panel, _parents, accept_counts, credit_limits
    rows = [SimpleNamespace(y=(200,210,240,275,305,350,400,420,411,390,400,395),
                            u=(0.,)*12 + (1.,)*12),
            SimpleNamespace(y=(200,175,150,120,113,102,91,85,73,66,60,58),
                            u=(1.,)*24)]
    for scenario in (S0,S1):
        for theta in (s.Theta.exact(),s.Theta.true_two_type(),
                      s.Theta((.57,6.23),.2,(.13,.18,.21,.16,.17,.03,.01,.2),(1.5,2.1))):
            opts = dict(scenario=scenario,init=DET,particles=8,split="unit",
                        source_arm=k.EXACT,policy_names=["off_on","on"])
            ref = s.causal_predictive_nll(theta,rows,reference=True,return_terms=True,**opts)
            fast = s.causal_predictive_nll(theta,rows,return_terms=True,**opts)
            np.testing.assert_array_equal(fast,ref)
            assert s.causal_predictive_nll(theta,rows,**opts)==math.fsum(map(math.fsum,ref))

    # A repeated CDF value, an exact tie, and the largest valid ticket.
    cdf=np.array([[0.,.25,.25,1.],[.1,.1,.8,1.]])
    tickets=np.array([[0.,.25,.99,.1],[.1,.8,.2,np.nextafter(1.,0.)]])
    np.testing.assert_array_equal(_parents(cdf,tickets),
                                  [np.searchsorted(a,b,side="right") for a,b in zip(cdf,tickets)])

    # Each trajectory's partial-lottery padding controls its PCG64 draw count.
    theta=s.Theta.exact()
    cap=credit_limits(theta,S1)
    counts=np.array([[[388,80],[421,60],[440,68]],[[406,67],[390,72],[430,46]]])
    apps=np.array([[[18,6],[9,8],[2,4]],[[31,10],[33,9],[28,7]]])
    streams=[stream(k.EXACT,idx=i) for i in range(2)]
    expected=np.zeros_like(apps)
    for i,g in enumerate(streams):
        a,b=apps[i].T
        j=np.arange((a+b).max())
        labels=(j<a[:,None]).astype(np.int8)-((j>=a[:,None]) & (j<(a+b)[:,None]))
        for h,order in enumerate(g.permuted(labels,axis=1)):
            ns,nr=counts[i,h]
            for label in order:
                if label==1 and nr<=cap[ns+12]:
                    ns+=12
                    expected[i,h,0]+=1
                elif label==-1 and nr+12<=cap[ns]:
                    nr+=12
                    expected[i,h,1]+=1
    replay=[stream(k.EXACT,idx=i) for i in range(2)]
    np.testing.assert_array_equal(accept_counts(counts,apps,cap,replay),expected)
    assert [g.bit_generator.state for g in streams]==[g.bit_generator.state for g in replay]

    # Different zero-dose coefficients must not change CIS or contaminate other rows.
    names=["CIS","AT_Ref"]
    rows=[SimpleNamespace(y=(200,)*30,u=(1.,)*60),SimpleNamespace(y=(200,)*30,u=(0.,)*60)]
    panel=Panel(rows,names,S1,DET,k.EXACT,"unit")
    objective=s.TrainingLikelihood(panel,names)
    for q in (.02,.13):
        theta=s.Theta((0,6),.2,(q,.03,.05,.02))
        assert objective(theta)==math.fsum(panel(theta))
    assert objective.hits==1


def test_audited_route_is_s1_only():
    from src import routing as r
    status = r.verify_step_a()
    assert status["historical_joint"] == "FAIL_OR_UNIDENTIFIED" and status["S1"] == "PASS"
    assert status["S0"] == "S0_Q1_STOPPED_PER_STEP_A_AUDIT"
    assert len(r.targets()) == 7
    for arm, rho in r.arms():
        for q in ("Q2", "Q3"):
            for scenario in (S0,S1):
                r.authorize("policies", q, scenario, DET, arm, rho, "test", None)
        with pytest.raises(PermissionError):
            r.authorize("s1_prediction", "Q1_data", S0, DET, arm, rho, "train", None)
        if arm == k.EXACT:
            with pytest.raises(PermissionError):
                r.authorize("s1_prediction", "Q1_data", S1, DET, arm, rho, "test", None)
        else:
            assert (S1,arm,rho) in r.targets()
            r.authorize("s1_prediction", "Q1_data", S1, DET, arm, rho, "val", None)
    with pytest.raises(PermissionError):
        r.authorize("policies","Q3",S1,DET,k.MENDELIAN,None,"test",object())
    with pytest.raises(PermissionError):
        r.authorize("policies","Q2",S0,DET,k.BINOMIAL,None,"train",None)


def test_decoupled_optimizer_counts_every_start():
    from src.exploration import check_starts
    rows = [dict(id=f"p{d}-s{i}", converged=True, failure=None, paired_SE=1.,
                 paired_delta_nll=0 if (d,i)==(5,0) else 3.)
            for d in (5,7,13) for i in range(12)]
    fit = dict(near=["p5-s0"], selected="p5-s0", reliable=True, all_starts=rows)
    assert check_starts(fit)
    rows[-1].update(converged=False, failure="ITERATION_LIMIT", paired_delta_nll=118477.)
    assert not check_starts(fit)
    rows.pop()
    with pytest.raises(ValueError):
        check_starts(fit)


@pytest.mark.parametrize("eps", [.030,.080])
def test_boundaries_remain_strict_for_step_b(eps):
    from src.prediction import classify
    hi = np.nextafter(eps, 1.)
    assert classify([(0.,eps)],eps,[False]) == "PASS"
    assert classify([(eps,hi)],eps,[False]) == "IMPRECISE"
    assert classify([(hi,1.)],eps,[False]) == "MISMATCH"
    assert classify([(hi,1.),(0.,eps)],eps,[False,False]) == "UNIDENTIFIED"
    assert classify([(0.,eps)],eps,[True]) == "IMPRECISE"


def test_policy_pipeline_does_not_import_an_estimator():
    import subprocess
    program = """
from src.step_b import _independent
from src.copy_clock import copy_batch
from src.policy_trials import select_grid, run_comparisons, _domain
from src.trials import Recorder
_independent()
grid = [dict(policy=k, val=dict(R_T=0.,E_T=60.)) for k in _domain()]
select_grid(grid)
_independent()
"""
    subprocess.run([sys.executable, "-B", "-c", program], cwd=TRACK, check=True)


@pytest.mark.parametrize("arm,rho", ARMS + [(k.UNCOUPLED,None)])
def test_discrete_native_matches_scalar_on_unit_addresses(arm,rho):
    from src import copy_clock, trials
    from dataclasses import fields
    for i, policy in enumerate((policies.Constant(.625),policies.Threshold(285,240,True))):
        address = dict(experiment="clock_unit", scenario=S1, kernel=trials.arm_name(arm,rho),
                       policy=f"unit{i}", split="unit")
        batch = copy_clock.copy_batch(range(1),address,S1,DET,arm,rho,policy)
        if batch is None:
            assert copy_clock._compiled() is None
            batch = trials._batch(range(1),address,S1,DET,arm,rho,policy,None,None)
        tr = engine.run(policy,kernel=arm,scenario=S1,init=DET,rho=rho,
                        rng=make_rng(**address,traj_idx=0))
        for field in fields(engine.Ledger):
            np.testing.assert_array_equal(batch[field.name][0],
                [getattr(v,field.name) for v in tr.ledgers], err_msg=field.name)
        for key in ("n","u","y","total_copies","max_k"):
            np.testing.assert_array_equal(batch[key][0],getattr(tr,key),err_msg=key)
        assert trials._check(batch,arm,False) < P["ledger_atol"]
