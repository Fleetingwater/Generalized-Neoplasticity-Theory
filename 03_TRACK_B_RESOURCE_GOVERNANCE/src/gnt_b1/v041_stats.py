"""Frozen v0.4.1 reductions. No model calls, sampling or analysis of partial batches.

The runner checks the batch and replays the legal packet chains before calling
adjudicate once. Every difference below is formed within replicate, prior to
rounding or averaging. The offset in each reported vector is the replicate ID.
"""
from collections import defaultdict
from fractions import Fraction
from itertools import combinations_with_replacement, product
from math import fsum, isfinite, sqrt
from typing import NamedTuple

N = 128
REPS = range(N)
ENV = ("e00", "e01", "e10", "e11")
ARCH = ("central", "partitioned")
SAMPLING = ("random", "adaptive")
# Fixed quantiles qt(1 - 0.05/(2*J), df=127), no family resizing.
T = {12: 2.9180890814250802, 32: 3.2327011198598874}
MDE = {"mse": 1/2560, "lag": 1/512, "A_plus": 1/512, "loss": 1/1024, "exit": .05}
PAIRED = ("mse", "age", "lag", "loss", "exit")
EXACT = ("D", "loss", "mse", "age", "lag")
FUNCTION = ("exit", "loss")
HISTORY = ("mse", "lag", "loss")
PACKET = ("mse", "A_plus", "loss")
DESCENDANTS = ("desc_births", "desc_exposure", "desc_attempts", "desc_rate",
               "desc_count", "desc_share", "desc_ru_share")


class Cell(NamedTuple):
    exp: str
    stage: str
    env: str
    mode: str
    arch: str
    sampling: str
    entry: str
    rho: str
    pulse: str
    timing: str
    branch: str


def _moments(values):
    xs = [float(x) for x in values if x is not None]
    if not all(map(isfinite, xs)):
        raise ValueError("Nonfinite statistic")
    n = len(xs)
    total = fsum(xs)
    avg = total / n if n else None
    var = None
    if n >= 2:
        var = 0. if min(xs) == max(xs) else fsum((x-avg)**2 for x in xs)/(n-1)
    return dict(n=n, sum=total if n else None, mean=avg, variance=var,
                se=sqrt(var/n) if var is not None else None)


def _describe(values):
    by_rep = [float(x) if x is not None else None for x in values]
    return dict(**_moments(by_rep), by_rep=by_rep,
                positive=sum(v > 0 for v in by_rep if v is not None),
                negative=sum(v < 0 for v in by_rep if v is not None),
                zero=by_rep.count(0), missing=by_rep.count(None))


def _interval(avg, variance, J, metric):
    m = MDE[metric]
    answer = dict(mean=avg, variance=variance, n=N, J=J, mde=m, critical=T[J],
                  lower=None, upper=None, width=None, half_width=None,
                  status="zero_variance", passed=False)
    if variance == 0:
        return answer
    h = T[J] * sqrt(variance/N)
    lo, hi = avg-h, avg+h
    if h > m:
        status = "imprecise"
    elif lo > m or hi < -m:
        status = "substantial"
    elif -m < lo and hi < m:
        status = "small_at_this_scale"
    else:
        status = "unresolved"
    answer.update(lower=lo, upper=hi, width=2*h, half_width=h, status=status,
                  passed=status == "substantial")
    return answer


def risk_cell(p, q, z):
    """§7.7. Only a single environment's paired C−P exit indicators."""
    if any(type(i) is not int or i < 0 for i in (p, q, z)) or p+q+z != N:
        raise ValueError("Expected 128 ternary pairs")
    variance = (p+q - (p-q)**2/N)/(N-1)
    return dict(_interval((p-q)/N, variance, 32, "exit"), counts=[p, q, z])


