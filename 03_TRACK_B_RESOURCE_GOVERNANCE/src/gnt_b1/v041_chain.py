"""§4.2 single-packet audit. Trace message IDs, never pair unrelated time series.

The full journals retain all paths. Return the first complete time-compatible
witness in decision/region order for this pair, not a claim of pure mediation.
"""
from fractions import Fraction as F

from .channel import parameters
from .config import ANOMALY, LOOKAHEAD, REGIONS, TIMEOUT
from .v041_engine import config041, pulse_difference
from .v041_gate import require
from .v041_rng import POOL


def _identity(sim):
    s = sim.state
    rng = s.rng
    require(s.cfg == config041(pulse=True) and not s.rescue and s.control is None
            and s.substitute is None and s.n == len(sim.rows) == 128
            and s.pre_cost == (0, 32) and len(sim.prelude) == 22
            and sim.prelude[-2].receipt.maintenance == 32, "Wrong single-packet history")
    require((rng.pool, rng.mode, rng.stage, rng.batch, rng.design) ==
            (POOL, "exploration", "II", "exploration", "paired")
            and type(rng.replicate) is int and 0 <= rng.replicate < 128,
            "Wrong single-packet stream")
    return rng.replicate


def _check_pair(late, packet):
    rep = _identity(late)
    require(rep == _identity(packet) and late.prelude == packet.prelude
            and late.state.rng.trace[0] == packet.state.rng.trace[0],
            "Different repeats, addresses or histories")
    a, b = late.rows[0], packet.rows[0]
    require(a.h == b.h and a.x == b.x == (0,)*4 and a.original == b.original
            and a.receipt == b.receipt and a.exchange.commands == b.exchange.commands
            and a.exchange.samples[:2] + a.exchange.samples[3:] ==
            b.exchange.samples[:2] + b.exchange.samples[3:], "Changed initial information or costs")
    natural, swapped = a.exchange.samples[2], b.exchange.samples[2]
    require(natural.innovation == swapped.innovation, "Noise innovation not paired")
    early_h = a.h[:2] + (a.h[2] - pulse_difference("maintenance"), a.h[3])
    for sample, h in ((natural, a.h), (swapped, early_h)):
        f = sample.flight
        p = parameters(2, "up", (2, 2, 3), h)
        require((f.n, f.r, f.direction, f.k) == (0, 2, "up", 3)
                and (f.sigma, f.p, f.tau, f.hop_p) == (p.sigma, p.p, p.tau, p.hop_p)
                and sample.y == f.sigma * sample.innovation, "Wrong initial uplink")
    require(all(not x or y for x, y in zip(natural.flight.hop_lost, swapped.flight.hop_lost,
                                           strict=True)), "Non-nested maintenance losses")
    for branch, sim in enumerate((late, packet)):
        for n, t in enumerate(sim.rows):
            require(t.n == n and t.receipt.residual == 0, "Invalid chain time or balance")
            for msg in t.exchange.samples + t.exchange.commands:
                f = msg.flight
                changed = branch == 1 and (n, f.r, f.direction) == (0, 2, "up")
                require(f.origin == ("single_packet" if changed else "endo"),
                        "Unexpected channel intervention")
    return rep


def _fresh(rows, n, r):
    """Mode I. A physical arrival only counts when selected for the legal estimate."""
    t = rows[n]
    update = t.exchange.update
    seq = update.updated[r]
    old = rows[n-1].estimates[r] if n else 0
    if seq is None:
        require(t.estimates[r] == old, "Estimate changed without an observation")
        return None
    require(0 <= seq < n <= seq + TIMEOUT and seq in update.inputs[r]
            and seq == update.latest[r], "Invalid estimator input")
    sample = next(m for m in rows[seq].exchange.samples if m.flight.r == r)
    require(sample.flight.due == n and not sample.flight.lost
            and t.estimates[r] == min(F(1), max(F(0), F(sample.y))),
            "Unreceived or incorrectly projected sample")
    return r, seq


