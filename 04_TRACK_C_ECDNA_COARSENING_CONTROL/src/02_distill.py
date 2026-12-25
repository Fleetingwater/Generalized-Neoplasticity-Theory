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
from src.config import CFG, P, SPEC, smoke_address
from src.routing import MODE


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
    parser.add_argument("--mode", choices=("smoke", "w2_shibata", "explore_q1_q2_q3", MODE), default="smoke")
    args = parser.parse_args()
    work, _ = read_config()
    folder = external(work / "C" / valid(args.source_run_id))
    if folder.parent.parent != work:
        raise ValueError("invalid source path")
    result = plain(TRACK / "results" / valid(args.result_id))
    if result.exists():
        raise FileExistsError("never replace a previous result")
    if args.mode == MODE:
        if args.source_run_id != MODE or args.result_id != MODE:
            raise ValueError("wrong Step B ID")
        return decoupled(folder, result)
    if args.mode != "smoke":
        return formal(external(folder/args.mode), result, args)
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
    publish(result,out,manifest)
    print("SMOKE_ONLY", result.name, "verified", error, "RU maximum residual")


def formal(folder,result,args):
    from src.distillation import w2_tables, experiment_tables
    from src.provenance import load_verified, W2, fingerprint
    meta, summary = load_verified(folder,args.mode,args.source_run_id)
    out, inputs = (w2_tables(summary) if args.mode==W2 else experiment_tables(folder,summary))
    inputs.update({"run.json":sha(folder/"run.json"),"summary.json":meta["files"]["summary.json"]})
    extra = dict(elapsed_seconds=meta["elapsed_seconds"])
    if args.mode != W2:
        from src.config import CFG
        extra.update(K0_FORMAL_GATE=summary["K0_FORMAL_GATE"], step_b=summary["step_b"],
                     max_residual=summary["max_residual"], rng_namespace=CFG["rng"]["active"],
                     bootstrap_reps=CFG["inference"]["bootstrap_reps"])
        if summary["K0_FORMAL_GATE"] == "PASS":
            companion = external(folder.parent/W2)
            wm, ws = load_verified(companion, W2, args.source_run_id)
            if wm["source_commit"] != meta["source_commit"]:
                raise ValueError("W2 and Q1 sources differ")
            wout, win = w2_tables(ws)
            out["w2_shibata_summary.csv"] = wout["key_metrics.csv"]
            out["SUMMARY.md"] += "\n" + wout["SUMMARY.md"].replace("# W2", "## W2", 1)
            inputs.update(win, w2_run=sha(companion/"run.json"), w2_summary=wm["files"]["summary.json"])
            extra.update(w2_sample_flow=wm["sample_flow"],w2_seconds=wm["elapsed_seconds"])
    manifest = dict(**extra,schema_version="1.0",reproduction_mode=args.mode,submode=meta["submode"],
                    status="EXPLORATORY_ONLY",source_run_id=args.source_run_id,result_id=result.name,
                    source_commit=meta["source_commit"],source_dirty=False,
                    source_sha256=meta["source_sha256"],python=meta["python"],numpy=meta["numpy"],
                    config_sha256={SPEC.name:meta["config_sha256"],"SPEC.md":meta["spec_sha256"]},
                    input_sha256=inputs,sample_flow=meta["sample_flow"],
                    output_sha256={k:sha256(v.encode()).hexdigest() for k,v in out.items()})
    fingerprint()
    publish(result,out,manifest)
    print("EXPLORATORY_ONLY",args.mode,result.name,meta["sample_flow"]["included"],"included")


def decoupled(base, result):
    from src.provenance import load_verified, W2, fingerprint
    from src.step_b_tables import tables
    folder, companion = external(base/"simulation"), external(base/W2)
    meta, summary = load_verified(folder, MODE, MODE)
    wm, w2 = load_verified(companion, W2, MODE)
    if meta["source_commit"] != wm["source_commit"]:
        raise ValueError("source mismatch between Step B modules")
    out, inputs = tables(folder,summary,w2)
    # Each verified run.json contains the complete SHA256 inventory of its raw batches.
    for prefix, path, info in (("simulation",folder,meta),("w2",companion,wm)):
        inputs[prefix+"_run.json"] = sha(path/"run.json")
        inputs.update({prefix+"_"+k.replace("/","_"):v for k,v in info["files"].items()
                       if not k.endswith(".npz")})
    gate = summary["step_a"]
    inputs["step_a_manifest"] = gate["manifest_sha256"]
    inputs.update({"step_a_"+k:v for k,v in gate["outputs"].items()})
    manifest = dict(schema_version="1.0", reproduction_mode=MODE, status="EXPLORATORY_ONLY",
                    source_run_id=MODE, result_id=MODE, historical_joint=gate["historical_joint"],
                    step_a_commit=gate["commit"], S0_Q1=gate["S0"], S1_K0=gate["S1"],
                    source_commit=meta["source_commit"], source_dirty=meta["source_dirty"],
                    source_sha256=meta["source_sha256"], python=meta["python"], numpy=meta["numpy"],
                    config_sha256={SPEC.name:meta["config_sha256"],"SPEC.md":meta["spec_sha256"]},
                    input_sha256=inputs, sample_flow=meta["sample_flow"], w2_sample_flow=wm["sample_flow"],
                    raw_inventory="simulation_run.json binds every individual batch SHA256",
                    batches=summary["batches"], max_residual=summary["max_residual"],
                    rng_namespace=CFG["rng"]["active"], bootstrap_reps=CFG["inference"]["bootstrap_reps"],
                    discrete_backend=summary["backend"], simulation_seconds=meta["elapsed_seconds"],
                    policy_seconds=summary["policy_seconds"], q1_seconds=summary["q1_seconds"],
                    w2_seconds=wm["elapsed_seconds"], elapsed_seconds=meta["elapsed_seconds"]+wm["elapsed_seconds"],
                    output_sha256={k:sha256(v.encode()).hexdigest() for k,v in out.items()})
    fingerprint()
    publish(result,out,manifest)
    print("EXPLORATORY_ONLY",MODE,summary["paths"],"paths",w2["records"],"pairs",flush=True)


def publish(result,out,manifest):
    out["repro_manifest.json"] = json.dumps(manifest, indent=2, allow_nan=False) + "\n"
    if any(re.search(r"(?:^|[\s\"',=])(?:/(?:[^/\s]+/|Users\b|home\b|private\b|tmp\b)|~[/\\]|[A-Za-z]:[/\\])",v,re.M) for v in out.values()):
        raise ValueError("absolute path in release")
    sizes = [len(v.encode()) for v in out.values()]
    total = sum(p.stat().st_size for p in TRACK.rglob("*") if p.is_file())
    if max(sizes) > 200*1024 or total + sum(sizes) > 2*1024**2:
        raise ValueError("artifact or track budget exceeded")
    result.mkdir()
    for path, content in out.items():
        with (result / path).open("xb") as f:
            f.write(content.encode())


if __name__ == "__main__":
    main()
