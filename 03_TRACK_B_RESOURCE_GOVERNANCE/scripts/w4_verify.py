"""Read-only, bounded-memory verification of the W4 v0.1 journals.

All RU amounts on this grid are multiples of 1/4. The amount checks below use
exact binary arithmetic. Only the 12-significant-digit signal logs need tolerance.
This module does not load the engine or access any random streams.
"""
import csv
import json
from collections import Counter
from contextlib import contextmanager
from itertools import product
from math import isfinite
from pathlib import Path

MARK = "EXPLORATORY ONLY — NOT CONFIRMATION"
CONTROL = "DEGENERATE_CONTROL_UNDERBUDGETED"
COSTS = "task replication maintenance sense comm response decision upkeep move waste".split()
HEADER = ("run_id n h f v estimates ages A M U".split() + COSTS +
          "S J Q commitments releases accepted protections sends_tau_k_lost requested timeouts "
          "attempts deaths births redraws changes migration occupancy residual".split())
ARMS = tuple(product(("central", "partitioned"), ("random", "adaptive")))
REPS = range(32)
ENTRY = ("Iz0", "Imm", "Imp", "Ipm", "Ipp")
RHO = {"IIp": "3/4", "IIi": "0", "IIm": "-3/4"}


def _check(ok, message):
    if not ok:
        raise ValueError(f"W4 journal audit: {message}")


@contextmanager
def _opened(path):
    with path.open(encoding="utf-8", newline="") as stream:
        _check(stream.readline().rstrip("\r\n") == MARK, f"bad marker in {path}")
        yield stream


def _json(path):
    with _opened(path) as stream:
        return json.load(stream)


def _table(path):
    with _opened(path) as stream:
        return list(csv.DictReader(stream))


def _layout(job, paths):
    """Recreate the finite schedule independently, including conditional matches."""
    exp = job[0]
    mode = job[1:-1] if exp == "A" else "I"
    arch, sampling = ARMS[int(job[-1] if exp == "A" else job[3])]
    code = job[4:] if exp == "B" else ""
    stage = "I" if code in ENTRY else "II"
    entry = code[1:] if stage == "I" else "z0"
    expected = {}
    if exp == "A":
        expected["calibration", "none", "none", "endo"] = set(range(256))
        expected["donor", "none", "none", "endo"] = set(REPS)
        for kind, timing in product(("maintenance", "load"), ("early", "late")):
            branches = ["endo", "rescue", "mean", "rms", "donor"]
            if timing == "late":
                branches.append("packet")
            for branch in branches:
                expected["A", kind, timing, branch] = set(REPS)
    else:
        expected[exp, "none", "none", "endo"] = set(REPS)
        if exp == "B" and (stage == "I" or code == "IIi"):
            expected["B", "none", "none", "rescue"] = set(REPS)
        if exp == "B" and stage == "II":
            changed = {int(p["rep"]) for p in paths if p["branch"] == "endo" and p["first_change"]}
            if changed:
                expected["B", "none", "none", "matched"] = changed
    sources = {(p["exp"], p["rep"]): p for p in paths if p["branch"] == "endo"}
    for i, p in enumerate(paths):
        rid = p["run_id"]
        key = (p["exp"], p["pulse"], p["timing"], p["branch"])
        rep = int(p["rep"])
        _check(key in expected and rep in expected[key], f"{job} unexpected/duplicate {key} {rep}")
        expected[key].remove(rep)
        env = ("e1" if p["exp"] == "A" else "e0") if exp == "A" else job[1:3]
        dims = tuple(p[k] for k in ("stage", "L", "env", "mode", "arch", "sampling", "entry", "rho"))
        _check(rid == f"{job}-{i:04}" and dims == (
            stage, "16" if exp == "C" else "8", env, mode, arch, sampling, entry, RHO.get(code, "0")
        ), f"incorrect dimensions for {rid}")
        _check(p["label"] == (CONTROL if exp == "C" else MARK), f"incorrect label for {rid}")
        source = fork = ""
        if p["exp"] == "A":
            if p["branch"] == "donor":
                source = sources["donor", p["rep"]]["run_id"]
            elif p["branch"] in ("mean", "rms"):
                source = job
            else:
                fork = "0"
        if exp == "B" and p["branch"] != "endo":
            original = sources["B", p["rep"]]
            source = original["run_id"]
            fork = ("8" if stage == "I" else "32") if p["branch"] == "rescue" else (
                original["first_change"].split("|")[0])
        _check((p["source_id"], p["fork"]) == (source, fork), f"bad pairing for {rid}")
    missing = {k: v for k, v in expected.items() if v}
    _check(not missing, f"{job} missing group/replicates {missing}")
    return len(expected)


