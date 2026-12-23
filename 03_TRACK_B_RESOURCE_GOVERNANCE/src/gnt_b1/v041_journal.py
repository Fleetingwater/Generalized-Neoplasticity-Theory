"""Lossless v0.4.1 evaluator records, never exposed to a controller.

raw/JOB.jsonl indexes ticks/JOB.gz. Each path is an independent gzip member
containing one protocol-5 pickle of original objects, including exact rationals.
Use only with locally trusted logs and the sealed code. Tick.original and .slots
give both sides of the population update. Tick.costs[slot] gives base maintenance
and replication before protection. Tick.transfer is the region supplement and
4 * Tick.competition.opportunities[slot] is actual slot replication. Packet IDs
are (direction, r, n). Their outcomes, deadlines and actions join to dispositions
by (r, seq). The event prefix and trace[n] give every address including hop/draw.
"""
from contextlib import ExitStack
import gzip
from hashlib import sha256
import json
from math import ceil, sqrt
import pickle

from .config import BASE, CPU, ENDPOINTS, K, LOOKAHEAD, REGIONS, TIMEOUT
from .rng import REGISTRY as OLD_REGISTRY, UNIT
from .v041_rng import POOL, SPEC

MARK = "EXPLORATORY ONLY — NOT CONFIRMATION"
ENV = dict(e0="e00", low_fast="e01", high_slow="e10", e1="e11")
ENTRY = dict(zip((BASE,) + ENDPOINTS, ("z0", "mm", "mp", "pm", "pp"), strict=True))
COSTS = "task replication maintenance sense comm response decision upkeep move waste".split()


def _check(valid, message):
    if not valid:
        raise ValueError(message)


def _vector(values):
    return "|".join(map(str, values))


def _add(m, x, y):
    m[0] += 1
    m[1] += x
    m[2] += y
    m[3] += x*x
    m[4] += y*y
    m[5] += x*y


def _corr(m):
    n, x, y, xx, yy, xy = m
    product = (n*xx - x*x) * (n*yy - y*y)
    return (n*xy - x*y) / sqrt(product) if product > 0 else None


def _check_flight(f, cfg, n, direction):
    _check(f.n == n and f.direction == direction and f.r in REGIONS
           and f.path == cfg.path(f.r, direction) and f.clock == cfg.clock == "continuous",
           "Incorrect packet ID, route or clock")
    sent = n if direction == "up" else n + CPU
    due = ceil(sent + f.tau)
    _check(f.sent == sent and f.k == due - n and 1 <= f.k <= TIMEOUT,
           "Incorrect send or eligibility time")
    if f.lost:
        _check(f.arrival is f.due is None, "Lost packet received a timestamp")
    else:
        _check(f.arrival == sent + f.tau and f.due == due, "Arrival before legal delivery")
    if f.hop_p:
        _check(len(f.path) == len(f.hop_p) == len(f.hop_lost)
               and any(f.hop_lost) == f.lost, "Missing physical hop")


