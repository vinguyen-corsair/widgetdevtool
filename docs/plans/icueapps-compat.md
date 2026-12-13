# Plan: iCUE Apps compatibility check and fixes

## Why

Some packages import into iCUE 5 but not into iCUE Apps. The example is `Doodle Pad-1.icuewidget` from Elgato, id `com.corsair.widget.doodle-pad`, version 1.0.0.

iCUE Apps applies the rules of the official `icuewidget` CLI, which is 0.5.2 on this machine. iCUE 5 does not apply them.

Running `icuewidget validate` on an extracted copy and fixing one error at a time found 3 blocking errors. The CLI stops at the first error, so it reports only one per run.

| # | Error | Already handled by widgetdevtool? |
|---|-------|-----------------------------------|
| 1 | `manifest.min_app_version` is missing | Yes. The iCUE Apps build adds it to the build copy. |
| 2 | 14 void elements in `<head>` don't self-close (`<link ...>`, `<meta ...>`). iCUE parses `<head>` as XML. | Yes, but only when Legacy Compatibility is ON. |
| 3 | Non-ASCII `—` (U+2014) in `<head>`, line 14. It sits inside an HTML comment. | **No.** `legacy.analyze` reports `non-ascii-head` as NOT fixable. |

After fixing all 3, `icuewidget validate` printed "Widget is valid". It also gave 2 warnings: there is an inline `<style>` and an inline `<script>` in `<head>`. Their content currently has no `<`, `&` or `--`, so they pass today.

Two more facts:
- The iCUE Apps build is hidden with `SHOW_ICUEAPPS_BUILD = False` in `main_window.py`, so users never see these checks.
- The code and docs say "CLI 0.5.1 rules", but the installed CLI is 0.5.2.

## Goal

1. A user can see why a widget will not import into iCUE Apps, without building anything.
2. The safe fixes are applied to the build copy only. The source folder is never written.

## Tasks

### 1. Fix non-ASCII characters in `<head>` comments (`widgetdevtool/legacy.py`)
- Split the `non-ascii-head` finding in two:
  - **Inside `<!-- -->` comments:** fixable. Replace the character with ASCII in the build copy, for example `—` and `–` become `-`, and typographic quotes become `'` or `"`. Remove any other non-ASCII character inside the comment.
  - **Anywhere else** (`<title>`, attribute values, inline script or style): keep it NOT fixable and report it. Changing it would change what the widget shows or does.
- Apply the comment fix in `legacy.stage(...)` under the same Legacy Compatibility switch as the self-close fix, and list it in `staging.changes` and the diff.
- Update the module docstring: there are now three verified changes, not two.

### 2. Warn about inline `<style>`/`<script>` in `<head>` (`legacy.analyze`)
- Add an Issue with `fixable=False`, rule `head-inline-xml`. Report it only when the content of an inline style or script in `<head>` contains `<`, `&` or `--`. The exception is `<script id="x-icue-groups">`, which belongs in `<head>`.
- Doodle Pad must produce **no** issue for this rule, because its head script is clean.

### 3. Update the CLI version references
- Change "CLI 0.5.1" to "CLI 0.5.2" in `legacy.py`, `packager.py`, `package_dialog.py` and `docs/TECHNICAL_NOTES.md`. Do this only after checking that the rules above match what 0.5.2 enforces (run it on a copy, as in "Why").

### 4. Read-only "iCUE Apps check" in the iCUE tab (`main_window.py`, `_refresh_icue_info`)
- Add a small section to the iCUE tab. It runs `legacy.analyze(active.check.folder)` and lists each issue with its status: `fixed by build` or `must fix in source`, plus the line numbers.
- It must be visible even while `SHOW_ICUEAPPS_BUILD` is False. It only reads files.
- It must work for a package opened with **Open Package**, because that package is extracted into the widgets folder.

## Constraints

