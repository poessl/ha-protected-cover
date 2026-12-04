# Home Assistant compatibility log

## Pinned baseline

Verified in Compose with Core **2026.12.0**, bundled frontend **20261125.4** and Python **3.14.10**. The Python suite uses the Core team's `pytest-homeassistant==2026.12.0` fixture provider. The same Core package was tested on macOS with Python 3.14.2. The alternative custom-component fixture provider currently pins a different Core release.

| Finding | Evidence |
| --- | --- |
| Cover services | Verified with the pinned fixture provider. Core dispatches toggle to `async_toggle`. The built-in direction history applies when stationary and a moving Stop-capable cover toggles to Stop. |
| Source rename | Verified with the registry rename API. The registry UUID remains stable and source tracking follows the new entity ID. |
| Subentry mutations | Core source routes add, edit and delete through the same save/notify function. Verified through add/reconfigure flows and native deletion in the integration suite. One scoped update listener swaps the policy in place. |
| Checker lifecycle | The pinned API is `condition.async_from_config`, following native async validation. It returns a checker with synchronous `async_check` and `async_unload` callbacks. |
| Unavailable wrappers | Core filters unavailable entities out of standard cover service dispatch. If the wrapper loses native position support but the source remains reachable with Stop, target the source directly for Stop. |
| Card asset delivery | Deferred with the dashboard card. |
| HACS clean install and upgrade | Repository layout is provided. Live HACS installation and upgrade require a remotely accessible repository and a published release. |

## Condition support

| Condition | Editing and compilation | Input health | Reactive detection |
| --- | --- | --- | --- |
| State, including multiple permitted states | Native | State, attribute and input-helper operands preflighted | State changes |
| Numeric state, including entity thresholds | Native | Finite numbers required for values and threshold entities | State changes |
| AND, OR, NOT | Native | Preflight covers enabled children, including branches that native evaluation could short-circuit | Union of child dependencies |
| State duration, templates, time, sun, device and other integration conditions | Native selector and validation where the condition is available. May be rejected if HA compilation fails or selector data cannot be stored as JSON. | Indeterminate in passive mode | Unsupported in reactive modes |

There is no polling fallback. Condition entity IDs follow native stored condition syntax. After renaming a condition input, verify its rule configuration. Source registry renames are tracked independently.

## Release verification

The UI-only fixture and protected cover are configured through Core's config-entry flows. Compose starts with an empty writable configuration directory. The browser suite uses the native graphical state selector to store and reconfigure both permitted window states, opens a stored nested OR in the graphical editor, deletes a restriction in the integration page and checks the remaining policy after a container restart. Source-command checks cover clamp, conflict, unavailable dependencies, Stop and corrective recovery.

The release check should compare the pinned minimum against the latest stable Core and run the compatibility browser suite on both when they differ. Add the final repository documentation URL to the manifest when the release destination is known. The hassfest workflow uses the GitHub repository URL during checkout validation.
