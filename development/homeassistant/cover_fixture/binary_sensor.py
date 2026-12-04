"""Expose the two terrace restrictions' binary inputs."""

from homeassistant.components.binary_sensor import BinarySensorEntity

from . import Mirror


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([TerraceSensor(name) for name in ("door", "occupied")])


class TerraceSensor(Mirror, BinarySensorEntity):
    def __init__(self, name):
        self._attr_name = f"Test terrace {name}"
        self._attr_unique_id = name
        self.inputs = (f"switch.fixture_terrace_{name}",)

    @property
    def is_on(self):
        return self.hass.states.is_state(self.inputs[0], "on")
