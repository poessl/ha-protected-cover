import asyncio
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from homeassistant.components.cover import DATA_COMPONENT
from homeassistant.components.cover import CoverEntityFeature as Feature
from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

DOMAIN = "protected_cover"
SOURCE = "cover.fixture"
WRAPPER = "cover.safe"
WINDOW = "sensor.test_window"
WIND = "sensor.test_wind_speed"
FEATURES = int(Feature.SET_POSITION | Feature.STOP)


@pytest.fixture
async def configured(hass, enable_custom_integrations):
    hass.config.config_dir = str(Path(__file__).resolve().parents[1])
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "cover", "cover", "fixture", suggested_object_id="fixture"
    )
    hass.states.async_set(
        SOURCE, "open", {"current_position": 60, "supported_features": FEATURES}
    )
    hass.states.async_set(WINDOW, "open")
    hass.states.async_set(WIND, "60")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] == "form", result
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "name": "Safe",
            "source": SOURCE,
            "enforcement_mode": "passive",
            "failure_policy": "fail_closed",
            "violation_behavior": "clamp",
        },
    )
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    entry = result["result"]
    calls = []

    async def record(call):
        if call.data.get("service_data", {}).get("entity_id") == SOURCE:
            calls.append(call)

    unsub = hass.bus.async_listen("call_service", record)
    yield entry, calls
    unsub()


async def rule(hass, entry, name, low, high, conditions, **options):
    flow = hass.config_entries.subentries.async_init
    result = await flow(
        (entry.entry_id, "restriction"), context={"source": SOURCE_USER}
    )
    assert result["type"] == "form", result
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        dict(
            name=name,
            enabled=True,
            min_position=low,
            max_position=high,
            conditions=conditions,
            **options,
        ),
    )
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    return next(reversed(entry.subentries.values()))


async def command(hass, service, *, context=None, **data):
    await hass.services.async_call(
        "cover", service, {"entity_id": WRAPPER, **data}, blocking=True, context=context
    )
    await hass.async_block_till_done()


def window():
    return {"condition": "state", "entity_id": WINDOW, "state": ["open", "tilted"]}


@pytest.fixture
def source_dispatch(hass):
    """Keep normal wrapper services while implementing a local source entity."""
    from homeassistant.components.cover import DATA_COMPONENT, CoverEntity

    class Fixture(CoverEntity):
        _attr_name = "Fixture"
        _attr_unique_id = "fixture"
        _attr_supported_features = Feature(FEATURES)
        _attr_current_cover_position = 60
        _attr_is_closed = False

        async def async_set_cover_position(self, **kwargs):
            pass

        async def async_stop_cover(self, **kwargs):
            state = hass.states.get(self.entity_id)
            self._attr_current_cover_position = state.attributes["current_position"]
            self._attr_is_closed = self._attr_current_cover_position == 0

    async def add():
        hass.states.async_remove(SOURCE)
        await hass.data[DATA_COMPONENT].async_add_entities([Fixture()])
        await hass.async_block_till_done()

    return add


