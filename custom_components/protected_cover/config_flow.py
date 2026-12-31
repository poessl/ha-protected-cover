"""Native entry and restriction forms."""

import logging
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

import probatio as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import (
    BooleanSelector,
    ConditionSelector,
    EntitySelector,
    NumberSelector,
    NumberSelectorMode,
    SelectSelector,
    TextSelector,
)

from .conditions import compile_rule, default_bounds, rule_bounds
from .protection import RuleType, position
from .runtime import DEFAULT_MOVEMENT_TIMEOUT, MAX_MOVEMENT_TIMEOUT
from .source import DOMAIN, resolve

_LOGGER = logging.getLogger(__name__)


def schema(
    fields: dict, suggested: Mapping[str, Any], *, optional: tuple[str, ...] = ()
) -> vol.Schema:
    return vol.Schema(
        {
            (vol.Optional if key in optional else vol.Required)(
                key,
                description={"suggested_value": suggested[key]}
                if key in suggested
                else None,
            ): selector
            for key, selector in fields.items()
        }
    )


class ProtectedCoverFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {"restriction": RestrictionFlow}

    async def async_step_user(self, user_input: dict | None = None) -> ConfigFlowResult:
        return await self._form("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict | None = None
    ) -> ConfigFlowResult:
        return await self._form(
            "reconfigure", user_input, self._get_reconfigure_entry()
        )

    async def _form(
        self, step: str, data: dict | None, entry: ConfigEntry | None = None
    ) -> ConfigFlowResult:
        registry = er.async_get(self.hass)
        errors = {}
        values = {
            "violation_behavior": "clamp",
            "enforcement_mode": "passive",
            "failure_policy": "fail_closed",
            "default_min_position": 0,
            "default_max_position": 100,
            "movement_timeout": DEFAULT_MOVEMENT_TIMEOUT,
        }
        if entry:
            values.update(entry.data)
            source = resolve(self.hass, entry.data["source_entity_registry_id"])
            if source.entity_id:
                values["source"] = source.entity_id
        if data is not None:
            values.update(data)
            timeout = values["movement_timeout"]
            if not isinstance(timeout, (int, float)) or not (
                1 <= timeout <= MAX_MOVEMENT_TIMEOUT
            ):
                errors["movement_timeout"] = "invalid_movement_timeout"
            try:
                default = default_bounds(values)
            except ValueError as err:
                errors["base"] = str(err)
            else:
                if entry:
                    for subentry in entry.subentries.values():
                        if (
                            subentry.subentry_type == "restriction"
                            and subentry.data.get("rule_type") == RuleType.PERMISSION
                        ):
                            try:
                                rule_bounds(subentry.data, default)
                            except ValueError:
                                errors["base"] = "permission_excludes_default"
                                break
            chosen = registry.async_get(data["source"])
            reactive = data["enforcement_mode"] != "passive"
            if chosen is None or not resolve(self.hass, chosen.id).available:
                errors["source"] = "invalid_source"
            elif reactive and not resolve(self.hass, chosen.id).reactive:
                errors["source"] = "reactive_source"
            else:
                if any(
                    other is not entry
                    and other.data["source_entity_registry_id"] == chosen.id
                    for other in self._async_current_entries()
                ):
                    errors["source"] = "duplicate_source"
                if not errors:
                    stored = {
                        key: value for key, value in data.items() if key != "source"
                    }
                    stored["source_entity_registry_id"] = chosen.id
                    stored["default_min_position"] = position(
                        values["default_min_position"]
                    )
                    stored["default_max_position"] = position(
                        values["default_max_position"]
                    )
                    stored["movement_timeout"] = timeout
                    await self.async_set_unique_id(chosen.id)
                    if entry:
                        result = self.async_update_and_abort(
                            entry, title=data["name"], data=stored, unique_id=chosen.id
                        )
                        devices = dr.async_get(self.hass)
                        if device := devices.async_get_device_by_identifier(
                            (DOMAIN, entry.entry_id), entry.entry_id
                        ):
                            devices.async_update_device(device.id, name=entry.title)
                        return result
                    return self.async_create_entry(title=data["name"], data=stored)
        return self.async_show_form(
            step_id=step,
            data_schema=schema(
                {
                    "name": TextSelector(),
                    "source": EntitySelector({"filter": {"domain": "cover"}}),
                    "default_min_position": POSITION_SELECTOR,
                    "default_max_position": POSITION_SELECTOR,
                    "movement_timeout": NumberSelector(
                        {
                            "min": 1,
                            "max": MAX_MOVEMENT_TIMEOUT,
                            "mode": NumberSelectorMode.BOX,
                            "unit_of_measurement": "s",
                        }
                    ),
                    "violation_behavior": SelectSelector(
                        {
                            "options": ["clamp", "reject"],
                            "translation_key": "violation_behavior",
                        }
                    ),
                    "enforcement_mode": SelectSelector(
                        {
                            "options": ["passive", "stop", "corrective"],
                            "translation_key": "enforcement_mode",
                        }
                    ),
                    "failure_policy": SelectSelector(
                        {
                            "options": ["fail_closed", "activate_restriction"],
                            "translation_key": "failure_policy",
                        }
                    ),
                },
                values,
                optional=(
                    "default_min_position",
                    "default_max_position",
                    "movement_timeout",
                ),
            ),
            errors=errors,
        )