def _score(t, r):
    value = 3*t.estimates[r]/4 + sum(t.estimates)/16
    decision = t.exchange.commands[r].decision
    require(decision.score == value and decision.protect == (value >= ANOMALY),
            "Protection is inconsistent with the legal CA score")
    return value


def _arrived(rows, n, r, *, adoption):
    cmd = rows[n].exchange.commands[r]
    f = cmd.flight
    require((f.n, f.r, f.direction) == (n, r, "down"), "Wrong command ID")
    k = f.due
    if f.lost or k is None or k >= len(rows):
        return None
    require(n < k <= n + TIMEOUT, "Expired command used")
    t = rows[k]
    d = next((d for d in t.exchange.resolved if (d.r, d.seq) == (r, n)), None)
    require(d is not None and d.reason in ("accepted", "superseded"), "Unresolved delivery")
    if not adoption:
        return k  # Even a superseded action can register the sampling permit.
    if d.reason != "accepted":
        return None
    require(d.execute == k and t.accepted[r] == n and t.exchange.protected[r]
            and (r, n) in rows[n].receipt.committed and (r, n) in t.receipt.executed
            and t.transfer[r] == sum(c.rep for (i, _), c in t.costs.items() if i == r)/2,
            "Invalid protection execution or RU transfer")
    return k


def _trace(rows):
    # Keys are (region, send tick). Subsequent entries require an earlier
    # differential sampling request and an on-time permit for exactly n+5.
    pending = {(2, 0): []}
    active = {}
    for n, pair in enumerate(zip(*rows, strict=True)):
        diff = [pair[0].estimates[r] - pair[1].estimates[r] for r in REGIONS]
        for r in REGIONS:
            fresh = tuple(_fresh(branch, n, r) for branch in rows)
            if not diff[r]:
                active.pop(r, None)
            elif fresh != (None, None):
                active.pop(r, None)
                source = next((key for key in fresh if key in pending), None)
                if source is not None:
                    active[r] = pending[source] + [
                        dict(uplink=source, used_at=n, fresh=fresh, estimate_delta=str(diff[r]))]
            # No fresh update in either branch preserves the legal memory link.
        if not active:
            continue
        for r in REGIONS:
            commands = [t.exchange.commands[r] for t in pair]
            actions = [c.decision for c in commands]
            score = _score(pair[0], r) - _score(pair[1], r)
            # Central pooling uses all four regions, with positive coefficients.
            src = next((i for i in active if diff[i] * score > 0), None)
            if src is None:
                continue
            edge = dict(command=(r, n), contributing_region=src, score_delta=str(score))
            if actions[0].request != actions[1].request and n + LOOKAHEAD < len(rows[0]):
                j = int(actions[1].request)
                require(j == int(score < 0), "Sampling request not on the common innovation")
                due = _arrived(rows[j], n, r, adoption=False)
                if due is not None:
                    pending[r, n+LOOKAHEAD] = active[src] + [
                        dict(**edge, permit_at=due, requesting_branch=j)]
            if actions[0].protect == actions[1].protect:
                continue
            j = int(actions[1].protect)
            k = _arrived(rows[j], n, r, adoption=True)
            if k is None:
                continue
            shift = [branch[k].transfer[r] for branch in rows]
            if shift[j] <= 0 or shift[0] == shift[1]:
                continue
            # Step 3 has already settled at execution. A difference in D carried
            # from an earlier tick does not constitute a new loss difference.
            for m in range(k+1, len(rows[0])):
                delta = sum(rows[0][m].loss) - sum(rows[1][m].loss)
                if delta:
                    return dict(order=["late_natural", "late_packet"], difference="first_minus_second",
                                links=active[src], **edge, protecting_branch=j, executed_at=k,
                                transfer_delta=str(shift[0] - shift[1]), loss_at=m,
                                loss_delta=str(delta), interpretation="time_compatible_only")
    return None


def packet_chain(late, packet):
    """Use only the two completed, protocol-audited members of the same CA pair."""
    rep = _check_pair(late, packet)
    evidence = _trace((late.rows, packet.rows))
    if evidence is not None:
        return dict(rep=rep, **evidence)
    return None