async def test_native_crud_and_services(hass, configured, source_dispatch):
    entry, calls = configured
    await source_dispatch()
    wrapper = er.async_get(hass).async_get(WRAPPER)
    identity = wrapper.id
    window_rule = await rule(
        hass, entry, "Window", 40, 100, [{"condition": "or", "conditions": [window()]}]
    )
    wind = await rule(
        hass,
        entry,
        "Wind",
        0,
        70,
        [{"condition": "numeric_state", "entity_id": WIND, "above": 50}],
    )
    state = hass.states.get(WRAPPER)
    assert (state.attributes["min_position"], state.attributes["max_position"]) == (
        40,
        70,
    )
    ctx = Context()
    await command(hass, "open_cover", context=ctx)
    await command(hass, "close_cover")
    await hass.services.async_call(
        "cover",
        "set_cover_position",
        {"position": 55},
        target={"device_id": wrapper.device_id},
        blocking=True,
    )
    assert [
        call.data["service_data"]["position"]
        for call in calls
        if call.data["service"] == "set_cover_position"
    ][-3:] == [70, 40, 55]
    assert any(call.context.id == ctx.id for call in calls)
    conflict = await rule(hass, entry, "Terrace", 100, 100, [window()])
    with pytest.raises(HomeAssistantError):
        await command(hass, "open_cover")
    await command(hass, "stop_cover")
    hass.config_entries.async_remove_subentry(entry, conflict.subentry_id)
    await hass.async_block_till_done()
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "restriction"),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": wind.subentry_id},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**wind.data, "enabled": False}
    )
    assert result["type"] == "abort", result
    await hass.async_block_till_done()
    assert hass.states.get(WRAPPER).attributes["max_position"] == 100
    hass.states.async_set(WINDOW, "unavailable")
    await hass.async_block_till_done()
    assert hass.states.get(WRAPPER).attributes["min_position"] == 0
    assert not hass.states.get(WRAPPER).attributes["position_blocked"]
    assert er.async_get(hass).async_get(WRAPPER).id == identity
    assert set(entry.subentries) == {window_rule.subentry_id, wind.subentry_id}
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("mode", ["passive", "stop", "corrective"])
@pytest.mark.parametrize("polling", [False, True])
async def test_reactive_restriction(
    hass, configured, source_dispatch, mode, polling, monkeypatch
):
    entry, calls = configured
    await source_dispatch()
    hass.config_entries.async_update_entry(
        entry, data=entry.data | {"enforcement_mode": mode}
    )
    hass.states.async_set(WINDOW, "closed")
    await hass.async_block_till_done()
    register = Mock()
    monkeypatch.setattr(
        "custom_components.protected_cover.runtime.async_track_time_interval", register
    )
    condition = (
        {
            "condition": "template",
            "value_template": "{{ is_state('" + WINDOW + "', 'tilted') }}",
        }
        if polling
        else window()
    )
    await rule(hass, entry, "Window", 40, 100, [condition])
    await command(hass, "close_cover")
    hass.states.async_set(
        SOURCE, "closing", {"current_position": 30, "supported_features": FEATURES}
    )
    await hass.async_block_till_done()
    hass.states.async_set(WINDOW, "tilted")
    await hass.async_block_till_done()
    if polling:
        assert len(calls) == 1
        register.call_args.args[1](None)
        await hass.async_block_till_done()
    else:
        register.assert_not_called()
    assert [call.data["service"] for call in calls] == [
        "set_cover_position",
        *(["stop_cover"] if mode != "passive" else []),
        *(["set_cover_position"] if mode == "corrective" else []),
    ]
    assert hass.states.get(WRAPPER).state == (
        "closing" if mode == "passive" else "open"
    )
    hass.states.async_set(
        SOURCE, "open", {"current_position": 30, "supported_features": FEATURES}
    )
    await hass.async_block_till_done()
    entry.runtime_data.changed()
    await hass.async_block_till_done()
    if mode == "corrective":
        assert calls[-1].data["service_data"]["position"] == 40
        assert hass.states.get(WRAPPER).attributes["last_action"] == "corrected"
    assert len(calls) == {"passive": 1, "stop": 2, "corrective": 3}[mode]


async def test_toggle_rename_reject_and_recovery(hass, configured, source_dispatch):
    entry, calls = configured
    await source_dispatch()
    registry = er.async_get(hass)
    identity = registry.async_get(WRAPPER).id
    window_rule = await rule(hass, entry, "Window", 40, 100, [window()])
    await command(hass, "toggle")
    assert calls[-1].data["service_data"]["position"] == 40
    hass.states.async_set(
        SOURCE, "closing", {"current_position": 50, "supported_features": FEATURES}
    )
    await hass.async_block_till_done()
    await command(hass, "toggle")
    assert calls[-1].data["service"] == "stop_cover"
    hass.config_entries.async_update_entry(
        entry, data=entry.data | {"violation_behavior": "reject"}
    )
    await hass.async_block_till_done()
    count = len(calls)
    with pytest.raises(HomeAssistantError, match="outside the permitted range"):
        await command(hass, "close_cover")
    assert len(calls) == count
    registry.async_update_entity(SOURCE, new_entity_id="cover.renamed")
    await hass.async_block_till_done()
    assert entry.runtime_data.source.entity_id == "cover.renamed"
    await command(hass, "set_cover_position", position=45)
    assert entry.runtime_data.action == "forwarded"
    assert registry.async_get(WRAPPER).id == identity
    assert window_rule.subentry_id in entry.subentries
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get(WRAPPER).id == identity
    assert hass.states.get(WRAPPER).attributes["min_position"] == 40


