"""Browser smoke test for a fresh Compose configuration."""

import json
import os
import subprocess
from pathlib import Path
from secrets import token_urlsafe
from time import monotonic, sleep

from playwright.sync_api import APIRequestContext, sync_playwright

BASE = os.environ.get("HA_URL", "http://127.0.0.1:8123").rstrip("/")
CLIENT = BASE + "/"


def onboard(api: APIRequestContext) -> dict:
    deadline = monotonic() + 120
    while monotonic() < deadline:
        try:
            if api.get("/api/onboarding", timeout=2000).ok:
                break
        except Exception:
            pass
        sleep(1)
    else:
        raise RuntimeError("Home Assistant onboarding did not become ready")
    status = api.get("/api/onboarding").json()
    assert any(step["step"] == "user" and not step["done"] for step in status), (
        "Run the smoke test against a fresh disposable configuration"
    )
    user = api.post(
        "/api/onboarding/users",
        data={
            "name": "Browser fixture",
            "username": "browser_fixture",
            "password": token_urlsafe(24),
            "client_id": CLIENT,
            "language": "en",
        },
    )
    assert user.ok, user.status
    token = api.post(
        "/auth/token",
        form={
            "grant_type": "authorization_code",
            "code": user.json()["auth_code"],
            "client_id": CLIENT,
        },
    )
    assert token.ok, token.status
    tokens = token.json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    for path in ("core_config", "analytics", "integration"):
        result = api.post(
            f"/api/onboarding/{path}",
            headers=headers,
            data={"client_id": CLIENT, "redirect_uri": CLIENT}
            if path == "integration"
            else None,
        )
        assert result.ok, (path, result.status)
    while monotonic() < deadline:
        response = api.get("/api/config", headers=headers)
        if response.ok and response.json()["state"] == "RUNNING":
            return tokens
        sleep(1)
    raise RuntimeError("Home Assistant did not reach RUNNING")


WRAPPER = "cover.browser_safe"
SOURCE = "cover.fixture_delayed"
INTEGRATION = "/config/integrations/integration/protected_cover"


def wait_state(api, entity_id, predicate, timeout=20):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        try:
            response = api.get(f"/api/states/{entity_id}", timeout=2000)
            if response.ok and predicate(response.json()):
                return response.json()
        except Exception:
            pass
        sleep(0.1)
    raise AssertionError(f"Expected state did not arrive for {entity_id}")


def service(api, action, entity_id=None, *, rejected=False, **data):
    domain, name = action.split(".")
    if entity_id:
        data["entity_id"] = entity_id
    response = api.post(f"/api/services/{domain}/{name}", data=data)
    assert response.ok != rejected, (action, response.status)


def add_rule(api, entry_id, name, low, high, conditions):
    url = "/api/config/config_entries/subentries/flow"
    result = api.post(url, data={"handler": [entry_id, "restriction"]})
    assert result.ok, result.status
    flow_id = result.json()["flow_id"]
    result = api.post(
        f"{url}/{flow_id}",
        data={
            "name": name,
            "enabled": True,
            "min_position": low,
            "max_position": high,
            "conditions": conditions,
        },
    )
    assert result.ok and result.json()["type"] == "create_entry", (name, result.status)


def add_wrapper(page):
    page.goto("/config/integrations/dashboard")
    page.get_by_role("button", name="Add integration", exact=True).click()
    page.get_by_placeholder("Search all brands and integrations").fill(
        "Protected Cover"
    )
    page.get_by_text("Protected Cover", exact=True).last.click()
    page.get_by_role("textbox", name="Name*").fill("Browser Safe")
    page.get_by_role("button", name="Source cover Select an entity *").click()
    page.get_by_text("Fixture Delayed", exact=True).last.click()
    timeout = page.get_by_role("spinbutton", name="Movement command timeout")
    timeout.click()
    timeout.press("ControlOrMeta+a")
    timeout.press("6")
    timeout.press("Tab")
    page.get_by_role("button", name="Submit", exact=True).click()