- Do **not** change `SHOW_ICUEAPPS_BUILD`. The owner decides when to show the iCUE Apps build again.
- Never write to the source widget folder. All fixes go to the staging copy (`%TEMP%\wdt_stage_*`).
- Don't install the CLI or any npm package.
- Don't change anything in the WidgetsXE repo, including the Doodle Pad package.
- Do work on a new branch from `main`. Don't commit or push unless asked. If you commit, add no AI attribution lines (no Co-Authored-By, no "Generated with ...").

## Tests (`tests/`, run offscreen)

Run them with:

```
set QT_QPA_PLATFORM=offscreen
.venv\Scripts\python.exe -m unittest discover -s tests
```

- `legacy.analyze` on a fixture shaped like Doodle Pad returns:
  - `min_app_version` and `void-elements` as fixable;
  - `non-ascii-head` as fixable, because the character is in a comment.
- `legacy.analyze` on a fixture with `—` inside `<title>` returns `non-ascii-head` as NOT fixable.
- With Legacy Compatibility ON, `legacy.stage` produces a copy with no non-ASCII before `</head>`. The source fixture is byte-identical before and after.
- `head-inline-xml`:
  - fires for a head `<script>` that contains `a < b`;
  - does not fire for a clean script;
  - does not fire for `x-icue-groups`.
- The iCUE tab shows the check section for a valid widget, and shows "no known issue" when there is none.
- Known baseline: 8 tests already fail on `main` (RealLibraryTests, LegacyRealWidgetAnalysisTests, RealSensorBarTests) because WidgetsXE content changed. The rest of the suite must stay green.

## Part 2: Scan packages and Convert for iCUE Apps

Do Part 2 after tasks 1 to 4 above. Its checks use the updated `legacy.analyze`.

### Why

The goal is to check many `.icuewidget` files at once, for example a batch of marketplace packages from Elgato, without opening them one by one. The owner also needs to make an iCUE Apps package from a downloaded one, such as Doodle Pad, to test the import in iCUE Apps. This must work while `SHOW_ICUEAPPS_BUILD` stays False.

### 5. Scan logic, without Qt (new module `widgetdevtool/package_scan.py`)

`scan_folder(folder, recursive=False) -> list[ScanResult]` handles every `*.icuewidget` in the folder, sorted by file name. For each package:

1. Call `package_import.read_package(path)`. If it raises `PackageError`, return a result with status `unreadable` and the error message.
2. Extract the package into a new temporary folder (`tempfile.mkdtemp(prefix="wdt_scan_")`), using the safe path checks that `package_import` already has. Strip the `prefix`.
3. Run `legacy.analyze(<extracted root>)`.
4. Delete the temporary folder in a `finally` block.

Each `ScanResult` holds:
- `path`, `type_id`, `name`, `version`, `author` (from the manifest);
- `issues`, a list of `legacy.Issue`;
- `status`:
  - `ok`: there are no issues;
  - `fixable`: every issue is fixable;
  - `blocked`: at least one issue is NOT fixable;
  - `unreadable`.

`to_markdown(results) -> str` builds one table row per package with these columns: File, Name, Version, Author, Status, and Issues. Write the issues as short rule ids, with lines where known, for example `void-elements (7, 10, 11)`. Add a totals line at the end, for example `37 packages: 5 ok, 30 fixable, 2 blocked`.

Rules:
- Never extract into the widgets folder or the source folder.
- Never change the scanned `.icuewidget` files.
- Don't run the `icuewidget` CLI during a scan. It must stay fast and work offline.

### 6. Scan Packages dialog (new `widgetdevtool/scan_dialog.py`, plus a button in `main_window.py`)

- Add a top-bar button "Scan Packages" with an icon from `icons`, next to Open Package. Use the same button helper so it gets the same shortcut and tooltip style, and include it in the top-bar width calculation (`_top_texts` and the `need +=` sum).
- The dialog has:
  - a folder row with a Browse button; QSettings remembers the last folder, and it defaults to the user's Downloads folder;
  - a "Include subfolders" checkbox;
  - a **Scan** button.
