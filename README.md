# Protected Cover

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=poessl&repository=ha-protected-cover&category=integration)

Set limits on how far a cover can open or close in Home Assistant. For example, you can keep a shutter at least 40% open while a window is tilted. Set up limits using Home Assistant's condition editor and control the new cover with the usual cover actions.

Tested with Home Assistant Core **2026.12.0**.

> [!WARNING]
> ha-protected-cover was developed with AI coding tools up to the point where i don't even look at the code anymore. It is is provided as is without any warranty.
> I make no guarantee that it will enforce your configured limits, stop your cover in time, or prevent injury or property damage.

> [!CAUTION]
> **Test it with your own cover before relying on it.** Use independent hardware safeguards wherever unexpected movement could cause harm.
> If you don't trust AI generated code interacting with your physical appliances (you shouldn't), maybe other integrations or some template covers are a better fit.

> [!NOTE]
> If you like the project, leave a GitHub star so I can call funding my slow obsolescence at the hands of lake-emptying LLMs a strategy.

## Install

- **Manual install.** Copy the repository's `custom_components/protected_cover` directory into `custom_components` in your Home Assistant configuration directory. Restart Home Assistant.
- **HACS.** Once a GitHub release is available, use the button below to open this repository in HACS, then install it. You can also add the repository URL manually as a custom repository of type **Integration**.

