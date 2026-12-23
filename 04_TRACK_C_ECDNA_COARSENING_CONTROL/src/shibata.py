"""W2. Conditional sensitivity of folded FISH counts, never a K2 calibration."""
from collections import Counter, defaultdict
import csv
from fractions import Fraction
import hashlib
from pathlib import Path
from typing import NamedTuple
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import numpy as np

from .config import CFG


FILENAME = "41467_2026_76566_MOESM13_ESM.xlsx"
SHA256 = "4765abb2fba1c0ebd829ffd9b5f22452b2d069d3dc49eebef1545bd2835a8f3b"
# Sheet -> (records, folders, folder-image keys, odd observed sums), per SOURCES.
EXPECTED = {"Fig3d": (2758, 12, 1558, 1339), "Fig6e-f, FigS9d": (2026, 12, 1055, 1025),
            "Fig7g-h": (447, 4, 269, 208), "FigS11d": (1559, 12, 910, 763),
            "FigS11f": (241, 2, 132, 130)}
FROZEN = CFG["kernels"]["K2_BetaBinomial"]["rho_K2"]
UNKNOWN = "UNIDENTIFIED_UNDER_CURRENT_METADATA"


def rho_mom(mu, rho_asym):
    """Effective second moment after uniform random relabeling, for S > 1."""
    return 4*mu*(1-mu)*rho_asym + (2*mu-1)**2


