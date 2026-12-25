"""Track C run identity. A published run has one complete, verified inventory."""
import json
import platform
import re

import numpy as np

from repo_setup import check_run, git, plain, sha, write_json
from .config import SPEC, TRACK

W2 = "w2_shibata"
EXPERIMENT = "explore_q1_q2_q3"


def fingerprint():
    hashes = {p.name:sha(plain(p)) for p in sorted((TRACK/"src").glob("*")) if p.suffix in (".py", ".c")}
    config, spec = sha(plain(SPEC)), sha(plain(TRACK/"SPEC.md"))
    if (config != "c6b39d21d281659cc9c1968881d3e11d40bf2646c13aeaca217c0b927903d26a"
            or spec != "f7ab41d1c691071ecd5f59589041434658f9d4fc06562afb8b0b0a5d999458b7"):
        raise ValueError("unrecognized frozen specification")
    dirty = bool(git("status", "--porcelain", "--untracked-files=all"))
    if dirty:
        raise ValueError("clean source checkout required")
    return dict(source_dirty=dirty, source_commit=git("rev-parse","HEAD"),
                source_sha256=hashes, config_sha256=config, spec_sha256=spec)


def inventory(folder):
    check_run(folder)
    return {p.relative_to(folder).as_posix():sha(p) for p in sorted(folder.rglob("*"))
            if p.is_file() and p != folder/"run.json"}


def sample_flow(mode, summary):
    n = summary["records" if mode == W2 else "paths"]
    if type(n) is not int or n <= 0:
        raise ValueError("invalid primary count")
    return dict(input=n, included=n, excluded=0, exclusions=[],
                identity="input = included + excluded", unit="pair" if mode == W2 else "path")


def complete(folder, identity, args, summary, seconds):
    with (folder/"summary.json").open("x", encoding="utf8") as handle:
        json.dump(summary, handle, indent=1, allow_nan=False, ensure_ascii=False)
        handle.write("\n")
    files = inventory(folder)
    if fingerprint() != identity:
        raise ValueError("source changed during run")
    meta = dict(**identity, mode=args.mode, submode=args.submode, run_id=args.run_id,
                python=platform.python_version(), numpy=np.__version__,
                sample_flow=sample_flow(args.mode,summary), status="COMPLETE",
                elapsed_seconds=seconds, files=files)
    write_json(folder/"run.json",meta)
    print("COMPLETE",args.run_id,args.mode,round(seconds,3),"s",flush=True)


def load_verified(folder, mode, run_id):
    files = inventory(folder)
    meta = json.loads((folder/"run.json").read_bytes())
    identity = fingerprint()
    if (meta["status"] != "COMPLETE" or meta["mode"] != mode or meta["run_id"] != run_id
            or meta["submode"] != ("full" if mode == EXPERIMENT else None)
            or run_id == "preflight_check" or meta["source_dirty"] is not False
            or not re.fullmatch("[0-9a-f]{40,64}",meta["source_commit"])
            or any(meta[k]!=v for k,v in identity.items() if k != "source_commit")
            or not all(re.fullmatch(r"[0-9]+(?:\.[0-9]+){2}", meta[x]) for x in ("python","numpy"))
            or meta["files"] != files or "failed.json" in files):
        raise ValueError("unpublishable run, incorrect identity or file digest")
    summary = json.loads((folder/"summary.json").read_bytes())
    if meta["sample_flow"] != sample_flow(mode,summary):
        raise ValueError("sample flow mismatch")
    return meta,summary
