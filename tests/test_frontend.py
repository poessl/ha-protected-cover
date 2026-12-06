from types import SimpleNamespace
from unittest.mock import Mock

from homeassistant.core import Context

from custom_components.protected_cover.frontend import subscribe_clamps


async def test_clamp_subscription_only_for_requesting_user(hass):
    connection = SimpleNamespace(
        user=SimpleNamespace(id="alice"),
        subscriptions={},
        send_message=Mock(),
        send_result=Mock(),
    )
    subscribe_clamps(hass, connection, {"id": 7})
    for reason, user in (
        ("clamped", "bob"),
        ("rejected", "alice"),
        ("clamped", "alice"),
    ):
        hass.bus.async_fire(
            "protected_cover_command_blocked",
            {"reason": reason},
            context=Context(user_id=user),
        )
    await hass.async_block_till_done()
    connection.send_message.assert_called_once()
    connection.send_result.assert_called_once_with(7)
    connection.subscriptions[7]()
    hass.bus.async_fire(
        "protected_cover_command_blocked",
        {"reason": "clamped"},
        context=Context(user_id="alice"),
    )
    await hass.async_block_till_done()
    connection.send_message.assert_called_once()
