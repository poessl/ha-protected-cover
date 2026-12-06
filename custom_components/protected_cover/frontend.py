"""Browser feedback for manually requested, clamped cover moves."""

from pathlib import Path

import probatio as vol
from homeassistant.components import frontend, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback

URL = "/protected_cover/clamp-toast.js?v=1"


async def async_setup(hass: HomeAssistant) -> None:
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                URL.split("?")[0],
                str(Path(__file__).with_name("clamp-toast.js")),
                False,
            )
        ]
    )
    frontend.add_extra_js_url(hass, URL)
    websocket_api.async_register_command(hass, subscribe_clamps)


@websocket_api.websocket_command(
    {vol.Required("type"): "protected_cover/subscribe_clamps"}
)
@callback
def subscribe_clamps(hass, connection, msg):
    """Expose only clamp events belonging to this authenticated user."""

    @callback
    def forward(event):
        if (
            event.data["reason"] == "clamped"
            and event.context.user_id == connection.user.id
        ):
            connection.send_message(websocket_api.event_message(msg["id"], event))

    connection.subscriptions[msg["id"]] = hass.bus.async_listen(
        "protected_cover_command_blocked", forward
    )
    connection.send_result(msg["id"])