def _rows(files):
    for path in files:
        with _opened(path) as stream:
            reader = csv.reader(stream)
            _check(next(reader, None) == HEADER, f"{path} tick schema mismatch")
            first = next(reader, None)
            _check(first and first[1] == "0", f"{path} missing path start")
            yield first
            yield from reader


def _path(p, rows):
    rid = p["run_id"]
    size = 32 if p["stage"] == "I" else 128
    capacity = 4 * int(p["L"])
    occupied, q = capacity, 256 // capacity
    pulse = p["exp"] == "A"
    initial = 896 if pulse else 0
    prelude = {"none": "0|0", "maintenance": "0|4", "load": "4|0"}[p["pulse"]]
    _check(int(p["J_start"]) == initial and p["prelude"] == prelude, f"{rid} prelude")
    costs = [0.] * len(COSTS)
    J, Q = initial, 0
    committed = released = attempts = births = deaths = redraws = changed = moves = 0
    opportunities = sent = drops = timeouts = ages = never = 0
    loss1 = loss2 = mse = 0.
    for n in range(size):
        row = next(rows, None)
        if not row or len(row) != len(HEADER) or row[0] != rid or int(row[1]) != n:
            raise ValueError(f"{rid} tick {n} missing or out of order")
        pay = list(map(float, row[10:20]))
        S, j, outstanding, new, refund = map(int, row[20:25])
        task, rep, maint, sense, comm, response, decision, upkeep, move, waste = pay
        balance = J + Q + 300 - S - j - outstanding - sum(pay)
        if (balance or min(pay) < 0 or min(j, outstanding, new, refund) < 0 or S or waste
                or outstanding != Q + new - response - refund or response + refund > Q
                or not 0 <= new <= 4 or decision != 4 or upkeep != 4
                or response != row[26].count("1") or move != 4 * bool(row[35])
                or task + rep + maint != occupied * q
                or task != sum(map(float, row[7].split("|")))
                or maint != sum(map(float, row[8].split("|")))
                or j - J != (capacity - occupied)*q + 44 - 8 - sense - comm - new - move + refund):
            raise ValueError(f"{rid} tick {n} balance/commitment mismatch, residual {balance} RU")
        for k, value in enumerate(pay):
            if not (4 * value).is_integer():
                raise ValueError(f"{rid} tick {n} {COSTS[k]} outside exact quarter-RU grid")
            costs[k] += value
        J, Q = j, outstanding
        committed += new
        released += refund
        opportunities += occupied
        a, d, b, r, z = map(int, row[30:35])
        occupied += b - d
        if (not 0 <= z <= r <= b <= a or not 0 <= occupied <= capacity
                or occupied != sum(map(int, row[36].split("|")))):
            raise ValueError(f"{rid} tick {n} population mismatch")
        attempts += a
        deaths += d
        births += b
        redraws += r
        changed += z
        moves += bool(row[35])
        packets = row[27]
        sent += packets.count("|") + 1
        drops += packets.count("/1|") + packets.endswith("/1")
        timeouts += int(row[29])
        age = tuple(map(int, row[6].split("|")))
        ages += sum(age)
        never += age.count(n + 1)
        v1, v2 = map(float, row[4].split("|"))
        loss1 += max(0., .75 - v1) / 2
        loss2 += max(0., .75 - v2) / 2
        f = tuple(map(float, row[3].split("|")))
        mse += sum((est + val - 1)**2 for est, val in zip(map(float, row[5].split("|")), f, strict=True))
        if n == 0:
            _check(abs(f[2] - float(p["f0"])) < 1e-11 and
                   abs(float(row[2].split("|")[2]) - float(p["h0"])) < 1e-11, f"{rid} initial state")
            if p["exp"] == "C":
                expected = .6 if p["env"] == "e0" else .48
                _check(f == (expected,)*4 and p["tau"] == "0" and p["exit"] == "1",
                       f"{rid} degenerate boundary")
    fields = dict(zip(COSTS, costs))
    fields.update(opportunities=opportunities, attempts=attempts, births=births,
                  deaths=deaths, mutations=redraws, changed=changed, sent=sent, drops=drops,
                  moves=moves, timeouts=timeouts, actions=costs[5], committed=committed,
                  released=released, S_end=S, J_end=J+Q, Q_cancel=Q,
                  mutation_opportunities=births if size == 128 else 0,
                  age=ages/(4*size), never=never/(4*size))
    for name, actual in fields.items():
        _check(actual == float(p[name]), f"{rid} {name} mismatch against recorded ticks")
    _check(committed == costs[5] + released + Q and sum(costs) + J + Q == size*300 + initial,
           f"{rid} terminal accounting")
    for name, actual in (("D1", loss1), ("D2", loss2), ("D", loss1 + loss2),
                         ("loss", (loss1 + loss2)/size), ("mse", mse/(4*size))):
        _check(abs(float(p[name]) - actual) < 1e-9, f"{rid} {name} inconsistent with signal log")
    return size


