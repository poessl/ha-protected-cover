import pytest
from hypothesis import given
from hypothesis import strategies as st

from custom_components.protected_cover.protection import (
    Bounds,
    EvaluatedRule,
    Outcome,
    evaluate,
    position,
)


@given(
    st.lists(st.tuples(st.integers(0, 100), st.integers(0, 100))), st.integers(0, 100)
)
def test_intersection(intervals, requested):
    rules = [
        EvaluatedRule(str(index), Bounds(min(a, b), max(a, b)), Outcome.MATCHED)
        for index, (a, b) in enumerate(intervals)
    ]
    policy = evaluate(rules, "fail_closed")
    assert policy == evaluate(reversed(rules), "fail_closed")
    target, reason = policy.target(requested, "clamp")
    if target is None:
        assert reason == "conflicted"
        assert not any(
            all(rule.bounds.contains(i) for rule in rules) for i in range(101)
        )
        return
    assert all(rule.bounds.contains(target) for rule in rules)
    assert policy.target(target, "reject") == (target, "forwarded")
    assert policy.target(requested, "reject") == (
        (target, "forwarded") if requested == target else (None, "rejected")
    )


def test_failure_policies():
    rule = EvaluatedRule("broken", Bounds(40, 100), Outcome.INDETERMINATE)
    assert evaluate([rule], "fail_closed").target(0, "clamp") == (None, "indeterminate")
    policy = evaluate([rule], "activate_restriction")
    assert policy.target(0, "clamp") == (40, "clamped")
    assert policy.active == policy.failed == ("broken",)
    assert (
        evaluate(
            [EvaluatedRule("false", Bounds(40, 100), Outcome.NOT_MATCHED)],
            "fail_closed",
        ).bounds
        == Bounds()
    )


@pytest.mark.parametrize(
    "value", [True, False, -1, 101, 2.5, None, "20", float("nan"), float("inf")]
)
def test_bad_position(value):
    with pytest.raises(ValueError, match="invalid_position"):
        position(value)


def test_integral_selector_positions():
    assert position(0) == 0
    assert position(100.0) == 100
