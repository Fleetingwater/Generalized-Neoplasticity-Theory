"""§§4–6. Exact RU accounts. Only S can fund another tick or another birth."""
from dataclasses import dataclass, field
from fractions import Fraction as F

from .config import GOV_LIMIT, K, MOVE_LIMIT, Q_MAX, REGIONS, TIMEOUT, TOTAL_RU

Key = tuple[int, int]  # (region, slot) or (region, command sequence)
GOV = K * GOV_LIMIT
RESERVED = GOV + MOVE_LIMIT


class AccountingError(ValueError):
    """A rejected posting or failed identity stops the trajectory, even under -O."""


def _check(ok, message):
    if not ok:
        raise AccountingError(message)


def _ru(value):
    if type(value) not in (int, F) or value < 0:
        raise AccountingError(f"Invalid RU amount: {value!r}")
    return F(value) if type(value) is int else value


def _region(r):
    _check(type(r) is int and r in REGIONS, "Unknown region")


def _funds(S, B, N):
    free = _ru(S) + _ru(B) - RESERVED
    _check(free >= 0, "Insufficient general funds for guaranteed allocations")
    q = min(F(Q_MAX), free / N)
    surplus = free - q * N
    reserve = min(F(Q_MAX * N), surplus)
    return q, reserve, surplus - reserve


@dataclass(frozen=True, slots=True)
class Receipt:
    n: int
    B: F
    S0: F
    J0: F
    Q0: F
    S: F
    J: F
    Q: F
    task: F
    maintenance: F
    N: int = 0  # No regular allocations in the three prelude ticks.
    q: F = F(0)
    occupied: int = 0
    replication: F = F(0)
    sense: F = F(0)
    comm: F = F(0)
    decision: F = F(0)
    upkeep: F = F(0)
    move: F = F(0)
    waste: F = F(0)
    committed: tuple[Key, ...] = ()
    executed: tuple[Key, ...] = ()
    released: tuple[Key, ...] = ()
    outstanding: tuple[Key, ...] = ()

    @property
    def response(self):
        return F(len(self.executed))

    @property
    def gov(self):
        return self.sense + self.comm + self.decision + self.response + self.upkeep

    @property
    def residual(self):
        return (self.S0 + self.J0 + self.Q0 + self.B - self.S - self.J - self.Q
                - self.task - self.maintenance - self.replication - self.gov - self.move - self.waste)

    def assert_conservation(self):
        for value in (self.S0, self.J0, self.Q0, self.B, self.S, self.J, self.Q, self.q,
                      self.task, self.maintenance, self.replication, self.sense, self.comm,
                      self.decision, self.upkeep, self.move, self.waste):
            _ru(value)
        _check(self.residual == 0, "§4.3 RU residual")
        _check(self.Q == len(self.outstanding) ==
               self.Q0 + len(self.committed) - self.response - len(self.released),
               "Unbalanced packet commitments")
        if self.n < 0:
            _check(self.S == self.Q == self.gov == self.replication == self.move == self.waste == 0
                   and self.J - self.J0 == self.B - self.task - self.maintenance, "Prelude leakage")
            return
        _check((self.q, self.S, self.waste) == _funds(self.S0, self.B, self.N), "Invalid slot funding")
        _check(self.task + self.maintenance + self.replication == self.occupied * self.q,
               "Occupied slots did not spend exactly their own shares")
        # Executions use old Q. New promises, not executions, consume today's quota.
        unused = GOV - (self.gov - self.response) - len(self.committed)
        vacancies = (self.N - self.occupied) * self.q
        _check(min(unused, vacancies, MOVE_LIMIT - self.move) >= 0, "Quota exceeded")
        _check(self.J - self.J0 ==
               vacancies + unused + MOVE_LIMIT - self.move + len(self.released),
               "Quarantined resources diverted")


@dataclass(slots=True)
class Ledger:
    S: F = F(0)
    J: F = F(0)
    pending: dict[Key, F] = field(default_factory=dict)
    last: int | None = None

    @property
    def Q(self):
        return sum(self.pending.values(), F(0))

    def begin(self, n, B, N):
        _check(n >= 0 and (self.last is None or n == self.last + 1), "Wrong accounting tick")
        _check(type(N) is int and N in (8 * K, 16 * K), "Invalid capacity")
        for (r, seq), cost in self.pending.items():
            _region(r)
            _check(0 <= seq < n <= seq + TIMEOUT and _ru(cost) == 1, "Invalid carried promise")
        q, reserve, waste = _funds(self.S, B, N)
        return Book(n, _ru(B), N, q, reserve, waste, _ru(self.S), _ru(self.J),
                    tuple(sorted(self.pending)))

    def prelude(self, n, task, maintenance):
        """§8.4 external work orders. No sensor, controller or population spending."""
        task, maintenance = _ru(task), _ru(maintenance)
        _check(n in (-3, -2, -1) and n == (-3 if self.last is None else self.last + 1)
               and self.S == 0 and not self.pending, "Invalid prelude state")
        _check((task, maintenance) in ((0, 0), (0, 4), (4, 0))
               and (n != -1 or task + maintenance == 0), "Invalid pulse or washout")
        balance = _ru(self.J) + TOTAL_RU - task - maintenance
        row = Receipt(n, F(TOTAL_RU), self.S, self.J, self.Q, F(0), balance, F(0),
                      task, maintenance)
        row.assert_conservation()
        self.J, self.last = balance, n
        return row

    def cancel(self):
        """After reporting the terminal receipt, close all remaining Q without actions."""
        amount = self.Q
        _check(all(_ru(cost) == 1 for cost in self.pending.values()), "Invalid terminal promise")
        self.J = _ru(self.J) + amount
        self.pending.clear()
        return amount


