"""Signed v0.4.1 one-time entry point (POSIX). No trial, resume or tuning flags.

Explicit --execute starts the unique sealed batch. With no arguments, verify
the pre-run seal only. This module never launches workers on import.
"""
import json
import os
from pathlib import Path
from hashlib import sha256
import signal
import sys
from time import monotonic
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gnt_b1.v041_batch import perform, save
from gnt_b1.v041_gate import SEAL_FILE, digest, require, verify_seal
from gnt_b1.v041_plan import (CapHit, MAX_PATHS, MAX_PROCESSES, WALL_SECONDS, check_clock,
                             check_job, jobs, partition)
from gnt_b1.v041_stats import adjudicate

OUT = ROOT / "outputs/w4_exploration_v0.4.1"


def _timeout(*_):
    raise CapHit("Wall clock or reserved path ceiling")


def _stop(*_):
    raise RuntimeError("Worker interrupted or peer failure")


def _work(root, tasks, deadline):
    check_clock(deadline)
    remaining = deadline - monotonic()
    if remaining <= 0:
        _timeout()
    signal.setitimer(signal.ITIMER_REAL, remaining)
    for job, cfg in tasks:
        check_clock(deadline)
        perform(root, job, cfg, deadline)
    check_clock(deadline)


def _workers(root, bundles, deadline):
    """The parent does one share. Five children plus parent, no manager or extra pool."""
    require(1 <= len(bundles) <= 6 and len(bundles) <= MAX_PROCESSES, "Process cap")
    children = set()
    owner = os.getpid()
    handlers = {signal.SIGALRM: _timeout, signal.SIGTERM: _stop,
                signal.SIGUSR1: _stop, signal.SIGUSR2: _timeout}
    old = {s: signal.signal(s, handler) for s, handler in handlers.items()}
    try:
        for tasks in bundles[1:]:
            pid = os.fork()
            if pid == 0:
                try:
                    _work(root, tasks, deadline)
                except BaseException as exc:
                    signal.setitimer(signal.ITIMER_REAL, 0)
                    try:
                        save(root / f"worker-{os.getpid()}.failure.json",
                             dict(failure=traceback.format_exc()))
                    finally:
                        try:
                            if os.getppid() == owner:
                                os.kill(owner, signal.SIGUSR2 if isinstance(exc, CapHit) else signal.SIGUSR1)
                        finally:
                            os._exit(1)
                os._exit(0)
            children.add(pid)
        _work(root, bundles[0], deadline)
        while children:
            pid, status = os.waitpid(-1, 0)
            children.remove(pid)
            require(status == 0, f"Worker {pid} failed with status {status}")
        check_clock(deadline)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        for s in (signal.SIGUSR1, signal.SIGUSR2):
            signal.signal(s, signal.SIG_IGN)
        for pid in children:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        for pid in children:
            os.waitpid(pid, 0)
        for s, handler in old.items():
            signal.signal(s, handler)


def _reconcile(root):
    """Offline, read-only cross-check of finished path logs. No model calls."""
    rows, chains, empty = [], [], 0
    planned = dict(jobs())
    for sub, suffix in (("raw", ".jsonl"), ("ticks", ".gz")):
        require({p.name for p in (root/sub).iterdir()} == {j+suffix for j in planned},
                "Missing or foreign job file")
    for job, cfg in planned.items():
        done = json.loads((root / f"{job}.done.json").read_bytes())
        if cfg.pulse:
            laws = json.loads((root / f"{job}.laws.json").read_bytes())
            require(len(laws["layers"]) == 8, "Missing calibration layers")
        records = []
        with (root / "raw" / f"{job}.jsonl").open() as index, \
                (root / "ticks" / f"{job}.gz").open("rb") as raw:
            for i, line in enumerate(index):
                row = json.loads(line)
                require(row["run_id"] == f"{job}-{i:04}" and row["raw_offset"] == raw.tell()
                        and row["raw_bytes"] > 0, "Bad log identity or member offset")
                blob = raw.read(row["raw_bytes"])
                require(len(blob) == row["raw_bytes"] and sha256(blob).hexdigest() == row["raw_sha256"],
                        "Truncated or damaged raw member")
                records.append(row)
            require(not raw.read(1), "Unaccounted raw bytes")
        holes = check_job(cfg, records)
        require(len(records) == done["paths"] and holes == done["no_event"], "Changed job log")
        if done["chains"]:
            require(cfg.pulse and (cfg.mode, cfg.architecture, cfg.sampling) ==
                    ("I", "central", "adaptive"), "Wrong proof stratum")
            late_ids = {(r["rep"], r["branch"]): r["run_id"] for r in records if
                        (r["pulse"], r["timing"]) == ("maintenance", "late")}
            require(all(w["natural_id"] == late_ids[w["rep"], "endo"] and
                        w["packet_id"] == late_ids[w["rep"], "packet"] for w in done["chains"]),
                    "Unpaired evidence")
        chains.extend(done["chains"])
        empty += holes
        rows.extend(records)
    require(len(rows) + empty == 60416 and len(rows) <= MAX_PATHS
            and len({w["rep"] for w in chains}) == len(chains), "Incomplete or duplicate batch")
    return rows, chains, empty


def _record_failure(out, exc):
    status = "INCOMPLETE_CAP_HIT" if isinstance(exc, CapHit) else "BLOCKED_IMPLEMENTATION"
    save(out / "failure.json", dict(status=status, complete=False, retry=False,
                                   error=str(exc), trace=traceback.format_exc()))


def execute():
    seal = verify_seal()
    require((MAX_PATHS, WALL_SECONDS, MAX_PROCESSES) == (60416, 2700, 6), "Changed caps")
    bundles = partition()
    require(OUT.parent.resolve() == ROOT / "outputs", "Redirected output root")
    OUT.mkdir(exist_ok=False)  # Permanent one-use claim, including interrupted attempts.
    try:
        for sub in ("ticks", "raw"):
            (OUT/sub).mkdir()
        save(OUT / "plan.json", dict(seal_sha256=digest(SEAL_FILE), paths=60416, seconds=2700,
                                    processes=len(bundles), jobs=[{j: repr(c) for j, c in tasks}
                                                                 for tasks in bundles]))
        start = monotonic()
        deadline = start + 2700
        _workers(OUT, bundles, deadline)
        wall = monotonic() - start
        if wall >= 2700:
            _timeout()
        # All simulations, forks, tables and journals have closed. Only offline
        # integrity review and the single fixed reduction remain (§5.1).
        require(verify_seal() == seal, "Pre-run inputs changed")
        rows, chains, empty = _reconcile(OUT)
        require(all(r["residual"] == 0 for r in rows), "Resource residual")
        report = adjudicate(rows, chains)
        save(OUT / "adjudication.json", report)
        save(OUT / "complete.json", dict(status="COMPLETE", paths=len(rows), no_event=empty,
                                        wall_seconds=wall, residual_RU=0,
                                        decision=report["decision"]["outcome"]))
    except BaseException as exc:
        _record_failure(OUT, exc)
        raise


def main(args):
    try:
        if not args:
            verify_seal()
            print("PRE-RUN SEAL VERIFIED. No batch started.")
        elif args == ["--execute"]:
            execute()
        else:
            raise ValueError("Only --execute is recognized")
    except (Exception, KeyboardInterrupt) as exc:
        print(f"v0.4.1 blocked: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
