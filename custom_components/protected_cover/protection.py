"""Pure interval and command policy."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum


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


@dataclass(frozen=True)
class Policy:
    bounds: Bounds
    active: tuple[str, ...]
    failed: tuple[str, ...]
    blocked: str | None

    def target(self, requested: int, behavior: str) -> tuple[int | None, str]:
        if self.blocked:
            return None, self.blocked
        if self.bounds.contains(requested):
            return requested, "forwarded"
        if behavior == "reject":
            return None, "rejected"
        return self.bounds.clamp(requested), "clamped"


def evaluate(rules: Iterable[EvaluatedRule], failure_policy: str) -> Policy:
    low, high = 0, 100
    active, failed = [], []
    for rule in rules:
        if rule.outcome == Outcome.INDETERMINATE:
            failed.append(rule.id)
        if rule.outcome == Outcome.MATCHED or (
            rule.outcome == Outcome.INDETERMINATE
            and failure_policy == "activate_restriction"
        ):
            active.append(rule.id)
            low = max(low, rule.bounds.low)
            high = min(high, rule.bounds.high)
    blocked = None
    if low > high:
        blocked = "conflicted"
    elif failed and failure_policy != "activate_restriction":
        blocked = "indeterminate"
    return Policy(
        Bounds(low, high), tuple(sorted(active)), tuple(sorted(failed)), blocked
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
