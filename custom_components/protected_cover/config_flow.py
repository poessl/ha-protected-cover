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

from .conditions import compile_rule
from .protection import position
from .source import DOMAIN, resolve

_LOGGER = logging.getLogger(__name__)


def schema(fields: dict, suggested: Mapping[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(key, description={"suggested_value": suggested[key]})
            if key in suggested
            else vol.Required(key): selector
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
        }
        if entry:
            values.update(entry.data)
            source = resolve(self.hass, entry.data["source_entity_registry_id"])
            if source.entity_id:
                values["source"] = source.entity_id
        if data is not None:
            values.update(data)
            chosen = registry.async_get(data["source"])
            reactive = data["enforcement_mode"] != "passive"
            if chosen is None or not resolve(self.hass, chosen.id).available:
                errors["source"] = "invalid_source"
            elif reactive and not resolve(self.hass, chosen.id).reactive:
                errors["source"] = "reactive_source"
            else:
                if reactive and entry:
                    for subentry in entry.subentries.values():
                        try:
                            rule = await compile_rule(
                                self.hass, subentry.subentry_id, subentry.data, True
                            )
                        except Exception:
                            errors["enforcement_mode"] = "unsupported_condition"
                            break
                        rule.checker.async_unload()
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
            ),
            errors=errors,
        )


class PositionSelector(NumberSelector):
    def __call__(self, value: Any) -> int:
        try:
            return position(value)
        except ValueError as exc:
            raise vol.Invalid(str(exc)) from exc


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
        values = {"enabled": True, "min_position": 0, "max_position": 100}
        if subentry:
            values.update(subentry.data)
        errors = {}
        if data is not None:
            values.update(data)
            try:
                cleaned = dict(data)
                for key in ("min_position", "max_position"):
                    cleaned[key] = position(data[key])
                rule = await compile_rule(
                    self.hass, "", cleaned, entry.data["enforcement_mode"] != "passive"
                )
            except Exception as err:
                _LOGGER.warning(
                    "Unable to validate restriction %s: %s",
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
                        "unsupported_condition",
                    }
                    else "invalid_conditions"
                )
            else:
                rule.checker.async_unload()
                if subentry:
                    return self.async_update_and_abort(
                        entry, subentry, title=data["name"], data=cleaned
                    )
                return self.async_create_entry(title=data["name"], data=cleaned)
        number = PositionSelector(
            {"min": 0, "max": 100, "step": 1, "mode": NumberSelectorMode.BOX}
        )
        return self.async_show_form(
            step_id=step,
            data_schema=schema(
                {
                    "name": TextSelector(),
                    "enabled": BooleanSelector(),
                    "min_position": number,
                    "max_position": number,
                    "conditions": StoredConditionSelector(),
                },
                values,
            ),
            errors=errors,
        )
