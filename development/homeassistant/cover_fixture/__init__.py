"""Development fixture installed through the Home Assistant UI."""

from homeassistant.core import callback
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.event import async_track_state_change_event

PLATFORMS = ["binary_sensor", "button", "cover", "number", "select", "sensor", "switch"]


async def async_setup_entry(hass, entry):
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


class Mirror(Entity):
    """Refresh a sensor when one of its fixture controls changes."""

    _attr_should_poll = False

    async def async_added_to_hass(self):
        self.async_on_remove(
            async_track_state_change_event(self.hass, self.inputs, self._changed)
        )

    @callback
    def _changed(self, event):
        self.async_write_ha_state()