async def test_failed_swap_blocks_movement_but_stop_remains(
    hass, configured, source_dispatch
):
    entry, calls = configured
    await source_dispatch()
    restriction = await rule(hass, entry, "Window", 40, 100, [window()])
    hass.config_entries.async_update_subentry(
        entry, restriction, data=restriction.data | {"conditions": []}
    )
    await hass.async_block_till_done()
    assert (
        hass.states.get(WRAPPER).attributes["protection_status"]
        == "configuration_pending"
    )
    with pytest.raises(HomeAssistantError, match="configuration"):
        await command(hass, "close_cover")
    await command(hass, "stop_cover")
    assert [call.data["service"] for call in calls] == ["stop_cover"]
    hass.config_entries.async_remove_subentry(entry, restriction.subentry_id)
    await hass.async_block_till_done()
    await command(hass, "close_cover")
    assert calls[-1].data["service_data"]["position"] == 0


async def test_explicit_target_with_unknown_position_and_activate_failure(
    hass, configured, source_dispatch
):
    from custom_components.protected_cover.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    entry, calls = configured
    await source_dispatch()
    await rule(hass, entry, "Private rule name", 40, 100, [window()])
    hass.config_entries.async_update_entry(
        entry, data=entry.data | {"failure_policy": "activate_restriction"}
    )
    hass.states.async_remove(WINDOW)
    hass.states.async_set(SOURCE, "unknown", {"supported_features": FEATURES})
    await hass.async_block_till_done()
    assert "current_position" not in hass.states.get(WRAPPER).attributes
    with pytest.raises(HomeAssistantError, match="direction"):
        await command(hass, "toggle")
    await command(hass, "close_cover")
    assert calls[-1].data["service_data"]["position"] == 40
    report = await async_get_config_entry_diagnostics(hass, entry)
    assert report["indeterminate_rules"] == 1
    assert "Private" not in str(report)
    assert WINDOW not in str(report)


async def test_user_stop_preempts_queued_motion(
    hass, configured, source_dispatch, monkeypatch
):
    entry, calls = configured
    await source_dispatch()
    runtime = entry.runtime_data
    source = hass.data[DATA_COMPONENT].get_entity(SOURCE)
    started, release = asyncio.Event(), asyncio.Event()
    follow_up, release_follow_up = asyncio.Event(), asyncio.Event()
    order = []

    async def set_position(self, **kwargs):
        target = kwargs["position"]
        if target == 20:
            started.set()
            await release.wait()
        order.append(target)

    async def stop_cover(self, **kwargs):
        order.append("stop")
        if order.count("stop") == 2:
            follow_up.set()
            await release_follow_up.wait()

    monkeypatch.setattr(type(source), "async_set_cover_position", set_position)
    monkeypatch.setattr(type(source), "async_stop_cover", stop_cover)
    async with asyncio.timeout(2):
        first = asyncio.create_task(runtime.move(20, None))
        await started.wait()
        second = asyncio.create_task(runtime.move(30, None))
        await asyncio.sleep(0)
        await runtime.stop(None)
        # A second user request while the follow-up is pending shares the same Stop.
        await runtime.stop(None)
        assert order == ["stop"]
        latest = asyncio.create_task(runtime.move(40, None))
        release.set()
        await first
        with pytest.raises(HomeAssistantError, match="superseded"):
            await second
        await follow_up.wait()
        assert not latest.done()
        assert order == ["stop", 20, "stop"]
        release_follow_up.set()
        await latest
    await hass.async_block_till_done()
    assert [call.data["service"] for call in calls] == [
        "set_cover_position",
        "stop_cover",
        "stop_cover",
        "set_cover_position",
    ]
    assert order == ["stop", 20, "stop", 40]


