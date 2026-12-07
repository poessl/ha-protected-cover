from unittest.mock import patch

import pytest

from custom_components.protected_cover.conditions import compile_rule
from custom_components.protected_cover.protection import Outcome


def data(*conditions):
    return {
        "name": "Rule",
        "min_position": 30,
        "max_position": 70,
        "conditions": list(conditions),
    }


async def test_nested_attributes_thresholds_and_disabled_children(hass):
    hass.states.async_set("sensor.value", "healthy", {"measure": "4"})
    hass.states.async_set("input_number.limit", "3")
    checker = await compile_rule(
        hass,
        "complex",
        data(
            {
                "condition": "and",
                "conditions": [
                    {
                        "condition": "numeric_state",
                        "entity_id": "sensor.value",
                        "attribute": "measure",
                        "above": "input_number.limit",
                    },
                    {
                        "condition": "not",
                        "conditions": [
                            {
                                "condition": "state",
                                "entity_id": "sensor.value",
                                "state": "error",
                            }
                        ],
                    },
                    {
                        "condition": "state",
                        "entity_id": "sensor.missing",
                        "state": "open",
                        "enabled": False,
                    },
                ],
            }
        ),
        True,
    )
    try:
        assert checker.evaluate(hass).outcome == Outcome.MATCHED
        with patch.object(
            type(checker.checker), "_async_check", side_effect=RuntimeError
        ):
            assert checker.evaluate(hass).outcome == Outcome.INDETERMINATE
        for bad in (None, "bad", "inf", "unknown", True):
            hass.states.async_set("sensor.value", "healthy", {"measure": bad})
            assert checker.evaluate(hass).outcome == Outcome.INDETERMINATE
        hass.states.async_set("sensor.value", "healthy", {"measure": "2"})
        assert checker.evaluate(hass).outcome == Outcome.NOT_MATCHED
        hass.states.async_remove("input_number.limit")
        assert checker.evaluate(hass).outcome == Outcome.INDETERMINATE
    finally:
        checker.checker.async_unload()
    assert checker.evaluate(hass).outcome == Outcome.INDETERMINATE


async def test_opaque_condition_policies(hass):
    config = data({"condition": "template", "value_template": "{{ false }}"})
    with pytest.raises(ValueError, match="unsupported_condition"):
        await compile_rule(hass, "opaque", config, True)
    rule = await compile_rule(hass, "opaque", config, False)
    assert rule.evaluate(hass).outcome == Outcome.INDETERMINATE
    rule.checker.async_unload()


@pytest.mark.parametrize(
    ("payload", "reason"),
    [(data(), "empty_conditions"), (data() | {"min_position": 80}, "invalid_bounds")],
)
async def test_invalid_rule_config(hass, payload, reason):
    with pytest.raises(ValueError, match=reason):
        await compile_rule(hass, "invalid", payload, False)


async def test_state_helper_operand_and_duration_limitation(hass):
    hass.states.async_set("sensor.value", "open")
    hass.states.async_set("input_text.expected", "open")
    config = data(
        {
            "condition": "state",
            "entity_id": "sensor.value",
            "state": "input_text.expected",
        }
    )
    rule = await compile_rule(hass, "helper", config, True)
    try:
        assert rule.evaluate(hass).outcome == Outcome.MATCHED
        hass.states.async_set("input_text.expected", "unavailable")
        assert rule.evaluate(hass).outcome == Outcome.INDETERMINATE
    finally:
        rule.checker.async_unload()
    config["conditions"][0]["state"] = "open"
    config["conditions"][0]["for"] = {"seconds": 2}
    with pytest.raises(ValueError, match="unsupported_condition"):
        await compile_rule(hass, "duration", config, True)


async def test_templated_enabled_is_untrackable(hass):
    with pytest.raises(ValueError, match="unsupported_condition"):
        await compile_rule(
            hass,
            "dynamic",
            data(
                {
                    "condition": "state",
                    "entity_id": "sensor.value",
                    "state": "on",
                    "enabled": "{{ true }}",
                }
            ),
            True,
        )


async def test_failure_logs_change_and_recovery(hass, caplog):
    caplog.set_level("DEBUG", logger="custom_components.protected_cover.conditions")
    rule = await compile_rule(
        hass,
        "logging",
        data({"condition": "numeric_state", "entity_id": "sensor.value", "above": 3}),
        True,
    )
    try:
        assert rule.evaluate(hass).outcome == Outcome.INDETERMINATE
        assert "sensor.value: entity missing" in caplog.text
        warnings = [
            record for record in caplog.records if record.levelname == "WARNING"
        ]
        rule.evaluate(hass)
        assert len(
            [record for record in caplog.records if record.levelname == "WARNING"]
        ) == len(warnings)
        hass.states.async_set("sensor.value", "bad")
        rule.evaluate(hass)
        assert "expected a finite number, got 'bad'" in caplog.text
        hass.states.async_set("sensor.value", "4")
        assert rule.evaluate(hass).outcome == Outcome.MATCHED
        assert "evaluation recovered" in caplog.text
        caplog.clear()
        with patch.object(
            type(rule.checker),
            "_async_check",
            side_effect=RuntimeError("broken checker"),
        ):
            rule.evaluate(hass)
            rule.evaluate(hass)
        warnings = [
            record for record in caplog.records if record.levelname == "WARNING"
        ]
        assert len(warnings) == 1
        assert warnings[0].exc_info[0] is RuntimeError
        assert "Rule (logging)" in warnings[0].message
        assert "broken checker" in warnings[0].message
        assert rule.evaluate(hass).outcome == Outcome.MATCHED
        assert "evaluation recovered" in caplog.text
    finally:
        rule.checker.async_unload()


async def test_unsupported_condition_warning_explains_type(hass, caplog):
    rule = await compile_rule(
        hass,
        "opaque",
        data({"condition": "template", "value_template": "{{ false }}"}),
        False,
    )
    try:
        rule.evaluate(hass)
        assert "unsupported condition type 'template'" in caplog.text
    finally:
        rule.checker.async_unload()
