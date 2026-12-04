"""Reset the delayed cover to a known stationary position."""

from homeassistant.components.button import ButtonEntity

RESET_EVENT = "cover_fixture_reset"


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ResetButton()])


class ResetButton(ButtonEntity):
    _attr_name = "Fixture reset"
    _attr_unique_id = "reset"

    async def async_press(self):
        self.hass.bus.async_fire(RESET_EVENT)
