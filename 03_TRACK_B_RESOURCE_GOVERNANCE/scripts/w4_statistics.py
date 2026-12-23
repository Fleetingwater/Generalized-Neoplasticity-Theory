"""W4 §7–9 exploratory readouts. Pure reductions over target trajectories only."""
from collections import defaultdict
from fractions import Fraction
from functools import lru_cache
from itertools import combinations_with_replacement
from math import atan, cos, fsum, isfinite, sin, sqrt
from typing import NamedTuple


class Cell(NamedTuple):
    exp: str
    stage: str
    L: str
    env: str
    mode: str
    arch: str
    sampling: str
    entry: str
    rho: str
    pulse: str
    timing: str
    branch: str


N = 32
REPS = frozenset(range(N))
META = set(Cell._fields) | {"rep", "label", "run_id", "source_id", "tau", "fork",
                           "first_change", "prelude", "exact"}
PAIRED = ("mse", "age", "lag", "loss", "exit")
EXACT = ("D", "loss", "mse", "age", "lag")
EFFECTS = PAIRED + ("D", "actions", "births")
LINEAGE = ("desc_births", "desc_rate", "desc_count", "desc_share", "desc_ru_share",
           "desc_attempts", "desc_exposure")
PACKET = ("first_p", "first_k", "first_lost", "first_sigma", "first_tau")


def _number(x):
    if x is None or x == "":
        return None
    value = float(Fraction(x)) if isinstance(x, str) and "/" in x else float(x)
    if not isfinite(value):
        raise ValueError(f"Nonfinite reported metric {x!r}")
    return value


def _moments(values):
    """Mean and sample variance of observed values. Undefined fields stay blank."""
    xs = [v for v in values if v is not None]
    n = len(xs)
    total = fsum(xs) if n else None
    avg = total / n if n else None
    var = sd = se = None
    if n >= 2:
        # Explicit constant check avoids creating a false SE by rounding the mean.
        if min(xs) == max(xs):
            avg, var = xs[0], 0.0
        else:
            var = fsum((x - avg)**2 for x in xs) / (n - 1)
        sd = sqrt(var)
        se = sd / sqrt(n)
    return dict(n=n, sum=total, mean=avg, variance=var, sd=sd, se=se)


@lru_cache(maxsize=None)
def _critical_t(J):
    """t_(31,1-.05/(2J)). Integrate with t=sqrt(df)*tan(theta), then bisect."""
    df = N - 1

    def integral(t):
        # Integral of cos(theta)^(df-1) on [0, atan(t/sqrt(df))].
        angle = atan(t / sqrt(df))
        s, c = sin(angle), cos(angle)
        v = angle  # df=31 is odd, so the base power is zero.
        for k in range(2, df, 2):
            v = (s * c**(k-1) + (k-1) * v) / k
        return v

    target = (1 - 0.05 / J) * integral(float("inf"))
    low, high = 0.0, 1.0
    while integral(high) < target:
        high *= 2
    for _ in range(60):
        mid = (low + high) / 2
        if integral(mid) < target:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def _family(cell, contrast, metric):
    # Only the two prespecified main families receive adjusted reference intervals.
    if (cell.mode, cell.L, cell.stage, cell.entry, cell.rho) != ("I", "8", "II", "z0", "0"):
        return None
    if (cell.exp == "A" and contrast == "pulse_interaction"
            and cell.arch == "central" and cell.sampling == "adaptive"
            and cell.pulse in ("maintenance", "load") and metric in ("mse", "lag", "loss")):
        return 6
    if (cell.exp == "B" and contrast == "central_minus_partitioned"
            and cell.env in ("e0", "e1") and metric == "exit"):
        return 4
    return None


