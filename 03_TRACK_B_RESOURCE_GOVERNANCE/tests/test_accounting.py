"""§§4, 8.4 and 10. Deterministic posting and cancellation adversaries."""
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction as F

import pytest

from gnt_b1.ledger import AccountingError, Ledger


def heartbeats(book, price=1):
    for r in range(4):
        book.send(r, 1, price)
    return book


def test_protection_is_charged_once_even_with_reordered_commands():
    ledger = Ledger()
    for n in (0, 1):
        book = heartbeats(ledger.begin(n, 300, 32))
        book.commit(2, n)
        row = book.close(ledger)
        assert row.response == 0 and row.Q == n + 1
        assert row.J - row.J0 == 256 + (40 - 8 - 4 - 1) + 4

    book = ledger.begin(2, 300, 32)
    book.allocate(2, 0, 4, 2, 2)
    book.allocate(2, 1, 4, 1, 3)
    assert (ledger, book) == deepcopy((ledger, book))
    heartbeats(book)
    book.settle(2, 1, True)
    # Sequence 0 has not arrived. A newer executed command cannot release it.
    book.transfer(2, 0, 1)
    book.transfer(2, 1, F(3, 2))
    book.move()
    row = book.close(ledger)
    assert row.outstanding == ((2, 0),) and row.response == 1
    assert (row.task, row.maintenance, row.replication) == (8, F(11, 2), F(5, 2))
    assert row.J - row.J0 == 30 * 8 + (40 - 8 - 4)
    assert row.move == 4 and row.residual == 0

    row = heartbeats(ledger.begin(3, 300, 32)).close(ledger)
    assert row.outstanding == ((2, 0),)
    book = heartbeats(ledger.begin(4, 300, 32))
    with pytest.raises(AccountingError, match="expired"):
        deepcopy(book).close(deepcopy(ledger))
    book.settle(2, 0, False)
    book.commit(3, 4)
    row = book.close(ledger)
    assert row.released == ((2, 0),) and row.outstanding == ((3, 4),)
    assert row.J - row.J0 == 256 + (40 - 8 - 4 - 1) + 4 + 1
    assert row == deepcopy(row)
    assert ledger.cancel() == row.Q == 1
    assert ledger.J == row.J + 1 and ledger.Q == ledger.cancel() == 0


def test_competing_responses_and_prepaid_repeated_hops():
    ledger = Ledger(pending={(2, 0): F(1), (2, 1): F(1)})
    book = ledger.begin(2, 300, 32)
    book.sense(2)
    book.send(2, 3, 1)
    for r, hops in enumerate((1, 2, 3, 2)):
        book.send(r, hops, 1)
    book.commit(2, 2)
    book.settle(2, 0, False)
    book.settle(2, 1, True)
    row = book.close(ledger)
    assert row.comm == 11 and row.sense == 1 and row.response == 1
    assert row.gov == 21 and row.Q == 1 and row.J == 280
    assert (row.Q0, row.executed, row.released) == (2, ((2, 1),), ((2, 0),))


def test_empty_ring_quarantine_and_general_overflow():
    ledger = Ledger()
    for n in range(12):
        row = heartbeats(ledger.begin(n, 600, 64), price=0).close(ledger)
        assert row.q == 8 and row.J - row.J0 == 512 + 32 + 4
        assert row.S == min(512, 44 * (n + 1))
        assert row.waste == (16 if n == 11 else 0)
        assert row.task == row.replication == row.maintenance == row.comm == 0
    assert ledger.begin(12, 44, 64).q == 8
    with pytest.raises(AccountingError):
        Ledger(J=F(10000)).begin(0, 43, 32)
    assert Ledger(J=F(10000)).begin(0, 44, 32).q == 0


def test_negative_double_and_cross_account_postings_are_rejected():
    ledger = Ledger(pending={(0, 0): F(1), (0, 1): F(1)})
    book = ledger.begin(2, 300, 32)
    book.allocate(0, 1, 4, 2, 2)
    book.sense(0)
    book.send(0, 1, 1)
    heartbeats(book)
    book.commit(0, 2)
    book.settle(0, 1, True)
    book.transfer(0, 1, 1)
    book.move()
    for post in (
        lambda: book.allocate(1, 0, 7, -1, 2), lambda: book.allocate(1, 0, 4, 2, 3),
        lambda: book.allocate(0, 1, 4, 2, 2), lambda: book.send(0, 1, 1),
        lambda: book.send(1, 4, 1), lambda: book.commit(0, 2), lambda: book.sense(0),
        lambda: book.settle(0, 0, True), lambda: book.settle(0, 1, False),
        lambda: book.settle(0, 2, True), lambda: book.transfer(0, 1, 1), book.move,
    ):
        with pytest.raises(AccountingError):
            post()
    row = book.close(ledger)
    with pytest.raises(AccountingError):
        book.close(ledger)
    # A balanced total alone would miss a transfer of quarantine to births.
    diverted = replace(row, J=row.J - 1, replication=row.replication + 1)
    assert diverted.residual == 0
    for faulty in (diverted, replace(row, S=F(-1)), replace(row, J=row.J + F(1, 10**30))):
        with pytest.raises(AccountingError):
            faulty.assert_conservation()
