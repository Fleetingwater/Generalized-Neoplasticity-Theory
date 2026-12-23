"""Sealed logical seats. Each scheduled job and each seat may be claimed just once."""
from dataclasses import replace
from itertools import product
from time import monotonic

from .channel import calibration_id, donor_id
from .config import ARMS, BASE, ENDPOINTS, RHOS
from .v041_engine import CELL, config041
from .v041_gate import require
from .v041_rng import POOL, SPEC

MAX_PATHS, WALL_SECONDS, MAX_PROCESSES = 60416, 2700, 6
REPS = range(128)
KINDS = ("maintenance", "load")
HISTORIES = ("early", "late")
CONTROLS = ("endo", "rescue", "mean", "rms", "donor")
ENTRY = dict(zip((BASE,) + ENDPOINTS, ("z0", "mm", "mp", "pm", "pp"), strict=True))


class CapHit(RuntimeError):
    pass


def jobs():
    for mode, (i, (arch, sampling)) in product(("I", "II"), enumerate(ARMS)):
        yield f"A{mode}{i}", config041(mode=mode, architecture=arch, sampling=sampling, pulse=True)
    for env, (i, (arch, sampling)) in product(CELL, enumerate(ARMS)):
        cfg = config041(env, architecture=arch, sampling=sampling)
        for rho, key in zip(RHOS, "pim", strict=True):
            yield f"B{env}{i}II{key}", replace(cfg, rho=rho)
        for trait, key in ENTRY.items():
            yield f"B{env}{i}I{key}", replace(cfg, stage="I", entry=trait)


def seats(cfg):
    """No-event matched seats can remain unused. Empty-window events still have a seat."""
    if cfg.pulse:
        for rep in range(256):
            yield ("calibration", rep, "none", "none", "endo")
        for rep in REPS:
            yield ("donor", rep, "none", "none", "endo")
            for pulse, timing in product(KINDS, HISTORIES):
                for branch in CONTROLS + (("packet",) if timing == "late" else ()):
                    yield ("A", rep, pulse, timing, branch)
    else:
        for rep in REPS:
            yield ("B", rep, "none", "none", "endo")
            if cfg.stage == "II":
                yield ("B", rep, "none", "none", "matched")
            if cfg.stage == "I" or cfg.rho == 0:
                yield ("B", rep, "none", "none", "rescue")


def partition():
    """Disjoint budgets sum to the hard cap. Balance using registered ticks, never outcomes."""
    bins = [[] for _ in range(MAX_PROCESSES)]
    loads = [0] * len(bins)
    total = 0
    work = []
    for job, cfg in jobs():
        keys = list(seats(cfg))
        require(len(set(keys)) == len(keys), "Overlapping seats")
        total += len(keys)
        if total > MAX_PATHS:
            raise CapHit("Oversubscribed path plan")
        work.append((len(keys) * (cfg.T + 1), job, cfg))
    require(total == MAX_PATHS and len({j for _, j, _ in work}) == len(work), "Incomplete plan")
    for ticks, job, cfg in sorted(work, key=lambda x: -x[0]):
        i = loads.index(min(loads))
        bins[i].append((job, cfg))
        loads[i] += ticks
    return bins


def check_clock(deadline):
    if monotonic() >= deadline:
        raise CapHit("45-minute wall limit")


class Admission:
    """Each call precedes the first step of a new logical branch, including forks."""
    def __init__(self, cfg, deadline):
        self.open = set(seats(cfg))
        self.deadline = deadline
        self.count = 0
        self.empty = set()

    def claim(self, key, *, no_event=False):
        check_clock(self.deadline)
        if key not in self.open or self.count >= MAX_PATHS:
            raise CapHit(f"Duplicate or excess path {key}")
        self.open.remove(key)
        if no_event:
            require(key[0] == "B" and key[-1] == "matched", "Non-matched empty seat")
            self.empty.add(key)
        else:
            self.count += 1


def seat(row):
    return tuple(row[k] for k in ("exp", "rep", "pulse", "timing", "branch"))


def check_job(cfg, rows):
    """Independent reconciliation of the on-disk index against every scheduled key."""
    env = next(k for k, v in CELL.items() if v == cfg.environment)
    expected = set(seats(cfg))
    records = {}
    designs = {"calibration": calibration_id(cfg), "donor": donor_id(cfg), "exploration": "paired"}
    for row in rows:
        key = seat(row)
        require(key in expected and key not in records and type(row["rep"]) is int,
                "Missing, foreign or repeated trajectory")
        source = key[0] in ("calibration", "donor")
        batch = key[0] if source else "exploration"
        require((row["pool"], row["batch"], row["design"], row["seed_id"]) ==
                (POOL, batch, designs[batch], SPEC["seed_ids"][batch][row["rep"]]),
                "Wrong event address prefix")
        require((row["stage"], row["L"], row["env"], row["mode"], row["arch"],
                 row["sampling"], row["entry"], row["rho"]) ==
                (cfg.stage, 8, "e00" if source else env, cfg.mode, cfg.architecture,
                 cfg.sampling, ENTRY[cfg.entry], str(cfg.rho)), "Wrong registered stratum")
        require(row["ticks"] == cfg.T + 1 and row["residual"] == 0, "Window or RU failure")
        records[key] = row
    holes = set()
    for key in expected:
        if key[-1] == "matched":
            ref = records[key[:-1] + ("endo",)]
            if not ref["first_change"]:
                holes.add(key)
                continue
            n = int(ref["first_change"].split("|")[0])
            require(records[key]["fork"] == n and records[key]["source_id"] == ref["run_id"],
                    "Unmatched lineage")
        elif key[-1] in ("rescue", "packet"):
            paired = records[key[:-1] + ("endo",)]
            require(records[key]["fork"] == cfg.fork_tick
                    and records[key]["source_id"] == paired["run_id"], "Misplaced paired fork")
        elif key[-1] == "donor":
            source_id = records[("donor", key[1], "none", "none", "endo")]["run_id"]
            require(records[key]["source_id"] == source_id, "Donor not paired 1:1")
    require(records.keys() == expected - holes, "Invalid no-event accounting")
    return len(holes)