async def parent_flow(
    hass, source=SOURCE, mode="passive", entry=None, name="Safe", **options
):
    context = {"source": SOURCE_USER}
    if entry:
        context = {"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
    result = await hass.config_entries.flow.async_init(DOMAIN, context=context)
    return await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "name": name,
            "source": source,
            "enforcement_mode": mode,
            "failure_policy": "fail_closed",
            "violation_behavior": "clamp",
            **options,
        },
    )


async def test_movement_timeout_retains_in_flight_command(
    hass, configured, source_dispatch, monkeypatch, caplog
):
    entry, _ = configured
    await source_dispatch()
    runtime = entry.runtime_data
    source = hass.data[DATA_COMPONENT].get_entity(SOURCE)
    assert runtime.movement_timeout == 3
    result = await parent_flow(hass, entry=entry, movement_timeout=float("nan"))
    assert result["errors"] == {"movement_timeout": "invalid_movement_timeout"}
    result = await parent_flow(hass, entry=entry, movement_timeout=1)
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert runtime.movement_timeout == 1
    release, follow_up = asyncio.Event(), asyncio.Event()
    order = []

    async def set_position(self, **kwargs):
        await release.wait()
        order.append("move")

    async def stop_cover(self, **kwargs):
        order.append("stop")
        if order.count("stop") == 2:
            follow_up.set()

    monkeypatch.setattr(type(source), "async_set_cover_position", set_position)
    monkeypatch.setattr(type(source), "async_stop_cover", stop_cover)
    try:
        async with asyncio.timeout(3):
            with pytest.raises(HomeAssistantError, match="complete the command"):
                await command(hass, "close_cover")
            assert "timed out after 1s for cover.fixture (position=0)" in caplog.text
            with pytest.raises(HomeAssistantError, match="still processing"):
                await command(hass, "open_cover")
            await hass.services.async_call(
                "cover", "stop_cover", {"entity_id": WRAPPER}, blocking=True
            )
            assert order == ["stop"]
            release.set()
            await follow_up.wait()
    finally:
        release.set()
    assert order == ["stop", "move", "stop"]


async def test_reactive_stop_dispatches_during_movement(
    hass, configured, source_dispatch, monkeypatch
):
    entry, _ = configured
    await source_dispatch()
    result = await parent_flow(hass, entry=entry, mode="stop")
    assert result["reason"] == "reconfigure_successful"
    hass.states.async_set(WINDOW, "closed")
    await rule(hass, entry, "Window", 40, 100, [window()])
    source = hass.data[DATA_COMPONENT].get_entity(SOURCE)
    started, release = asyncio.Event(), asyncio.Event()
    first_stop, follow_up = asyncio.Event(), asyncio.Event()
    order = []

    async def set_position(self, **kwargs):
        started.set()
        await release.wait()
        order.append("move")

    async def stop_cover(self, **kwargs):
        order.append("stop")
        if not first_stop.is_set():
            first_stop.set()
        else:
            follow_up.set()

    monkeypatch.setattr(type(source), "async_set_cover_position", set_position)
    monkeypatch.setattr(type(source), "async_stop_cover", stop_cover)
    async with asyncio.timeout(2):
        move = asyncio.create_task(command(hass, "close_cover"))
        await started.wait()
        hass.states.async_set(WINDOW, "open")
        await first_stop.wait()
        assert not move.done()
        release.set()
        await move
        await follow_up.wait()
    assert order == ["stop", "move", "stop"]
    assert hass.states.get(WRAPPER).attributes["last_action"] == "automatic_stop"


