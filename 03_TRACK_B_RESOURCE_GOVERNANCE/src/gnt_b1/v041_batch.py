"""Fixed within-cell schedule. Only the sealed entry point supplies production jobs."""
from collections import defaultdict
from copy import copy, deepcopy
from dataclasses import replace
from fractions import Fraction as F
import json
from math import comb
from time import monotonic

from .channel import Calibration, Donor, baseline_config, calibration_id, donor_id
from .config import BASE, HEALTHY, REGIONS, TIMEOUT
from .simulator import coarse
from .v041_chain import packet_chain
from .v041_engine import Simulator041, pulse_difference
from .v041_gate import require
from .v041_journal import Journal, MARK
from .v041_plan import Admission, HISTORIES, KINDS, REPS, check_clock
from .v041_rng import Events041


def save(path, data):
    with path.open("x", encoding="utf8") as out:
        json.dump(dict(label=MARK, **data), out, ensure_ascii=False,
                  separators=(",", ":"), allow_nan=False)
        out.write("\n")


def channel_laws(cal, target):
    """Check exact joint (eligibility, success) mass, not a sampled histogram."""
    rms, mean = cal.rms(), cal.mean()
    require(len(cal.layers) == 8, "Missing channel stratum")
    report = []
    for (r, path, direction, phase), layer in cal.layers.items():
        require(path == target.path(r, direction), "Wrong stratum")
        observed = defaultdict(F)
        total = len(layer.rows)
        for f in layer.rows:
            late = f.tau > TIMEOUT if direction == "up" else f.k > TIMEOUT
            observed[f.k, "timeout" if late else "success"] += 1 - f.p
            observed[f.k, "lost"] += f.p
        law = rms.effective_law(r, direction)
        require({k: v / total for k, v in observed.items()} == law
                and sum(law.values()) == 1 and layer.sigma2 >= layer.mean.sigma**2,
                "Joint RMS law mismatch")
        report.append(dict(r=r, path=path, direction=direction, phase=str(phase),
                           sends=total, sigma2=str(layer.sigma2),
                           mean=[str(getattr(layer.mean, k)) for k in ("sigma", "p", "tau")],
                           second_minus_first=(list(map(str, layer.second_minus_first))
                                               if layer.second_minus_first else None),
                           mean_law={str(k): str(v) for k, v in mean.effective_law(r, direction).items()},
                           rms_law={str(k): str(v) for k, v in law.items()}))
    return report


def clone(sim):
    # Earlier, fully settled evaluator rows are read-only. The live state,
    # unfinished book, queues, memory, and event trace are disjoint copies.
    alt = copy(sim)
    alt.state = deepcopy(sim.state)
    alt.rows = list(sim.rows)
    alt.prelude = list(sim.prelude)
    require(alt.state == sim.state and alt.state.rng is not sim.state.rng, "Unequal fork")
    return alt


def _run(sim):
    while sim.state.n <= sim.state.cfg.T:
        sim.step()


def _source(cfg, rep, batch):
    design = calibration_id(cfg) if batch == "calibration" else donor_id(cfg)
    return Simulator041(baseline_config(cfg), Events041("II", rep, batch, design))


def _calibrate(journal, cfg, budget):
    runs = []
    for i in range(256):
        budget.claim(("calibration", i, "none", "none", "endo"))
        start = monotonic()
        sim = _source(cfg, i, "calibration")
        _run(sim)
        journal.record(sim, "calibration", "endo", snapshots={}, seconds=monotonic()-start)
        sends = [m.flight for t in sim.rows for m in t.exchange.samples + t.exchange.commands]
        # Keep only the source identity and actual sends; trace already logged.
        runs.append((replace(sim.state.rng), sim.state.cfg, sends))
    cal = Calibration.from_runs(runs, cfg)
    save(journal.root / f"{journal.job}.laws.json",
         dict(layers=channel_laws(cal, cfg), unsent=cal.unsent))
    return cal


def _packet_check(early, late, swapped):
    a, b, z = early.rows[0], late.rows[0], swapped.rows[0]
    require(b.x == z.x and b.exchange.commands == z.exchange.commands
            and b.next_h == z.next_h and b.receipt == z.receipt
            and late.state.rng.trace[0] == swapped.state.rng.trace[0],
            "Single-packet substitution changed other events")
    for r in REGIONS:
        recipient = z.exchange.samples[r]
        if r == 2:
            source = a.exchange.samples[r]
            require(recipient.innovation == source.innovation == b.exchange.samples[r].innovation
                    and recipient.flight.origin == "single_packet"
                    and replace(recipient.flight, origin="endo") == source.flight,
                    "First uplink snapshot or common innovation mismatch")
        else:
            require(recipient == b.exchange.samples[r], "Other uplink changed")


def check_projections(left, right, kind):
    """Verify the actual entrance to the two restricted projections, before any send.

    Coarse equality is stronger than equality of C0. Neither the omitted h nor
    these evaluator-only proxies are supplied to controller code.
    """
    require(coarse(left) == coarse(right) and right.h[2] - left.h[2] == pulse_difference(kind)
            and left.frame.f == HEALTHY and left.ledger.J == right.ledger.J == 6568,
            "Unequal projected states")
    expected = (0, 32) if kind == "maintenance" else (32, 0)
    require(left.pre_cost == expected and left.frame.book.q == 8, "Wrong entrance prices")
    for r in REGIONS:
        group = [left.slots[r, j] for j in range(8)]
        require(len({u.founder for u in group}) == 8 and all(
            u.founder == u.uid == (-1, r, j) and u.z == BASE for j, u in enumerate(group)),
            "Row 1 ancestry or composition mismatch")
        q = left.frame.book.q
        amounts = [left.frame.costs[r, j] for j in range(8)]
        require(all(c.maint / q == c.rep / q == F(1, 4) for c in amounts),
                "Row 1 expenditure projection")
        y = sum((r, j) not in left.slots for j in range(2, 8))
        counts = (7 - y, y, 0, 1)
        require(counts == (7, 0, 0, 1) and 1 - F(comb(8-y-2, 2), comb(6, 2)) == 0,
                "Row 2a current gate mismatch")


