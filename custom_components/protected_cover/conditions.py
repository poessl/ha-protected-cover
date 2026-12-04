"""Native checker lifecycle and conservative dependency preflight."""

import json
from collections.abc import Iterator, Mapping
from copy import deepcopy
from dataclasses import dataclass
from math import isfinite
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import condition
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.condition import ConditionChecker
from homeassistant.helpers.selector import ConditionSelector

from .protection import Bounds, EvaluatedRule, Outcome, position


@dataclass(frozen=True)
class Input:
    entity_id: str
    attribute: str | None = None
    numeric: bool = False

    def healthy(self, hass: HomeAssistant) -> bool:
        state = hass.states.get(self.entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return False
        value = (
            state.state
            if self.attribute is None
            else state.attributes.get(self.attribute)
        )
        if value is None or value in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return False
        if self.numeric:
            try:
                return not isinstance(value, bool) and isfinite(float(value))
            except TypeError, ValueError, OverflowError:
                return False
        return True


def inputs(node: dict[str, Any]) -> Iterator[Input]:
    """Extract only dependencies with a verified state-event contract."""
    enabled = node.get("enabled", True)
    if enabled is False:
        return
    if enabled is not True:
        raise ValueError("unsupported_condition")
    kind = node["condition"]
    if kind in ("and", "or", "not"):
        for child in node["conditions"]:
            yield from inputs(child)
        return
    if (
        kind not in ("state", "numeric_state")
        or node.get("for") is not None
        or (node.get("value_template") is not None)
    ):
        raise ValueError("unsupported_condition")
    ids = node.get("entity_id", [])
    if not ids:
        raise ValueError("unsupported_condition")
    numeric = kind == "numeric_state"
    for entity_id in ids:
        if not isinstance(entity_id, str):
            raise ValueError("unsupported_condition")
        yield Input(entity_id, node.get("attribute"), numeric)
    if numeric:
        for threshold in (node.get("above"), node.get("below")):
            if isinstance(threshold, str):
                yield Input(threshold, numeric=True)
            elif threshold is not None and not isfinite(threshold):
                raise ValueError("unsupported_condition")
    else:
        states = node["state"]
        for value in states if isinstance(states, list) else [states]:
            if isinstance(value, str) and cv.INPUT_ENTITY_ID.match(value):
                yield Input(value)


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    bounds: Bounds
    checker: ConditionChecker
    dependencies: tuple[Input, ...] | None

    def evaluate(self, hass: HomeAssistant) -> EvaluatedRule:
        result = Outcome.INDETERMINATE
        if self.dependencies is not None:
            try:
                if all(item.healthy(hass) for item in self.dependencies):
                    result = (
                        Outcome.NOT_MATCHED
                        if self.checker.async_check() is False
                        else Outcome.MATCHED
                    )
            except Exception:
                # A checker exception must never turn into permission to move.
                pass
        return EvaluatedRule(self.id, self.bounds, result)


async def compile_rule(
    hass: HomeAssistant, rule_id: str, data: Mapping[str, Any], reactive: bool
) -> Rule:
    low, high = position(data["min_position"]), position(data["max_position"])
    if low > high:
        raise ValueError("invalid_bounds")
    payload = data["conditions"]
    if not isinstance(payload, list) or not payload:
        raise ValueError("empty_conditions")
    json.dumps(payload, allow_nan=False)
    checked = ConditionSelector()(deepcopy(payload))
    config = await condition.async_validate_condition_config(
        hass, {"condition": "and", "conditions": checked}
    )
    try:
        dependencies = tuple(inputs(config))
    except ValueError, KeyError, TypeError:
        if reactive and data.get("enabled", True):
            raise ValueError("unsupported_condition") from None
        dependencies = None
    checker = await condition.async_from_config(hass, config)
    return Rule(rule_id, data["name"], Bounds(low, high), checker, dependencies)
