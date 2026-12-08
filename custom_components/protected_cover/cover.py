"""Standard Home Assistant cover facade."""

from typing import Any

from homeassistant.components.cover import CoverDeviceClass, CoverEntity
from homeassistant.components.cover import CoverEntityFeature as Feature
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ProtectedEntry
from .protection import position
from .runtime import Runtime, error
from .source import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ProtectedEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([ProtectedCover(entry.runtime_data)])


class ProtectedCover(CoverEntity):
    _attr_should_poll = False

    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime
        self._attr_unique_id = runtime.entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, runtime.entry.entry_id)},
            name=runtime.entry.title,
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def name(self) -> str:
        return self.runtime.entry.title

    @property
    def device_class(self) -> CoverDeviceClass | None:
        source = self.runtime.source.state
        value = source.attributes.get("device_class") if source else None
        return (
            CoverDeviceClass(value)
            if isinstance(value, str) and value in CoverDeviceClass
            else None
        )

    async def async_added_to_hass(self) -> None:
        self.runtime.publish = self._publish
        self.runtime.changed()

    async def async_will_remove_from_hass(self) -> None:
        self.runtime.publish = lambda: None

    @callback
    def _publish(self) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        return self.runtime.source.available

    @property
    def current_cover_position(self) -> int | None:
        return self.runtime.source.actual

    @property
    def is_opening(self) -> bool:
        return self.runtime.source.motion == "opening"

    @property
    def is_closing(self) -> bool:
        return self.runtime.source.motion == "closing"

    @property
    def is_closed(self) -> bool | None:
        motion = self.runtime.source.motion
        return motion == "closed" if motion in ("closed", "open") else None

    @property
    def supported_features(self) -> Feature:
        features = Feature(0)
        if self.runtime.source.available:
            features |= Feature.OPEN | Feature.CLOSE | Feature.SET_POSITION
        if self.runtime.source.stop:
            features |= Feature.STOP
        return features

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        runtime = self.runtime
        policy = runtime.policy
        return {
            "protection_version": 1,
            "min_position": policy.bounds.low,
            "max_position": policy.bounds.high,
            "protection_status": runtime.status,
            "position_blocked": runtime.block is not None,
            "active_restrictions": [
                rule.name for rule in runtime.rules if rule.id in policy.active
            ],
            "active_permissions": [
                rule.name for rule in runtime.rules if rule.id in policy.permissions
            ],
            "indeterminate_restrictions": len(policy.failed),
            "last_action": runtime.action,
        }

    @callback
    def _command_blocked(
        self,
        action: str,
        target: int | None,
        reason: str,
        context: Context | None,
        applied_position: int | None = None,
    ) -> None:
        self.hass.bus.async_fire(
            "protected_cover_command_blocked",
            {
                "entity_id": self.entity_id,
                "source_entity_id": self.runtime.source.entity_id,
                "action": action,
                "requested_position": target,
                "applied_position": applied_position,
                "reason": reason,
                "active_restrictions": [
                    rule.name
                    for rule in self.runtime.rules
                    if rule.id in self.runtime.policy.active
                ],
            },
            context=context,
        )

    async def _move(self, action: str, target: int) -> None:
        context = self._context
        try:
            applied = await self.runtime.move(target, context)
        except HomeAssistantError as exc:
            reason = exc.translation_key
            if reason:
                self._command_blocked(action, target, reason, context)
            raise
        if applied != target:
            self._command_blocked(action, target, "clamped", context, applied)

    async def async_open_cover(
        self, *, _action: str = "open_cover", **kwargs: Any
    ) -> None:
        await self._move(_action, 100)

    async def async_close_cover(
        self, *, _action: str = "close_cover", **kwargs: Any
    ) -> None:
        await self._move(_action, 0)

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        try:
            target = position(kwargs["position"])
        except ValueError:
            self._command_blocked(
                "set_cover_position", None, "invalid_position", self._context
            )
            raise error("invalid_position") from None
        await self._move("set_cover_position", target)

    async def async_stop_cover(self, **kwargs: Any) -> None:
        try:
            await self.runtime.stop(self._context)
        except HomeAssistantError as exc:
            if reason := exc.translation_key:
                self._command_blocked("stop_cover", None, reason, self._context)
            raise

    async def async_toggle(self, **kwargs: Any) -> None:
        if self.runtime.source.motion not in ("open", "closed", "opening", "closing"):
            self._command_blocked("toggle", None, "unknown_direction", self._context)
            raise error("unknown_direction")
        await super().async_toggle(_action="toggle", **kwargs)
