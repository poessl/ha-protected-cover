"""Control window state and delayed cover feedback."""

from homeassistant.components.select import SelectEntity
from homeassistant.helpers.restore_state import RestoreEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        [
            FixtureSelect("Window", ["closed", "open", "tilted", "unavailable"]),
            FixtureSelect("Feedback", ["normal", "unknown_position", "unavailable"]),
        ]
    )


class FixtureSelect(SelectEntity, RestoreEntity):
    _attr_should_poll = False

    def __init__(self, name, options):
        self._attr_name = f"Fixture {name}"
        self._attr_unique_id = name
        self._attr_options = options
        self._attr_current_option = options[0]

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state in self.options:
            self._attr_current_option = last.state

    async def async_select_option(self, option):
        self._attr_current_option = option
        self.async_write_ha_state()
