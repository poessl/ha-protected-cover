"""Standard Home Assistant cover facade."""

from typing import Any

from homeassistant.components.cover import CoverDeviceClass, CoverEntity
from homeassistant.components.cover import CoverEntityFeature as Feature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ProtectedEntry
from .protection import position
from .runtime import Runtime, error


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
            "indeterminate_restrictions": len(policy.failed),
            "last_action": runtime.action,
        }

    async def async_open_cover(self, **kwargs: Any) -> None:
        await self.runtime.move(100, self._context)

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self.runtime.move(0, self._context)

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        try:
            target = position(kwargs["position"])
        except ValueError:
            raise error("invalid_position") from None
        await self.runtime.move(target, self._context)

    async def async_stop_cover(self, **kwargs: Any) -> None:
        await self.runtime.stop(self._context)

    async def async_toggle(self, **kwargs: Any) -> None:
        if self.runtime.source.motion not in ("open", "closed", "opening", "closing"):
            raise error("unknown_direction")
        await super().async_toggle(**kwargs)