@dataclass(slots=True)
class Book:
    """Open journal. The step-3 snapshot includes the allocations and incoming Q."""
    n: int
    B: F
    N: int
    q: F
    reserve: F
    waste: F
    S0: F
    J0: F
    incoming: tuple[Key, ...]
    slots: dict[Key, tuple[F, F, F]] = field(default_factory=dict)
    transfers: dict[Key, F] = field(default_factory=dict)
    sensed: set[int] = field(default_factory=set)
    packets: dict[int, list[F]] = field(default_factory=lambda: {r: [] for r in REGIONS})
    promises: set[Key] = field(default_factory=set)
    resolutions: dict[Key, bool] = field(default_factory=dict)
    moved: bool = False
    closed: bool = False

    def allocate(self, r, j, task, maint, rep):
        _region(r)
        _check(type(j) is int and 0 <= j < self.N // K and (r, j) not in self.slots,
               "Invalid or duplicate slot")
        amounts = _ru(task), _ru(maint), _ru(rep)
        _check(sum(amounts) == self.q and rep <= 3, "Slot spending outside allocation")
        self.slots[r, j] = amounts

    def sense(self, r):
        _region(r)
        _check(r not in self.sensed, "Sample charged twice")
        self.sensed.add(r)

    def send(self, r, hops, price):
        _region(r)
        _check(type(hops) is int and 1 <= hops <= 3 and len(self.packets[r]) < 2
               and _ru(price) in (0, 1), "Invalid packet charge")
        self.packets[r].append(hops * _ru(price))

    def commit(self, r, seq):
        _region(r)
        _check(seq == self.n and (r, seq) not in self.promises, "Invalid new promise")
        self.promises.add((r, seq))

    def settle(self, r, seq, executed):
        key = (r, seq)
        _check(key in self.incoming and key not in self.resolutions, "Unknown or spent promise")
        _check(not executed or not any(k[0] == r and v for k, v in self.resolutions.items()),
               "Two accepted actions in one region")
        self.resolutions[key] = bool(executed)

    def transfer(self, r, j, amount):
        key = (r, j)
        _check(key in self.slots and key not in self.transfers, "Invalid transfer source")
        if _ru(amount):
            _check(amount == self.slots[key][2] / 2, "Protection must transfer exactly half")
            self.transfers[key] = F(amount)

    def move(self):
        _check(not self.moved, "Migration charged twice")
        self.moved = True

    def close(self, ledger):
        _check(not self.closed and (ledger.last is None or ledger.last + 1 == self.n)
               and (ledger.S, ledger.J) == (self.S0, self.J0)
               and ledger.pending == dict.fromkeys(self.incoming, F(1)), "Stale book")
        executed = tuple(sorted(k for k, ok in self.resolutions.items() if ok))
        released = tuple(sorted(k for k, ok in self.resolutions.items() if not ok))
        pending = tuple(sorted((set(self.incoming) - self.resolutions.keys()) | self.promises))
        _check(all(seq + TIMEOUT > self.n for _, seq in pending), "Unsettled expired command")

        protected = {r for r, _ in executed}
        task = maintenance = replication = F(0)
        for key, (a, b, c) in self.slots.items():
            amount = self.transfers.get(key, F(0))
            _check(amount == (c / 2 if key[0] in protected else 0), "Unfunded or selective transfer")
            task += a
            maintenance += b + amount
            replication += c - amount

        comm = unused = F(0)
        for r, packets in self.packets.items():
            _check(len(packets) == 1 + (r in self.sensed), "Missing heartbeat or sample mismatch")
            charged = sum(packets)
            remaining = GOV_LIMIT - 2 - (r in self.sensed) - charged - ((r, self.n) in self.promises)
            _check(remaining >= 0, "Regional governance overdraw")
            comm += charged
            unused += remaining
        move = F(MOVE_LIMIT if self.moved else 0)
        quarantine = (self.J0 + self.q * (self.N - len(self.slots))
                      + unused + MOVE_LIMIT - move + len(released))
        row = Receipt(
            n=self.n, B=self.B, S0=self.S0, J0=self.J0, Q0=ledger.Q,
            S=self.reserve, J=quarantine, Q=F(len(pending)), waste=self.waste,
            N=self.N, q=self.q, occupied=len(self.slots), move=move,
            task=task, maintenance=maintenance, replication=replication,
            sense=F(len(self.sensed)), comm=comm, decision=F(K), upkeep=F(K),
            committed=tuple(sorted(self.promises)), executed=executed,
            released=released, outstanding=pending,
        )
        row.assert_conservation()
        ledger.S, ledger.J, ledger.last = row.S, row.J, self.n
        ledger.pending = dict.fromkeys(pending, F(1))
        self.closed = True
        return row