async def test_timed_out_stop_keeps_its_place_before_later_movement(
    hass, configured, source_dispatch, monkeypatch, caplog
):
    entry, calls = configured
    await source_dispatch()
    runtime = entry.runtime_data
    source = hass.data[DATA_COMPONENT].get_entity(SOURCE)
    result = await parent_flow(hass, entry=entry, movement_timeout=1)
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    release = asyncio.Event()

    async def stop_cover(self, **kwargs):
        await release.wait()

    monkeypatch.setattr(type(source), "async_stop_cover", stop_cover)
    monkeypatch.setattr("custom_components.protected_cover.runtime.STOP_TIMEOUT", 0.01)
    try:
        async with asyncio.timeout(2):
            with pytest.raises(HomeAssistantError, match="complete the command"):
                await runtime.stop(None)
            assert "Source command stop_cover timed out" in caplog.text
            with pytest.raises(HomeAssistantError, match="still processing"):
                await runtime.move(20, None)
            newer = asyncio.create_task(runtime.move(20, None))
            await asyncio.sleep(0)
            assert not newer.done()
            assert [call.data["service"] for call in calls] == ["stop_cover"]
            release.set()
            await newer
    finally:
        release.set()
    await hass.async_block_till_done()
    assert [call.data["service"] for call in calls] == [
        "stop_cover",
        "set_cover_position",
    ]


@pytest.mark.parametrize("replace_source", [False, True])
async def test_follow_up_stop_rechecks_source(
    hass, configured, source_dispatch, monkeypatch, caplog, replace_source
):
    entry, calls = configured
    await source_dispatch()
    runtime = entry.runtime_data
    source = hass.data[DATA_COMPONENT].get_entity(SOURCE)
    started, release = asyncio.Event(), asyncio.Event()

    async def set_position(self, **kwargs):
        started.set()
        await release.wait()

    monkeypatch.setattr(type(source), "async_set_cover_position", set_position)
    try:
        async with asyncio.timeout(2):
            move = asyncio.create_task(runtime.move(20, None))
            await started.wait()
            await runtime.stop(None)
            pending_stop = runtime._pending_stop
            assert pending_stop is not None
            if replace_source:
                er.async_get(hass).async_get_or_create(
                    "cover", "cover", "second", suggested_object_id="second"
                )
                hass.states.async_set(
                    "cover.second", "open", {"supported_features": FEATURES}
                )
                result = await parent_flow(hass, entry=entry, source="cover.second")
                assert result["reason"] == "reconfigure_successful"
            else:
                source._attr_supported_features = Feature.SET_POSITION
                source.async_write_ha_state()
            release.set()
            await move
            await pending_stop.finished
    finally:
        release.set()
    assert [call.data["service"] for call in calls] == [
        "set_cover_position",
        "stop_cover",
    ]
    assert (
        "Source unavailable for follow-up Stop" in caplog.text
    ) is not replace_source


@pytest.mark.parametrize("mode,action", [("stop", "stop"), ("corrective", "move")])
async def test_failure_during_reactive_dispatch(
    hass, configured, source_dispatch, monkeypatch, mode, action
):
    entry, _ = configured
    await source_dispatch()
    result = await parent_flow(hass, entry=entry, mode=mode)
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    source = hass.data[DATA_COMPONENT].get_entity(SOURCE)
    attempts = []

    async def failed_stop(self, **kwargs):
        attempts.append("stop")
        raise HomeAssistantError("Fixture refused Stop")

    async def failed_move(self, **kwargs):
        attempts.append("move")
        raise HomeAssistantError("Fixture refused movement")

    monkeypatch.setattr(type(source), "async_stop_cover", failed_stop)
    monkeypatch.setattr(type(source), "async_set_cover_position", failed_move)
    if mode == "stop":
        source._attr_is_closing = True
        source.async_write_ha_state()
    await rule(hass, entry, "Window", 70, 100, [window()])
    assert attempts == [action]
    assert hass.states.get(WRAPPER).attributes["last_action"] == "source_failure"


