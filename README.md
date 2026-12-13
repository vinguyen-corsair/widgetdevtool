# iCUE Widget Dev Tool

Preview and debug iCUE HTML widgets on your PC, without installing them in iCUE.
Edit the widget's files and the preview reloads by itself.

## Setup (once)

Needs Windows and [Python 3.13](https://www.python.org/downloads/).

```powershell
cd <the widgetdevtool folder>
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Run

```powershell
.venv\Scripts\python.exe -m widgetdevtool
```

You can also pass a widget folder or a `.icuewidget` file to open it straight away:

```powershell
.venv\Scripts\python.exe -m widgetdevtool "<path to a widget folder>"
```

The tool remembers your open widgets and settings for the next start.

## What you can do

| Button / place | What it does |
|---|---|
| **Open Widget** (Ctrl+O) | Open a widget folder (the one with `manifest.json` and `index.html`). |
| **Open Package** (Ctrl+Shift+O) | Open a downloaded `.icuewidget`: it is unpacked next to your other widgets, then opened. |
| **Scan Packages** (Ctrl+Shift+K) | Check `.icuewidget` packages for iCUE Apps without opening them. **Choose Packages…** picks one or more files (Ctrl+A in the dialog picks a whole folder, Downloads by default); the scan starts right after, and each package gets the status ok, fixable, blocked or unreadable. **Copy Report** copies a Markdown table. **Open in Tool** opens the selected package. **Convert for iCUE Apps…** builds `<name>-icueapps.icuewidget` from a temporary copy (needs the `icuewidget` CLI). The original packages are never changed. |
| **Import from iCUE** (Ctrl+I) | Copy the settings of a widget you placed in iCUE into the tool, to see what iCUE shows. Read-only: iCUE is never changed. |
| **Build Package** (Ctrl+Shift+B) | Build a `.icuewidget` file of the open widget, ready to install in iCUE 5. |
| Top of the preview | Pick the device (XENEON EDGE, pump LCD...), the widget size and the orientation. |
| **Instances** (left) | Run several copies of a widget, each with its own settings and storage. |
| **Console** (bottom) | The widget's JavaScript logs and errors. |
| **Settings** tab (right) | Change the widget's settings, as in iCUE. |
| **Personalization** tab | The device/screen colours iCUE gives a widget when its Custom Style is off. |
| **iCUE** tab | How iCUE sees the widget: id, group, thumbnails, and warnings (e.g. a missing or dark thumbnail). Also where you change the widgets folder. The **iCUE Apps check** lists what would stop iCUE Apps from importing the widget, each marked `fixed by build` or `must fix in source` with line numbers (read-only). |
| **Sensors** tab | Only for widgets that use PC sensors: invented test values, or the real sensors of this PC (needs iCUE Apps running). |

**Widgets folder**: the folder that holds all your widget folders. The tool finds it from the first widget you open; change it in the **iCUE** tab. Import from iCUE and Open Package use it.

## Good to know

- The preview is close to iCUE, not identical: some iCUE features are simulated. Always check the final widget in iCUE.
- The tool never writes into iCUE's folders or files.
- Its own data (instances, storage) is in `%LOCALAPPDATA%\WidgetDevTool`.

## For developers

- Tests: `.venv\Scripts\python.exe -m unittest discover -s tests`
- Some tests use a WidgetsXE checkout and the iCUE source. They are skipped when those folders do not exist. Set their location with `WIDGETDEVTOOL_WIDGETS_DIR` and `WIDGETDEVTOOL_ICUE_DIR` (defaults are in `widgetdevtool/paths.py`).
- How each feature works, its sources and its limits: [docs/TECHNICAL_NOTES.md](docs/TECHNICAL_NOTES.md). Development history and open points: [AI_HANDOFF.md](AI_HANDOFF.md).
