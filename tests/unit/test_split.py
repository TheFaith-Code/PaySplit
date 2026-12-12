import pytest

from app.engine.split import OverAllocationError, RuleSpec, SplitError, compute_split

NGN = 100  # kobo per naira


def test_brief_example():
    rules = [
        RuleSpec("r1", "emergency", "percent", 1000, 1),
        RuleSpec("r2", "mother", "fixed", 100_000 * NGN, 2),
        RuleSpec("r3", "brother", "fixed", 50_000 * NGN, 3),
        RuleSpec("r4", "savings", "fixed", 200_000 * NGN, 4),
    ]
    res = compute_split(600_000 * NGN, rules)
    assert [a.amount for a in res.allocations] == [60_000 * NGN, 100_000 * NGN, 50_000 * NGN, 200_000 * NGN]
    assert res.unallocated == 190_000 * NGN


def test_remainder_takes_leftover():
    res = compute_split(1000, [RuleSpec("a", "x", "fixed", 300), RuleSpec("b", "y", "remainder")])
    assert [a.amount for a in res.allocations] == [300, 700]
    assert res.unallocated == 0


def test_rounding_never_creates_or_loses_money():
    for amount in range(1, 5000, 37):
        rules = [RuleSpec("a", "x", "percent", 3333), RuleSpec("b", "y", "percent", 3333, 1)]
        res = compute_split(amount, rules)
        assert sum(a.amount for a in res.allocations) + res.unallocated == amount


def test_over_allocation_rejected():
    with pytest.raises(OverAllocationError):
        compute_split(1000, [RuleSpec("a", "x", "fixed", 800), RuleSpec("b", "y", "fixed", 300)])


def test_two_remainders_rejected():
    with pytest.raises(SplitError):
        compute_split(1000, [RuleSpec("a", "x", "remainder"), RuleSpec("b", "y", "remainder")])


def test_zero_percent_rounding_is_dropped():
    res = compute_split(5, [RuleSpec("a", "x", "percent", 100)])  # 1% of 5 kobo = 0
    assert res.allocations == [] and res.unallocated == 5
