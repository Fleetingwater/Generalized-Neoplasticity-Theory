"""Validate one isolated run and emit only small, independently auditable summaries."""
import argparse
import csv
from hashlib import sha256
import io
import json
import math
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
TRACK = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TRACK), str(TRACK.parent / "scripts")]

from repo_setup import check_run, external, plain, read_config, sha, valid
from src.config import P, SPEC, smoke_address


def verify(tr):
    grid = list(range(0, P["T"], P["delta_obs"]))
    if (tr["obs_ticks"] != grid or len(tr["y"]) != len(grid)
            or len(tr["u"]) != P["T"] or len(tr["ledgers"]) != P["T"]
            or any(len(tr[k]) != P["T"] + 1 for k in ("n", "max_k", "total_copies"))):
        raise ValueError("incomplete clocks")
    n, c = tr["n"], tr["total_copies"]
    tau = next((t for t, value in enumerate(n) if value > P["N_fail"]), None)
    if (n[0] != P["N0"] or tau != tr["tau_exit"] or int(tau is not None) != tr["R_T"]
            or math.fsum(tr["u"]) != tr["E_T"] or sum(n)/(len(n)*P["N_fail"]) != tr["D_T"]):
        raise ValueError("endpoint mismatch")
    maximum = 0.0
    for i, row in enumerate(tr["ledgers"]):
        amounts = [row[k] for k in ("E_maint", "E_rep", "B_unused")]
        error = abs(math.fsum(amounts) - P["B"])
        if (not all(x >= 0 for x in amounts) or not error < P["ledger_atol"]
                or n[i+1] != n[i] + row["divisions"] - row["deaths"]
                or c[i+1] != c[i] - row["copies_removed"] + row["copies_duplicated"]
                or row["absolute_flux"] or row["copy_residual"]):
            raise ArithmeticError(f"tick {i} failed")
        maximum = max(maximum, error)
    return maximum


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source-run-id", required=True)
    parser.add_argument("--result-id", required=True)
    parser.add_argument("--mode", choices=("smoke", "w2_shibata", "explore_q1_q2_q3"), default="smoke")
    args = parser.parse_args()
    if args.mode != "smoke":
        parser.error("reserved mode, batch distillation unavailable")
    work, _ = read_config()
    folder = external(work / "C" / valid(args.source_run_id))
    if folder.parent.parent != work:
        raise ValueError("invalid source path")
    check_run(folder)
    inputs = {file: sha(plain(folder / file)) for file in ("run.json", "trajectory.json")}
    meta = json.loads((folder / "run.json").read_bytes())
    sources = {p.name: sha(plain(p)) for p in (TRACK / "src").glob("*.py")}
    if (meta["mode"] != args.mode or meta["run_id"] != folder.name
            or not re.fullmatch("[0-9a-f]{40,64}", meta["source_commit"])
            or meta["rng_address"] != smoke_address()
            or not all(re.fullmatch(r"[0-9]+(?:\.[0-9]+){2}", meta[x]) for x in ("python","numpy"))
            or type(meta["source_dirty"]) is not bool or meta["source_sha256"] != sources
            or meta["config_sha256"] != sha(plain(SPEC))
            or meta["trajectory_sha256"] != inputs["trajectory.json"]):
        raise ValueError("run identity or provenance mismatch")
    error = verify(json.loads((folder / "trajectory.json").read_bytes()))
    result = plain(TRACK / "results" / valid(args.result_id))
    if result.exists():
        raise FileExistsError("never replace a previous result")
    metrics = io.StringIO()
    writer = csv.writer(metrics, lineterminator="\n")
    writer.writerows([["metric", "value", "unit"], ["ticks", P["T"], "tick"],
                      ["max_budget_residual", error, "RU"]])
    out = {"SUMMARY.md": "# SMOKE_ONLY\n\nOne engineering check. No scientific inference.\n",
           "key_metrics.csv": metrics.getvalue(),
           "audit_units.csv": "unit,status\ntrajectory_0,INCLUDED\n"}
    manifest = dict(schema_version="1.0", reproduction_mode="smoke", status="SMOKE_ONLY",
                    source_run_id=folder.name, result_id=result.name,
                    source_commit=meta["source_commit"], source_dirty=meta["source_dirty"],
                    rng_address=smoke_address(), python=meta["python"], numpy=meta["numpy"],
                    source_sha256=sources, config_sha256={SPEC.name: meta["config_sha256"]},
                    input_sha256=inputs, sample_flow=dict(input=1, included=1, excluded=0,
                    identity="input = included + excluded", exclusions=[]),
                    output_sha256={k:sha256(v.encode()).hexdigest() for k,v in out.items()})
    out["repro_manifest.json"] = json.dumps(manifest, indent=2, allow_nan=False) + "\n"
    sizes = [len(v.encode()) for v in out.values()]
    total = sum(p.stat().st_size for p in TRACK.rglob("*") if p.is_file())
    if max(sizes) > 200*1024 or total + sum(sizes) > 2*1024**2:
        raise ValueError("artifact or track budget exceeded")
    result.mkdir()
    for path, content in out.items():
        with (result / path).open("xb") as f:
            f.write(content.encode())
    print("SMOKE_ONLY", result.name, "verified", error, "RU maximum residual")


if __name__ == "__main__":
    main()
