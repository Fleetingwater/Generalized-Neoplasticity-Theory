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


def stream(kernel, *, idx=0, scenario=S0, split="unit", pool="explore_pool"):
    return make_rng(experiment="acceptance", scenario=scenario, kernel=kernel,
                    policy="fixture", split=split, traj_idx=idx, pool=pool)


def test_frozen_source_and_address():
    assert list(SPEC.parent.glob("*.json")) == [SPEC]
    assert sha256(SPEC.read_bytes()).hexdigest() == "93ac4c8c583236a481a05d8d49399636fe818b1a0689a6c4f4a90203858379fc"
    assert len(ARMS) == 7 and all(name != k.UNCOUPLED for name, _ in ARMS)
    assert set(CFG["Q1"]["P_test"]).isdisjoint(CFG["Q1"]["P_train"])
    base = CFG["rng"]["explore_pool"]["seed_base"]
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
        k.sample(k.BETA,[1],stream(k.BETA),rho=0)


@pytest.mark.parametrize("scenario", (S0,S1))
@pytest.mark.parametrize("kernel,rho", ARMS)
def test_full_clock_and_books(scenario,kernel,rho):
    for rep in range(2):
        tr = engine.run(policies.policy_by_name("AT_Ref"), kernel=kernel, rho=rho,
                        scenario=scenario, init=DET,
                        rng=stream(f"{kernel}:{rho}",idx=rep,scenario=scenario))
        assert len(tr.n)==len(tr.total_copies)==len(tr.max_k)==61
        assert len(tr.ledgers)==len(tr.u)==60
        assert tr.obs_ticks==tuple(range(0,60,2)) and len(tr.y)==30
        assert tr.u[::2] == tr.u[1::2]
        assert tr.E_T == sum(tr.u)
        assert tr.D_T == sum(tr.n)/(61*400)
        assert tr.tau_exit == next((t for t,n in enumerate(tr.n) if n>400),None)
        assert tr.R_T == int(max(tr.n)>400)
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


@pytest.mark.parametrize("kernel,rho", ARMS)
def test_synchronous_linear_baseline(kernel,rho,monkeypatch):
    # Isolated linear limit with positive copy prices and no application penalty.
    c = dict(CFG["scenarios"][S1], gamma_burden=0)
    monkeypatch.setitem(CFG["scenarios"], "linear_fixture", c)
    p = dict(P,T=4,p0=1,d0=0,d_max=0,B=10**6)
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
    assert tr.n[1]==P["N_fail"] and tr.tau_exit==2


def test_extinction_and_uncoupled_flux():
    p=dict(P,T=4,d0=1)
    tr=engine.run(policies.policy_by_name("CIS"),kernel=k.EXACT,scenario=S1,init=DET,
                  rng=stream(k.EXACT,split="extinction"),process=p)
    assert tr.n[1:]==(0,)*4 and tr.max_k[1:]==(None,)*4
    assert tr.E_T==p["T"] and tr.ledgers[0].E_maint>0 and tr.ledgers[1].phi_M==1
    start=np.full(128,6)
    end,entry=engine.step(start,0,stream(k.UNCOUPLED),kernel=k.UNCOUPLED,
                          scenario=S0,process=dict(P,d0=0,p0=1))
    assert entry.absolute_flux>0
    assert int(end.sum()-2*start.sum())==entry.copy_residual


def test_no_clip_and_overflow_is_explicit():
    big = 2**54 + 11
    a,b=k.sample(k.ZERO_FREE,[big],stream(k.ZERO_FREE))
    assert int(a[0])+int(b[0])==2*big and min(a[0],b[0])>2**53
    with pytest.raises(OverflowError):
        k.sample(k.EXTREME,[2**62],stream(k.EXTREME))


class InOrder:
    def random(self,n):
        return np.zeros(n)

    def permutation(self,values):
        return values