def add_window(page):
    page.goto(INTEGRATION)
    page.get_by_text("Browser Safe", exact=True).first.wait_for()
    page.get_by_role("button", name="Add rule", exact=True).click()
    page.get_by_role("button", name="Add condition", exact=True).click()
    page.get_by_role("button", name="By type").click()
    page.get_by_role("button", name="Entity", exact=True).click()
    page.get_by_role("button", name="State Tests if an entity").click()
    page.get_by_role("button", name="Entity Select an entity *").click()
    picker = page.get_by_role("dialog", name="Entity", exact=True)
    picker.get_by_role("textbox").fill("sensor.test_window")
    picker.get_by_text("Test window", exact=True).click()
    state_picker = page.get_by_role("dialog", name="State", exact=True)
    for value in ("open", "tilted"):
        page.locator("ha-entity-states-picker ha-entity-state-picker").last.get_by_role(
            "button"
        ).first.click()
        state_picker.get_by_role("textbox").fill(value)
        state_picker.get_by_role("option", name=f'Add custom state "{value}"').click()
        state_picker.wait_for(state="hidden")
    page.get_by_role("textbox", name="Name*").fill("Window")
    page.get_by_role("spinbutton", name="Minimum position*").fill("40")
    page.get_by_role("button", name="Submit", exact=True).click()
    page.get_by_role("button", name="Finish", exact=True).click()


def range_is(low, high):
    return lambda state: (
        (
            state["attributes"].get("min_position"),
            state["attributes"].get("max_position"),
        )
        == (low, high)
    )


def reactive_scenarios(api, entry_id):
    service(api, "number.set_value", "number.fixture_wind", value=0)
    service(api, "number.set_value", "number.fixture_report_delay", value=0.5)
    for mode in ("stop", "corrective"):
        service(
            api,
            "select.select_option",
            "select.fixture_window",
            option="closed",
        )
        service(api, "button.press", "button.fixture_reset")
        wait_state(api, WRAPPER, range_is(0, 100))
        wait_state(
            api, SOURCE, lambda state: state["attributes"].get("current_position") == 60
        )
        url = "/api/config/config_entries/flow"
        begin = api.post(url, data={"handler": "protected_cover", "entry_id": entry_id})
        assert begin.ok, begin.status
        form = begin.json()
        fields = {field["name"]: field for field in form["data_schema"]}
        assert fields["movement_timeout"]["description"]["suggested_value"] == 6
        finish = api.post(
            f"{url}/{form['flow_id']}",
            data={
                "name": "Browser Safe",
                "source": SOURCE,
                "enforcement_mode": mode,
                "failure_policy": "fail_closed",
                "violation_behavior": "clamp",
            },
        )
        assert finish.ok and finish.json()["type"] == "abort", finish.status
        service(api, "cover.close_cover", WRAPPER)
        wait_state(
            api,
            SOURCE,
            lambda state: (
                state["state"] == "closing"
                and state["attributes"]["current_position"] <= 30
            ),
        )
        service(
            api,
            "select.select_option",
            "select.fixture_window",
            option="open",
        )
        if mode == "stop":
            stopped = wait_state(api, SOURCE, lambda state: state["state"] == "open")
            assert 0 < stopped["attributes"]["current_position"] <= 30
            wait_state(
                api,
                WRAPPER,
                lambda state: (
                    state["attributes"].get("last_action") == "automatic_stop"
                ),
            )
        else:
            wait_state(
                api,
                SOURCE,
                lambda state: (
                    state["state"] == "open"
                    and state["attributes"]["current_position"] == 40
                ),
            )
            wait_state(
                api,
                WRAPPER,
                lambda state: state["attributes"].get("last_action") == "corrected",
            )