[![Add Protected Cover to HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=poessl&repository=ha-protected-cover&category=integration)

To roll back, back up your Home Assistant configuration, restore the previous version of the integration, and restart Home Assistant.

## Set up your cover

1. In **Settings → Devices & services → Add integration**, select **Protected Cover**. Name the protected cover and choose a registered cover that supports setting an exact position. Home Assistant creates a device with its own `cover` entity.
2. Open the Protected Cover integration page and use the cover's entry to add a restriction. Use the restriction's own menu to edit, disable, or delete it. [Open Protected Cover in Home Assistant](http://my.home-assistant.io/redirect/integration/?domain=protected_cover)
3. Use the new cover entity in your dashboards, automations, scripts, and voice controls. Remove the original cover from everyday controls where appropriate.

Use **Reconfigure** on the integration entry to change the source cover or policies and keep the same protected cover entity ID.

Commands sent to the original cover, including through other integrations, bypass these limits. Physical controls can also bypass them. How quickly the cover reports its position and stops depends on the device.

## Choose how the cover responds

| Configuration label | What it means |
| --- | --- |
| **Name** | The name you'll see for the new cover in Home Assistant. |
| **Source cover** | The original cover that reports position and receives commands. |
| **Default minimum / maximum position** | Allowed range before conditional rules. Existing covers default to 0–100%. |
| **Movement command timeout** | How long to wait for the source to respond to a positioning command, from 1 to 30 seconds. Defaults to 3 seconds. |
| **Out-of-range requests → Clamp** | Move to the nearest allowed position. With a 40–70% range, Open moves the cover to 70%. |
| **Out-of-range requests → Reject** | Decline the request. The cover may continue moving if it received an earlier command. |
| **Enforcement mode → Passive** | Check restrictions when you send a command. If a condition changes mid-move, the cover keeps going. |
| **Enforcement mode → Stop incompatible motion** | Send Stop if the current restrictions rule out a move that's pending or underway. |
| **Enforcement mode → Stop and correct position** | Apply the same Stop behavior. If the cover is stationary and outside the allowed range, it can move to the nearest allowed position on its own. |
| **Condition failure policy → Block positioning** | Block positioning when Home Assistant raises an error evaluating an enabled restriction. |
| **Condition failure policy → Activate affected restrictions** | Treat a restriction whose checker raises an error as active. Check the other restrictions as usual. |

## Set limits and conditions

Choose **Add rule**, select **Restriction** or **Permission**, and set its **Minimum position** and **Maximum position**. Existing rules are restrictions. Both limits are allowed. A position of 0% is fully closed and 100% is fully open.

Use **Conditions** to choose when the restriction applies. Every condition in the list must match. Put alternatives in an **Or** group to match any of them. Turn off **Enabled** to pause a restriction.

When multiple restrictions apply, their ranges must overlap. If they share no allowed position, the wrapper reports a **conflict** and blocks positioning. If Home Assistant raises an evaluation error, the restriction is **indeterminate** and your condition failure policy applies. You can still send Stop if the source supports it.

Stop is sent immediately. If a movement command is already in flight, Protected Cover sends one follow-up Stop after the source service call finishes and before sending a newer move. A movement timeout ends the caller's wait, and the source may still apply the command. While a source call stays pending, Protected Cover can report that it is still processing a command. The follow-up assumes that the source has applied or ordered the older command when its service call returns.

| Restriction | Condition | Allowed range |
| --- | --- | --- |
| Window | `sensor.test_window` is `open` or `tilted` | 40–100% |
| Wind | `sensor.test_wind_speed` is above 50 | 0–70% |
| Terrace | Either of the two terrace binary sensors is on | 100% only |

If the window and wind restrictions both apply, the cover can move within 40–70%. With the default **Clamp** policy, Open moves to 70%, Close moves to 40%, and a request for 55% goes through. If the terrace restriction also applies, the cover can't move because wind caps it at 70% and the terrace requires 100%.

### Combine permissions and restrictions

A permission extends the default range when its conditions match. Its interval must include the entire default range. For example, with a default of 40–60%, matching permissions for 20–60% and 40–90% allow 20–90%. A matching restriction for 30–70% then limits the result to 30–70%. Rule order has no effect, and an empty intersection blocks positioning.

Each permission independently authorizes its extension. If two conditions must both be true to permit a move, put them in the same rule. A permission whose checker raises an error withholds its extension. The failure policy for restrictions still applies. In reactive modes, losing a permission can trigger Stop or correction if the cover is outside the newly allowed range or moving toward a now-disallowed target.

### Handle unavailable inputs

Home Assistant decides whether a condition matches. After upgrading from the version with input preflight, review existing rules that relied on it. For example, a state condition matching only `open` or `tilted` stops matching when the window sensor reports `unavailable`. To keep the restriction active unless the window is confirmed closed, use a template condition such as `{{ not is_state('sensor.test_window', 'closed') }}`. This matches for `unknown`, `unavailable`, and a missing entity as well.

For a permission, use a positive check such as `{{ is_state('sensor.test_window', 'closed') }}` to widen a conservative default only when the sensor confirms it is safe.

Home Assistant notifies Protected Cover of condition changes where the checker supports subscriptions. Conditions that need polling share a one-second timer across all protected covers. A change that only polling can detect may wait until the next tick, and Stop or correction also depends on dispatch time. If you need event-driven updates for an entity-based template, create a Home Assistant Template Binary Sensor and use it in a state condition.

At a partial position, **Toggle** reverses the last reported direction. While the cover is moving, **Toggle** sends Stop if supported.

Before enabling either Stop mode, check that your cover reports motion reliably and stops on command. Automatic correction needs a known position and working condition inputs. If you send Stop, correction pauses until you request another move or the active policy changes. [Condition support matrix](development/compatibility.md#condition-support)

## Check why a cover is blocked

Inspect the wrapper's attributes in Home Assistant to see which restrictions are active and how your last command was handled.

| State attribute | Meaning |
| --- | --- |
| `protection_version` | Version of these attributes |
| `min_position`, `max_position` | Current allowed limits. If the minimum is higher than the maximum, there is no allowed position. |
| `protection_status` | `ready`, `outside_range`, `conflicted`, `indeterminate`, `configuration_pending`, `enforcement_degraded`, or `source_unavailable` |
| `position_blocked` | Whether the wrapper currently blocks positioning requests |
| `active_restrictions` | Names of the restrictions that currently apply |
| `active_permissions` | Names of the permissions that currently apply |
| `indeterminate_restrictions` | Number of restrictions that couldn't be checked |
| `last_action` | The wrapper's latest decision or the reason it sent a command. Check the source cover for actual position and motion. |

Use the integration entry menu to download redacted diagnostics. If the wrapper becomes unavailable because the source lost position control, you can still send Stop directly to the source if it supports Stop.

Condition evaluation failures are logged at warning level with the restriction name, ID, and cause. Checker exceptions include a traceback. An unchanged failure is logged once until recovery or a different failure. Recovery is logged at info level. Restriction validation, configuration activation, and source command failures also include tracebacks.

For debug logs, enable debug logging from the Protected Cover integration menu, or configure:

```yaml
logger:
  logs:
    custom_components.protected_cover: debug
```

Restart Home Assistant after changing YAML. Debug logs show rule outcome changes, tracked dependencies, and source commands with their target and reason. Logs may contain entity IDs, restriction names, and invalid input values; downloaded diagnostics remain redacted.

## Developer guide

### How it works

The code lives in `custom_components/protected_cover`. The config flow creates a wrapper per source and stores each rule as a Home Assistant subentry. The wrapper receives ordinary cover actions and mirrors the source's feedback. The runtime evaluates conditions, widens the default range with permissions, applies restrictions, and serializes dispatches to the source. It also handles reactive Stop and correction. The backend policy lives in `protection.py`, native checker setup in `conditions.py`, and the blocked-command event in `cover.py`.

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
3. Before tagging, regenerate `CHANGELOG.md` from the release branch. Replace `v0.1.0` with the version tag that matches the manifest. Review the diff and commit the generated file with a subject such as `chore(release): update changelog for v0.1.0`.

   ```sh
   uvx --from git-cliff git-cliff --config cliff.toml --use-branch-tags --tag v0.1.0 --output CHANGELOG.md
   ```

4. When ready to publish, create and push the stable tag on the release commit that includes the updated changelog. The **Build and publish HACS release** workflow packages the integration as `protected-cover.zip` and publishes it as a GitHub Release with notes for that tag. HACS uses that asset and shows the release notes to users. [HACS integration packaging](https://www.hacs.dev/docs/publish/integration/)

GitHub does not start the separate **HACS validation** workflow when the release was published with the workflow token. That workflow is available through **Run workflow** in the Actions tab. [GitHub workflow token behavior](https://docs.github.com/en/actions/how-tos/writing-workflows/choosing-when-your-workflow-runs/triggering-a-workflow#triggering-a-workflow-from-a-workflow)

### Run the local simulator

```sh
docker compose config -q
docker compose up -d
docker compose logs -f homeassistant
```

Open the local test instance and finish onboarding. In **Settings → Devices & services → Add integration**, add **Protected Cover fixture**. Home Assistant creates the simulated covers and controls. Then add **Protected Cover** from the same menu and select **Fixture Delayed**. [Local test instance](http://127.0.0.1:8123)

The browser suite creates a **Protected Cover demo** dashboard in Home Assistant's UI-managed storage. To set up the demo manually, add an Entities card in the dashboard editor with the wrapper, **Fixture Window**, **Fixture Wind**, **Fixture Wind offline**, both **Fixture Terrace** switches, **Fixture Feedback**, **Fixture Start**, **Fixture Report delay**, and **Fixture reset**. Use **Fixture Start** and **Fixture reset** to restore a known position. The delayed cover reports five-point travel increments and stops progression on Stop. The instant cover and no-Stop cover have independent state. Listen for `cover_fixture_command` in Developer Tools to see source dispatches.

All Home Assistant setup uses native UI forms. Compose mounts the integration and fixture and starts Home Assistant with a writable data directory. Home Assistant generates its own default startup files on first boot.

To run the example, configure the three restrictions from the table. Set the window to tilted and wind to 60, then exercise Open, Close and target 55. Turn the terrace sensor on to create a conflict. Clear the terrace conflict, mark the window unavailable to see the window restriction stop matching, then recover it. To test reactivity, start with window closed and wind below 50. Close the delayed cover and change the window to open while the cover is closing below 40. Compare passive operation, reactive Stop and corrective recovery to 40. Restart with `docker compose restart homeassistant` and verify the same wrapper and rule entries remain.

Run the Python suite with `uv run --locked pytest --cov`. For the browser smoke, install Chromium with `uv run --locked playwright install chromium` and run `uv run --locked python development/browser/smoke.py` against a fresh disposable Compose instance. Failures save a trace under `test-results/`. To test in parallel with a local instance, set `COMPOSE_PROJECT_NAME`, `HA_PORT`, `HA_CONFIG_DIR`, and `HA_URL` to an isolated project, port, writable host directory, and matching URL. To reset the default instance, run `docker compose down`, move `work/ha-config` to a backup location, and start Compose again.

## Notifications for blocked commands

When you operate a protected cover in Home Assistant's UI, a clamped move shows
a temporary toast with the requested position, permitted position, and active
restrictions. The toast appears in the visible browser tab that sent the cover
action. Rejected requests use Home Assistant's existing error feedback. Reload
open browser tabs after installing or updating the integration to load the toast
module.

To get a notification when the wrapper blocks a move, add an **Event** trigger for
`protected_cover_command_blocked` in the automation editor. To watch just one
cover, set `entity_id` in the trigger's event data to that wrapper's entity ID.
Then add a **Create persistent notification** action or your phone's
notification action.

The wrapper sends one `protected_cover_command_blocked` event per clamped or rejected request, including repeated attempts. Clamped requests use `reason: clamped` and include the permitted target in `applied_position`. Rejected and failed requests have `applied_position: null`. Use `entity_id`
for the wrapper, `source_entity_id` for the original cover (null if it can't
be found), and `reason` to explain why the move was blocked. A rejected
Close, for example, has `action: close_cover`, `requested_position: 0`,
and `reason: rejected`. The requested position is included when known.
Failures sending commands to the source and failed Stop requests also emit this event. Requests must reach the protected entity for it to emit an event.

### Example with a phone notification and an explicit bypass

Create an automation under **Settings → Automations & scenes**. Choose **Edit in YAML** from the three-dot menu, paste the example, and replace `notify.mobile_app_example_phone` with your phone's Companion app action.

The notification shows the cover's friendly name. Each cover has its own tag in the `protected-cover` group, so a new alert replaces the previous alert for that cover. [Companion app notification grouping and replacement](https://companion.home-assistant.io/docs/notifications/notifications-basic/)

Only send this automation's notification to people who should be able to override the limits. **Move original cover anyway** sends the requested position directly to the original cover. The button appears only when the event includes a source cover and an exact position. Each alert has its own action ID, and the override expires after five minutes. If a Stop mode is enabled, it can still respond to the resulting motion. [Companion app actionable notifications](https://companion.home-assistant.io/docs/notifications/actionable-notifications/)

```yaml
alias: Notify when a protected cover is blocked
mode: parallel
max: 20
triggers:
  - trigger: event
    event_type: protected_cover_command_blocked
actions:
  - variables:
      wrapper: "{{ trigger.event.data.entity_id }}"
      source: "{{ trigger.event.data.source_entity_id }}"
      requested: "{{ trigger.event.data.requested_position }}"
      override_button: "{{ 'PROTECTED_COVER_OVERRIDE_' ~ context.id }}"
  - variables:
      can_override: >-
        {{ source is string and source.startswith('cover.') and source != wrapper
        and requested is number and 0 <= requested <= 100 }}
  - action: notify.mobile_app_example_phone
    data:
      title: Protected cover blocked
      message: >-
        {{ state_attr(wrapper, 'friendly_name') or wrapper }} is blocked
        ({{ trigger.event.data.reason | replace('_', ' ') }}).
      data:
        group: protected-cover
        tag: "{{ 'protected-cover-' ~ wrapper }}"
        actions: >-
          {{ [{'action': override_button, 'title': 'Move original cover anyway'}]
          if can_override else [] }}
  - condition: template
    value_template: "{{ can_override }}"
  - wait_for_trigger:
      - trigger: event
        event_type: mobile_app_notification_action
        event_data:
          action: "{{ override_button }}"
    timeout: "00:30:00"
    continue_on_timeout: false
  - action: cover.set_cover_position
    target:
      entity_id: "{{ source }}"
    data:
      position: "{{ requested }}"
```