def _effect(cell, name, metric, values):
    stats = _moments(values)
    n = stats["n"]
    J = _family(cell, name, metric)
    t = _critical_t(J) if J and n == N else None
    lo = hi = None
    if not n:
        status = "no_pairs"
    elif n != N:
        status = "incomplete_pairs"
    elif stats["variance"] == 0:
        status = "zero_variance"
    elif J is None:
        status = "descriptive"
    else:
        radius = t * stats["se"]
        lo, hi = stats["mean"] - radius, stats["mean"] + radius
        if J == 6:
            status = "above_zero" if lo > 0 else "below_zero" if hi < 0 else "includes_zero"
        else:
            status = "above_margin" if lo > .05 else "below_margin" if hi < -.05 else "margin_not_met"
    return dict(**cell._asdict(), contrast=name, metric=metric, **stats, J=J, critical_t=t,
                lower=lo, upper=hi, status=status, positive=sum(x > 0 for x in values if x is not None),
                negative=sum(x < 0 for x in values if x is not None), zero=values.count(0))


def _plans(cells):
    """Yield signed component cells. The same replicate is required across all terms."""
    for c in sorted(cells):
        if c.exp == "C":
            continue  # Degenerate boundary: no risk contrasts or rankings.
        if c.exp == "A" and c.timing == "late" and c.branch != "packet":
            early = c._replace(timing="early")
            both = c._replace(timing="both")
            yield both, "late_minus_early", EFFECTS, [(1, c), (-1, early)]
            if c.branch == "endo":
                yield both, "pulse_interaction", EFFECTS, [
                    (1, c), (-1, early), (-1, c._replace(branch="rescue")),
                    (1, early._replace(branch="rescue"))]
                yield c, "single_packet", EFFECTS + PACKET, [(1, c), (-1, c._replace(branch="packet"))]
        if c.branch != "endo":
            continue
        for branch in ("rescue", "mean", "rms", "donor"):
            other = c._replace(branch=branch)
            if other in cells:
                name = "psi" if branch == "rescue" else "endo_minus_" + branch
                yield c, name, EFFECTS, [(1, c), (-1, other)]
        if c.exp != "B":
            continue
        if c.stage == "I" and c.entry != "z0":
            yield c, "H_C", EFFECTS + LINEAGE, [(1, c), (-1, c._replace(entry="z0"))]
        if c.stage == "II":
            # Prior costs are identical until the intervention, so D differences
            # equal remaining-window contrasts, including the empty final window.
            yield c, "H_C", EFFECTS, [(1, c), (-1, c._replace(branch="matched"))]
            if c.rho != "0":
                yield c, "rho_minus_independent", EFFECTS, [(1, c), (-1, c._replace(rho="0"))]
        if c.arch != "central":
            continue
        local = c._replace(arch="partitioned")
        yield c._replace(arch="both"), "central_minus_partitioned", EFFECTS, [(1, c), (-1, local)]
        if c.sampling == "adaptive":
            both = c._replace(arch="both", sampling="both")
            arms = [c, local, c._replace(sampling="random"), local._replace(sampling="random")]
            for name, weights in (
                ("architecture_main", (.5, -.5, .5, -.5)),
                ("sampling_main", (.5, .5, -.5, -.5)),
                ("architecture_sampling_interaction", (1, -1, -1, 1)),
            ):
                yield both, name, EFFECTS, list(zip(weights, arms))


def _window(row):
    """The treatment is assigned after birth, so the last tick has no follow-up."""
    value = row.get("first_change")
    if not value:
        return "missing"
    n = int(value.split("|")[0])
    if not 0 <= n <= 127:
        raise ValueError("Invalid first change time")
    return "empty" if n == 127 else "observed"


def _difference(components, metric):
    if any(row is None or row.get(metric) is None for _, row in components):
        return None
    if metric in EXACT:
        # Sum before rounding, especially for the four-branch pulse interaction.
        return float(sum(Fraction(w) * row["exact"][metric] for w, row in components))
    return fsum(w * row[metric] for w, row in components)