class PositionSelector(NumberSelector):
    def __call__(self, value: Any) -> int:
        try:
            return position(value)
        except ValueError as exc:
            raise vol.Invalid(str(exc)) from exc


POSITION_SELECTOR = PositionSelector(
    {"min": 0, "max": 100, "step": 1, "mode": NumberSelectorMode.BOX}
)


class StoredConditionSelector(ConditionSelector):
    def __call__(self, value: Any) -> Any:
        # Native validation can turn strings into live Template objects.
        super().__call__(deepcopy(value))
        return value


class RestrictionFlow(ConfigSubentryFlow):
    async def async_step_user(
        self, user_input: dict | None = None
    ) -> SubentryFlowResult:
        return await self._form("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict | None = None
    ) -> SubentryFlowResult:
        return await self._form("reconfigure", user_input)

    async def _form(self, step: str, data: dict | None) -> SubentryFlowResult:
        entry = self._get_entry()
        subentry = self._get_reconfigure_subentry() if step == "reconfigure" else None
        values = {
            "enabled": True,
            "rule_type": RuleType.RESTRICTION.value,
            "min_position": 0,
            "max_position": 100,
        }
        if subentry:
            values.update(subentry.data)
        errors = {}
        if data is not None:
            values.update(data)
            try:
                cleaned = dict(data)
                cleaned["rule_type"] = values["rule_type"]
                for key in ("min_position", "max_position"):
                    cleaned[key] = position(data[key])
                rule = await compile_rule(
                    self.hass, "", cleaned, default_bounds(entry.data)
                )
                rule.checker.async_unload()
                rule_bounds(cleaned, default_bounds(entry.data))
            except Exception as err:
                _LOGGER.warning(
                    "Unable to validate rule %s: %s",
                    data.get("name"),
                    err,
                    exc_info=True,
                )
                reason = str(err)
                errors["base"] = (
                    reason
                    if reason
                    in {
                        "invalid_position",
                        "invalid_bounds",
                        "empty_conditions",
                        "permission_excludes_default",
                    }
                    else "invalid_conditions"
                )
            else:
                if subentry:
                    return self.async_update_and_abort(
                        entry, subentry, title=data["name"], data=cleaned
                    )
                return self.async_create_entry(title=data["name"], data=cleaned)
        return self.async_show_form(
            step_id=step,
            data_schema=schema(
                {
                    "name": TextSelector(),
                    "enabled": BooleanSelector(),
                    "rule_type": SelectSelector(
                        {
                            "options": [kind.value for kind in RuleType],
                            "translation_key": "rule_type",
                        }
                    ),
                    "min_position": POSITION_SELECTOR,
                    "max_position": POSITION_SELECTOR,
                    "conditions": StoredConditionSelector(),
                },
                values,
                optional=("rule_type",),
            ),
            errors=errors,
        )