async def test_polling_is_shared_across_covers(hass, configured, monkeypatch):
    entry, _ = configured
    register = Mock()
    monkeypatch.setattr(
        "custom_components.protected_cover.runtime.async_track_time_interval", register
    )
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "cover", "cover", "second", suggested_object_id="second"
    )
    hass.states.async_set(
        "cover.second", "open", {"current_position": 60, "supported_features": FEATURES}
    )
    result = await parent_flow(hass, source="cover.second", name="Second")
    assert result["type"] == "create_entry"
    second = result["result"]
    await hass.async_block_till_done()
    state_rule = await rule(hass, entry, "State", 0, 100, [window()])
    register.assert_not_called()

    template = {
        "condition": "template",
        "value_template": "{{ is_state('" + WINDOW + "', 'closed') }}",
    }
    polled_rule = await rule(hass, entry, "Template", 30, 100, [template])
    await rule(hass, second, "Template", 40, 100, [template])
    assert register.call_count == 1
    _, tick, interval = register.call_args.args
    assert interval == timedelta(seconds=1)

    hass.states.async_set(WINDOW, "closed")
    await hass.async_block_till_done()
    assert second.runtime_data.policy.bounds.low == 0
    tick(None)
    await hass.async_block_till_done()
    assert entry.runtime_data.policy.bounds.low == 30
    assert second.runtime_data.policy.bounds.low == 40

    hass.config_entries.async_remove_subentry(entry, polled_rule.subentry_id)
    await hass.async_block_till_done()
    assert state_rule.subentry_id in entry.subentries
    assert entry.runtime_data.policy.bounds.low == 0
    register.return_value.assert_not_called()
    assert await hass.config_entries.async_unload(second.entry_id)
    register.return_value.assert_called_once_with()


async def test_parent_validation_and_reconfigure(hass, configured, source_dispatch):
    entry, _ = configured
    await source_dispatch()
    assert (await parent_flow(hass))["errors"] == {"source": "duplicate_source"}
    assert (await parent_flow(hass, WRAPPER))["errors"] == {"source": "invalid_source"}
    assert (await parent_flow(hass, "cover.missing"))["errors"] == {
        "source": "invalid_source"
    }
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "cover", "cover", "no_stop", suggested_object_id="no_stop"
    )
    hass.states.async_set(
        "cover.no_stop", "open", {"supported_features": int(Feature.SET_POSITION)}
    )
    assert (await parent_flow(hass, "cover.no_stop", "stop"))["errors"] == {
        "source": "reactive_source"
    }
    await rule(hass, entry, "Window", 20, 100, [window()])
    result = await parent_flow(hass, mode="stop", entry=entry)
    assert result["type"] == "abort" and result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.runtime_data.mode == "stop"
    assert hass.states.get(WRAPPER).attributes["min_position"] == 20
    assert (await parent_flow(hass, mode="passive", entry=entry))["type"] == "abort"
    await rule(
        hass,
        entry,
        "Template",
        20,
        100,
        [{"condition": "template", "value_template": "{{ true }}"}],
    )
    result = await parent_flow(hass, mode="corrective", entry=entry)
    assert result["type"] == "abort" and result["reason"] == "reconfigure_successful"


