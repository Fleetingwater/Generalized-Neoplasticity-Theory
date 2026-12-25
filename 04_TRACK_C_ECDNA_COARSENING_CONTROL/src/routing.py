"""Audit dated 2026-12-25. The historical joint decision remains a stop."""
import csv
from hashlib import sha256
import json
import subprocess

from .config import CFG, TRACK, SPEC
from .kernels import EXACT, MENDELIAN

MODE = "stage1_step_b"
INIT = "init_fixed_det"
S1 = "S1_ModCopyBurden"
S0_STOP = "S0_Q1_STOPPED_PER_STEP_A_AUDIT"
A_COMMIT = "07ae5ac02c4e12548e7412685b0bb418814de93e"
A_MANIFEST = "4970dd5b7cec5383c3701baf2be83000385fe64a2f6b20422c828829a82e209b"
ROOT = TRACK / "results" / "stage1_explore"


def arms():
    return [(k, r) for k, spec in CFG["kernels"].items() for r in spec.get("rho_K2", [None])]


def targets():
    return [(S1, k, r) for k, r in arms() if k != EXACT]


def authorize(route, experiment, scenario, init, kernel, rho, split, theta):
    """Reject wrong source, sampling role or stage before addressing a trajectory."""
    if init != INIT or (kernel, rho) not in arms() or scenario not in CFG["scenarios"]:
        raise PermissionError("not a registered condition")
    if route == "policies":
        if (experiment not in ("Q2", "Q3") or theta is not None or
                split not in ("train", "val", "test") or
                experiment == "Q2" and split != "test" and kernel != MENDELIAN):
            raise PermissionError("policies require discrete independent arms and frozen transfer")
    elif route == "s1_prediction":
        if (scenario, kernel, rho) not in targets():
            raise PermissionError("no S0 Q1, repeated K0 or active diagnostic")
        if split == "pred":
            if theta is None or not experiment.startswith("Q1_pred:"):
                raise PermissionError("missing fitted alternative")
        elif (theta is not None or experiment != "Q1_data" or
              split not in ("train", "val", "test", "iid_pred", "iid_test")):
            raise PermissionError("invalid source role")
    else:
        raise PermissionError("unknown Step B route")


def _hash(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("invalid historical input")
    return sha256(path.read_bytes()).hexdigest()


def historical(name):
    with (ROOT/name).open(encoding="utf8", newline="") as stream:
        return list(csv.DictReader(stream))


def verify_step_a():
    """Check the committed S1 evidence without importing any estimator or reading old paths."""
    source = ROOT.relative_to(TRACK.parent).as_posix()
    def tree(commit):
        return subprocess.check_output(
            ["git", "--no-replace-objects", "rev-parse", f"{commit}:{source}"],
            cwd=TRACK.parent).strip()
    manifest = ROOT/"repro_manifest.json"
    if tree("HEAD") != tree(A_COMMIT) or _hash(manifest) != A_MANIFEST:
        raise ValueError("historical Step A has changed")
    m = json.loads(manifest.read_bytes())
    if (m["K0_FORMAL_GATE"] != "FAIL_OR_UNIDENTIFIED" or m["step_b"] != "BLOCKED"
            or m["source_dirty"] is not False or _hash(SPEC) != m["config_sha256"][SPEC.name]):
        raise ValueError("Step A identity, configuration or global stop changed")
    for name, digest in m["output_sha256"].items():
        if _hash(ROOT/name) != digest:
            raise ValueError("historical digest mismatch")
    def exact(name):
        return [r for r in historical(name) if r["scenario"] == S1 and r["arm"] == EXACT]
    unit, = exact("audit_units.csv")
    starts, metrics, candidates = map(exact, ("starts.csv", "key_metrics.csv", "candidates.csv"))
    ids = {f"p{d}-s{i}" for d in CFG["fit"]["families"] for i in range(CFG["fit"]["n_starts"])}
    near = {r["candidate_id"] for r in starts if float(r["paired_delta_nll"]) <=
            max(CFG["fit"]["near_nll"], CFG["fit"]["near_se"]*float(r["paired_SE"]))}
    expected = {(key, p) for key in near for p in CFG["Q1"]["P_test"]}
    if (len(starts) != 36 or {r["candidate_id"] for r in starts} != ids or
            any(r["converged"] != "True" or r["failure"] for r in starts) or
            unit["reliable"] != "True" or unit["init"] != INIT or
            set(unit["near_ids"].split()) != near or len(near) != 5 or
            len(candidates) != len(expected) or len(expected) != int(unit["family_size"]) or
            {(r["candidate_id"],r["policy"]) for r in candidates} != expected or
            len(metrics) != 3 or any(r["decision"] != "PASS" or r["supported"] != "True"
                                     for r in metrics) or
            any(r["Y_status"] != "PASS" or r["R_status"] != "PASS" or
                r["Y_degenerate"] != "False" or r["R_degenerate"] != "False" or
                not 0 <= float(r["Y_high"]) <= .030 or not 0 <= float(r["R_high"]) <= .080
                for r in candidates)):
        raise PermissionError("S1 K0 did not pass the full local gate")
    return dict(commit=A_COMMIT, manifest_sha256=A_MANIFEST, outputs=m["output_sha256"],
                historical_joint=m["K0_FORMAL_GATE"], S0=S0_STOP, S1="PASS")