def test_lottery_skips_expensive_survivor_and_accepts_exact_balance():
    # Maintenance costs 4 in S1. A 6-RU request loses, then an exact 2-RU request wins.
    state,entry=engine.step(np.array([100,0]),0,InOrder(),kernel=k.EXACT,scenario=S1,
                            process=dict(P,B=6,d0=0,p0=1))
    assert entry.applicants==2 and entry.divisions==1 and entry.B_unused==0
    assert state.tolist()==[100,0,0]
    _,entry=engine.step(np.array([100,0]),0,InOrder(),kernel=k.EXACT,scenario=S1,
                        process=dict(P,B=2,d0=0,p0=1))
    assert entry.phi_M==0.5 and entry.E_rep==0 and entry.E_maint==2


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
        assert (len(types)-nr,nr)==(160,40)
    else:
        assert nr==rng().binomial(200,0.20)
    policy=policies.policy_by_name("AT_Ref")
    tr=engine.run(policy,kernel=k.EXACT,scenario=S1,init=init,rng=rng())
    ref=s.rollout_closed_loop(theta,policy,rng=rng(),scenario=S1,init=init)
    assert asdict(tr)==asdict(ref)


def test_binomial_initial_variance_exact():
    class RequireBinomial:
        def binomial(self,n,p):
            assert (n,p)==(200,0.2)
            return 37
    for theta in (None,s.Theta.exact(RAND)):
        assert np.count_nonzero(engine.initialize(RAND,RequireBinomial(),theta=theta))==37
    n=P["N0"]
    q=F(str(CFG["initial"][RAND]["p_R"]))
    masses=[math.comb(n,j)*q**j*(1-q)**(n-j) for j in range(n+1)]
    assert sum(masses)==1 and sum((j-n*q)**2*m for j,m in enumerate(masses))==32


def test_policies_exposure_and_negative_boundary():
    q=CFG["Q3"]
    forced=policies.candidates(q["forced_class"])
    nested=policies.candidates(q["nested_class"])
    cis=policies.policy_by_name("CIS")
    assert len(forced)==16 and len(nested)==33
    assert set(forced)<set(nested) and cis in nested and cis not in forced
    for pi in forced:
        u=()
        for t in range(0,P["T"],P["delta_obs"]):
            u+=(pi.select_action(t,(1000,)*(t//P["delta_obs"]+1),u),)*P["delta_obs"]
        assert u.count(0)>=q["m"] and not any(u[q["max_on"]:q["max_on"]+q["m"]])
    def path(policy):
        return engine.run(policy,kernel=k.BINOMIAL,scenario=S1,init=DET,
                          rng=stream(k.BINOMIAL,split="identical"))
    assert path(cis)==path(policies.Periodic(P["T"],1))
    exp=[P["T"]/2]*CFG["budget"]["M_train"]
    assert policies.constant_from_training(exp,split="train").dose==0.5
    with pytest.raises(ValueError):
        policies.constant_from_training(exp,split="test")


def test_seed_guard_and_replay():
    with pytest.raises(PermissionError):
        stream(k.EXACT,pool="confirm_reserved_pool")
    with pytest.raises(ValueError):
        stream(k.EXACT,split="a|b")
    assert len({stream(k.EXACT,split=spl).bit_generator.random_raw()
                for spl in ("train","val","test","iid_pred","iid_test")})==5
    def replay():
        tr=engine.run(policies.policy_by_name("Intermittent_8on_6off"),kernel=k.BINOMIAL,
                      scenario=S0,init=DET,rng=stream(k.BINOMIAL,split="replay"))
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
    assert a[0]==pytest.approx(-s.observation_logpmf(200,200,P))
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
    a=np.arange(200)[:,None]+np.zeros((200,30))
    b=a[::-1]+20
    assert assessment.marginal_w1(a,b)==pytest.approx(.05)
    assert assessment.epsilon_y(a,b)==pytest.approx(.1)
    assert assessment.epsilon_y(a,a.copy())==.03
    with pytest.raises(ValueError):
        assessment.epsilon_y(a[:100],b)
    bands=assessment.simultaneous_bands([0,.1],np.tile([.01,.12],(10000,1)))
    assert np.allclose(bands,[[-.02,.02],[.08,.12]])
    unsigned=assessment.absolute_risk_bands([0,-.1],np.tile([.01,-.12],(10000,1)))
    assert np.allclose(unsigned,[[0,.02],[.08,.12]])
