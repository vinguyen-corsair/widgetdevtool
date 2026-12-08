# Plan: support the `sensors-combobox` editor in WidgetDevTool

## Problem
In the Settings panel, every `sensors-combobox` property (Spectrum `Sensor 1..4`, Chrono `CPU Temperature Sensor`, Vigil, RigBuddy,
StreamHealthDeck...) shows a read-only box `current value: <id>` and a red line:

> Unsupported: needs the iCUE sensors provider - not implemented

## Root cause (not a widget bug)
`widgetdevtool/settings_editors.py`:
- `EDITABLE_TYPES` (line ~35) does not contain `"sensors-combobox"`.
- `UNSUPPORTED_REASONS["sensors-combobox"]` (line ~44) is that red text; `unsupported_reason()` returns it, `SettingEditor` builds
  `_build_unsupported` and `_refresh_status()` paints it with `theme.set_tone(self.status, "error")`.

The reason text is outdated. The "sensors provider" now exists: `sensor_source.py` (active source), `sensors_mock.py`
(mock catalog) and `olympus_hub.py` (live sensors). The `sensors-factory` editor already uses them
(`SettingEditor._build_sensors_factory`). Only the single-sensor combobox was never built.
The parser already handles the type (`properties.py`, `elif t == "sensors-combobox": p.default = _text_property(env, p, "data-default")`).

A blank `current value:` (e.g. Spectrum Sensor 2) is correct and is not part of this fix. The `data-default` is `''`, or
`getDefaultSensorIdBlock(...)` found no sensor of that type in the active source.

## iCUE behaviour to reproduce (source: c:\Work\reference\icue\Application, v5.55)
- `src/lib/widgets/htmlwidgetcore/src/models/EditorSettingsModels.cpp` `SensorsComboboxEditorSettingModel`:
  - `sensor()` = the STORED value when the instance contains the key, otherwise the parsed `data-default` (`parameter->sensorId`).
    This differs from the other models, which show the empty value of the type.
  - `setSensor(v)`: does nothing when `v` equals the current value; otherwise `setValue(property, v)` (a plain QString, no braces).
- `src/qml/com/corsair/cue/htmlwidgets/qml/SensorsComboboxEditorSetting.qml`: `CueComboBox`, `textRole: "name"`, `valueRole: "id"`,
  `onActivated` -> `model.sensor = valueAt(index)`. `currentIndex = indexOfValue(model.sensor)` on completion AND whenever the
  list count changes. When there is no match (`currentIndex === -1`) the box shows the text `Unavailable`. The stored value is
  never corrected.
- `src/lib/widgets/htmlwidgetcore/src/models/SensorsListModel.cpp` (list content):
  - `name` = `(deviceName + " " + sensorName).trimmed()`; `id` = sensor uuid WITHOUT braces.
  - Filter: only CONNECTED sensors; excludes sensors of a `CLinkSystemDeviceType::System` device; only value types
    Temperature, RPM and LoadPercentage.
  - Sort: internal device id, then sensor type, then sensor index.

## Implementation steps

### 1. Shared sensor-list helper (no duplication with sensors-factory)
In `settings_editors.py`, take the source-watching code out of `_build_sensors_factory`
(`_sensor_rebuild` QTimer 300 ms, `_watch_sensor_source`, `_on_sensor_source_switched`, "never rebuild under an open drop-down")
and put it in one helper that both editors use, e.g. a small `QObject` `_SensorListWatcher(editor, on_change)` or
private methods that take a callback. Keep the sensors-factory behaviour and its tests unchanged.

Add a function `combobox_sensors(source) -> list[sensor]` that applies the iCUE filter and sort:
- `sensor.connected` is True;
- `sensor.type in {"temperature", "fan", "pump", "load"}` (INFERRED mapping of the iCUE value types: Temperature ->
  `temperature`, RPM -> `fan`/`pump`, LoadPercentage -> `load`; write this in a comment as INFERRED);
- sort by `(sensor.device, sensor.type, original order)`. This only approximates iCUE (internal device id / type enum / index):
  say so in a comment.
- The "System device" exclusion cannot be simulated (neither source exposes the device type): note it as NOT simulated.

The sensors-factory editor keeps its current unfiltered list (do not change it in this task).

