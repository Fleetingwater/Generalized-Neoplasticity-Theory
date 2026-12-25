"""Compute one isolated Track C run. Exploration requires an explicit submode."""
import argparse
from dataclasses import asdict
from pathlib import Path
import platform
import sys
from time import perf_counter

sys.dont_write_bytecode = True
TRACK = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TRACK), str(TRACK.parent / "scripts")]

import numpy as np
from repo_setup import external, git, plain, read_config, sha, valid, write_json
from src.config import CFG, SPEC, make_rng, smoke_address
from src.policies import policy_by_name
from src.sim_engine import run
from src.provenance import EXPERIMENT, W2, complete, fingerprint


def formal(args, base, work):
    identity = fingerprint()
    folder = external(base / args.mode)
    if base.exists():
        from repo_setup import check_run
        check_run(base)
        if any(p.name not in (W2, EXPERIMENT) or not p.is_dir() for p in base.iterdir()):
            raise ValueError("this id already identifies a different kind of run")
    if args.mode == W2:
        from src.provenance import load_verified
        from src.exploration import require_step_b
        _, batch = load_verified(base/EXPERIMENT, EXPERIMENT, args.run_id)
        require_step_b(batch["q1"])
        if batch["step_b"] != "COMPLETE" or batch["K0_FORMAL_GATE"] != "PASS":
            raise PermissionError("W2 requires a completed Step B")
        from src.shibata import FILENAME, SHA256, analyze
        book = external((args.shibata_dir or work/"pre_track_c_w2") / FILENAME)
        if sha(book) != SHA256:
            raise ValueError("wrong workbook")
    folder.mkdir(parents=True,exist_ok=False)
    start = perf_counter()
    try:
        if args.mode == W2:
            summary = analyze(book,folder)
        else:
            from src.exploration import run_experiment
            summary = run_experiment(folder,args.submode,args.workers)
        complete(folder,identity,args,summary,perf_counter()-start)
    except BaseException as exc:
        write_json(folder/"failed.json",dict(status="INCOMPLETE",failure=type(exc).__name__,
                                           elapsed_seconds=perf_counter()-start))
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--mode", required=True, choices=("smoke", "w2_shibata", "explore_q1_q2_q3"))
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--submode",choices=("full",))
    parser.add_argument("--shibata-dir",type=Path)
    parser.add_argument("--workers",type=int,default=8)
    args = parser.parse_args()
    if (args.mode == EXPERIMENT) != (args.submode is not None):
        parser.error("specify a submode exactly for explore_q1_q2_q3")
    if args.shibata_dir and args.mode != W2:
        parser.error("--shibata-dir is W2 only")
    if args.run_id == "preflight_check" and (args.submode == "full" or args.mode=="smoke"):
        parser.error("reserved for preflight only")
    if not 1 <= args.workers <= CFG["fit"]["n_starts"]:
        parser.error("workers must be positive and at most the number of starts")
    work, _ = read_config()
    dest = external(work / "C" / valid(args.run_id))
    if dest.parent.parent != work:
        raise ValueError("unsafe cache path")
    if args.mode != "smoke":
        return formal(args,dest,work)
    spec = CFG["smoke"]
    source = sorted((TRACK / "src").glob("*.py"))
    addr = smoke_address()
    meta = dict(mode=args.mode, run_id=dest.name, source_commit=git("rev-parse", "HEAD"),
                source_dirty=bool(git("status", "--porcelain", "--", TRACK.name + "/src", TRACK.name + "/configs")),
                source_sha256={f.name: sha(plain(f)) for f in source},
                config_sha256=sha(plain(SPEC)), rng_address=addr,
                python=platform.python_version(), numpy=np.__version__)
    dest.mkdir(parents=True, exist_ok=False)
    trajectory = run(policy_by_name(spec["policy"]), kernel=spec["kernel"],
                     scenario=spec["scenario"], init=spec["init"], rng=make_rng(**addr))
    payload = dest / "trajectory.json"
    write_json(payload, asdict(trajectory))
    meta["trajectory_sha256"] = sha(payload)
    write_json(dest / "run.json", meta)
    print("SMOKE_ONLY", dest.name, "one trajectory", len(trajectory.ledgers), "ticks")


if __name__ == "__main__":
    main()
