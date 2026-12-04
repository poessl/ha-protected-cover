# ha-safe-cover

ha-safe-cover wraps a Home Assistant cover and limits the positions requested through the wrapper. It uses standard cover actions and the native condition editor. Tested with Home Assistant Core **2026.12.0**.

Install `custom_components/protected_cover` into your HA configuration directory under `custom_components`, then restart HA. When distributed from a Git repository, add its URL to HACS as a custom repository of type **Integration**. HACS installs the same component directory. To roll back, back up your HA configuration, restore the previous component version, and restart HA.

In **Settings → Devices & services → Helpers**, create a **ha-safe-cover** helper with a registered source that supports native set-position. Open the [integration detail page](http://my.home-assistant.io/redirect/integration/?domain=protected_cover) or navigate to `/config/integrations/integration/protected_cover`. Use the entry menu to add a restriction. Use the restriction's menu to edit, disable or delete it. The parent **Reconfigure** menu changes source and policy settings while preserving the wrapper entity ID.

Point dashboards, automations, scripts and voice exposure at the wrapper. Remove the source from ordinary controls and voice exposure as appropriate. Direct source actions, physical controls and other integrations can bypass the wrapper. Use hardware interlocks for physical safety. Source feedback latency, travel and braking remain properties of the device.

## Configuration behavior

Positions are inclusive from 0 (closed) to 100 (open). The allowed range intersects all active restrictions. Clamp sends the closest allowed target. Reject reports an error without sending movement. Empty intersections always block movement. A condition evaluation failure either blocks movement or adds the failed restriction to the intersection. Stop bypasses the policy when the source reports it can receive Stop.

| Restriction | Condition | Allowed range |
| --- | --- | --- |
| Window | `sensor.test_window` state is either `open` or `tilted` | 40–100 |
| Wind | `sensor.test_wind_speed` is above 50 | 0–70 |
| Terrace | OR over the two terrace binary sensors being on | 100–100 |

Window and wind together allow 40–70. The default clamp policy opens to 70, closes to 40 and forwards a target of 55. Adding terrace while wind is active blocks movement. The built-in toggle reverses the most recently reported direction at partial positions and requests Stop during motion when supported.

Passive mode gates commands only. Stop mode also responds to changes in tracked conditions and motion. Corrective mode can initiate movement to the closest allowed boundary once stationary feedback is available. Enable reactive modes only after verifying that your source reports motion reliably and stops on command. Correction requires a known position and healthy rule inputs. A user Stop suppresses correction until an explicit movement request or a policy transition. See the [condition support matrix](development/compatibility.md) for what can be tracked.

| State attribute | Meaning |
| --- | --- |
| `protection_version` | Attribute contract version |
| `min_position`, `max_position` | Current inclusive limits. In a conflict the minimum exceeds the maximum. |
| `protection_status` | `ready`, `outside_range`, `conflicted`, `indeterminate`, `configuration_pending`, `enforcement_degraded`, or `source_unavailable` |
| `position_blocked` | Whether the wrapper currently blocks explicit positioning |
| `active_restrictions` | Active rule names |
| `indeterminate_restrictions` | Count of rules with unknown outcomes |
| `last_action` | Last decision or dispatch reason. Actual position and motion still come from the source. |

Download redacted diagnostics through the entry menu. If the source loses position control but still supports Stop, send Stop directly to the source because Home Assistant skips unavailable wrappers.

## Development

```sh
docker compose config -q
docker compose up -d
docker compose logs -f homeassistant
```

Open [the local test instance](http://127.0.0.1:8123) and finish onboarding. In **Settings → Devices & services → Add integration**, add **Safe cover fixture**. Home Assistant creates the simulated covers and controls from that config entry. Add a **ha-safe-cover** helper on the Helpers tab and select **Fixture Delayed**.

The browser suite creates a **Safe cover demo** dashboard in Home Assistant's UI-managed storage. To set up the demo manually, add an Entities card in the dashboard editor with the wrapper, **Fixture Window**, **Fixture Wind**, **Fixture Wind offline**, both **Fixture Terrace** switches, **Fixture Feedback**, **Fixture Start**, **Fixture Report delay**, and **Fixture reset**. Use **Fixture Start** and **Fixture reset** to restore a known position. The delayed cover reports five-point travel increments and stops progression on Stop. The instant cover and no-Stop cover have independent state. Listen for `cover_fixture_command` in Developer Tools to see source dispatches.

All Home Assistant setup uses native UI forms. Compose mounts the integration and fixture and starts Home Assistant with a writable data directory. Home Assistant generates its own default startup files on first boot.

To run the example, configure the three restrictions from the table. Set the window to tilted and wind to 60, then exercise Open, Close and target 55. Turn the terrace sensor on to create a conflict. Clear the terrace conflict, mark the window unavailable, then recover it. To test reactivity, start with window closed and wind below 50. Close the delayed cover and change the window to open while the cover is closing below 40. Compare passive operation, reactive Stop and corrective recovery to 40. Restart with `docker compose restart homeassistant` and verify the same wrapper and rule entries remain.

Run the Python suite with `uv run --locked pytest --cov`. For the browser smoke, install Chromium with `uv run --locked playwright install chromium` and run `uv run --locked python development/browser/smoke.py` against a fresh disposable Compose instance. Failures save a trace under `test-results/`. To test in parallel with a local instance, set `COMPOSE_PROJECT_NAME`, `HA_PORT`, `HA_CONFIG_DIR`, and `HA_URL` to an isolated project, port, writable host directory, and matching URL. To reset the default instance, run `docker compose down`, move `work/ha-config` to a backup location, and start Compose again.

## Notifications for blocked commands

In the automation editor, add an **Event** trigger for
`protected_cover_command_blocked`. To notify for only one cover, set
`entity_id` to the wrapper in the trigger's event data. Add a **Create persistent
notification** action or your phone's notification action.

Each blocked movement attempt emits its own event. The event data includes
`entity_id` for the wrapper, `source_entity_id` for the original cover (null
when unresolved), `action`, `requested_position` (when known), and `reason`.
For example, a rejected Close reports `action: close_cover`,
`requested_position: 0`, and `reason: rejected`. Clamping and source dispatch
failures do not emit this event. Home Assistant can discard requests to
unavailable entities before the wrapper receives them.