def summarize(rows):
    """Read one record per target cell and replicate, already separated from source libraries."""
    if not rows:
        raise ValueError("Empty trajectory log")
    cells = defaultdict(dict)
    labels = {}
    numeric = [key for key in rows[0] if key not in META]
    for row in rows:
        c = Cell(*(str(row[k]) for k in Cell._fields))
        rep = int(row["rep"])
        if c.exp not in ("A", "B", "C") or rep not in REPS or rep in cells[c]:
            raise ValueError(f"Invalid or duplicate target {c}, replicate {rep}")
        values = {m: _number(row[m]) for m in numeric}
        if any(values.get(m) is None for m in PAIRED + ("D", "eligible", "censored", "wait_sum")):
            raise ValueError(f"Missing primary outcome at {c}, replicate {rep}")
        values["exact"] = dict(zip(EXACT, map(Fraction, row["exact"].split("|")), strict=True))
        if any(float(v) != values[m] for m, v in values["exact"].items()):
            raise ValueError(f"Inconsistent exact outcomes at {c}, replicate {rep}")
        values["window"] = _window(row) if c.exp == "B" and c.stage == "II" else None
        cells[c][rep] = values
        labels[c] = row.get("label", "")

    groups, covariance, contrasts, pairs = [], [], [], []
    for c in sorted(cells):
        data = cells[c]
        if data.keys() != REPS and not (c.exp == "B" and c.stage == "II" and c.branch == "matched"):
            raise ValueError(f"Incomplete target {c}")
        records = list(data.values())
        g = dict(**c._asdict(), label=labels[c], n=len(records))
        windows = [r["window"] for r in records]
        for col, code in (("absent", "missing"), ("final", "empty"), ("identifiable", "observed")):
            g["first_change_" + col] = windows.count(code) if c.exp == "B" and c.stage == "II" else None
        for m in numeric:
            stats = _moments(row[m] for row in records)
            g[m] = stats["mean"]
            for key in ("n", "sum", "variance", "sd", "se"):
                suffix = "var" if key == "variance" else key
                if key == "sum" and m == "wait":
                    suffix = "total"  # wait_sum is a separate input metric.
                g[f"{m}_{suffix}"] = stats[key]
        g["responded_sum"] = g["eligible_sum"] - g["censored_sum"]
        g["pooled_wait"] = g["wait_sum_sum"] / g["eligible_sum"] if g["eligible_sum"] else None
        groups.append(g)
        if c.exp == "C":
            continue
        for x, y in combinations_with_replacement(PAIRED, 2):
            cov = fsum((r[x] - g[x]) * (r[y] - g[y]) for r in records) / len(records)
            covariance.append(dict(**c._asdict(), x=x, y=y, n=len(records), covariance=cov))

    fields = EFFECTS + LINEAGE + PACKET
    for c, name, metrics, terms in _plans(cells):
        columns = {m: [] for m in metrics}
        lineage = name == "H_C" and c.stage == "II"
        windows = []
        for rep in range(N):
            components = []
            for weight, key in terms:
                row = cells.get(key, {}).get(rep)
                if row is None and key.branch != "matched":
                    raise ValueError(f"Missing required pair {key}, replicate {rep}")
                components.append((weight, row))
            window = components[0][1]["window"] if lineage else None
            if lineage and ((window == "missing") != (components[1][1] is None)):
                raise ValueError(f"Inconsistent first-change matching at {c}, replicate {rep}")
            windows.append(window)
            paired = dict(**c._asdict(), contrast=name, rep=rep, window=window, **dict.fromkeys(fields))
            for m in metrics:
                delta = _difference(components, m)
                columns[m].append(delta)
                paired[m] = delta
            pairs.append(paired)
        for m, values in columns.items():
            outcome = _effect(c, name, m, values)
            for code in ("missing", "empty", "observed"):
                outcome[code + "_window"] = windows.count(code) if lineage else None
            contrasts.append(outcome)

    return {"groups": groups, "covariance": covariance, "contrasts": contrasts,
            "paired_differences": pairs}
