"""EXPLORATORY ONLY — NOT CONFIRMATION

Track B v0.3, one immutable output version. Execute from the track directory:
    python scripts/run_w4_exploration.py
    python scripts/run_w4_exploration.py --report
The second step reads finished paths only. Neither step edits the locked engine.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from fractions import Fraction as F
from math import sqrt
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from gnt_b1.channel import (Calibration, Donor, baseline_config, calibration_id, donor_id)
from gnt_b1.config import (ARMS, BASE, CALIBRATION_SIZE, Config, ENDPOINTS,
                           EXPLORATION_SIZE, REGIONS, RHOS)
from gnt_b1.rng import Events, EXPLORE, REGISTRY, SEAL
from gnt_b1.simulator import Simulator, coarse

OUT = ROOT / "outputs" / "w4_exploration_v0.1"
MARK = "EXPLORATORY ONLY — NOT CONFIRMATION"
DEGENERATE = "DEGENERATE_CONTROL_UNDERBUDGETED"
SPEC = "51bae9b0d7ca3bb6e2f028fdffd799bca42c91d0fd81cc7c59db1616fbfc1063"
COSTS = "task replication maintenance sense comm response decision upkeep move waste".split()
ENTRY = dict(zip((BASE,) + ENDPOINTS, ("z0", "mm", "mp", "pm", "pp")))
REPS = range(EXPLORATION_SIZE)
WORKERS = min(6, os.cpu_count() or 1)


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def opened(path):
    with path.open("x", encoding="utf-8", newline="") as f:
        f.write(MARK + "\n")
        yield f


def write_json(name, obj):
    with opened(OUT / name) as f:
        json.dump(obj, f, indent=2, ensure_ascii=False, default=str)
        f.write("\n")


def write_table(path, rows):
    keys = list(dict.fromkeys(k for row in rows for k in row))
    check(bool(keys), f"Empty table {path}")
    with opened(path) as f:
        writer = csv.DictWriter(f, keys, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_table(path):
    with path.open(encoding="utf-8", newline="") as f:
        check(f.readline().rstrip() == MARK, f"Missing boundary: {path}")
        yield from csv.DictReader(f)


def streams(config, i, batch="exploration", design="paired"):
    # No user-supplied pool, seed, trial count, or fallback to an engine default.
    return Events(stage=config.stage, replicate=i, pool=EXPLORE, batch=batch,
                  design=design, mode="exploration")


def corr(m):
    n, x, y, xx, yy, xy = m
    denominator = (n * xx - x*x) * (n * yy - y*y)
    return (n*xy - x*y) / sqrt(denominator) if denominator > 0 else None


def add(m, x, y):
    m[0] += 1
    m[1] += x
    m[2] += y
    m[3] += x*x
    m[4] += y*y
    m[5] += x*y


def vector(values):
    return "|".join(map(str, values))


def real(values):
    return "|".join(format(float(v), ".12g") for v in values)


TICK_KEYS = ("run_id n h f v estimates ages A M U task replication maintenance sense comm response "
             "decision upkeep move waste S J Q commitments releases accepted protections "
             "sends_tau_k_lost requested timeouts attempts deaths births redraws changes "
             "migration occupancy residual").split()


class Journal:
    """Chunked UTF-8 logs. Each run stays in one chunk, preserving tick order."""
    def __init__(self, job):
        self.job = job
        self.paths = []
        self.chunks = 0
        self.ticks = 0
        self.stream = None

    def close(self):
        if self.stream:
            self.stream.close()
            self.stream = None

    def start(self):
        if not self.stream or self.ticks >= 24576:
            self.close()
            self.chunks += 1
            self.ticks = 0
            self.name = f"{self.job}_{self.chunks:02}.csv"
            self.stream = (OUT / "ticks" / self.name).open("x", encoding="utf-8", newline="")
            self.stream.write(MARK + "\n")
            self.writer = csv.writer(self.stream, lineterminator="\n")
            self.writer.writerow(TICK_KEYS)

    def record(self, sim, y, exp, branch, elapsed, shared=0., pulse="none", timing="none",
               source_id="", fork=None):
        c, event = sim.state.cfg, sim.state.rng
        check(event.pool == EXPLORE and sim.state.n == c.T + 1, "Unsealed or incomplete run")
        check(sim.cancelled == sim.rows[-1].receipt.Q and not sim.state.ledger.Q, "Bad closure")
        rid = f"{self.job}-{len(self.paths):04}"
        self.start()
        counts = dict.fromkeys(("opportunities", "births", "attempts", "mutations", "changed",
                                "deaths", "moves", "actions", "received", "updates", "drops",
                                "timeouts", "expired", "superseded", "sent", "desc_births",
                                "desc_exposure", "desc_attempts", "released", "committed"), 0)
        totals = dict.fromkeys(COSTS, 0.)
        inherited, actual, successful = ([0]*6 for _ in range(3))
        total_slots = 0
        for t in sim.rows:
            b, x, pop = t.receipt, t.exchange, t.competition
            pay = [float(getattr(b, key)) for key in COSTS]
            for key, amount in zip(COSTS, pay):
                totals[key] += amount
            counts["committed"] += len(b.committed)
            counts["released"] += len(b.released)
            counts["opportunities"] += len(pop.opportunities)
            counts["attempts"] += len(pop.attempts)
            counts["births"] += len(pop.births)
            counts["moves"] += int(bool(t.migration))
            counts["deaths"] += len(pop.deaths)
            counts["actions"] += sum(x.protected)
            counts["received"] += sum(map(len, x.update.inputs))
            counts["updates"] += sum(v is not None for v in x.update.updated)
            ntimeout = sum(map(len, x.update.timeouts))
            counts["timeouts"] += ntimeout
            counts["expired"] += sum(z.reason == "expired" for z in x.resolved)
            counts["superseded"] += sum(z.reason == "superseded" for z in x.resolved)
            redraws = sum(z.redrawn for z in pop.births)
            changes = sum(z.changed for z in pop.births)
            counts["mutations"] += redraws
            counts["changed"] += changes
            total_slots += len(t.original)
            if exp == "B":
                for (r, j), u in t.original.items():
                    if c.stage == "I":
                        counts["desc_exposure"] += u.founder == (-1, 2, 0)
                    else:
                        cost = t.costs[r, j]
                        shift = float(cost.rep) / 2 if x.protected[r] else 0.
                        add(actual, float(cost.rep) - shift, float(cost.maint) + shift)
                if c.stage == "I":
                    counts["desc_attempts"] += sum(t.original[k].founder == (-1, 2, 0)
                                                    for k in pop.attempts)
                for z in pop.births:
                    if c.stage == "I":
                        counts["desc_births"] += z.child.founder == (-1, 2, 0)
                    else:
                        pair = float(z.child.z.rep), float(z.child.z.maint)
                        add(successful, *pair)
                        if z.redrawn:
                            add(inherited, *pair)
            packets = []
            for msg in x.samples + x.commands:
                f = msg.flight
                counts["sent"] += 1
                counts["drops"] += f.lost
                packets.append(f"{f.direction[0]}{f.r}/{float(f.tau):.12g}/{f.k}/{int(f.lost)}")
            self.writer.writerow((rid, t.n, real(t.h), real(t.f), real(t.v), real(t.estimates),
                                  vector(t.age), real(t.A), real(t.M), real(t.U), *pay,
                                  b.S, b.J, b.Q, len(b.committed), len(b.released),
                                  vector(t.accepted), vector(map(int, x.protected)), vector(packets),
                                  vector(int(m.decision.request) for m in x.commands), ntimeout,
                                  len(pop.attempts), len(pop.deaths), len(pop.births), redraws,
                                  changes, vector(j for r, j in t.migration), vector(t.occupancy), 0))
        self.ticks += len(sim.rows)
        start_J = sim.rows[0].receipt.J0
        check(sum(totals.values()) + sim.state.ledger.S + sim.state.ledger.J ==
              c.B * (c.T + 1) + start_J, "Window spending mismatch")
        check(counts["committed"] == counts["released"] + counts["actions"] + sim.cancelled,
              "Unbalanced protection promises")
        if exp == "C":
            expected = F(3, 5) if c.environment == "e0" else F(12, 25)
            check(y.tau_V == 0 and sim.rows[0].f == (expected,)*4, "Boundary failure")
        first = sim.rows[0].exchange.samples[2].flight
        waits = [w for w in y.response if w is not None]
        desc = sum(u.founder == (-1, 2, 0) for u in sim.state.slots.values())
        desc_ok = exp == "B" and c.stage == "I"
        if not desc_ok:
            for k in ("desc_births", "desc_exposure", "desc_attempts"):
                counts[k] = None
        self.paths.append(dict(
            exp=exp, stage=c.stage, L=c.L, env=c.environment, mode=c.mode, arch=c.architecture,
            sampling=c.sampling, entry=ENTRY[c.entry], rho=str(c.rho), pulse=pulse, timing=timing,
            branch=branch, rep=event.replicate, run_id=rid, source_id=source_id, fork=fork,
            label=DEGENERATE if exp == "C" else MARK, tau=y.tau_V, exit=y.exit_indicator,
            D=float(y.D_T), loss=float(y.normalized_loss), D1=float(y.components[0]),
            D2=float(y.components[1]), mse=float(y.mse), age=float(y.age),
            never=float(y.never_seen), lag=float(y.B_lag),
            wait=float(y.conditional_wait) if waits else None, eligible=len(waits),
            censored=sum(w.censored for w in waits), wait_sum=sum(w.wait for w in waits),
            recovery=y.recovery, recovery_censored=int(y.recovery is None) if c.pulse else None,
            first_change=vector(sim.state.first_change or ()), first_p=float(first.p),
            first_lost=int(first.lost), first_k=first.k, first_sigma=float(first.sigma),
            first_tau=float(first.tau), f0=float(sim.rows[0].f[2]), h0=float(sim.rows[0].h[2]),
            desc_count=desc if desc_ok else None,
            desc_rate=counts["desc_births"]/counts["desc_exposure"] if desc_ok else None,
            desc_share=desc/len(sim.state.slots) if desc_ok and sim.state.slots else None,
            desc_ru_share=counts["desc_exposure"]/total_slots if desc_ok else None,
            corr_redraw=corr(inherited), corr_invest=corr(actual), corr_born=corr(successful),
            mutation_opportunities=counts["births"] if c.mu > 0 else 0,
            **counts, **totals, S_end=sim.state.ledger.S, J_end=sim.state.ledger.J,
            Q_cancel=sim.cancelled, prelude=vector(sim.state.pre_cost), J_start=start_J,
            exact=vector((y.D_T, y.normalized_loss, y.mse, y.age, y.B_lag)),
            seconds=elapsed, shared_seconds=shared))
        return rid

    def run(self, sim, exp, branch, **kwargs):
        t0 = time.perf_counter()
        y = sim.run()
        return self.record(sim, y, exp, branch, time.perf_counter()-t0, **kwargs)


def calibration(journal, cfg):
    base = baseline_config(cfg)
    runs = []
    for i in range(CALIBRATION_SIZE):
        ev = streams(base, i, "calibration", calibration_id(cfg))
        sim = Simulator(base, ev)
        journal.run(sim, "calibration", "endo")
        sends = [m.flight for t in sim.rows for m in t.exchange.samples + t.exchange.commands]
        runs.append((ev, base, sends))
    t0 = time.perf_counter()
    cal = Calibration.from_runs(runs, cfg)
    report = []
    for (r, path, direction, phase), layer in cal.layers.items():
        law = cal.rms().effective_law(r, direction)
        mean_law = cal.mean().effective_law(r, direction)
        check(sum(law.values()) == sum(mean_law.values()) == 1, "Bad timing law")
        check(layer.sigma2 >= layer.mean.sigma**2, "Negative variance")
        for k in range(1, 5):
            part = [x for x in layer.rows if x.k == k]
            ok = sum((1 - x.p for x in part), F(0)) / len(layer.rows)
            lost = sum((x.p for x in part), F(0)) / len(layer.rows)
            check(law.get((k, "success"), 0) == ok and law.get((k, "lost"), 0) == lost,
                  "Joint law mismatch")
            report.append(dict(job=journal.job, mode=cfg.mode, arch=cfg.architecture,
                               sampling=cfg.sampling, region=r, path=vector(path), direction=direction,
                               phase=float(phase), sends=len(layer.rows), k=k, count=len(part),
                               lost_real=sum(f.lost for f in part), sigma=float(layer.mean.sigma),
                               rms=sqrt(layer.sigma2), variance_gap=float(layer.sigma2-layer.mean.sigma**2),
                               p=float(layer.mean.p), tau=float(layer.mean.tau),
                               d_sigma=float(layer.second_minus_first[0]),
                               d_p=float(layer.second_minus_first[1]), d_tau=float(layer.second_minus_first[2]),
                               baseline_ok=float(ok), rms_ok=float(law.get((k, "success"), 0)),
                               baseline_loss=float(lost), rms_loss=float(law.get((k, "lost"), 0)),
                               mean_ok=float(mean_law.get((k, "success"), 0)),
                               mean_loss=float(mean_law.get((k, "lost"), 0))))
    write_table(OUT / "raw" / f"{journal.job}_laws.csv", report)
    return cal, time.perf_counter()-t0


def experiment_a(journal, cfg):
    cal, overhead = calibration(journal, cfg)
    base = baseline_config(cfg)
    mean, rms = cal.mean(), cal.rms()
    for i in REPS:
        target = streams(cfg, i)
        # A target cell is fixed by the full Config. Its four intervention histories
        # use the same indexed donor field, never another cell's or replicate's.
        source = streams(base, i, "donor", donor_id(cfg))
        donor_sim = Simulator(base, source)
        sid = journal.run(donor_sim, "donor", "endo")
        start = time.perf_counter()
        donor = Donor.from_snapshots((t.h for t in donor_sim.rows), source, cfg, source_config=base)
        overhead += time.perf_counter()-start
        for kind, delta in (("maintenance", F(19, 16000)), ("load", F(-19, 64000))):
            start = time.perf_counter()
            early, late = (Simulator(cfg, target, pulse=(kind, k)) for k in ("early", "late"))
            a, b = early.checkpoint(), late.checkpoint()
            check(coarse(a) == coarse(b) and b.h[2] - a.h[2] == delta and
                  a.frame.f == (1,)*4 and a.pre_cost == b.pre_cost, "Pulse projection mismatch")
            single = late.single_packet(early)
            overhead += time.perf_counter()-start
            for timing, path in (("early", early), ("late", late)):
                opts = dict(pulse=kind, timing=timing)
                start = time.perf_counter()
                nat, rescue = path.rescue_pair()
                check(nat.state == replace(rescue.state, rescue=False), "Unequal X*")
                overhead += time.perf_counter()-start
                journal.run(nat, "A", "endo", fork=0, **opts)
                journal.run(rescue, "A", "rescue", fork=0, **opts)
                if timing == "late":
                    journal.run(single, "A", "packet", fork=0, **opts)
                    check(nat.rows[0].exchange.samples[2].innovation ==
                          single.rows[0].exchange.samples[2].innovation, "Innovation drift")
                for mapping in (mean, rms, donor):
                    alt = Simulator(cfg, target, mapping, pulse=(kind, timing))
                    journal.run(alt, "A", mapping.kind, **opts,
                                source_id=sid if mapping is donor else journal.job)
    return overhead


def experiment_b(journal, cfg):
    for i in REPS:
        events = streams(cfg, i)
        start = time.perf_counter()
        sim = Simulator(cfg, events)
        matched = None
        rescue = None
        if cfg.stage == "II":
            pair = sim.lineage_pair()
            if pair is not None:
                sim, matched = pair
        if cfg.stage == "I" or cfg.rho == 0:
            # A late first mutation cannot move the rescue fork. In that case replay
            # the common prefix by address, and check equality of its natural history.
            if sim.state.n >= cfg.fork_tick:
                prefix = Simulator(cfg, events)
                _, rescue = prefix.rescue_pair()
                check(prefix.rows == sim.rows[:cfg.fork_tick], "Replay prefix drift")
            else:
                sim, rescue = sim.rescue_pair()
        shared = time.perf_counter()-start
        sid = journal.run(sim, "B", "endo", shared=shared)
        if matched is not None:
            journal.run(matched, "B", "matched", source_id=sid, fork=matched.state.n)
        if rescue is not None:
            journal.run(rescue, "B", "rescue", source_id=sid, fork=cfg.fork_tick)
            check(sim.rows[:cfg.fork_tick] == rescue.rows[:cfg.fork_tick], "Changed prefix")
    return 0.


def jobs():
    for mode in ("I", "II"):
        for j, (arch, sampling) in enumerate(ARMS):
            yield f"A{mode}{j}", Config(pulse=True, mode=mode, architecture=arch,
                                        sampling=sampling, environment="e1")
    for env in ("e0", "e1"):
        for j, (arch, sampling) in enumerate(ARMS):
            cfg = Config(architecture=arch, sampling=sampling, environment=env)
            for rho, tag in zip(RHOS, ("p", "i", "m")):
                yield f"B{env}{j}II{tag}", replace(cfg, rho=rho)
            for z, tag in ENTRY.items():
                yield f"B{env}{j}I{tag}", replace(cfg, stage="I", entry=z)
            yield f"C{env}{j}", replace(cfg, L=16)


def perform(job, cfg):
    started = time.perf_counter()
    journal = Journal(job)
    extra = 0.
    try:
        if job.startswith("A"):
            extra = experiment_a(journal, cfg)
        elif job.startswith("B"):
            extra = experiment_b(journal, cfg)
        else:
            for i in REPS:
                journal.run(Simulator(cfg, streams(cfg, i)), "C", "endo")
    finally:
        journal.close()
        if journal.paths:
            write_table(OUT / "raw" / f"{job}_paths.csv", journal.paths)
    return dict(job=job, paths=len(journal.paths), ticks=sum(32 if p["stage"] == "I" else 128
                                                           for p in journal.paths),
                wall=time.perf_counter()-started, setup=extra, config=repr(cfg))


def run():
    check(REGISTRY["pools"][EXPLORE]["batches"] ==
          {"exploration":32, "donor":32, "calibration":256}, "Changed registry")
    check(digest(ROOT / "RESEARCH_SPEC_B1_v0.3_W3_LOCK_CANDIDATE.md") == SPEC, "Spec mismatch")
    OUT.mkdir(exist_ok=False)
    (OUT / "ticks").mkdir()
    (OUT / "raw").mkdir()
    todo = list(jobs())
    started = time.perf_counter()
    write_json("plan.json", dict(start=now(), version="v0.1", python=platform.python_version(),
               pool=EXPLORE, seal=SEAL, spec=SPEC, workers=WORKERS, trials=EXPLORATION_SIZE,
               source_files={str(p.relative_to(ROOT)):digest(p) for p in
                             [Path(__file__).resolve(), *sorted((ROOT/"src/gnt_b1").glob("*.py"))]},
               jobs={k: repr(v) for k, v in todo}, arms=ARMS,
               strata={k:dict(calibration=calibration_id(c), donor=donor_id(c))
                       for k, c in todo if k.startswith("A")},
               target_design="paired", order="registration order, no outcome selection",
               donor_pairing="one entire donor per target config and replicate across pulse contrasts"))
    records = []
    try:
        with ProcessPoolExecutor(max_workers=WORKERS) as pool:
            pending = {pool.submit(perform, job, cfg):job for job, cfg in todo}
            for task in as_completed(pending):
                try:
                    result = task.result()
                except BaseException:
                    for other in pending:
                        other.cancel()
                    raise
                records.append(result)
                print(f"{len(records)}/{len(todo)} {result['job']} {result['paths']} paths "
                      f"{result['wall']:.2f}s", flush=True)
        write_table(OUT / "jobs.csv", sorted(records, key=lambda d: d["job"]))
        write_json("complete.json", dict(end=now(), wall=time.perf_counter()-started,
                   jobs=len(records), paths=sum(r["paths"] for r in records),
                   ticks=sum(r["ticks"] for r in records)))
    except BaseException:
        with opened(OUT / "failure.txt") as f:
            traceback.print_exc(file=f)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", action="store_true", help="read completed logs only")
    if parser.parse_args().report:
        from w4_report import publish
        publish()
    else:
        run()
