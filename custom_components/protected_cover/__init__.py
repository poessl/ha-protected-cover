"""ha-safe-cover integration lifecycle."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .runtime import Runtime

type ProtectedEntry = ConfigEntry[Runtime]


async def async_setup_entry(hass: HomeAssistant, entry: ProtectedEntry) -> bool:
    runtime = entry.runtime_data = Runtime(hass, entry)
    entry.async_on_unload(runtime.close)
    entry.async_on_unload(entry.add_update_listener(runtime.reconcile))
    await runtime.reconcile(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, [Platform.COVER])
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ProtectedEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, [Platform.COVER])
