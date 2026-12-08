"""Diagnostics expose counts and codes without identifying conditions or sources."""

from typing import Any

from homeassistant.core import HomeAssistant

from . import ProtectedEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ProtectedEntry
) -> dict[str, Any]:
    runtime = entry.runtime_data
    return {
        "configured_mode": runtime.mode,
        "effective_mode": runtime.mode
        if runtime.mode == "passive"
        or (runtime.source.reactive and runtime.block != "configuration_pending")
        else "degraded",
        "status": runtime.status,
        "last_action": runtime.action,
        "enabled_rules": len(runtime.rules),
        "polling_rules": sum(rule.checker.needs_polling for rule in runtime.rules),
        "indeterminate_rules": len(runtime.policy.failed),
    }