- Run the scan in a worker thread so the UI does not freeze. Show the progress as `n / total`, and add a Cancel button.
- Show the results in a table with the Markdown columns. Color the Status column with the `theme` tones: ok is green, fixable is info, blocked and unreadable are error.
- Selecting a row shows the full issue details below the table, in the same format as the iCUE tab check from task 4.
- Buttons:
  - **Copy Report** copies `to_markdown` to the clipboard.
  - **Open in Tool** calls the existing `open_package(path)` for the selected row.
  - **Convert for iCUE Apps…** is described in task 7. It is enabled only for `ok` and `fixable` rows.

### 7. Convert for iCUE Apps (in `scan_dialog.py`, reusing `packager.build`)

This makes a package that iCUE Apps can import, so the owner can test it.

1. Ask for the output folder. QSettings remembers it; the default is the folder that was scanned. Also ask for `min_app_version`, pre-filled with `packager.DOCUMENTED_MIN_APP_VERSION` (5.47). Keep an existing value from the manifest.
2. Extract the package into a temporary folder (`wdt_convert_*`).
3. Call `packager.build(cli, <extracted root>, out_dir, manifest, target=TARGET_ICUEAPPS, legacy_mode=True, min_app_version=...)`. Use the same CLI detection as `PackageDialog`. Check the real parameter names in `packager.build` before calling it. When the CLI is missing, show `packager.INSTALL_HINT` and stop.
4. Name the output `<original stem>-icueapps.icuewidget`. If the file exists, ask before you overwrite it.
5. Delete the temporary folder in a `finally` block, whether the build passes or fails.
6. Show the result:
   - on success: the CLI validate and package output, the list of changes made, the output path, and an **Open Output Folder** button;
   - on failure: the CLI error text, unchanged.

Rules:
- The original package is never modified.
- The converted file is never written next to it unless the owner picks that folder.
- `SHOW_ICUEAPPS_BUILD` stays False. This dialog is a separate entry point.

### Tests for Part 2

Run them offscreen, with fixture packages zipped in a temporary folder during the test.

- `scan_folder` on a folder with four packages:
  - one clean package gives `ok`;
  - one shaped like Doodle Pad (no `min_app_version`, an open `<link>`, `—` in a head comment) gives `fixable`;
  - one with `—` inside `<title>` gives `blocked`;
  - one file that is not a zip gives `unreadable`.
- The scanned files keep the same bytes and modification time. No `wdt_scan_*` folder is left in `%TEMP%`.
- `to_markdown` has one row per package and a correct totals line.
- The dialog opens, scans the four fixtures, fills 4 rows, and Copy Report puts the Markdown on the clipboard.
- Convert is disabled for `blocked` and `unreadable` rows.
- Convert with the CLI mocked:
  - it calls `packager.build` with `TARGET_ICUEAPPS` and `legacy_mode=True`;
  - it writes `<stem>-icueapps.icuewidget`;
  - it leaves no `wdt_convert_*` folder.
- If `icuewidget` is in PATH, run a real test, skipped when the CLI is missing: converting the Doodle-Pad-shaped fixture gives a package that passes `icuewidget validate`.

## Done when

- All new tests pass, and no test fails beyond the baseline 8.
- README "What you can do" table and `docs/TECHNICAL_NOTES.md` describe the iCUE Apps check, Scan Packages and Convert for iCUE Apps in a few lines each.
- In a final message, list:
  - what was done;
  - the test command and its result;
  - anything not done or not verified.
- Manual check by the owner, not by Droid:
  1. Use Open Package on `Doodle Pad-1.icuewidget`. The iCUE tab lists the 3 issues, all `fixed by build`.
  2. Use Scan Packages on Downloads. Doodle Pad shows as `fixable`.
  3. Run Convert for iCUE Apps. You get `Doodle Pad-1-icueapps.icuewidget`.
  4. Import it into iCUE Apps.
