"""Pure interval and command policy."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum


class RuleType(StrEnum):
    RESTRICTION = "restriction"
    PERMISSION = "permission"


class Outcome(StrEnum):
    MATCHED = "matched"
    NOT_MATCHED = "not_matched"
    INDETERMINATE = "indeterminate"


@dataclass(frozen=True)
class Bounds:
    low: int = 0
    high: int = 100

    def clamp(self, target: int) -> int:
        return max(self.low, min(self.high, target))

    def contains(self, target: int) -> bool:
        return self.low <= target <= self.high


@dataclass(frozen=True)
class EvaluatedRule:
    id: str
    bounds: Bounds
    outcome: Outcome
    rule_type: RuleType = RuleType.RESTRICTION


@dataclass(frozen=True)
class Policy:
    bounds: Bounds
    active: tuple[str, ...]
    failed: tuple[str, ...]
    blocked: str | None
    permissions: tuple[str, ...] = ()

    def target(self, requested: int, behavior: str) -> tuple[int | None, str]:
        if self.blocked:
            return None, self.blocked
        if self.bounds.contains(requested):
            return requested, "forwarded"
        if behavior == "reject":
            return None, "rejected"
        return self.bounds.clamp(requested), "clamped"


def evaluate(
    rules: Iterable[EvaluatedRule], failure_policy: str, default: Bounds = Bounds()
) -> Policy:
    granted_low, granted_high = default.low, default.high
    low, high = 0, 100
    active, failed, permissions = [], [], []
    for rule in rules:
        if rule.rule_type == RuleType.PERMISSION:
            if rule.outcome == Outcome.MATCHED:
                permissions.append(rule.id)
                granted_low = min(granted_low, rule.bounds.low)
                granted_high = max(granted_high, rule.bounds.high)
            continue
        if rule.outcome == Outcome.INDETERMINATE:
            failed.append(rule.id)
        if rule.outcome == Outcome.MATCHED or (
            rule.outcome == Outcome.INDETERMINATE
            and failure_policy == "activate_restriction"
        ):
            active.append(rule.id)
            low = max(low, rule.bounds.low)
            high = min(high, rule.bounds.high)
    low, high = max(low, granted_low), min(high, granted_high)
    blocked = None
    if low > high:
        blocked = "conflicted"
    elif failed and failure_policy != "activate_restriction":
        blocked = "indeterminate"
    return Policy(
        Bounds(low, high),
        tuple(sorted(active)),
        tuple(sorted(failed)),
        blocked,
        tuple(sorted(permissions)),
    )


def position(value: object) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not 0 <= value <= 100
        or int(value) != value
    ):
        raise ValueError("invalid_position")
    return int(value)


def bounds(low: object, high: object) -> Bounds:
    result = Bounds(position(low), position(high))
    if result.low > result.high:
        raise ValueError("invalid_bounds")
    return result
