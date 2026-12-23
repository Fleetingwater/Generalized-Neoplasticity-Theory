"""Compute one isolated engineering smoke run. No exploration is enabled here."""
import argparse
from dataclasses import asdict
from pathlib import Path
import platform
import sys

sys.dont_write_bytecode = True
TRACK = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TRACK), str(TRACK.parent / "scripts")]

import numpy as np
from repo_setup import external, git, plain, read_config, sha, valid, write_json
from src.config import CFG, SPEC, make_rng, smoke_address
from src.policies import policy_by_name
from src.sim_engine import run


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--mode", required=True, choices=("smoke", "w2_shibata", "explore_q1_q2_q3"))
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    if args.mode != "smoke":
        parser.error("reserved entry point; no batch implemented or authorized")
    work, _ = read_config()
    dest = external(work / "C" / valid(args.run_id))
    if dest.parent.parent != work:
        raise ValueError("unsafe cache path")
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