def verify(out: Path) -> list[dict]:
    """Return one summary per job, or reject the first incomplete/inconsistent record."""
    plan = _json(out / "plan.json")
    done = _json(out / "complete.json")
    jobs = _table(out / "jobs.csv")
    groups = {f"A{m}{a}" for m in ("I", "II") for a in range(4)}
    for e, a in product(("e0", "e1"), range(4)):
        groups.add(f"C{e}{a}")
        groups.update(f"B{e}{a}{k}" for k in (*ENTRY, *RHO))
    _check(plan["pool"] == "w4_exploration_only" and plan["trials"] == 32 and
           done["jobs"] == len(jobs) == len(groups) and
           set(plan["jobs"]) == {j["job"] for j in jobs} == groups, "job set or pool mismatch")
    _check({p.stem[:-6] for p in (out/"raw").glob("*_paths.csv")} == groups, "unexpected path files")
    _check({p.stem.rsplit("_", 1)[0] for p in (out/"ticks").glob("*.csv")} == groups,
           "unexpected tick files")
    result = []
    for spec in jobs:
        job = spec["job"]
        paths = _table(out/"raw"/f"{job}_paths.csv")
        _check(spec["config"] == plan["jobs"][job] and len(paths) == int(spec["paths"]),
               f"{job} plan/path count")
        group_count = _layout(job, paths)
        files = sorted((out/"ticks").glob(f"{job}_*.csv"))
        _check(all(f.name == f"{job}_{i:02}.csv" for i, f in enumerate(files, 1)),
               f"{job} nonconsecutive tick files")
        rows = _rows(files)
        ticks = sum(_path(p, rows) for p in paths)
        _check(next(rows, None) is None and ticks == int(spec["ticks"]), f"{job} tick count")
        counts = Counter(p["exp"] for p in paths)
        sums = {k: sum(float(p[k]) for p in paths) for k in
                (*COSTS, "committed", "released", "actions", "Q_cancel", "S_end", "J_start",
                 "J_end", "seconds", "shared_seconds")}
        wall = float(spec["wall"])
        _check(0 < sums["seconds"] + sums["shared_seconds"] <= wall and isfinite(wall),
               f"{job} invalid worker timing")
        result.append(dict(job=job, paths=len(paths), ticks=ticks, chunks=len(files),
                           groups=group_count, **{k: counts[k] for k in ("calibration","donor","A","B","C")},
                           max_residual=0, hours=wall/3600, worker_wall=wall, supplied=ticks*300,
                           cancelled=sums["Q_cancel"], **sums))
    for k in ("paths", "ticks"):
        _check(sum(job[k] for job in result) == done[k], f"global {k} count")
    return result
