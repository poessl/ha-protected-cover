"""Expose the example window and wind conditions."""

from homeassistant.components.sensor import SensorEntity

from . import Mirror


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([TestWindow(), TestWind()])


class TestWindow(Mirror, SensorEntity):
    _attr_name = "Test window"
    _attr_unique_id = "window"
    inputs = ("select.fixture_window",)

    @property
    def available(self):
        return self.native_value not in ("unknown", "unavailable")

    @property
    def native_value(self):
        return (
            self.hass.states.get(self.inputs[0]).state
            if self.hass.states.get(self.inputs[0])
            else "unknown"
        )


class TestWind(Mirror, SensorEntity):
    _attr_name = "Test wind speed"
    _attr_unique_id = "wind"
    inputs = ("number.fixture_wind", "switch.fixture_wind_offline")

    @property
    def available(self):
        return not self.hass.states.is_state(self.inputs[1], "on")

    @property
    def native_value(self):
        state = self.hass.states.get(self.inputs[0])
        return (
            float(state.state)
            if state and state.state not in ("unknown", "unavailable")
            else None
        )
