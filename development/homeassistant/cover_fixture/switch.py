"""Control outages and terrace inputs."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers.restore_state import RestoreEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        [
            FixtureSwitch(name)
            for name in ("Wind offline", "Terrace door", "Terrace occupied")
        ]
    )


class FixtureSwitch(SwitchEntity, RestoreEntity):
    _attr_should_poll = False
    _attr_is_on = False

    def __init__(self, name):
        self._attr_name = f"Fixture {name}"
        self._attr_unique_id = name

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self._attr_is_on = last is not None and last.state == "on"

    async def async_turn_on(self, **kwargs):
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        self._attr_is_on = False
        self.async_write_ha_state()
