"""§6. Within-region preparation, competition, inheritance, then a simultaneous rotation."""
from dataclasses import dataclass
from fractions import Fraction as F
from typing import NamedTuple

from .config import BASE, K, REGIONS, Trait, kernel

ID = tuple[int, int, int]
Slot = tuple[int, int]


class Unit(NamedTuple):
    uid: ID
    parent: ID | None
    founder: ID
    z: Trait


def founders(cfg):
    return {(r, j): Unit((-1, r, j), None, (-1, r, j),
                         cfg.entry if (r, j) == (2, 0) else BASE)
            for r in REGIONS for j in range(cfg.L)}


class Allocation(NamedTuple):
    task: F
    maint: F
    rep: F


@dataclass(frozen=True, slots=True)
class Birth:
    slot: Slot
    source: Slot
    child: Unit
    redrawn: bool
    changed: bool


@dataclass(frozen=True, slots=True)
class Competition:
    opportunities: dict[Slot, F]
    attempts: tuple[Slot, ...]
    deaths: tuple[Slot, ...]
    candidate_order: tuple[tuple[int, ...], ...]
    vacancy_order: tuple[tuple[int, ...], ...]
    births: tuple[Birth, ...]


def redraw(rho, u):
    cumulative = F(0)
    for z, weight in kernel(rho):
        cumulative += weight
        if u < cumulative:
            return z
    raise ValueError("invalid redraw")


def compete(cfg, rng, n, slots, replication):
    """Charge preparation outside this function. Label-free keys refer to physical slots."""
    parents = slots.copy()
    opportunities = {key: amount / 4 for key, amount in replication.items()}
    if parents.keys() != opportunities.keys() or not all(
            0 <= p <= F(3, 4) for p in opportunities.values()):
        raise ArithmeticError("Unfunded or overfunded candidate")
    attempts = tuple(key for key, p in opportunities.items()
                     if rng.uniform("candidate", n, *key) < p)
    deaths = tuple(key for key in sorted(parents)
                   if rng.uniform("death", n, *key) < cfg.death)
    for key in deaths:
        del slots[key]

    def ordered(op, r, indices):
        return tuple(sorted(indices, key=lambda j: (rng.uniform(op, n, r, j), j)))

    candidates = tuple(ordered("candidate_order", r, (j for i, j in attempts if i == r))
                       for r in REGIONS)
    vacancies = tuple(ordered("vacancy_order", r,
                              (j for j in range(cfg.L) if (r, j) not in slots))
                      for r in REGIONS)
    births = []
    for r in REGIONS:
        for j, dest in zip(candidates[r], vacancies[r]):
            parent = parents[r, j]  # may already have died
            mutate = rng.uniform("mutation", n, r, dest) < cfg.mu
            z = redraw(cfg.rho, rng.uniform("redraw", n, r, dest)) if mutate else parent.z
            child = Unit((n, r, dest), parent.uid, parent.founder, z)
            slots[r, dest] = child
            births.append(Birth((r, dest), (r, j), child, mutate, z != parent.z))
    return Competition(opportunities, attempts, deaths, candidates, vacancies, tuple(births))


def migrate(cfg, rng, n, slots, book):
    if rng.uniform("migration", n) >= cfg.m:
        return ()
    selected = tuple((r, rng.index(cfg.L, "movement_slot", n, r)) for r in REGIONS)
    contents = tuple(slots.pop(key, None) for key in selected)
    for r, unit in enumerate(contents):
        if unit is not None:
            slots[selected[(r + 1) % K]] = unit
    book.move()  # all four dispatch fees, including empty positions
    return selected
