"""§9.1 stateless, random-access event streams. The registry is part of the source tree."""
from dataclasses import dataclass
from fractions import Fraction
from hashlib import blake2b, sha256
import json
from pathlib import Path
from statistics import NormalDist

SEAL = "9d59025235ca523cb89134067644c9fb54c3eec5e0f0f758feb225153c453211"
RAW = (Path(__file__).resolve().parents[2] / "configs/w4_rng_event_registry.json").read_bytes()
if sha256(RAW).hexdigest() != SEAL:
    raise RuntimeError("RNG registry seal mismatch")
REGISTRY = json.loads(RAW)
UNIT = "unit_limit_tests"
EXPLORE = "w4_exploration_only"
RESERVED = "w5_confirmation_reserved"


@dataclass(frozen=True, slots=True)
class Events:
    stage: str = "II"
    replicate: int = 0
    pool: str = UNIT
    batch: str = "unit"
    design: str = "paired"
    mode: str = "test"

    def __post_init__(self):
        if self.pool not in (UNIT, EXPLORE) or RESERVED in (self.batch, self.design):
            raise PermissionError("Reserved or unregistered seed namespace")
        if (self.pool, self.mode) not in ((UNIT, "test"), (EXPLORE, "exploration")):
            raise PermissionError("Cross-pool access")
        pool = REGISTRY["pools"][self.pool]
        if self.batch not in pool["batches"]:
            raise PermissionError("Unregistered or reserved batch")
        if type(self.replicate) is not int or not 0 <= self.replicate < pool["batches"][self.batch]:
            raise ValueError("Replicate outside sealed list")
        if self.stage not in ("I", "II") or not isinstance(self.design, str) or not self.design:
            raise ValueError("Missing stage/design")
        if self.batch not in ("unit", "exploration") and self.design == "paired":
            raise ValueError("Supply a calibration stratum or target cell")

    def _word(self, op, n, r, obj, hop, draw):
        if op not in REGISTRY["operations"]:
            raise KeyError(op)
        if not all(type(x) is int for x in (n, r, hop, draw)) or n < 0 or draw < 0:
            raise ValueError("Invalid event address")
        if type(obj) is not int and obj not in ("up", "down"):
            raise ValueError("Unknown slot or packet")
        spec = REGISTRY["pools"][self.pool]
        address = [spec["domain_sha256"], self.stage, self.batch, self.design, self.replicate,
                   n, r, obj, op, hop, draw]
        key = json.dumps(address, ensure_ascii=True, separators=(",", ":")).encode("utf8")
        return int.from_bytes(blake2b(key, digest_size=16,
                                     key=bytes.fromhex(spec["master_seed_hex"])).digest(), "big")

    def uniform(self, op, n, r=-1, obj=-1, hop=-1, draw=0):
        return Fraction(2 * self._word(op, n, r, obj, hop, draw) + 1, 1 << 129)

    def index(self, size, op, n, r=-1, obj=-1, hop=-1, draw=0):
        if size <= 0:
            raise ValueError("Empty sampling frame")
        u = self.uniform(op, n, r, obj, hop, draw)
        return size * u.numerator // u.denominator

    def normal(self, n, r):
        word = self._word("sense_noise", n, r, "up", -1, 0)
        return NormalDist().inv_cdf((2 * (word >> 76) + 1) / (1 << 53))
