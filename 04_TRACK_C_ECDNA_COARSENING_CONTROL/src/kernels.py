"""Track C daughter-copy laws. Only a successful division invokes a kernel."""

from fractions import Fraction
from math import comb, isqrt
from operator import index
from typing import NamedTuple

import numpy as np

from .config import CFG


EXACT = "K0_ExactTwoType"
MENDELIAN = "K0_Mendelian"
BINOMIAL = "K1_Binomial"
BETA = "K2_BetaBinomial"
ZERO_FREE = "K3_MomentMatched_ZeroFree"
EXTREME = "K4_ExtremeJump"
UNCOUPLED = "K1_Uncoupled_Marginal"


def _parameter(kernel, rho):
    """Return the total mutation rate, symmetric beta shape or None."""
    if kernel not in CFG["kernels"]:
        raise ValueError(f"Unknown kernel {kernel!r}")
    spec = CFG["kernels"][kernel]
    if kernel == BETA:
        if rho is None:
            raise ValueError("K2 requires an explicit scenario rho_K2")
        low, high = (Fraction(str(x)) for x in spec["rho_K2"])
        r = Fraction(str(rho))
        if not 0 < low <= r <= high < 1:
            raise ValueError("rho_K2 outside frozen range")
        return (1 - r) / (2 * r)
    if rho is not None:
        raise ValueError("rho_K2 applies only to K2")
    if kernel in (EXACT, MENDELIAN):
        return Fraction(str(spec["mu"]))
    if kernel not in (BINOMIAL, ZERO_FREE, EXTREME, UNCOUPLED):
        raise ValueError("No implementation for this kernel")
    return None


def exact_pmf(kernel, k, rho=None) -> dict[int, Fraction]:
    """First-daughter marginal, including the independent diagnostic arm."""
    k = index(k)
    if k < 0:
        raise ValueError("Negative copies")
    param = _parameter(kernel, rho)
    if k == 0 or kernel == EXACT:
        return {k: Fraction(1)}
    n = 2 * k
    if kernel in (BINOMIAL, UNCOUPLED):
        return {j: Fraction(comb(n, j), 2**n) for j in range(n + 1)}
    if kernel == BETA:
        # Exact adjacent beta-binomial mass ratios, normalized at the end.
        weights = [Fraction(1)]
        for j in range(n):
            ratio = Fraction(n-j, j+1) * (param+j) / (param+n-j-1)
            weights.append(weights[-1] * ratio)
        norm = sum(weights)
        return {j: w / norm for j, w in enumerate(weights)}
    if kernel == MENDELIAN:
        step, p = 1, param / 2
    elif kernel == ZERO_FREE:
        step = 1 + isqrt((k - 1) // 2)
        p = Fraction(k, 4 * step**2)
    else:
        step, p = k, Fraction(1, 4*k)
    return {k-step: p, k: 1-2*p, k+step: p}


class Moments(NamedTuple):
    mean: Fraction
    variance: Fraction
    covariance: Fraction


def exact_moments(kernel, k, rho=None) -> Moments:
    """First-daughter mean, variance, and covariance with its sister."""
    law = exact_pmf(kernel, k, rho)
    mean = sum(j * p for j, p in law.items())
    var = sum((j - mean)**2 * p for j, p in law.items())
    return Moments(mean, var, Fraction(0) if kernel == UNCOUPLED else -var)


def sample(kernel, k, rng, rho=None):
    """Split one vector of mothers into two int64 vectors, preserving order."""
    param = _parameter(kernel, rho)
    source = np.asarray(k)
    if source.ndim != 1 or (source.size and source.dtype.kind not in "iu"):
        raise ValueError("Expected a vector of integer counts")
    if np.any(source < 0):
        raise ValueError("Negative copies")
    if np.any(source > np.iinfo(np.int64).max // 2):
        raise OverflowError("Doubling would overflow int64")
    left = source.astype(np.int64, copy=True)
    right = left.copy()
    positive = left > 0
    if kernel == EXACT or not positive.any():
        return left, right

    mothers = left[positive]
    total = 2 * mothers
    if kernel in (BINOMIAL, UNCOUPLED, BETA):
        p = rng.beta(float(param), float(param), size=mothers.size) if kernel == BETA else 0.5
        a = rng.binomial(total, p)
        b = rng.binomial(total, p) if kernel == UNCOUPLED else total - a
    else:
        # Integer tickets preserve both equal tails even at very small probabilities.
        if kernel == MENDELIAN:
            step, numerator, denom = 1, param.numerator, 2 * param.denominator
        elif kernel == ZERO_FREE:
            # Integer correction handles k just above 2s² even beyond float precision.
            half = (mothers + 1) // 2
            step = np.sqrt(half).astype(np.int64)
            step += step * step < half
            numerator = mothers.astype(np.uint64)
            denom = 4 * step.astype(np.uint64)**2
        else:
            step, numerator, denom = mothers, 1, 4 * mothers.astype(np.uint64)
        tickets = rng.integers(denom, size=mothers.size, dtype=np.uint64)
        jump = np.where(tickets < numerator, -step, np.where(tickets < 2 * numerator, step, 0))
        a, b = mothers + jump, mothers - jump
    left[positive], right[positive] = a, b
    return left, right