def reference(values, J, metric, *, single_cell=False):
    """§4.1. No clipping, missing-value deletion, or ternary filter on linear effects."""
    if len(values) != N or None in values:
        raise ValueError("Incomplete primary pairs")
    result = _describe(values)
    if single_cell:
        if J != 32 or metric != "exit" or not set(values) <= {-1, 0, 1}:
            raise ValueError("Only single-cell risk has a ternary count representation")
        result.update(risk_cell(result["positive"], result["negative"], result["zero"]))
    else:
        result.update(_interval(result["mean"], result["variance"], J, metric))
    return result


def _window(row):
    event = row["first_change"]
    if not event:
        return "missing"
    n = int(event.split("|")[0] if isinstance(event, str) else event[0])
    if not 0 <= n < N:
        raise ValueError("Bad first-change tick")
    return "empty" if n == N-1 else "observed"


def _index(rows):
    cells = defaultdict(dict)
    for row in rows:
        if row["residual"] != 0:
            raise ValueError("Nonzero ledger residual")
        if row["exp"] in ("calibration", "donor"):
            continue
        c = Cell(*(str(row[k]) for k in Cell._fields))
        i = row["rep"]
        if (c.exp not in ("A", "B") or row["L"] != 8 or type(i) is not int
                or i not in REPS or i in cells[c]):
            raise ValueError(f"Invalid or duplicate target {c}, rep {i}")
        data = {k: v for k, v in row.items()
                if k not in Cell._fields and k not in ("L", "rep", "exact")}
        for key, val in zip(EXACT, row["exact"].split("|"), strict=True):
            x = Fraction(val)
            if float(x) != data[key]:
                raise ValueError(f"Exact and reported {key} differ")
            data[key] = x
        area = 4 * (32 if c.stage == "I" else 128)
        if (data["exit"] not in (0, 1) or data["loss"] * (area//4) != data["D"]
                or not 0 <= data["positive"] <= area
                or data["A_plus"] != data["positive"]/area):
            raise ValueError(f"Invalid functional or action-rate denominator {c}")
        cells[c][i] = data
    for c, sample in cells.items():
        if c.branch != "matched" and sample.keys() != set(REPS):
            raise ValueError(f"Incomplete cell {c}")
    return dict(cells)


def _groups(cells):
    """§7.2. Covariance denominator is the group size, unlike the paired sample variance."""
    groups = []
    for c, sample in sorted(cells.items()):
        rows = list(sample.values())
        numeric = {k for row in rows for k, v in row.items()
                   if isinstance(v, (int, float, Fraction)) and k not in ("tau", "raw_offset")}
        moments = {k: _moments(row.get(k) for row in rows) for k in sorted(numeric)}
        covariance = {}
        for x, y in combinations_with_replacement(PAIRED, 2):
            mx, my = moments[x]["mean"], moments[y]["mean"]
            covariance[x+","+y] = fsum((float(r[x])-mx)*(float(r[y])-my)
                                       for r in rows)/len(rows)
        crossing = [r["tau"] for r in rows if r["tau"] is not None]
        if len(crossing) != moments["exit"]["sum"]:
            raise ValueError("Inconsistent first-exit records")
        counts = dict(no_exit=len(rows)-len(crossing), before_32=sum(t < 32 for t in crossing),
                      at_32=crossing.count(32), after_32=sum(t > 32 for t in crossing))
        groups.append(dict(**c._asdict(), n=len(rows), moments=moments, crossings=counts,
                           covariance=covariance, R_T=moments["exit"]["mean"],
                           loss=moments["loss"]["mean"]))
    return groups


def _a(pulse, timing, branch):
    return Cell("A", "II", "e11", "I", "central", "adaptive", "z0", "0", pulse, timing, branch)


def _b(env, arch, sampling):
    return Cell("B", "II", env, "I", arch, sampling, "z0", "0", "none", "none", "endo")


def _h1(cells):
    results = {}
    for pulse, code in (("maintenance", "M32"), ("load", "U32")):
        late = cells[_a(pulse, "late", "endo")]
        early = cells[_a(pulse, "early", "endo")]
        controls = [("I", "rescue")]
        if pulse == "maintenance":
            controls.append(("G", "donor"))
            packet = cells[_a(pulse, "late", "packet")]
            for z in PACKET:
                delta = [late[i][z] - packet[i][z] for i in REPS]
                results[f"P:{code}:{z}"] = reference(delta, 12, z)
        for name, branch in controls:
            alt_late = cells[_a(pulse, "late", branch)]
            alt_early = cells[_a(pulse, "early", branch)]
            for z in HISTORY:
                delta = [(late[i][z]-early[i][z]) - (alt_late[i][z]-alt_early[i][z])
                         for i in REPS]
                results[f"{name}:{code}:{z}"] = reference(delta, 12, z)
    return results


def linear(d00, d01, d10, d11):
    """§4.3. Arguments are four differences for the *same* replicate."""
    return {"A": (d00+d01+d10+d11)/4,
            "A_d": (d10+d11-d00-d01)/2,
            "A_m": (d01+d11-d00-d10)/2,
            "A_dm": d11-d10-d01+d00}


def _h2(cells):
    results, reversal = {}, {}
    for s in SAMPLING:
        for z in FUNCTION:
            d = {}
            for env in ENV:
                central, local = (cells[_b(env, a, s)] for a in ARCH)
                d[env] = [central[i][z] - local[i][z] for i in REPS]
                results[f"{s}:{z}:{env}"] = reference(d[env], 32, z, single_cell=z == "exit")
            combined = [linear(*(d[env][i] for env in ENV)) for i in REPS]
            for k in combined[0]:
                results[f"{s}:{z}:{k}"] = reference([r[k] for r in combined], 32, z)
        left, right = (results[f"{s}:exit:{e}"] for e in ("e00", "e11"))
        reversal[s] = left["passed"] and right["passed"] and left["mean"]*right["mean"] < 0
    return results, reversal


def _factor_tables(cells):
    """Descriptive only. Fixed migration and fixed demand differences are per arm."""
    out = {}
    for z in FUNCTION:
        for env in ENV:
            cr, ca, pr, pa = (cells[_b(env, a, s)] for a, s in product(ARCH, SAMPLING))
            contrasts = defaultdict(list)
            for i in REPS:
                u, v, w, x = (data[i][z] for data in (cr, ca, pr, pa))
                contrasts["central_minus_partitioned"].append((u+v-w-x)/2)
                contrasts["adaptive_minus_random"].append((v+x-u-w)/2)
                contrasts["architecture_by_sampling"].append((v-x)-(u-w))
            for name, values in contrasts.items():
                out[f"{z}:{env}:{name}"] = _describe(values)
        for a, s in product(ARCH, SAMPLING):
            for high, low in (("e10", "e00"), ("e11", "e01"), ("e01", "e00"), ("e11", "e10")):
                upper, lower = cells[_b(high, a, s)], cells[_b(low, a, s)]
                out[f"{z}:{a}:{s}:{high}-{low}"] = _describe(
                    upper[i][z] - lower[i][z] for i in REPS)
    return out


def _pairs(cells):
    """No extra tests. Full-D differences equal remaining-window differences at matched forks."""
    out = []
    for c, sample in sorted(cells.items()):
        if c.branch == "matched":
            continue
        comparisons = []
        if c.exp == "A" and c.timing == "late" and c.branch != "packet":
            comparisons.append(("late_minus_early", c._replace(timing="early")))
        if c.branch == "endo":
            if c.exp == "A" or c.stage == "I" or c.rho == "0":
                comparisons.append(("Psi", c._replace(branch="rescue")))
            if c.exp == "A" and c.timing == "late":
                comparisons.append(("single_packet", c._replace(branch="packet")))
            if c.exp == "B" and c.stage == "II":
                comparisons.append(("H_C", c._replace(branch="matched")))
                if c.rho != "0":
                    comparisons.append(("rho_minus_independent", c._replace(rho="0")))
            if c.exp == "B" and c.stage == "I" and c.entry != "z0":
                comparisons.append(("H_C", c._replace(entry="z0")))
        for name, other in comparisons:
            lineage = name == "H_C" and c.stage == "II"
            ref = cells.get(other, {}) if lineage else cells[other]
            windows = [_window(sample[i]) for i in REPS] if lineage else None
            if lineage:
                for i, status in enumerate(windows):
                    if (i not in ref) != (status == "missing"):
                        raise ValueError(f"Inconsistent matched slot {c}, rep {i}")
                    if status == "empty" and sample[i]["D"] != ref[i]["D"]:
                        raise ValueError("Unequal losses before last-birth intervention")
            metrics = PAIRED + ("D", "A_plus")
            if name == "H_C" and c.stage == "I":
                metrics += DESCENDANTS
            deltas = {}
            for key in metrics:
                deltas[key] = _describe(
                    sample[i][key] - ref[i][key] if i in ref and sample[i].get(key) is not None
                    and ref[i].get(key) is not None else None for i in REPS)
            result = dict(**c._asdict(), contrast=name, metrics=deltas)
            if name == "single_packet":
                # One hex digit per tick records the four positive-transfer bits.
                result["protection_sequences_by_rep"] = [
                    dict(natural=sample[i]["protections"], packet=ref[i]["protections"])
                    for i in REPS]
            if lineage:
                # An empty window contributes zero to the recorded difference,
                # but provides no identifiable follow-up. Missing events never count as zero.
                result["window_by_rep"] = windows
                result["window_counts"] = {w: windows.count(w) for w in ("missing", "empty", "observed")}
                result["D_nonempty"] = _moments(
                    deltas["D"]["by_rep"][i] for i in REPS if windows[i] == "observed")
            out.append(result)
    return out


def _decision(h1, chains):
    """Contract §3. Two projections use one shared set of tests. G is already in the nine."""
    required = {f"{op}:M32:{key}" for op in ("I", "G") for key in HISTORY}
    required.update(f"P:M32:{key}" for key in PACKET)
    failed = sorted(k for k in required if not h1[k]["passed"])
    donor = [h1[f"G:M32:{z}"] for z in HISTORY]
    if all(r["passed"] for r in donor):
        row4 = "distinguishable_specified_e00_donor_only"
    elif all(r["status"] == "small_at_this_scale" for r in donor):
        row4 = "absorbable_at_this_scale_specified_e00_donor_only"
    else:
        row4 = "unresolved"
    if any(type(item["rep"]) is not int or item["rep"] not in REPS for item in chains):
        raise ValueError("Invalid paired evidence ID")
    jointly = not failed and bool(chains)
    return dict(outcome="LIMITED_INDEPENDENT_REVIEW_ONLY" if jointly else "STOP_B1_NEGATIVE_BOUNDARY",
                failed_maintenance=failed, legal_packet_chains=chains,
                rows={"1": "distinguishable_static_R07_only" if jointly else "absorbable_or_unresolved",
                      "2a": "distinguishable_memoryless_q_only" if jointly else "absorbable_or_unresolved",
                      "4": row4},
                excluded_rows=["2b", "3a", "3b", "5"])


def adjudicate(rows, chains):
    """Called only after the runner verifies coverage, ledger residuals and witness legality."""
    cells = _index(rows)
    groups = _groups(cells)
    pairs = _pairs(cells)
    h1 = _h1(cells)
    h2, reversal = _h2(cells)
    if len(h1) != 12 or len(h2) != 32:
        raise ValueError("Primary family mismatch")
    factors = _factor_tables(cells)
    return dict(H1=h1, H2=h2, risk_reversal=reversal, H2_descriptive=factors,
                groups=groups, paired_diagnostics=pairs, by_rep_index="0..127",
                decision=_decision(h1, list(chains)))
