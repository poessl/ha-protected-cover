"""Native checker lifecycle and conservative dependency preflight."""

import json
import logging
from collections.abc import Iterator, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from math import isfinite
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import condition
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.condition import ConditionChecker
from homeassistant.helpers.selector import ConditionSelector

from .protection import Bounds, EvaluatedRule, Outcome, position

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Input:
    entity_id: str
    attribute: str | None = None
    numeric: bool = False

    def failure(self, hass: HomeAssistant) -> str | None:
        state = hass.states.get(self.entity_id)
        if state is None:
            return f"{self.entity_id}: entity missing"
        if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return f"{self.entity_id}: state is {state.state}"
        value = (
            state.state
            if self.attribute is None
            else state.attributes.get(self.attribute)
        )
        operand = self.entity_id + (
            f" attribute {self.attribute}" if self.attribute else ""
        )
        if value is None:
            return f"{operand}: value missing"
        if value in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return f"{operand}: value is {value}"
        if self.numeric:
            try:
                if not isinstance(value, bool) and isfinite(float(value)):
                    return None
            except TypeError, ValueError, OverflowError:
                pass
            return f"{operand}: expected a finite number, got {value!r}"
        return None


def inputs(node: dict[str, Any]) -> Iterator[Input]:
    """Extract only dependencies with a verified state-event contract."""
    enabled = node.get("enabled", True)
    if enabled is False:
        return
    if enabled is not True:
        raise ValueError("unsupported_condition: enabled must be a static boolean")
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
        raise ValueError(
            f"unsupported condition type {kind!r}, for={node.get('for')!r}, "
            f"value_template present={node.get('value_template') is not None}"
        )
    ids = node.get("entity_id", [])
    if not ids:
        raise ValueError("unsupported_condition: entity_id is missing")
    numeric = kind == "numeric_state"
    for entity_id in ids:
        if not isinstance(entity_id, str):
            raise ValueError("unsupported_condition: entity_id must be a string")
        yield Input(entity_id, node.get("attribute"), numeric)
    if numeric:
        for threshold in (node.get("above"), node.get("below")):
            if isinstance(threshold, str):
                yield Input(threshold, numeric=True)
            elif threshold is not None and not isfinite(threshold):
                raise ValueError(
                    "unsupported_condition: numeric threshold is not finite"
                )
    else:
        states = node["state"]
        for value in states if isinstance(states, list) else [states]:
            if isinstance(value, str) and cv.INPUT_ENTITY_ID.match(value):
                yield Input(value)


@dataclass
class Rule:
    id: str
    name: str
    bounds: Bounds
    checker: ConditionChecker
    dependencies: tuple[Input, ...] | None

    unsupported_reason: str | None = None
    _last_failure: str | None = field(default=None, init=False, repr=False)
    _last_outcome: Outcome | None = field(default=None, init=False, repr=False)

    def evaluate(self, hass: HomeAssistant) -> EvaluatedRule:
        result = Outcome.INDETERMINATE
        exception = None
        failure = self.unsupported_reason if self.dependencies is None else None
        if self.dependencies is None:
            failure = failure or "unsupported condition dependencies"
        else:
            try:
                failures = [item.failure(hass) for item in self.dependencies]
                failure = "; ".join(reason for reason in failures if reason) or None
                if failure is None:
                    result = (
                        Outcome.NOT_MATCHED
                        if self.checker.async_check() is False
                        else Outcome.MATCHED
                    )
            except Exception as exc:
                failure = f"condition checker raised {type(exc).__name__}: {exc}"
                exception = exc
        if failure != self._last_failure:
            if failure:
                _LOGGER.warning(
                    "Restriction %s (%s) cannot be evaluated: %s",
                    self.name,
                    self.id,
                    failure,
                    exc_info=exception,
                )
            else:
                _LOGGER.info(
                    "Restriction %s (%s) evaluation recovered", self.name, self.id
                )
        if result != self._last_outcome or failure != self._last_failure:
            _LOGGER.debug(
                "Restriction %s (%s): outcome=%s, failure=%s, dependencies=%s",
                self.name,
                self.id,
                result,
                failure,
                self.dependencies,
            )
        self._last_failure = failure
        self._last_outcome = result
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
    unsupported_reason = None
    try:
        dependencies = tuple(inputs(config))
    except (ValueError, KeyError, TypeError) as exc:
        unsupported_reason = str(exc)
        if reactive and data.get("enabled", True):
            raise ValueError("unsupported_condition") from exc
        dependencies = None
    checker = await condition.async_from_config(hass, config)
    return Rule(
        rule_id,
        data["name"],
        Bounds(low, high),
        checker,
        dependencies,
        unsupported_reason,
    )
