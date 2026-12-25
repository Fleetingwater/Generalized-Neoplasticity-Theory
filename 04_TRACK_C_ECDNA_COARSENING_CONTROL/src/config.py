"""The frozen JSON is the only numerical registration for Track C."""
from hashlib import sha256
import json
from pathlib import Path

from numpy.random import Generator, PCG64

TRACK = Path(__file__).resolve().parents[1]
SPEC = TRACK / "configs/spec_frozen.json"
CFG = json.loads(SPEC.read_text(encoding="utf-8"))
P = CFG["process"]


def validate():
    step, horizon = P["delta_obs"], P["T"]
    search = CFG["Q3"]
    det, rand = (CFG["initial"][name] for name in ("init_fixed_det", "init_fixed_N_binom"))
    if not (0 < P["N0"] == det["N_S"] + det["N_R"] < P["N_fail"]
            and 0 <= rand["p_R"] <= 1 and horizon >= 2 and 0 < step < horizon
            and horizon % step == 0 and 1 <= search["m"] < horizon
            and 0 < search["max_on"] <= horizon - search["m"]
            and all(x % step == 0 for x in (search["max_on"], search["m"]))):
        raise ValueError("inconsistent frozen time or initial law")
    if set(CFG["Q1"]["P_train"]) & set(CFG["Q1"]["P_test"]):
        raise ValueError("training and holdout overlap")
    if CFG["rng"]["generator"] != "PCG64":
        raise ValueError("unsupported generator")


validate()


def make_rng(*, experiment, scenario, kernel, policy, split, traj_idx, pool="explore_stage1_v2"):
    """Canonical seven-field UTF-8 address. Only the exploration base is read."""
    if pool != "explore_stage1_v2" or pool != CFG["rng"]["active"]:
        raise PermissionError("pool unavailable in exploration")
    fields = (experiment, scenario, kernel, policy, split)
    if any(not isinstance(x, str) or not x or "|" in x for x in fields):
        raise ValueError("invalid or ambiguous RNG address")
    if type(traj_idx) is not int or traj_idx < 0:
        raise ValueError("invalid trajectory ordinal")
    base = CFG["rng"][pool]["seed_base"]
    address = "|".join((str(base), *fields, str(traj_idx)))
    return Generator(PCG64(int.from_bytes(sha256(address.encode()).digest(), "big")))


def smoke_address():
    spec = CFG["smoke"]
    fields = {k: v for k, v in spec.items() if k != "init"}
    fields["experiment"] += ":" + spec["init"]
    return fields
