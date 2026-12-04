"""Resolve a source by its immutable registry identity."""

from dataclasses import dataclass

from homeassistant.components.cover import CoverEntityFeature as Feature
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from .protection import position

DOMAIN = "protected_cover"
MOVING = ("opening", "closing")
STATIONARY = ("open", "closed")


@dataclass(frozen=True)
class Source:
    entity_id: str | None = None
    state: State | None = None
    features: Feature = Feature(0)

    @property
    def motion(self) -> str | None:
        return self.state.state if self.state else None

    @property
    def actual(self) -> int | None:
        try:
            return (
                position(self.state.attributes.get("current_position"))
                if self.state
                else None
            )
        except ValueError:
            return None

    @property
    def reachable(self) -> bool:
        return self.state is not None and self.motion != "unavailable"

    @property
    def available(self) -> bool:
        return self.reachable and bool(self.features & Feature.SET_POSITION)

    @property
    def stop(self) -> bool:
        return self.reachable and bool(self.features & Feature.STOP)

    @property
    def reactive(self) -> bool:
        return self.available and self.stop and self.motion in (*MOVING, *STATIONARY)


def resolve(hass: HomeAssistant, registry_id: str) -> Source:
    entry = er.async_get(hass).async_get(registry_id)
    if (
        entry is None
        or entry.domain != "cover"
        or entry.platform == DOMAIN
        or entry.disabled
    ):
        return Source()
    state = hass.states.get(entry.entity_id)
    features = state.attributes.get("supported_features", 0) if state else 0
    return Source(
        entry.entity_id,
        state,
        Feature(features) if isinstance(features, int) else Feature(0),
    )