async def test_permissions_and_restrictions(hass, configured, source_dispatch):
    entry, calls = configured
    await source_dispatch()
    result = await parent_flow(
        hass, entry=entry, default_min_position=40, default_max_position=60
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    await command(hass, "close_cover")
    assert calls[-1].data["service_data"]["position"] == 40

    left = await rule(
        hass, entry, "Close farther", 20, 60, [window()], rule_type="permission"
    )
    wind = {"condition": "numeric_state", "entity_id": WIND, "above": 50}
    await rule(hass, entry, "Open farther", 40, 90, [wind], rule_type="permission")
    await rule(
        hass,
        entry,
        "Failed permission",
        0,
        100,
        [window() | {"entity_id": "sensor.missing"}],
        rule_type="permission",
    )
    await rule(hass, entry, "Wind cap", 30, 70, [wind])
    attrs = hass.states.get(WRAPPER).attributes
    assert (attrs["min_position"], attrs["max_position"]) == (30, 70)
    assert attrs["active_permissions"] == ["Close farther", "Open farther"]
    assert attrs["active_restrictions"] == ["Wind cap"]
    assert not attrs["position_blocked"]

    result = await parent_flow(hass, entry=entry, default_max_position=80)
    assert result["errors"] == {"base": "permission_excludes_default"}
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "restriction"),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": left.subentry_id},
    )
    flow_id = result["flow_id"]
    result = await hass.config_entries.subentries.async_configure(
        flow_id, left.data | {"min_position": 45}
    )
    assert result["errors"] == {"base": "permission_excludes_default"}
    result = await hass.config_entries.subentries.async_configure(
        flow_id, left.data | {"min_position": 30}
    )
    assert result["reason"] == "reconfigure_successful"

    await hass.async_block_till_done()
    await command(hass, "close_cover")
    assert calls[-1].data["service_data"]["position"] == 30
    hass.states.async_set(WINDOW, "unavailable")
    await hass.async_block_till_done()
    await command(hass, "close_cover")
    assert calls[-1].data["service_data"]["position"] == 40


async def test_expired_permission_stops_motion(hass, configured, source_dispatch):
    entry, calls = configured
    await source_dispatch()
    result = await parent_flow(hass, entry=entry, mode="stop", default_min_position=40)
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    await rule(hass, entry, "Close fully", 0, 100, [window()], rule_type="permission")
    await command(hass, "close_cover")
    assert calls[-1].data["service_data"]["position"] == 0
    hass.states.async_set(
        SOURCE, "closing", {"current_position": 50, "supported_features": FEATURES}
    )
    await hass.async_block_till_done()
    hass.states.async_remove(WINDOW)
    await hass.async_block_till_done()
    assert calls[-1].data["service"] == "stop_cover"
    assert hass.states.get(WRAPPER).attributes["min_position"] == 40


async def test_invalid_bounds_and_conditions_in_subentry(hass, configured):
    entry, _ = configured
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "restriction"), context={"source": SOURCE_USER}
    )
    flow_id = result["flow_id"]
    result = await hass.config_entries.subentries.async_configure(
        flow_id,
        {
            "name": "Bad",
            "enabled": True,
            "min_position": 60,
            "max_position": 40,
            "conditions": [window()],
        },
    )
    assert result["errors"] == {"base": "invalid_bounds"}
    result = await hass.config_entries.subentries.async_configure(
        flow_id,
        {
            "name": "Bad",
            "enabled": True,
            "min_position": 60,
            "max_position": 80,
            "conditions": [],
        },
    )
    assert result["errors"] == {"base": "empty_conditions"}
    assert not entry.subentries


async def test_stop_failure_and_degraded_source(
    hass, configured, source_dispatch, monkeypatch
):
    entry, calls = configured
    await source_dispatch()
    runtime = entry.runtime_data
    command_service = hass.services.async_call

    async def failing_service(self, domain, service, data, **kwargs):
        if data.get("entity_id") == SOURCE:
            raise HomeAssistantError("test source failure")
        return await command_service(domain, service, data, **kwargs)

    monkeypatch.setattr(type(hass.services), "async_call", failing_service)
    await command(hass, "set_cover_position", position=60)
    assert runtime.action == "unchanged"
    with pytest.raises(HomeAssistantError, match="complete the command"):
        await command(hass, "stop_cover")
    assert runtime.action == "source_failure"
    hass.config_entries.async_update_entry(
        entry, data=entry.data | {"enforcement_mode": "corrective"}
    )
    await hass.async_block_till_done()
    hass.states.async_set(
        SOURCE, "open", {"supported_features": int(Feature.SET_POSITION)}
    )
    await hass.async_block_till_done()
    with pytest.raises(HomeAssistantError, match="degraded"):
        await command(hass, "close_cover")
    with pytest.raises(HomeAssistantError, match="Stop is unavailable"):
        await runtime.stop(Context())
    hass.states.async_set(SOURCE, "open", {"supported_features": int(Feature.STOP)})
    await hass.async_block_till_done()
    assert hass.states.get(WRAPPER).state == "unavailable"
    assert runtime.status == "source_unavailable"
    assert not calls