def _a(journal, cfg, budget):
    cal = _calibrate(journal, cfg, budget)
    chains = []
    for i in REPS:
        budget.claim(("donor", i, "none", "none", "endo"))
        start = monotonic()
        source = _source(cfg, i, "donor")
        _run(source)
        sid = journal.record(source, "donor", "endo", snapshots={},
                             seconds=monotonic()-start)["run_id"]
        donor = Donor.from_snapshots((t.h for t in source.rows), source.state.rng,
                                     cfg, source_config=source.state.cfg)
        for kind in KINDS:
            for when in HISTORIES:
                budget.claim(("A", i, kind, when, "endo"))
            pair = [Simulator041(cfg, Events041("II", i), pulse=(kind, when)) for when in HISTORIES]
            left, right = (s.checkpoint() for s in pair)
            check_projections(left, right, kind)
            budget.claim(("A", i, kind, "late", "packet"))
            packet = pair[1].single_packet(pair[0])
            require(replace(packet.state, substitute=None) == right, "Unequal single packet X*")
            for when, sim, x in zip(HISTORIES, pair, (left, right), strict=True):
                def log(branch, path, ref=""):
                    check_clock(budget.deadline)
                    start = monotonic()
                    _run(path)
                    return journal.record(path, "A", branch, snapshots={"step3": x}, fork=0,
                                          pulse=kind, timing=when, source_id=ref,
                                          seconds=monotonic()-start)["run_id"]

                budget.claim(("A", i, kind, when, "rescue"))
                rescue = clone(sim)
                require(sim.state == rescue.state == x, "Unequal rescue X*")
                rescue.state.rescue = True
                rid = log("endo", sim)
                log("rescue", rescue, rid)
                if when == "late":
                    pid = log("packet", packet, rid)
                    _packet_check(pair[0], sim, packet)
                    if (kind, cfg.mode, cfg.architecture, cfg.sampling) == (
                            "maintenance", "I", "central", "adaptive"):
                        witness = packet_chain(sim, packet)
                        if witness is not None:
                            chains.append(dict(witness, natural_id=rid, packet_id=pid))
                for mapping in (cal.mean(), cal.rms(), donor):
                    budget.claim(("A", i, kind, when, mapping.kind))
                    alt = Simulator041(cfg, Events041("II", i), mapping, pulse=(kind, when))
                    alt.start()
                    require(replace(alt.state, control=None) == x, "Control changed physical X*")
                    log(mapping.kind, alt, sid if mapping is donor else journal.job)
    return chains


def _b(journal, cfg, budget):
    """Fork both interventions inside one natural traversal, including late first mutations."""
    cut = cfg.stage == "I" or cfg.rho == 0
    for i in REPS:
        budget.claim(("B", i, "none", "none", "endo"))
        start = monotonic()
        nat = Simulator041(cfg, Events041(cfg.stage, i))
        snapshots = {}
        rescue = matched = None
        if cfg.stage == "I":
            snapshots["entry"] = deepcopy(nat.state)
        for n in range(cfg.T + 1):
            nat.start()
            if cut and n == cfg.fork_tick:
                budget.claim(("B", i, "none", "none", "rescue"))
                snapshots["step3"] = deepcopy(nat.state)
                rescue = clone(nat)
                require(rescue.state == snapshots["step3"], "Rescue X* mismatch")
                rescue.state.rescue = True
            nat.before_migration()
            if cfg.stage == "II" and matched is None and nat.state.first_change is not None:
                budget.claim(("B", i, "none", "none", "matched"))
                uid = nat.state.first_change
                slot = uid[1:]
                require(uid[0] == n and nat.state.slots[slot].uid == uid, "Wrong first change")
                snapshots["before_reset"] = deepcopy(nat.state)
                matched = clone(nat)
                original = matched.state.slots[slot]
                matched.state.slots[slot] = original._replace(z=BASE)
                require(nat.state == snapshots["before_reset"], "Reset leaked into natural path")
            nat.finish()
        if cfg.stage == "II" and matched is None:
            require(nat.state.first_change is None, "Missing lineage intervention")
            budget.claim(("B", i, "none", "none", "matched"), no_event=True)
        rid = journal.record(nat, "B", "endo", snapshots=snapshots, seconds=monotonic()-start)["run_id"]
        for branch, alt, label in (("matched", matched, "before_reset"), ("rescue", rescue, "step3")):
            if alt is None:
                continue
            check_clock(budget.deadline)
            fork = alt.state.n
            start = monotonic()
            _run(alt)
            require(nat.rows[:fork] == alt.rows[:fork] and nat.rows[fork].loss == alt.rows[fork].loss
                    and nat.rows[fork].v == alt.rows[fork].v, "Early fork divergence")
            journal.record(alt, "B", branch, source_id=rid, fork=fork, snapshots={label: snapshots[label]},
                           seconds=monotonic()-start)
    return []


def perform(root, job, cfg, deadline):
    budget = Admission(cfg, deadline)
    start = monotonic()
    with Journal(root, job) as journal:
        chains = (_a if cfg.pulse else _b)(journal, cfg, budget)
        require(not budget.open and journal.count == budget.count, "Incomplete seat reconciliation")
    save(root / f"{job}.done.json", dict(paths=budget.count, no_event=len(budget.empty),
                                        chains=chains, seconds=monotonic()-start))
    check_clock(deadline)
