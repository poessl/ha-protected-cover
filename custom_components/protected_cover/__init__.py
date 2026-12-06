"""protected-cover integration lifecycle."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv

from .runtime import Runtime
from .source import DOMAIN

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type ProtectedEntry = ConfigEntry[Runtime]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    if "frontend" in hass.config.components:
        from .frontend import async_setup as setup_frontend

        await setup_frontend(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ProtectedEntry) -> bool:
    runtime = entry.runtime_data = Runtime(hass, entry)
    entry.async_on_unload(runtime.close)
    entry.async_on_unload(entry.add_update_listener(runtime.reconcile))
    await runtime.reconcile(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, [Platform.COVER])
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ProtectedEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, [Platform.COVER])
