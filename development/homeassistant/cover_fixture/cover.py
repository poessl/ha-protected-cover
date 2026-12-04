"""Development-only interruptible covers."""

import asyncio

from homeassistant.components.cover import CoverEntity, CoverEntityFeature
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_state_change_event

from .button import RESET_EVENT


async def async_setup_entry(hass, entry, async_add_entities):
    """Add independent sources with varying capabilities."""
    async_add_entities(
        [
            FixtureCover("Delayed", 0.25),
            FixtureCover("Instant", 0),
            FixtureCover("No Stop", 0, False),
        ]
    )


class FixtureCover(CoverEntity):
    """Simulate incremental travel and report commands independently."""

    _attr_should_poll = False

    def __init__(self, name, delay, stop=True):
        self._attr_name = f"Fixture {name}"
        self._attr_unique_id = name
        self._attr_supported_features = CoverEntityFeature.SET_POSITION
        if stop:
            self._attr_supported_features |= CoverEntityFeature.STOP
        self.delay = delay
        self.delayed = bool(delay)
        self.actual = 60
        self.target = 60
        self.task = None

    @property
    def available(self):
        return not self.delayed or not self.hass.states.is_state(
            "select.fixture_feedback", "unavailable"
        )

    @property
    def current_cover_position(self):
        if self.delayed and self.hass.states.is_state(
            "select.fixture_feedback", "unknown_position"
        ):
            return None
        return self.actual

    @property
    def extra_state_attributes(self):
        return {"fixture_target": self.target}

    async def async_added_to_hass(self):
        if self.delayed:
            self.async_on_remove(
                async_track_state_change_event(
                    self.hass,
                    ["select.fixture_feedback"],
                    self.feedback_changed,
                )
            )

            self.async_on_remove(self.hass.bus.async_listen(RESET_EVENT, self.reset))

    @callback
    def feedback_changed(self, event):
        self.async_write_ha_state()

    @callback
    def reset(self, event):
        self.cancel_motion()
        self.actual = self.target = int(
            float(self.hass.states.get("number.fixture_start").state)
        )
        self.async_write_ha_state()

    @property
    def is_closed(self):
        return self.actual == 0

    @property
    def is_opening(self):
        return self.actual < self.target

    @property
    def is_closing(self):
        return self.actual > self.target

    @callback
    def cancel_motion(self):
        if self.task:
            self.task.cancel()
            self.task = None
        self.target = self.actual

    async def async_set_cover_position(self, **kwargs):
        self.cancel_motion()
        self.target = kwargs["position"]
        self.hass.bus.async_fire(
            "cover_fixture_command",
            {"entity_id": self.entity_id, "target": self.target},
        )
        if not self.delay:
            self.actual = self.target
        elif self.actual != self.target:
            self.task = self.hass.async_create_background_task(
                self.travel(), self.entity_id
            )
        self.async_write_ha_state()

    async def travel(self):
        while self.actual != self.target:
            delay = self.hass.states.get("number.fixture_report_delay")
            await asyncio.sleep(float(delay.state) if delay else self.delay)
            self.actual += max(-5, min(5, self.target - self.actual))
            self.async_write_ha_state()
        self.task = None

    async def async_stop_cover(self, **kwargs):
        self.cancel_motion()
        self.hass.bus.async_fire(
            "cover_fixture_command", {"entity_id": self.entity_id, "stop": True}
        )
        self.async_write_ha_state()

    async def async_will_remove_from_hass(self):
        self.cancel_motion()
