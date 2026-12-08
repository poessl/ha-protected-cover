"""Native condition compilation and evaluation."""

import json
import logging
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import condition
from homeassistant.helpers.condition import ConditionChecker
from homeassistant.helpers.selector import ConditionSelector

from .protection import Bounds, EvaluatedRule, Outcome, RuleType, bounds

_LOGGER = logging.getLogger(__name__)


@dataclass
class Rule:
    id: str
    name: str
    bounds: Bounds
    checker: ConditionChecker
    rule_type: RuleType
    _last_failure: str | None = field(default=None, init=False, repr=False)
    _last_outcome: Outcome | None = field(default=None, init=False, repr=False)

    def evaluate(self) -> EvaluatedRule:
        failure = None
        exception = None
        try:
            result = (
                Outcome.MATCHED
                if self.checker.async_check() is True
                else Outcome.NOT_MATCHED
            )
        except Exception as exc:
            result = Outcome.INDETERMINATE
            failure = f"condition checker raised {type(exc).__name__}: {exc}"
            exception = exc
        if failure != self._last_failure:
            if failure:
                _LOGGER.warning(
                    "%s %s (%s) cannot be evaluated: %s",
                    self.rule_type.value.capitalize(),
                    self.name,
                    self.id,
                    failure,
                    exc_info=exception,
                )
            else:
                _LOGGER.info(
                    "%s %s (%s) evaluation recovered",
                    self.rule_type.value.capitalize(),
                    self.name,
                    self.id,
                )
        if result != self._last_outcome or failure != self._last_failure:
            _LOGGER.debug(
                "%s %s (%s): outcome=%s, failure=%s",
                self.rule_type.value.capitalize(),
                self.name,
                self.id,
                result,
                failure,
            )
        self._last_failure = failure
        self._last_outcome = result
        return EvaluatedRule(self.id, self.bounds, result, self.rule_type)


def default_bounds(data: Mapping[str, Any]) -> Bounds:
    return bounds(
        data.get("default_min_position", 0), data.get("default_max_position", 100)
    )


def rule_bounds(data: Mapping[str, Any], default: Bounds) -> tuple[RuleType, Bounds]:
    rule_type = RuleType(data.get("rule_type", RuleType.RESTRICTION))
    interval = bounds(data["min_position"], data["max_position"])
    if rule_type == RuleType.PERMISSION and not (
        interval.contains(default.low) and interval.contains(default.high)
    ):
        raise ValueError("permission_excludes_default")
    return rule_type, interval


async def compile_rule(
    hass: HomeAssistant,
    rule_id: str,
    data: Mapping[str, Any],
    default: Bounds = Bounds(),
) -> Rule:
    rule_type, interval = rule_bounds(data, default)
    payload = data["conditions"]
    if not isinstance(payload, list) or not payload:
        raise ValueError("empty_conditions")
    json.dumps(payload, allow_nan=False)
    checked = ConditionSelector()(deepcopy(payload))
    config = await condition.async_validate_condition_config(
        hass, {"condition": "and", "conditions": checked}
    )
    checker = await condition.async_from_config(hass, config)
    return Rule(rule_id, data["name"], interval, checker, rule_type)