### 2. Make the type editable
- Add `"sensors-combobox"` to `EDITABLE_TYPES`; remove it from `UNSUPPORTED_REASONS`.
- Add `SettingEditor._build_sensors_combobox(body)`:
  - `narrow_combo(QComboBox(), 6)`; item text = `f"{sensor.device} {sensor.name}".strip()`, item data = `sensor.id`
    (no braces), tooltip = text + id.
  - `apply(present, value)`: `shown = _qt_string(value) if present else str(self.param.default or "")` (the iCUE `sensor()` rule
    above); `index = combo.findData(shown.strip("{}"))`; when `index < 0` set the index to -1 and set the placeholder to
    `Unavailable` (and put the raw id in the tooltip). Keep `self._shown_sensor = shown` for the rebuild.
  - `combo.activated` -> commit `combo.itemData(i)` only when it differs from the shown value (`setSensor` equality check).
    Use `_commit` so programmatic updates never emit.
  - Rebuild the items when the watcher fires (source switched, sensor added/removed, `stateChanged`, and also `dataChanged`,
    because `connected` can change). Debounce the rebuild and never run it under an open popup. After the rebuild, set the
    current index again from `_shown_sensor`, as `onCountChanged` does. Do NOT listen to `valueChanged`: the live source sends
    about 60 of them per second.
- Status lines (`_refresh_status`): for `sensors-combobox` add one hint line naming the source, like sensors-factory does:
  `MOCK sensors (WidgetDevTool catalog, not this PC's hardware)` / `LIVE sensors of this PC (Olympus Hub, Sensors tab)`, and
  `List filtered as iCUE: connected temperature / RPM / load sensors only.`
- `_value_warnings`: when the shown id is non-empty and not in the list, add
  `Sensor id <id> is not in the <source.label> list (unknown, disconnected or filtered type): iCUE shows "Unavailable"; value kept.`
  This is a normal hint, not the error tone.
- Update the module docstring: add the behaviour source (the 3 files above) and remove sensors-combobox from "Not simulated".

### 3. Tests (`.venv\Scripts\python.exe -m unittest discover -s tests`, all must stay green)
- `tests/test_settings_panel.py`:
  - `test_supported_and_unsupported_controls_are_told_apart` computes `set(EDITABLE_TYPES) - {"sensors-factory"}`. Either add a
    `sensors-combobox` meta to the `ALL` fixture (then also update `test_panel_is_generated_from_the_metadata`'s editor list), or
    subtract `"sensors-combobox"` too. Adding it to `ALL` is preferred.
  - New class `SensorsComboboxEditorTests(PanelTestCase)` with the mock catalog (`self.addCleanup(catalog().reset)`):
    1. the list holds the connected temperature/fan/pump/load mock sensors; `_sid(7)` (disconnected) is NOT listed;
       the text is `"<device> <name>"`;
    2. new instance with `data-default="plugins.Sensorsdataprovider.getDefaultSensorIdBlock('temperature')"` -> the current item is
       `_sid(1)`;
    3. picking another item emits exactly one commit `(key, "<id without braces>")`; picking the same item emits none;
       `set_value(...)` emits none;
    4. stored unknown id `"{deadbeef-...}"` -> index -1, placeholder `Unavailable`, warning shown, nothing committed;
    5. key missing from a restored instance -> shows the parsed default (iCUE `sensor()` rule), with the "Key not stored" hint;
    6. `catalog().set_connected(_sid(2), False)` -> after the debounce `_sid(2)` disappears from the list; stored selection kept;
    7. switching the active source (use a fake `SensorSource` subclass like `tests/test_live_sensors.py` does) rebuilds the list.
  - `RealWidgetTests.new_value`: add a `sensors-combobox` branch that picks a listed id different from the current one, so
    the generic test exercises it. Then run the real-widget tests that open sensor widgets and fix what changes, without adding
    blanket ignores.
- `tests/test_live_sensors.py`: one test that, with the live (fake) source active, the combobox lists its sensors and drops
  non-listed types (e.g. `power`, `voltage`).
- Optional end-to-end (skipUnless the folder exists): open `WidgetsXE/system-monitor/CPUGPUMonitor-Chrono`, change
  `cpuTempSensor` in the panel, assert `window.cpuTempSensor` in the page equals the new id, no reload, no new console error.

### 4. Docs
- `AI_HANDOFF.md` D3 section: add `sensors-combobox` to `EDITABLE_TYPES` and remove it from the NOT supported list. Also remove
  `sensors-factory` from that list: it is already supported and the list is stale.
- `docs/TECHNICAL_NOTES.md` line ~70: the same correction (both types), plus one line next to the sensors-factory note (~line 151)
  describing the combobox (source, filter, `Unavailable`, default shown for a missing key).

## Out of scope
- The other `Unsupported` types stay red on purpose: `media-selector`, `colors`, `search-combobox`, `accounts-list`, `app-status`,
  `stream-deck-virtual-device`. Do not touch them.
- No change to any widget in WidgetsXE and no change to `sensors_mock.py` data.

## Done when
- Spectrum / Chrono / Vigil in the dev tool show a working dropdown for every sensors-combobox property, with no red line.
- Picking a sensor updates the widget live (no reload) in mock mode and live (Olympus Hub) mode.
- The full unittest suite passes; report the command output (number of tests, failures = 0).