def scenarios(page, api):
    page.goto("/config/integrations/dashboard/add?domain=cover_fixture")
    page.get_by_role("button", name="OK", exact=True).click()
    page.get_by_role("button", name="Submit", exact=True).click()
    wait_state(api, SOURCE, lambda state: state["state"] == "open")
    add_wrapper(page)
    wait_state(api, WRAPPER, lambda state: state["state"] == "open")
    page.goto("/config/devices/dashboard")
    page.get_by_text("Browser Safe", exact=True).wait_for()
    add_window(page)
    page.goto(INTEGRATION)
    page.get_by_text("Window", exact=True).wait_for()
    service(
        api,
        "select.select_option",
        "select.fixture_window",
        option="tilted",
    )
    wait_state(api, WRAPPER, range_is(40, 100))
    page.get_by_role("button", name="Configure", exact=True).click()
    page.get_by_role("heading", name="State is open or tilted").wait_for()
    page.get_by_role("spinbutton", name="Minimum position*").fill("45")
    page.get_by_role("button", name="Submit", exact=True).click()
    wait_state(api, WRAPPER, range_is(45, 100))
    page.goto(INTEGRATION)
    page.get_by_text("Window", exact=True).wait_for()
    page.get_by_role("button", name="Configure", exact=True).click()
    page.get_by_role("spinbutton", name="Minimum position*").fill("40")
    page.get_by_role("button", name="Submit", exact=True).click()
    entries = api.get("/api/config/config_entries/entry?domain=protected_cover")
    entry_id = entries.json()[0]["entry_id"]
    add_rule(
        api,
        entry_id,
        "Wind",
        0,
        70,
        [
            {
                "condition": "numeric_state",
                "entity_id": "sensor.test_wind_speed",
                "above": 50,
            }
        ],
    )
    add_rule(
        api,
        entry_id,
        "Terrace",
        100,
        100,
        [
            {
                "condition": "or",
                "conditions": [
                    {"condition": "state", "entity_id": entity_id, "state": "on"}
                    for entity_id in (
                        "binary_sensor.test_terrace_door",
                        "binary_sensor.test_terrace_occupied",
                    )
                ],
            }
        ],
    )
    service(api, "number.set_value", "number.fixture_wind", value=60)
    wait_state(api, WRAPPER, range_is(40, 70))
    for action, target, args in (
        ("open_cover", 70, {}),
        ("close_cover", 40, {}),
        ("set_cover_position", 55, {"position": 55}),
    ):
        service(api, f"cover.{action}", WRAPPER, **args)
        wait_state(
            api, SOURCE, lambda state: state["attributes"]["fixture_target"] == target
        )
    service(api, "switch.turn_on", "switch.fixture_terrace_door")
    wait_state(
        api,
        WRAPPER,
        lambda state: state["attributes"]["protection_status"] == "conflicted",
    )
    service(api, "cover.open_cover", WRAPPER, rejected=True)
    service(api, "cover.stop_cover", WRAPPER)
    service(
        api,
        "select.select_option",
        "select.fixture_window",
        option="unavailable",
    )
    service(api, "switch.turn_off", "switch.fixture_terrace_door")
    wait_state(
        api,
        WRAPPER,
        range_is(0, 70),
    )
    service(
        api,
        "select.select_option",
        "select.fixture_window",
        option="tilted",
    )
    wait_state(api, WRAPPER, range_is(40, 70))

    page.goto(INTEGRATION)
    terrace = page.get_by_role("listitem").filter(has_text="Terrace")
    terrace.get_by_role("button", name="Configure", exact=True).click()
    page.get_by_role(
        "heading", name="If any of 2 conditions matches", exact=True
    ).wait_for()
    page.get_by_role("button", name="Close", exact=True).last.click()
    terrace.get_by_role("button", name="Menu", exact=True).click()
    page.get_by_role("menuitem", name="Delete", exact=True).click()
    page.get_by_role("button", name="Delete", exact=True).click()
    page.get_by_role("dialog", name="Delete Terrace?", exact=True).wait_for(
        state="hidden"
    )
    page.goto(INTEGRATION)
    page.get_by_text("Window", exact=True).wait_for()
    terrace.wait_for(state="hidden")

    subprocess.run(
        ["docker", "compose", "restart", "homeassistant"], check=True, timeout=60
    )
    deadline = monotonic() + 120
    while monotonic() < deadline:
        try:
            state = api.get("/api/config", timeout=2000)
            if state.ok and state.json()["state"] == "RUNNING":
                current = api.get(f"/api/states/{WRAPPER}")
                if current.ok and range_is(40, 70)(current.json()):
                    break
        except Exception:
            pass
        sleep(1)
    else:
        raise AssertionError("Wrapper and restrictions did not recover after restart")
    page.goto(INTEGRATION)
    page.get_by_text("Window", exact=True).wait_for()
    page.get_by_text("Wind", exact=True).wait_for()
    terrace.wait_for(state="hidden")
    reactive_scenarios(api, entry_id)