class _Protocol:
    """Reconcile independent permit, observation, timeout and action histories."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.plans = {n: set(REGIONS) for n in range(LOOKAHEAD)}
        self.expected = {(r, n) for n in range(LOOKAHEAD) for r in REGIONS}
        self.inbox = {}
        self.down = {}
        self.watermark = [-1] * K
        self.permits = 0
        self.requests = 0

    def verify(self, t):
        n, x, b = t.n, t.exchange, t.receipt
        _check(self.plans.pop(n, set()) == {m.flight.r for m in x.samples}
               and b.sense == len(x.samples), "Unscheduled or missing sample")
        for m in x.samples:
            f = m.flight
            _check_flight(f, self.cfg, n, "up")
            if not f.lost:
                self.inbox.setdefault(f.due, set()).add((f.r, n))
        inputs = {(r, seq) for r in REGIONS for seq in x.update.inputs[r]}
        _check(inputs == self.inbox.pop(n, set()) and inputs <= self.expected
               and not any(x.update.late), "Ineligible observation")
        self.expected -= inputs
        expired = {(r, seq) for r, seq in self.expected if seq + TIMEOUT == n}
        _check(expired == {(r, seq) for r in REGIONS for seq in x.update.timeouts[r]},
               "Timeout before receipt or wrong expiry")
        self.expected -= expired
        _check(len(x.commands) == K and sum(x.traffic) == b.comm, "Invalid path charges")
        for r, cmd in enumerate(x.commands):
            f = cmd.flight
            _check_flight(f, self.cfg, n, "down")
            visible = REGIONS if self.cfg.architecture == "central" else (r,)
            ids = tuple((i, seq) for i in visible for seq in x.update.inputs[i])
            _check(f.r == r and cmd.inputs == ids and cmd.latest == x.update.latest[r],
                   "Ineligible controller inputs")
            if cmd.decision.request:
                self.requests += 1
                self.expected.add((r, n + LOOKAHEAD))
            end = n + TIMEOUT if f.lost else f.due
            self.down.setdefault(end, {})[r, n] = cmd

        due = self.down.pop(n, {})
        _check(len(due) == len(x.resolved) and due.keys() == {(d.r, d.seq) for d in x.resolved},
               "Missing or duplicate command disposition")
        newest = self.watermark.copy()
        for (r, seq), cmd in due.items():
            if not cmd.flight.lost:
                newest[r] = max(newest[r], seq)
                if cmd.decision.request:
                    self.plans.setdefault(seq + LOOKAHEAD, set()).add(r)
                    self.permits += 1
        winners = tuple(i if i > old else -1 for i, old in zip(newest, self.watermark))
        self.watermark = newest
        _check(winners == x.accepted == t.accepted, "Illegal adoption")
        for d in x.resolved:
            f = due[d.r, d.seq].flight
            winner = winners[d.r] == d.seq
            reason = "expired" if f.lost else "accepted" if winner else "superseded"
            _check(d.reason == reason and d.execute == (n if winner else None),
                   "Execution timestamp on unaccepted action")
        actual = tuple((r, seq) for r, seq in enumerate(winners)
                       if seq >= 0 and due[r, seq].decision.protect)
        _check(actual == b.executed == tuple((r, winners[r]) for r in REGIONS if x.protected[r]),
               "Unfunded or unexecuted protection")
        _check(all(a >= 0 and (a == 0 or x.protected[r]) for r, a in enumerate(t.transfer)),
               "Positive transfer without legal adoption")


def _audit(sim):
    """Validate the complete ledger chain, not a rounded path-level residual."""
    s, rows = sim.state, sim.rows
    cfg = s.cfg
    _check(len(rows) == s.n == cfg.T + 1 and len(sim.prelude) == (22 if cfg.pulse else 0),
           "Incomplete window")
    if s.rng.pool != UNIT:
        _check(s.rng.pool == POOL and s.rng.trace.keys() == set(range(s.n))
               and all(keys and len(keys) == len(set(keys)) for keys in s.rng.trace.values()),
               "Missing or duplicate event addresses")
    protocol = _Protocol(cfg)
    carry = (0, 0, 0)
    totals = dict.fromkeys(COSTS, 0)
    outstanding = set()
    for n, t in enumerate((*sim.prelude, *rows), -len(sim.prelude)):
        b = t.receipt
        _check(t.n == b.n == n and b.B == cfg.B and (b.S0, b.J0, b.Q0) == carry,
               "Discontinuous ledger")
        b.assert_conservation()
        carry = b.S, b.J, b.Q
        if n < 0:
            continue
        protocol.verify(t)
        settled = set(b.released) | set(b.executed)
        _check(settled <= outstanding and not set(b.released).intersection(b.executed)
               and b.committed == tuple((r, n) for r in REGIONS
                                         if t.exchange.commands[r].decision.protect),
               "Unmatched commitment")
        outstanding = (outstanding - settled) | set(b.committed)
        _check(outstanding == set(b.outstanding), "Wrong carried command IDs")
        for key in COSTS:
            totals[key] += getattr(b, key)
    last = rows[-1].receipt
    _check(s.ledger.Q == 0 and sim.cancelled == last.Q and s.ledger.S == last.S
           and s.ledger.J == last.J + sim.cancelled, "Terminal cancellation mismatch")
    residual = cfg.B * s.n + rows[0].receipt.J0 - sum(totals.values()) - s.ledger.S - s.ledger.J
    _check(residual == 0, "Window spending mismatch")
    return dict(residual=int(residual), permits=protocol.permits, requests=protocol.requests,
                **{key: float(value) for key, value in totals.items()})


def _summary(sim, exp):
    s, rows = sim.state, sim.rows
    cfg = s.cfg
    audit = _audit(sim)
    y = sim.summary()
    _check(rows[-1].D_T == y.D_T and rows[-1].tau_V == y.tau_V, "Stale functional readout")
    desc_ok = exp == "B" and cfg.stage == "I"
    total_slots = 0
    redraw, actual, born = ([0]*6 for _ in range(3))
    sequence = []
    count = dict.fromkeys((
        "opportunities births attempts mutations changed deaths moves actions received updates "
        "drops timeouts expired superseded sent desc_births desc_exposure desc_attempts released "
        "committed positive_transfers samples saturated near_protection_01 near_protection_05 "
        "near_sampling_01 near_sampling_05"
    ).split(), 0)
    for t in rows:
        x, pop = t.exchange, t.competition
        count["committed"] += len(t.receipt.committed)
        count["released"] += len(t.receipt.released)
        count["opportunities"] += len(pop.opportunities)
        count["attempts"] += len(pop.attempts)
        count["births"] += len(pop.births)
        count["moves"] += int(bool(t.migration))
        count["deaths"] += len(pop.deaths)
        count["actions"] += sum(x.protected)
        count["received"] += sum(map(len, x.update.inputs))
        count["updates"] += sum(v is not None for v in x.update.updated)
        count["timeouts"] += sum(map(len, x.update.timeouts))
        count["expired"] += sum(z.reason == "expired" for z in x.resolved)
        count["superseded"] += sum(z.reason == "superseded" for z in x.resolved)
        count["mutations"] += sum(z.redrawn for z in pop.births)
        count["changed"] += sum(z.changed for z in pop.births)
        count["sent"] += len(x.samples) + len(x.commands)
        count["drops"] += sum(m.flight.lost for m in x.samples + x.commands)
        count["samples"] += len(x.samples)
        count["saturated"] += t.f.count(1)
        # One hex digit per tick, bit r means a strictly positive transfer.
        mask = sum(1 << r for r, value in enumerate(t.transfer) if value > 0)
        sequence.append(format(mask, "x"))
        count["positive_transfers"] += mask.bit_count()
        for cmd in x.commands:
            score = cmd.decision.score
            a, b = score.numerator, score.denominator
            dist_p, dist_s = abs(5*a - b), abs(2*a - b)
            count["near_protection_01"] += 20 * dist_p < b
            count["near_protection_05"] += 4 * dist_p < b
            count["near_sampling_01"] += 50 * dist_s < b
            count["near_sampling_05"] += 10 * dist_s < b
        total_slots += len(t.original)
        if desc_ok:
            count["desc_exposure"] += sum(u.founder == (-1, 2, 0) for u in t.original.values())
            count["desc_attempts"] += sum(t.original[k].founder == (-1, 2, 0) for k in pop.attempts)
            count["desc_births"] += sum(z.child.founder == (-1, 2, 0) for z in pop.births)
        elif exp == "B":
            for (r, j), cost in t.costs.items():
                shift = float(cost.rep)/2 if x.protected[r] else 0.
                _add(actual, float(cost.rep)-shift, float(cost.maint)+shift)
            for z in pop.births:
                pair = float(z.child.z.rep), float(z.child.z.maint)
                _add(born, *pair)
                if z.redrawn:
                    _add(redraw, *pair)
    if not desc_ok:
        for key in ("desc_births", "desc_exposure", "desc_attempts"):
            count[key] = None
    desc = sum(u.founder == (-1, 2, 0) for u in s.slots.values())
    first = rows[0].exchange.samples[2].flight
    waits = [w for w in y.response if w is not None]
    scores = K * len(rows)
    parts = {}
    for tag, n in (("32", 32), ("_exit", y.tau_V if y.exit_indicator else len(rows))):
        before = rows[n-1].D_T if 0 < n <= len(rows) else 0
        current = sum(rows[n].loss) if n < len(rows) else 0
        parts.update({f"D_pre{tag}": float(before), f"D_at{tag}": float(current),
                      f"D_post{tag}": float(y.D_T - before - current)})
    return dict(
        stage=cfg.stage, L=cfg.L, env=ENV[cfg.environment], mode=cfg.mode,
        arch=cfg.architecture, sampling=cfg.sampling, entry=ENTRY[cfg.entry], rho=str(cfg.rho),
        rep=s.rng.replicate, tau=y.tau_V if y.exit_indicator else None, exit=y.exit_indicator,
        D=float(y.D_T), loss=float(y.normalized_loss), D1=float(y.components[0]),
        D2=float(y.components[1]), mse=float(y.mse), age=float(y.age), never=float(y.never_seen),
        lag=float(y.B_lag), wait=float(y.conditional_wait) if waits else None,
        eligible=len(waits), censored=sum(w.censored for w in waits), wait_sum=sum(w.wait for w in waits),
        recovery=y.recovery, recovery_censored=int(y.recovery is None) if cfg.pulse else None,
        first_change=_vector(s.first_change or ()), first_p=float(first.p), first_lost=int(first.lost),
        first_k=first.k, first_sigma=float(first.sigma), first_tau=float(first.tau),
        f0=float(rows[0].f[2]), h0=float(rows[0].h[2]), desc_count=desc if desc_ok else None,
        desc_rate=count["desc_births"]/count["desc_exposure"] if desc_ok else None,
        desc_share=desc/len(s.slots) if desc_ok and s.slots else None,
        desc_ru_share=count["desc_exposure"]/total_slots if desc_ok else None,
        corr_redraw=_corr(redraw), corr_invest=_corr(actual), corr_born=_corr(born),
        mutation_opportunities=count["births"] if cfg.mu > 0 else 0,
        S_end=float(s.ledger.S), J_end=float(s.ledger.J), Q_cancel=int(sim.cancelled),
        prelude=_vector(s.pre_cost), J_start=float(rows[0].receipt.J0),
        exact=_vector((y.D_T, y.normalized_loss, y.mse, y.age, y.B_lag)),
        positive=count["positive_transfers"], A_plus=count["positive_transfers"]/scores,
        protections="".join(sequence), saturation=count["saturated"]/scores,
        permits_initial=K * LOOKAHEAD, ticks=len(rows), **parts, **count, **audit,
    )


class Journal:
    """Exclusive append-only files. Failed audits leave the raw member in place."""

    def __init__(self, output_directory, job):
        self.root, self.job = output_directory, job
        self.count = 0

    def __enter__(self):
        with ExitStack() as stack:
            self.raw = stack.enter_context((self.root / "ticks" / (self.job + ".gz")).open("xb"))
            self.index = stack.enter_context((self.root / "raw" / (self.job + ".jsonl")).open(
                "x", encoding="utf-8"))
            self.stack = stack.pop_all()
        return self

    def __exit__(self, *exc):
        self.stack.close()

    def record(self, sim, exp, branch, *, snapshots, seconds, pulse="none", timing="none",
               source_id="", fork=None, shared_seconds=0.):
        s, rng = sim.state, sim.state.rng
        _check(all(getattr(x, "control", None) is None for x in snapshots.values()),
               "Store shared pre-intervention snapshots only, not control libraries")
        rid = f"{self.job}-{self.count:04}"
        self.count += 1
        identity = dict(label=MARK, run_id=rid, exp=exp, branch=branch, pulse=pulse,
                        timing=timing, source_id=source_id, fork=fork)
        if rng.pool == UNIT:
            domain, seed_id = OLD_REGISTRY["pools"][UNIT]["domain_sha256"], rng.replicate
        else:
            domain, seed_id = SPEC["domain_sha256"], rng.seed_id
        data = dict(**identity, pool=rng.pool, replicate=rng.replicate, cfg=s.cfg, prelude=sim.prelude, snapshots=snapshots,
                    rows=sim.rows, ledger=s.ledger, cancelled=sim.cancelled,
                    event_prefix=(domain, rng.stage, rng.batch, rng.design, seed_id),
                    trace=getattr(rng, "trace", {}))
        blob = gzip.compress(pickle.dumps(data, protocol=5), compresslevel=1, mtime=0)
        start = self.raw.tell()
        self.raw.write(blob)
        self.raw.flush()
        row = dict(**identity, pool=rng.pool, seed_id=seed_id, batch=rng.batch, design=rng.design,
                   seconds=seconds, shared_seconds=shared_seconds, raw_offset=start,
                   raw_bytes=len(blob), raw_sha256=sha256(blob).hexdigest(), **_summary(sim, exp))
        self.index.write(json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n")
        self.index.flush()
        return row
