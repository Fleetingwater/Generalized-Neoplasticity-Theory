"""Version-specific §9.1 registry. Event logging is not a stateful random cursor."""
from dataclasses import dataclass, field
from functools import lru_cache
from hashlib import blake2b, sha256
import json
from pathlib import Path

from .channel import calibration_id, donor_id
from .config import ARMS, Config
from .rng import Events, EXPLORE, REGISTRY as LEGACY, SEAL as OLD_SHA, RESERVED, UNIT

POOL = "w4_v041_exploration_only"
REGISTRY_PATH = Path(__file__).resolve().parents[2] / "configs/w4_v041_rng_event_registry.json"
RNG_SHA = "9c14c054daca545a4517f04dde0fa40da582b4755fbb405f799e79a4834aa2db"
COUNTS = {"exploration": 128, "calibration": 256, "donor": 128}


def registry():
    raw = REGISTRY_PATH.read_bytes()
    if sha256(raw).hexdigest() != RNG_SHA:
        raise RuntimeError("v0.4.1 RNG seal mismatch")
    data = json.loads(raw)
    pool = data["pools"][POOL]
    ids = pool["seed_ids"]
    legacy = LEGACY["pools"][EXPLORE]
    disallowed = {v["domain_sha256"] for v in LEGACY["pools"].values()}
    all_ids = [i for batch in COUNTS for i in ids[batch]]
    if (set(data["pools"]) != {POOL} or pool["batches"] != COUNTS
            or set(data["deny_pools"]) != {UNIT, EXPLORE, RESERVED}
            or data["legacy_registry_sha256"] != OLD_SHA
            or set(data["excluded_domains"]) != disallowed
            or pool["domain_sha256"] in disallowed
            or pool["domain_sha256"] != sha256(f"B1/v0.4.1/{POOL}".encode()).hexdigest()
            or pool["master_seed_hex"] == legacy["master_seed_hex"]
            or {k: len(v) for k, v in ids.items()} != COUNTS
            or len(set(all_ids)) != len(all_ids)
            or set(all_ids) & set(range(max(legacy["batches"].values())))):
        raise PermissionError("Non-exclusive v0.4.1 address space")
    return data


REGISTRY = registry()
SPEC = REGISTRY["pools"][POOL]
KEY = bytes.fromhex(SPEC["master_seed_hex"])
SOURCES = {"calibration": set(), "donor": set()}
for mode in ("I", "II"):
    for architecture, sampling in ARMS:
        target = Config(mode=mode, architecture=architecture, sampling=sampling,
                        environment="e1", pulse=True)
        SOURCES["calibration"].add(calibration_id(target))
        SOURCES["donor"].add(donor_id(target))


@lru_cache(maxsize=8192)
def _prefix(stage, batch, design, seed):
    # Constant prefix of exactly the same compact JSON representation.
    return json.dumps([SPEC["domain_sha256"], stage, batch, design, seed],
                      separators=(",", ":"), ensure_ascii=True)[:-1].encode() + b","


@lru_cache(maxsize=2048)
def _suffix(r, obj, op, hop, draw):
    return b"," + json.dumps([r, obj, op, hop, draw], separators=(",", ":")).encode()[1:]


@dataclass(frozen=True, slots=True)
class Events041:
    stage: str
    replicate: int
    batch: str = "exploration"
    design: str = "paired"
    pool: str = POOL
    mode: str = "exploration"
    trace: dict = field(init=False, default_factory=dict, repr=False)

    def __post_init__(self):
        if self.pool != POOL or self.mode != "exploration" or self.batch not in COUNTS:
            raise PermissionError("Unregistered pool, batch or mode")
        if (self.stage not in ("I", "II")
                or (self.batch == "exploration" and self.design != "paired")
                or (self.batch != "exploration" and
                    (self.stage != "II" or self.design not in SOURCES[self.batch]))):
            raise PermissionError("Outside the paired design or fixed source strata")
        if type(self.replicate) is not int or not 0 <= self.replicate < COUNTS[self.batch]:
            raise ValueError("Replicate outside sealed list")

    @property
    def seed_id(self):
        return SPEC["seed_ids"][self.batch][self.replicate]

    def address(self, op, n, r=-1, obj=-1, hop=-1, draw=0):
        if op not in REGISTRY["operations"]:
            raise KeyError(op)
        if (type(n) is not int or n < 0 or type(r) is not int or type(hop) is not int
                or type(draw) is not int or draw < 0
                or (type(obj) is not int and obj not in ("up", "down"))):
            raise ValueError("Invalid event address")
        return (_prefix(self.stage, self.batch, self.design, self.seed_id)
                + str(n).encode() + _suffix(r, obj, op, hop, draw))

    def _word(self, op, n, r, obj, hop, draw):
        counter = self.address(op, n, r, obj, hop, draw)
        self.trace.setdefault(n, []).append((r, obj, op, hop, draw))
        return int.from_bytes(blake2b(counter, digest_size=16, key=KEY).digest(), "big")

    # Reuse the exact registered conversions, never the old constructor or key.
    uniform = Events.uniform
    normal = Events.normal
    index = Events.index

    def __deepcopy__(self, memo):
        result = type(self)(self.stage, self.replicate, self.batch, self.design)
        memo[id(self)] = result
        result.trace.update({n: row.copy() for n, row in self.trace.items()})
        return result