def folded_pmf(n, alpha, beta):
    """Exact beta-binomial law of min(j,n-j), including the midpoint once."""
    a, b = Fraction(alpha), Fraction(beta)
    if n < 0 or min(a, b) <= 0:
        raise ValueError("invalid beta-binomial parameters")
    weights = [Fraction(1)]
    for j in range(n):
        weights.append(weights[-1] * Fraction(n-j, j+1) * (a+j) / (b+n-j-1))
    norm = sum(weights)
    return {j: (weights[j] + (weights[n-j] if 2*j != n else 0)) / norm
            for j in range(n//2+1)}


class Pair(NamedTuple):
    sheet: str
    folder: str
    image: str
    x: int
    y: int
    area1: float
    area2: float


def _pairs(book):
    """Read only the five signed pairing sheets. Preserve identifiers and all rows."""
    strings = ["".join(si.itertext()) for si in ET.fromstring(book.read("xl/sharedStrings.xml"))]
    targets = {r.get("Id"): r.get("Target") for r in ET.fromstring(
        book.read("xl/_rels/workbook.xml.rels"))}
    paths = {s.get("name"): targets[next(v for k, v in s.items() if k.endswith("}id"))]
             for s in ET.fromstring(book.read("xl/workbook.xml")).findall(".//{*}sheet")}
    for name in EXPECTED:
        path = paths[name]
        content = book.read(path.lstrip("/") if path.startswith("/") else "xl/" + path)
        rows = iter(ET.fromstring(content).findall(".//{*}row"))

        def columns(row):
            record = {}
            for cell in row.findall("{*}c"):
                val = cell.findtext("{*}v")
                if val is not None:
                    key = cell.get("r").rstrip("0123456789")
                    record[key] = strings[int(val)] if cell.get("t") == "s" else val
            return record

        names = columns(next(rows))
        for row in rows:
            r = {names[c]: val for c, val in columns(row).items()}
            p = Pair(name, r["Folder"], r["Image"], int(r["Cell1_ecDNA"]), int(r["Cell2_ecDNA"]),
                     float(r["Cell1_Area"]), float(r["Cell2_Area"]))
            if min(p.x, p.y) < 1 or not p.folder or not p.image:
                raise ValueError("unexpected counts or identifiers")
            yield p


def _mom(rows):
    """Ratio of sums. Keep negative discrepancy visible, even outside the model."""
    n = len(rows)
    sums = [r.x+r.y for r in rows]
    numerator = sum((r.x-r.y)**2 for r in rows) - sum(sums)
    denominator = sum(s*(s-1) for s in sums)
    return dict(n=n, odd_S=sum(s % 2 for s in sums),
                rho_mom=numerator/denominator if denominator else None)


def _projection(rows, bounds, observed):
    """Solve sum E[(2X-S)^2 | S, L<=X<=S-L] = observed sum by monotonicity.

    Within each support, adjacent beta-binomial mass ratios towards the centre
    decrease with rho. The expected squared imbalance therefore increases.
    """
    if not rows:
        return None
    if not any(bounds):
        return observed if 0 <= observed < 1 else None
    hist = Counter((r.x+r.y, low) for r, low in zip(rows, bounds, strict=True))
    n, low = np.array(list(hist)).T[:, :, None]
    freq = np.array(list(hist.values()))
    target = sum((r.x-r.y)**2 for r in rows)
    # Fold support. For a positive lower bound the limit rho -> 1 is finite here.
    width = n//2-low
    if not width.max():
        return None
    idx = np.arange(width.max()+1)
    j = low + np.minimum(idx, width)
    multiplicity = np.where(idx <= width, np.where(2*j == n, 1., 2.), 0.)
    square = (n-2*j)**2
    factor = (n-j+1)/j

    def prediction(rho):
        # alpha=(1-rho)/(2*rho), ratios scaled to avoid division by rho.
        ratios = factor * (1-rho+2*rho*(j-1)) / (1-rho+2*rho*(n-j))
        ratios[:, 0] = 1
        ratios[idx > width] = 1
        w = np.cumprod(ratios, axis=1) * multiplicity
        return float(freq @ ((w*square).sum(axis=1) / w.sum(axis=1)))

    left, right = 0., 1.
    if not prediction(left) <= target < prediction(right):
        return None
    for _ in range(42):
        mid = (left+right)/2
        if prediction(mid) < target:
            left = mid
        else:
            right = mid
    return (left+right)/2


# Hypothetical sensitivity checks only. No inference that these were the actual filters.
SCREENS = {
    "visible": (0, None, False),
    "positive": (1, None, False),
    "min2": (2, None, False),
    "positive_area_wide": (1, (0.3, 1.5), False),
    "positive_area_narrow": (1, (0.5, 1.0), False),
    "positive_area_wide_p95": (1, (0.3, 1.5), True),
}


def _position(value):
    if value is None:
        return "NO_SOLUTION"
    return "BELOW" if value < FROZEN[0] else "ABOVE" if value > FROZEN[1] else "WITHIN"


def _sensitivity(rows, caps):
    for name, (floor, area, use_cap) in SCREENS.items():
        selected, bounds = [], []
        for r in rows:
            if area and not (area[0] <= min(r.area1,r.area2) <= max(r.area1,r.area2) <= area[1]):
                continue
            low = max(floor, r.x+r.y-caps[r[:2]]) if use_cap else floor
            if min(r.x,r.y) >= low:
                selected.append(r)
                bounds.append(low)
        stats = _mom(selected)
        ref = _projection(selected, bounds, stats["rho_mom"])
        yield dict(assumption=name, **stats, rho_K2_conditional=ref, position=_position(ref))


def _write(path, rows):
    with path.open("x", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def analyze(workbook: Path, dest: Path) -> dict:
    """Return compact W2 summary. Write hierarchical detail into the new L2 run."""
    if workbook.is_symlink() or hashlib.sha256(workbook.read_bytes()).hexdigest() != SHA256:
        raise ValueError("MOESM13 source fingerprint mismatch")
    with ZipFile(workbook) as book:
        rows = list(_pairs(book))
    sheets, folders, images = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in rows:
        sheets[r.sheet].append(r)
        folders[r[:2]].append(r)
        images[r[:3]].append(r)
    for name, expected in EXPECTED.items():
        part = sheets[name]
        actual = (len(part), len({r.folder for r in part}), len({r[:3] for r in part}),
                  _mom(part)["odd_S"])
        if actual != expected:
            raise ValueError(f"{name}: expected {expected}, read {actual}")
    caps = {key: int(np.quantile([x for r in group for x in (r.x,r.y)], 0.95, method="linear"))
            for key, group in folders.items()}
    detail = [dict(sheet=name, folder=f, image_count=len({r.image for r in group}),
                   p95_cap=caps[name,f], **entry)
              for (name,f),group in sorted(folders.items()) for entry in _sensitivity(group, caps)]
    _write(dest/"w2_folders.csv", detail)
    _write(dest/"w2_images.csv", [dict(sheet=name, folder=f, image=i, **_mom(group))
                                  for (name,f,i),group in sorted(images.items())])
    combined = list(_sensitivity(rows,caps))
    by_sheet = [dict(sheet=name, folders=EXPECTED[name][1], images=EXPECTED[name][2], **entry)
                for name, group in sheets.items() for entry in _sensitivity(group,caps)]
    refs = [e["rho_K2_conditional"] for e in combined if e["rho_K2_conditional"] is not None]
    envelope = [min(refs),max(refs)] if refs else None
    pos = "NO_SOLUTION"
    if envelope:
        pos = ("BELOW" if max(refs)<FROZEN[0] else "ABOVE" if min(refs)>FROZEN[1]
               else "WITHIN" if min(refs)>=FROZEN[0] and max(refs)<=FROZEN[1] else "OVERLAPS")
    return dict(sha256=SHA256, records=len(rows), sheets=len(sheets), folders=len(folders),
                images=len(images), odd_S=combined[0]["odd_S"], aggregate=combined, by_sheet=by_sheet,
                rho_asym=UNKNOWN, rho_mom=combined[0]["rho_mom"], rho_K2=UNKNOWN,
                conditional_envelope=envelope, frozen_range=FROZEN, position=pos,
                assumptions=SCREENS, notes=[
                    "S is the visible sum. Assume label-neutral independent thinning, no false positives, "
                    "and latent beta propensity independent of S. Odd S is allowed. Never infer S=2k.",
                    "rho_mom is the observed proxy sum((C1-C2)^2-S)/sum(S*(S-1)) after random relabeling. "
                    "Filtering may bias this proxy. Negative discrepancies remain visible.",
                    "Screen tuple = minimum per daughter, both areas in interval, optional upper cap. "
                    "Cap = floor of pooled cell P95 in the original sheet-folder. Assume area ignorable "
                    "given S. Low-count merging, selection and detection are not identified.",
                    "rho_K2_conditional matches squared imbalance under a symmetric beta-binomial law "
                    "conditioned on S and retained counts. Null indicates no unique in-domain solution. "
                    "Envelope = range of feasible pooled screen projections, not a confidence interval.",
                    "Half Beta(a,a+1) plus half Beta(a+1,a) equals Beta(a,a), but the two underlying "
                    "rho_asym values differ. rho_mom = 4*mu*(1-mu)*rho_asym + (2*mu-1)^2 before selection.",
                    "All-sheet projections are descriptive only and pool heterogeneous interventions and "
                    "HSR controls. Sheet-folder and image keys are not independent biological replicates. "
                    "No K2 setting, resource cost or treatment effect is identified by these data."])