async def test_unavailable_source_can_be_explicitly_replaced(
    hass, configured, source_dispatch
):
    entry, _ = configured
    await source_dispatch()
    registry = er.async_get(hass)
    wrapper = registry.async_get(WRAPPER)
    devices = dr.async_get(hass)
    assert devices.async_get(wrapper.device_id).name == "Safe"
    registry.async_remove(SOURCE)
    await hass.async_block_till_done()
    assert hass.states.get(WRAPPER).state == "unavailable"
    replacement = registry.async_get_or_create(
        "cover", "cover", "new", suggested_object_id="new"
    )
    hass.states.async_set(
        "cover.new",
        "closed",
        {
            "current_position": 0,
            "supported_features": FEATURES,
            "device_class": "shade",
        },
    )
    result = await parent_flow(hass, "cover.new", entry=entry, name="New Safe")
    assert result["type"] == "abort"
    await hass.async_block_till_done()
    assert entry.runtime_data.source.entity_id == "cover.new"
    assert entry.data["source_entity_registry_id"] == replacement.id
    updated = registry.async_get(WRAPPER)
    assert updated.id == wrapper.id
    assert updated.device_id == wrapper.device_id
    assert devices.async_get(updated.device_id).name == "New Safe"
    assert hass.states.get(WRAPPER).attributes["device_class"] == "shade"


async def test_unload_cancels_pending_policy_swap(hass, configured, monkeypatch):
    import asyncio

    from custom_components.protected_cover import runtime as runtime_module

    entry, _ = configured
    restriction = await rule(hass, entry, "Window", 20, 100, [window()])
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def pending_compile(*args):
        started.set()
        try:
            await asyncio.Future()
        finally:
            cancelled.set()

    monkeypatch.setattr(runtime_module, "compile_rule", pending_compile)
    hass.config_entries.async_update_subentry(
        entry, restriction, data=restriction.data | {"min_position": 30}
    )
    async with asyncio.timeout(2):
        await started.wait()
        assert await hass.config_entries.async_unload(entry.entry_id)
        await cancelled.wait()
    await hass.async_block_till_done()
    assert hass.states.get(WRAPPER).state == "unavailable"


async def test_blocked_command_events_include_repeated_attempts(
    hass, configured, source_dispatch
):
    entry, calls = configured
    await source_dispatch()
    await rule(hass, entry, "Window", 40, 100, [window()])
    events = []
    hass.bus.async_listen("protected_cover_command_blocked", events.append)

    await command(hass, "close_cover")
    assert events[-1].data["reason"] == "clamped"
    assert events[-1].data["requested_position"] == 0
    assert events[-1].data["applied_position"] == 40
    hass.states.async_set(
        SOURCE, "open", {"current_position": 40, "supported_features": FEATURES}
    )
    await hass.async_block_till_done()
    await command(hass, "close_cover")
    assert len(events) == 2
    assert events[-1].data["reason"] == "clamped"
    assert len(calls) == 1
    events.clear()

    hass.config_entries.async_update_entry(
        entry, data=entry.data | {"violation_behavior": "reject"}
    )
    await hass.async_block_till_done()
    for action in ("close_cover", "close_cover", "toggle"):
        context = Context()
        with pytest.raises(HomeAssistantError):
            await command(hass, action, context=context)
        await hass.async_block_till_done()
        assert events[-1].context.id == context.id

    assert [event.data for event in events] == [
        {
            "entity_id": WRAPPER,
            "source_entity_id": SOURCE,
            "action": action,
            "requested_position": 0,
            "applied_position": None,
            "reason": "rejected",
            "active_restrictions": ["Window"],
        }
        for action in ("close_cover", "close_cover", "toggle")
    ]
    assert len(calls) == 1
