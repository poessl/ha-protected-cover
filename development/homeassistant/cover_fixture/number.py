"""Control wind, simulated travel delay and reset position."""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.helpers.restore_state import RestoreEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        [
            FixtureNumber("Wind", 0, 120, 1, 0),
            FixtureNumber("Start", 0, 100, 1, 60),
            FixtureNumber("Report delay", 0.1, 3, 0.05, 0.25),
        ]
    )


class FixtureNumber(NumberEntity, RestoreEntity):
    _attr_should_poll = False
    _attr_mode = NumberMode.BOX

    def __init__(self, name, minimum, maximum, step, initial):
        self._attr_name = f"Fixture {name}"
        self._attr_unique_id = name
        self._attr_native_min_value = minimum
        self._attr_native_max_value = maximum
        self._attr_native_step = step
        self._attr_native_value = initial

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state not in ("unknown", "unavailable"):
            self._attr_native_value = float(last.state)

    async def async_set_native_value(self, value):
        self._attr_native_value = value
        self.async_write_ha_state()
