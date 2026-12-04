# ha-safe-cover

ha-safe-cover wraps a Home Assistant cover and limits the positions requested through the wrapper. It uses standard cover actions and the native condition editor. Tested with Home Assistant Core **2026.12.0**.

> **Project status**
> This is a personal hobby project under active development. AI generated parts of the code, tests, and documentation. Verify the behavior with your own setup before relying on it, and use independent hardware safeguards wherever unexpected movement could cause harm.

Install `custom_components/protected_cover` into your HA configuration directory under `custom_components`, then restart HA. After the first GitHub release is published, add the repository URL to HACS as a custom repository of type **Integration**. HACS installs the released ZIP into the component directory. To roll back, back up your HA configuration, restore the previous component version, and restart HA.

In **Settings → Devices & services → Helpers**, create a **ha-safe-cover** helper with a registered source that supports native set-position. Open the [integration detail page](http://my.home-assistant.io/redirect/integration/?domain=protected_cover) or navigate to `/config/integrations/integration/protected_cover`. Use the entry menu to add a restriction. Use the restriction's menu to edit, disable or delete it. The parent **Reconfigure** menu changes source and policy settings while preserving the wrapper entity ID.

Point dashboards, automations, scripts and voice exposure at the wrapper. Remove the source from ordinary controls and voice exposure as appropriate. Direct source actions, physical controls and other integrations can bypass the wrapper. Use hardware interlocks for physical safety. Source feedback latency, travel and braking remain properties of the device.

## Configuration behavior

| Configuration label | What it means |
| --- | --- |
| **Name** | The display name of the new wrapper. Point your automations and dashboards at this entity. |
| **Source cover** | The existing cover that reports position and receives movement requests. It must support setting an exact position. |
| **Out-of-range requests → Clamp** | Move to the nearest allowed position. If the range is 40–70%, an Open request becomes 70%. |
| **Out-of-range requests → Reject** | Decline a request outside the allowed range. Some covers may still be moving from an earlier command. |
| **Enforcement mode → Passive** | Apply restrictions whenever a command reaches the wrapper. An already moving cover continues when a condition changes. |
| **Enforcement mode → Stop incompatible motion** | Watch condition and motion changes and issue Stop when ongoing motion is incompatible with the current restrictions. |
| **Enforcement mode → Stop and correct position** | Apply the same Stop behavior. Once stationary, a cover outside a valid range can move to the nearest allowed position without another user command. |
| **Condition failure policy → Block positioning** | Block movement if any enabled restriction cannot be evaluated, for example when its sensor is unavailable. |
| **Condition failure policy → Activate affected restrictions** | Apply the limits of each restriction whose condition cannot be evaluated. Other restrictions are evaluated normally. |

Each restriction has a **Name**, an **Enabled** switch, **Minimum position** and **Maximum position** boundaries, and a **Conditions** list. Disabled restrictions are ignored. Conditions determine when a restriction applies. Entries in the list must all match unless you put alternatives in an **Or** group.

Positions run from 0% fully closed to 100% fully open. Both boundaries are inclusive. When several restrictions apply, the cover must satisfy all of them. A **conflict** means their ranges do not overlap, which blocks movement. An **indeterminate** condition means Home Assistant could not determine whether it matched. The condition failure policy handles that separately. Stop remains available when the source reports it can receive Stop.

| Restriction | Condition | Allowed range |
| --- | --- | --- |
| Window | `sensor.test_window` state is either `open` or `tilted` | 40–100 |
| Wind | `sensor.test_wind_speed` is above 50 | 0–70 |
| Terrace | OR over the two terrace binary sensors being on | 100–100 |

Window and wind together allow 40–70. The default clamp policy opens to 70, closes to 40 and forwards a target of 55. Adding terrace while wind is active blocks movement. The built-in toggle reverses the most recently reported direction at partial positions and requests Stop during motion when supported.

Enable either reactive mode only after verifying that your source reports motion reliably and stops on command. Correction requires a known position and healthy rule inputs. A user Stop suppresses correction until an explicit movement request or a policy transition. See the [condition support matrix](development/compatibility.md) for what can be tracked.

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

## Developer guide

### How it works

The code lives in `custom_components/protected_cover`. The config flow creates a wrapper per source and stores each restriction as a Home Assistant subentry. The wrapper receives ordinary cover actions and mirrors the source's feedback. The runtime evaluates conditions, intersects the permitted ranges, and serializes dispatches to the source. It also handles reactive Stop and correction. The backend policy lives in `protection.py`, dependency tracking in `conditions.py`, and the blocked-command event in `cover.py`.

### Typical changes

| Task | Where to work |
| --- | --- |
| Change range calculation or rejection behavior | Update `protection.py` and the policy tests. |
| Add support for a condition type | Update `conditions.py`, cover missing input and recovery in tests, and update the compatibility matrix. |
| Change a configuration field or label | Update `config_flow.py`, `strings.json`, and the English and German translations. Keep existing config entries readable. |
| Change source dispatch, correction, or the event payload | Update `runtime.py` or `cover.py` and add a regression case using the simulator or integration tests. |
| Update the supported Home Assistant version | Keep the CI fixture provider, Compose image, HACS minimum, and compatibility log aligned with the verified versions. |

Use `uv sync --locked` to install development dependencies. The regular CI checks run Ruff, mypy, and the Python and browser suites. Use Conventional Commits and describe user-visible changes in the subject, since that text feeds the release notes.

### Cut a release

1. Update the version in the integration manifest and `pyproject.toml`, and keep the lockfile current. Review `hacs.json` if the minimum supported Home Assistant version changes.
2. Run **Release changelog** from GitHub Actions on the release branch. Review the Markdown in the job summary or download the `release-notes` artifact. git-cliff groups user-visible Conventional Commits and omits routine maintenance entries. [git-cliff GitHub integration](https://git-cliff.org/docs/integration/github/)
3. When ready to publish, create and push a stable tag matching the manifest, for example `v0.1.0` for `0.1.0`. The **Build and publish HACS release** workflow packages the integration as `ha-safe-cover.zip` and publishes it as a GitHub Release with notes for that tag. HACS uses that asset and shows the release notes to users. [HACS integration packaging](https://www.hacs.dev/docs/publish/integration/)

GitHub does not start the separate **HACS validation** workflow when the release was published with the workflow token. That workflow is available through **Run workflow** in the Actions tab. [GitHub workflow token behavior](https://docs.github.com/en/actions/how-tos/writing-workflows/choosing-when-your-workflow-runs/triggering-a-workflow#triggering-a-workflow-from-a-workflow)

### Run the local simulator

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

### Example with a phone notification and an explicit bypass

Create an automation under **Settings → Automations & scenes**. Open its code editor from the three-dot menu and paste the JSON below directly into the UI. Replace the fictitious `notify.mobile_app_example_phone` with your phone's Companion app action.

The notification uses the wrapper's friendly name. Every cover uses the group `ha-safe-cover`, and each wrapper has its own tag. A new notification for the patio cover replaces the previous patio notification while leaving other covers' notifications in place. [Companion app notification grouping and replacement](https://companion.home-assistant.io/docs/notifications/notifications-basic/)

**Move original cover anyway** deliberately bypasses the wrapper's command policy. It sends the original requested position to the source cover identified by `source_entity_id`. The button is offered only when the event supplies a source and an exact position. It expires after five minutes, and each notification has its own action ID. Send this action only to a device whose users should be able to override the cover limits. Reactive enforcement can still respond to the source's motion. [Companion app actionable notifications](https://companion.home-assistant.io/docs/notifications/actionable-notifications/)

```json
{
  "alias": "Notify when a protected cover is blocked",
  "mode": "parallel",
  "max": 20,
  "triggers": [
    {"trigger": "event", "event_type": "protected_cover_command_blocked"}
  ],
  "actions": [
    {
      "variables": {
        "wrapper": "{{ trigger.event.data.entity_id }}",
        "source": "{{ trigger.event.data.source_entity_id }}",
        "requested": "{{ trigger.event.data.requested_position }}",
        "override_button": "{{ 'HA_SAFE_COVER_OVERRIDE_' ~ context.id }}"
      }
    },
    {
      "variables": {
        "can_override": "{{ source is string and source.startswith('cover.') and source != wrapper and requested is number and 0 <= requested <= 100 }}"
      }
    },
    {
      "action": "notify.mobile_app_example_phone",
      "data": {
        "title": "Protected cover blocked",
        "message": "{{ state_attr(wrapper, 'friendly_name') or wrapper }} is blocked ({{ trigger.event.data.reason | replace('_', ' ') }}).",
        "data": {
          "group": "ha-safe-cover",
          "tag": "{{ 'ha-safe-cover-' ~ wrapper }}",
          "actions": "{{ [{'action': override_button, 'title': 'Move original cover anyway'}] if can_override else [] }}"
        }
      }
    },
    {"condition": "template", "value_template": "{{ can_override }}"},
    {
      "wait_for_trigger": [
        {
          "trigger": "event",
          "event_type": "mobile_app_notification_action",
          "event_data": {"action": "{{ override_button }}"}
        }
      ],
      "timeout": "00:05:00",
      "continue_on_timeout": false
    },
    {
      "action": "cover.set_cover_position",
      "target": {"entity_id": "{{ source }}"},
      "data": {"position": "{{ requested }}"}
    }
  ]
}
```
