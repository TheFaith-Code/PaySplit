"""Pure split engine. No I/O. Money is integer kobo; percents are basis points (1000 = 10%)."""
from dataclasses import dataclass
from typing import Sequence

PERCENT, FIXED, REMAINDER = "percent", "fixed", "remainder"
BPS = 10_000


class SplitError(ValueError):
    pass


class OverAllocationError(SplitError):
    pass


@dataclass(frozen=True)
class RuleSpec:
    rule_id: str
    recipient_id: str
    kind: str
    value: int = 0
    priority: int = 0


@dataclass(frozen=True)
class Allocation:
    rule_id: str
    recipient_id: str
    amount: int


@dataclass(frozen=True)
class SplitResult:
    allocations: list[Allocation]
    unallocated: int  # stays in the user's wallet


def compute_split(amount: int, rules: Sequence[RuleSpec]) -> SplitResult:
    """Invariant: sum(allocations) + unallocated == amount, always."""
    if amount <= 0:
        raise SplitError("amount must be positive")
    ordered = sorted(rules, key=lambda r: (r.priority, r.rule_id))
    remainders = [r for r in ordered if r.kind == REMAINDER]
    if len(remainders) > 1:
        raise SplitError("only one remainder rule is allowed")

    allocations: list[Allocation] = []
    total = 0
    for r in ordered:
        if r.kind == PERCENT:
            if not 0 < r.value <= BPS:
                raise SplitError("percent must be between 1 and 10000 basis points")
            amt = amount * r.value // BPS  # floor, so leftovers are never negative
        elif r.kind == FIXED:
            if r.value <= 0:
                raise SplitError("fixed amount must be positive")
            amt = r.value
        elif r.kind == REMAINDER:
            continue
        else:
            raise SplitError(f"unknown rule kind: {r.kind}")
        total += amt
        allocations.append(Allocation(r.rule_id, r.recipient_id, amt))

    if total > amount:
        raise OverAllocationError(f"rules allocate {total} but income is {amount}")

    left = amount - total
    if remainders and left > 0:
        allocations.append(Allocation(remainders[0].rule_id, remainders[0].recipient_id, left))
        left = 0
    return SplitResult([a for a in allocations if a.amount > 0], left)