def configure_demo_dashboard(page):
    page.wait_for_function("document.querySelector('home-assistant')?.hass")
    entities = [
        WRAPPER,
        SOURCE,
        "cover.fixture_instant",
        "cover.fixture_no_stop",
        "select.fixture_window",
        "number.fixture_wind",
        "switch.fixture_wind_offline",
        "switch.fixture_terrace_door",
        "switch.fixture_terrace_occupied",
        "select.fixture_feedback",
        "number.fixture_start",
        "number.fixture_report_delay",
        "button.fixture_reset",
    ]
    page.evaluate(
        """async (entities) => {
            const hass = document.querySelector("home-assistant").hass;
            const url_path = "protected-cover-fixture";
            const title = "Protected Cover demo";
            await hass.callWS({
                type: "lovelace/dashboards/create", url_path, title, show_in_sidebar: true,
            });
            await hass.callWS({
                type: "lovelace/config/save", url_path,
                config: {views: [{title, cards: [{type: "entities", title, entities}]}]},
            });
        }""",
        entities,
    )
    page.goto("/protected-cover-fixture")
    page.get_by_text("Fixture Report delay", exact=False).last.wait_for()


def clamp_toast(page, api):
    service(api, "number.set_value", "number.fixture_wind", value=0)
    service(api, "switch.turn_off", "switch.fixture_terrace_door")
    service(api, "switch.turn_off", "switch.fixture_terrace_occupied")
    service(api, "select.select_option", "select.fixture_window", option="tilted")
    wait_state(api, WRAPPER, range_is(40, 100))
    page.evaluate("""() => {
        window.clampToasts = [];
        document.querySelector("home-assistant").addEventListener("hass-notification", (event) => {
            if (event.detail.message.includes("limited to")) window.clampToasts.push(event.detail.message);
        });
    }""")
    page.get_by_text("Browser Safe", exact=True).click()
    close = page.locator("ha-more-info-dialog").get_by_role(
        "button", name="Close cover", exact=True
    )
    close.click()
    page.locator("ha-toast").get_by_text(
        "Browser Safe: requested 0%, limited to 40% (Window).", exact=True
    ).first.wait_for()
    page.wait_for_function("window.clampToasts.length === 1")
    wait_state(api, SOURCE, lambda state: state["attributes"]["current_position"] == 40)
    close.click()
    page.wait_for_function("window.clampToasts.length === 2")

    # A request from another client must not add feedback to this browser.
    service(api, "cover.close_cover", WRAPPER)
    assert page.evaluate("window.clampToasts.length") == 2
    page.locator("ha-more-info-dialog").get_by_role(
        "button", name="Close", exact=True
    ).click()
    # Without a fresh user gesture, a frontend service call also stays quiet.
    page.wait_for_function("document.visibilityState === 'visible'")
    page.wait_for_timeout(1600)
    page.evaluate("""async () => {
        await document.querySelector("home-assistant").hass.callService(
            "cover", "close_cover", {entity_id: "cover.browser_safe"}
        );
    }""")
    assert page.evaluate("window.clampToasts.length") == 2


def main():
    with sync_playwright() as playwright:
        api = playwright.request.new_context(base_url=BASE)
        tokens = onboard(api)
        api = playwright.request.new_context(
            base_url=BASE,
            extra_http_headers={"Authorization": f"Bearer {tokens['access_token']}"},
        )
        browser = playwright.chromium.launch()
        context = browser.new_context(base_url=BASE)
        context.tracing.start(screenshots=True, snapshots=True)
        context.add_init_script(
            script=f"""localStorage.setItem("hassTokens", JSON.stringify({{
                ...{json.dumps(tokens)}, hassUrl: {BASE!r}, clientId: {CLIENT!r},
                expires: Date.now() + 1000 * {tokens["expires_in"]}
            }}))"""
        )
        page = context.new_page()
        page.set_default_timeout(10000)
        try:
            scenarios(page, api)
            configure_demo_dashboard(page)
            clamp_toast(page, api)
            print("Home Assistant browser scenarios passed")
        except Exception:
            Path("test-results").mkdir(exist_ok=True)
            context.tracing.stop(path="test-results/home-assistant.zip")
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    main()
