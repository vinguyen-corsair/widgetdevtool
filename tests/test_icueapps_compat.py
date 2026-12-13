r"""iCUE Apps compatibility: the legacy.analyze rules for non-ASCII in <head> comments and inline <head> XML, the comment fix in the build
copy, the read-only iCUE Apps check of the iCUE tab, Scan Packages (package_scan.py, scan_dialog.py) and Convert for iCUE Apps.

Fixtures are written into temporary folders; packages are zipped there during the test. The real icuewidget CLI is used only by
RealConvertTests (skipped when it is not installed); everything else mocks it.
Run: .venv\Scripts\python.exe -m unittest discover -s tests -p test_icueapps_compat.py
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: E402,F401  (before QApplication)
from PySide6.QtWidgets import QApplication  # noqa: E402

from test_packager import make_compliant_widget  # noqa: E402
from test_runtime_bridge import PageTestCase  # noqa: E402
from widgetdevtool import legacy, package_scan, packager, scan_dialog  # noqa: E402
from widgetdevtool.main_window import SHOW_ICUEAPPS_BUILD  # noqa: E402
from widgetdevtool.packager import TARGET_ICUEAPPS  # noqa: E402
from widgetdevtool.scan_dialog import ScanDialog, convert_package  # noqa: E402

DOODLE_MANIFEST = {"id": "com.test.doodle-pad", "name": "Doodle pad", "description": "A drawing widget", "version": "1.0.0",
                   "author": "CORSAIR", "preview_icon": "resources/doodlepad.svg", "min_framework_version": "1.0.1",
                   "translation": "translation.json", "os": [{"platform": "windows"}],
                   "supported_devices": [{"type": "dashboard_lcd", "features": ["sensor-screen"]}], "interactive": True}
DOODLE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>TITLE</title>
  <link rel="icon" type="image/svg+xml" href="resources/doodlepad.svg">

  <!-- Xeneon Edge only, touch required -->
  <meta name="x-icue-property" content="color1" data-label="tr('Color 1')" data-type="color" data-default="'#785aff'">

  <!-- MediaViewer \u2014 inlined to avoid iCUE file:// script-loading restrictions -->
  <style>
.scale-container { transform-origin: top left; }
  </style>
  <script>
SCRIPT
  </script>
  <script id="x-icue-groups" type="application/json">
  [ { "title": "tr('Doodle Pad')", "properties": ["color1"] } ]
  </script>
  <link rel="stylesheet" type="text/css" href="styles/DoodlePad.css">
</head>
<body>
  <canvas id="pad"></canvas>
  <script>icueEvents = { onICUEInitialized: function () {} }; if (1 < 2) { document.title; }</script>
</body>
</html>
"""
CLEAN_SCRIPT = "class MediaViewer { constructor(options = {}) { this.container = options.container || null; } }"
DOODLE_TITLE = "tr('Doodle pad')"
SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><rect width="16" height="16"/></svg>'


def doodle_files(title: str = DOODLE_TITLE, script: str = CLEAN_SCRIPT) -> dict[str, str]:
    """A widget shaped like Doodle Pad 1.0.0: no min_app_version, open void elements in <head>, an em dash in a <head> comment, a clean
    inline <style>/<script> and the x-icue-groups script in <head>."""
    return {"manifest.json": json.dumps(DOODLE_MANIFEST, indent=2), "index.html": DOODLE_HTML.replace("TITLE", title).replace("SCRIPT", script),
            "resources/doodlepad.svg": SVG, "styles/DoodlePad.css": "#pad { width: 100%; }",
            "translation.json": json.dumps({"en": {"translation": {"Doodle pad": "Doodle pad"}}})}


def write_files(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(text.encode("utf-8"))
    return root


def zip_files(path: Path, files: dict[str, str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, text in files.items():
            zf.writestr(rel, text.encode("utf-8"))
    return path


def zip_folder(path: Path, folder: Path) -> Path:
    return zip_files(path, {p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8") for p in folder.rglob("*") if p.is_file()})


def tree_bytes(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def temp_dirs(prefix: str) -> set[str]:
    return {p.name for p in Path(tempfile.gettempdir()).glob(f"{prefix}*")}


def by_rule(issues: list[legacy.Issue]) -> dict[str, list[legacy.Issue]]:
    out: dict[str, list[legacy.Issue]] = {}
    for issue in issues:
        out.setdefault(issue.rule, []).append(issue)
    return out


class TempCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="wdt apps ü ")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)


class AnalyzeTests(TempCase):
    def test_doodle_pad_shape_has_three_fixable_issues(self) -> None:
        issues = by_rule(legacy.analyze(write_files(self.tmp / "doodle", doodle_files())))
        self.assertEqual(set(issues), {"min_app_version", "void-elements", "non-ascii-head"})
        self.assertTrue(all(i.fixable for group in issues.values() for i in group))
        self.assertEqual(len(issues["non-ascii-head"]), 1)
        self.assertEqual(issues["non-ascii-head"][0].lines, [12])
        self.assertEqual(issues["void-elements"][0].lines, [7, 10, 22])
        self.assertNotIn("head-inline-xml", issues)  # its head script is clean; x-icue-groups is skipped

    def test_non_ascii_in_the_title_is_not_fixable(self) -> None:
        issues = by_rule(legacy.analyze(write_files(self.tmp / "t", doodle_files(title="tr('Doodle \u2014 pad')"))))
        self.assertEqual(sorted((i.fixable, i.lines) for i in issues["non-ascii-head"]), [(False, [6]), (True, [12])])

    def test_non_ascii_in_an_attribute_or_inline_script_is_not_fixable(self) -> None:
        for name, files in (("attribute", doodle_files()), ("script", doodle_files(script="var s = 'caf\u00e9';"))):
            with self.subTest(name):
                if name == "attribute":
                    files["index.html"] = files["index.html"].replace('content="width=device-width', 'content="w\u00eddth=device-width')
                issues = by_rule(legacy.analyze(write_files(self.tmp / name, files)))
                self.assertEqual([i.fixable for i in issues["non-ascii-head"]], [True, False])

    def test_head_inline_xml_fires_only_for_unsafe_content(self) -> None:
        cases = {"less than": ("if (a < b) {}", True), "ampersand": ("x = a && b;", True), "double dash": ("i--;", True),
                 "clean": (CLEAN_SCRIPT, False)}
        for name, (script, fires) in cases.items():
            with self.subTest(name):
                issues = by_rule(legacy.analyze(write_files(self.tmp / name.replace(" ", "_"), doodle_files(script=script))))
                self.assertEqual("head-inline-xml" in issues, fires)
                if fires:
                    self.assertFalse(issues["head-inline-xml"][0].fixable)
                    self.assertEqual(issues["head-inline-xml"][0].lines, [16])

    def test_head_inline_xml_skips_x_icue_groups(self) -> None:
        files = doodle_files()
        files["index.html"] = files["index.html"].replace('"properties": ["color1"]', '"properties": ["color1"], "note": "a < b && c"')
        self.assertNotIn("head-inline-xml", by_rule(legacy.analyze(write_files(self.tmp / "g", files))))

    def test_status_text_and_format(self) -> None:
        self.assertEqual(legacy.format_issue(legacy.Issue("void-elements", True, "2 open", [7, 10])), "fixed by build: 2 open (lines 7, 10)")
        self.assertEqual(legacy.format_issue(legacy.Issue("title", False, "no title")), "must fix in source: no title")


class CommentFixTests(TempCase):
    def test_comment_characters_become_ascii_and_nothing_else_changes(self) -> None:
        html = ("<!DOCTYPE html><html><head><title>t</title>\n<!-- a \u2014 b \u2013 c \u201cq\u201d \u2018s\u2019 \u00e9t\u00e9 \u2026 -->\n"
                "<style>p::after { content: '\u2014'; }</style>\n</head><body><!-- body \u2014 kept --></body></html>")
        fixed, count = legacy.ascii_head_comments(html)
        self.assertEqual(count, 9)
        self.assertIn("<!-- a - b - c \"q\" 's' t ... -->", fixed)
        self.assertIn("content: '\u2014'", fixed)  # inline style: unchanged
        self.assertTrue(fixed.endswith("<!-- body \u2014 kept --></body></html>"))  # after </head>: unchanged
        self.assertEqual(legacy.ascii_head_comments(fixed), (fixed, 0))

    def test_the_fix_never_makes_an_invalid_xml_comment(self) -> None:
        for body in (" a \u2014\u2014 b ", " end \u2014", " x -\u2014 y ", " -\u00e9- ", "\u2014"):
            with self.subTest(body=body):
                fixed, _ = legacy.ascii_head_comments(f"<html><head><title>t</title><!--{body}--></head></html>")
                new = fixed.split("<!--", 1)[1].rsplit("-->", 1)[0]
                self.assertNotIn("--", new)
                self.assertFalse(new.endswith("-"))
                self.assertTrue(new.isascii())

    def test_stage_with_legacy_compatibility_leaves_no_non_ascii_in_head_and_never_writes_the_source(self) -> None:
        root = write_files(self.tmp / "src" / "doodle", doodle_files())
        before = tree_bytes(root)
        staging = legacy.stage(root, "5.47", self_close=True)
        try:
            html = (staging.root / "index.html").read_text(encoding="utf-8")
            self.assertTrue(html[:html.index("</head>")].isascii())
            self.assertIn("<!-- MediaViewer - inlined", html)
            self.assertIn("replaced 1 non-ASCII character(s)", " ".join(c.description for c in staging.changes))
            self.assertEqual([c.file for c in staging.changes], ["manifest.json", "index.html", "index.html"])
            self.assertIn("+  <!-- MediaViewer - inlined", staging.diff)
            self.assertEqual(staging.changed_files, ["index.html", "manifest.json"])
            self.assertEqual(legacy.analyze(staging.root), [])
        finally:
            staging.cleanup()
        self.assertEqual(tree_bytes(root), before)

    def test_stage_without_legacy_compatibility_keeps_the_comment(self) -> None:
        root = write_files(self.tmp / "src2" / "doodle", doodle_files())
        staging = legacy.stage(root, "5.47", self_close=False)
        try:
            self.assertEqual((staging.root / "index.html").read_bytes(), (root / "index.html").read_bytes())
        finally:
            staging.cleanup()


class IcueTabCheckTests(PageTestCase):
    def panel(self):
        return self.window.icue_info_panel

    def row_texts(self) -> list[str]:
        layout = self.panel().apps_rows
        return [layout.itemAt(i).widget().text() for i in range(layout.count())]

    def test_the_check_is_shown_while_the_icue_apps_build_is_hidden(self) -> None:
        self.assertFalse(SHOW_ICUEAPPS_BUILD)
        self.load(make_compliant_widget(Path(self._tmp.name) / "clean" / "w"))
        self.assertTrue(self.panel().apps_box.isVisibleTo(self.panel()))
        self.assertIn("no known issue", self.panel().apps_status.text())
        self.assertEqual(self.row_texts(), [])

    def test_the_doodle_pad_shape_lists_three_issues_fixed_by_build(self) -> None:
        root = write_files(Path(self._tmp.name) / "doodle" / "w", doodle_files())
        before = tree_bytes(root)
        self.load(root)
        rows = self.row_texts()
        self.assertEqual(len(rows), 3)
        self.assertTrue(all("fixed by build" in r for r in rows), rows)
        self.assertIn("lines 7, 10, 22", " ".join(rows))
        self.assertIn("all fixed by build", self.panel().apps_status.text())
        self.assertEqual(tree_bytes(root), before)  # only read

    def test_a_title_with_non_ascii_must_be_fixed_in_source(self) -> None:
        self.load(write_files(Path(self._tmp.name) / "t" / "w", doodle_files(title="tr('Doodle \u2014 pad')")))
        self.assertTrue(any(r.startswith("\u2716  must fix in source") and "line 6" in r for r in self.row_texts()), self.row_texts())

    def test_a_package_opened_with_open_package_is_checked(self) -> None:
        widgets = Path(self._tmp.name) / "WidgetsXE"
        widgets.mkdir()
        make_compliant_widget(widgets / "Other" / "widget" / "other")
        self.window.set_widgets_folder(widgets)
        package = zip_files(Path(self._tmp.name) / "Downloads" / "Doodle Pad-1.icuewidget", doodle_files())
        target = self.window.open_package(package, ask=False)
        self.assertIsNotNone(target)
        self.assertTrue(self.wait(lambda: self.window.state.name == "LOADED"))
        self.assertIs(self.window.inspector.currentWidget(), self.panel())
        rows = self.row_texts()
        self.assertEqual(len(rows), 3)
        self.assertTrue(all("fixed by build" in r for r in rows), rows)


class ScanFixture(TempCase):
    def setUp(self) -> None:
        super().setUp()
        self.folder = self.tmp / "Downloads ü"
        self.packages = {
            "a-clean.icuewidget": zip_folder(self.folder / "a-clean.icuewidget", make_compliant_widget(self.tmp / "clean" / "w")),
            "b-Doodle Pad-1.icuewidget": zip_files(self.folder / "b-Doodle Pad-1.icuewidget", doodle_files()),
            "c-blocked.icuewidget": zip_files(self.folder / "c-blocked.icuewidget", doodle_files(title="tr('Doodle \u2014 pad')")),
            "d-broken.icuewidget": self.folder / "d-broken.icuewidget",
        }
        self.packages["d-broken.icuewidget"].write_text("not a zip", encoding="utf-8")
        old = time.time() - 3600
        for path in self.packages.values():
            os.utime(path, (old, old))
        self.stats = {name: (p.read_bytes(), p.stat().st_mtime_ns) for name, p in self.packages.items()}
        self.scans = temp_dirs(package_scan.SCAN_PREFIX)
        self.converts = temp_dirs(scan_dialog.CONVERT_PREFIX)

    def assert_packages_untouched(self) -> None:
        self.assertEqual({name: (p.read_bytes(), p.stat().st_mtime_ns) for name, p in self.packages.items()}, self.stats)
        self.assertEqual(temp_dirs(package_scan.SCAN_PREFIX), self.scans)
        self.assertEqual(temp_dirs(scan_dialog.CONVERT_PREFIX), self.converts)


class ScanFolderTests(ScanFixture):
    def test_statuses_of_the_four_packages(self) -> None:
        results = package_scan.scan_folder(self.folder)
        self.assertEqual([r.path.name for r in results], sorted(self.packages))
        self.assertEqual([r.status for r in results], ["ok", "fixable", "blocked", "unreadable"])
        doodle = results[1]
        self.assertEqual((doodle.type_id, doodle.name, doodle.version, doodle.author), ("com.test.doodle-pad", "Doodle pad", "1.0.0", "CORSAIR"))
        self.assertEqual([i.rule for i in doodle.issues], ["min_app_version", "void-elements", "non-ascii-head"])
        self.assertIn("ZIP", results[3].error)
        self.assert_packages_untouched()

    def test_subfolders_only_when_asked(self) -> None:
        zip_files(self.folder / "sub" / "e-nested.icuewidget", doodle_files())
        self.assertEqual(len(package_scan.scan_folder(self.folder)), 4)
        self.assertEqual([r.path.name for r in package_scan.scan_folder(self.folder, recursive=True)][-1], "e-nested.icuewidget")

    def test_markdown_has_one_row_per_package_and_the_totals(self) -> None:
        results = package_scan.scan_folder(self.folder)
        text = package_scan.to_markdown(results)
        lines = text.strip().splitlines()
        self.assertEqual(lines[0], "| File | Name | Version | Author | Status | Issues |")
        rows = [line for line in lines[2:] if line.startswith("| ")]
        self.assertEqual(len(rows), 4)
        self.assertIn("| b-Doodle Pad-1.icuewidget | Doodle pad | 1.0.0 | CORSAIR | fixable | min_app_version, void-elements (7, 10, 22), "
                      "non-ascii-head (12) |", rows)
        self.assertEqual(lines[-1], "4 packages: 1 ok, 1 fixable, 1 blocked, 1 unreadable")
        self.assertEqual(package_scan.totals(results[:3]), "3 packages: 1 ok, 1 fixable, 1 blocked")


def fake_build(cli, source, output_dir, manifest, **kwargs):
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    package = output / "doodle-pad-1.0.0-icueapps.icuewidget"
    with zipfile.ZipFile(package, "w") as zf:
        zf.writestr("manifest.json", json.dumps(dict(manifest, min_app_version=kwargs.get("min_app_version"))))
    return packager.BuildResult(True, "success", f"Package created: {package}", package, target=kwargs.get("target", ""),
                                changes=[legacy.Change("index.html", "self-closed 3 void element(s)")])


FAKE_CLI = packager.CliInfo(["icuewidget"], "icuewidget", "0.5.2", "--output")


class ScanDialogTests(ScanFixture):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def make_dialog(self) -> ScanDialog:
        opened: list = []
        dialog = ScanDialog(settings=QSettings(str(self.tmp / "s.ini"), QSettings.Format.IniFormat), open_package=opened.append)
        dialog.opened = opened
        self.addCleanup(dialog.close)
        dialog.folder_edit.setText(str(self.folder))
        return dialog

    def wait(self, done: list, seconds: float = 30) -> None:
        end = time.monotonic() + seconds
        while not done and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.02)
        self.assertTrue(done, "timed out")

    def scan(self, dialog: ScanDialog) -> list:
        done: list = []
        dialog.scanFinished.connect(done.append)
        self.assertTrue(dialog.start_scan())
        self.wait(done)
        return done[0]

    def test_defaults_scan_rows_colors_and_copy_report(self) -> None:
        fresh = ScanDialog(settings=QSettings(str(self.tmp / "fresh.ini"), QSettings.Format.IniFormat))
        self.addCleanup(fresh.close)
        self.assertEqual(Path(fresh.folder_edit.text()), scan_dialog.default_scan_folder())
        dialog = self.make_dialog()
        results = self.scan(dialog)
        self.assertEqual(dialog.table.rowCount(), 4)
        self.assertEqual([dialog.table.item(r, 4).text() for r in range(4)], ["ok", "fixable", "blocked", "unreadable"])
        self.assertEqual(dialog.table.item(2, 4).foreground().color().name(), "#ff6b61")
        self.assertEqual(dialog.table.item(1, 4).foreground().color().name(), "#6aa9ff")
        self.assertIn("4 packages", dialog.progress_label.text())
        text = dialog.copy_report()
        self.assertEqual(QGuiApplication.clipboard().text(), package_scan.to_markdown(results))
        self.assertEqual(text, package_scan.to_markdown(results))
        dialog.table.selectRow(1)
        self.assertIn("fixed by build: manifest.min_app_version", dialog.details.toPlainText())
        self.assertEqual(QSettings(str(self.tmp / "s.ini"), QSettings.Format.IniFormat).value(scan_dialog.FOLDER_KEY), str(self.folder))
        self.assert_packages_untouched()

    def test_choose_packages_scans_only_the_picked_files_and_choose_folder_scans_all(self) -> None:
        dialog = self.make_dialog()
        dialog.folder_edit.setText(str(self.tmp))
        picked = sorted(self.folder.glob("*.icuewidget"))[1]
        done: list = []
        dialog.scanFinished.connect(done.append)
        self.assertTrue(dialog.choose_files([str(picked)]))
        self.wait(done)
        self.assertEqual([r.path for r in done[0]], [picked])
        self.assertEqual(Path(dialog.folder_edit.text()), self.folder)
        done.clear()
        self.assertTrue(dialog.start_scan())  # Scan Again: the same picked file
        self.wait(done)
        self.assertEqual(len(done[0]), 1)
        done.clear()
        self.assertTrue(dialog.browse(str(self.folder)))  # Choose Folder: every package again
        self.wait(done)
        self.assertEqual(dialog.table.rowCount(), 4)
        self.assertFalse(dialog.choose_files([]))
        self.assert_packages_untouched()

    def test_convert_is_enabled_only_for_ok_and_fixable_rows(self) -> None:
        dialog = self.make_dialog()
        self.scan(dialog)
        enabled = []
        for row in range(4):
            dialog.table.selectRow(row)
            enabled.append(dialog.convert_button.isEnabled())
        self.assertEqual(enabled, [True, True, False, False])
        dialog.table.selectRow(3)
        self.assertFalse(dialog.open_tool_button.isEnabled())
        dialog.table.selectRow(1)
        dialog.open_in_tool()
        self.assertEqual(dialog.opened, [self.packages["b-Doodle Pad-1.icuewidget"]])

    def test_convert_with_a_mocked_cli(self) -> None:
        dialog = self.make_dialog()
        self.scan(dialog)
        dialog.table.selectRow(1)
        out = self.tmp / "out ü"
        done: list = []
        dialog.convertFinished.connect(done.append)
        with mock.patch.object(packager, "find_cli", return_value=FAKE_CLI), mock.patch.object(packager, "probe_cli", side_effect=lambda c: c), \
                mock.patch.object(packager, "build", side_effect=fake_build) as build:
            self.assertTrue(dialog.convert(output_dir=out, min_app_version="5.47", overwrite=False))
            self.wait(done)
        result = done[0]
        self.assertTrue(result.ok, result.log())
        args, kwargs = build.call_args
        self.assertEqual((kwargs["target"], kwargs["legacy_mode"], kwargs["min_app_version"]), (TARGET_ICUEAPPS, True, "5.47"))
        self.assertTrue(Path(args[1]).name and scan_dialog.CONVERT_PREFIX in str(args[1]))  # built from the temporary extraction
        self.assertEqual(result.output, out / "b-Doodle Pad-1-icueapps.icuewidget")
        self.assertTrue(result.output.is_file())
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["b-Doodle Pad-1-icueapps.icuewidget"])
        self.assertTrue(dialog.open_output_button.isVisibleTo(dialog))
        self.assertIn("self-closed 3 void element(s)", dialog.log.toPlainText())
        self.assertIn(str(result.output), dialog.log.toPlainText())
        self.assert_packages_untouched()

    def test_missing_cli_shows_the_install_hint(self) -> None:
        dialog = self.make_dialog()
        self.scan(dialog)
        dialog.table.selectRow(0)
        with mock.patch.object(packager, "find_cli", return_value=None), mock.patch.object(packager, "build") as build:
            self.assertFalse(dialog.convert(output_dir=self.tmp / "out", overwrite=False))
        build.assert_not_called()
        self.assertEqual(dialog.log.toPlainText(), packager.INSTALL_HINT)

    def test_existing_output_is_not_overwritten_without_consent_and_temp_is_removed_on_failure(self) -> None:
        out = self.tmp / "out"
        out.mkdir()
        existing = out / "b-Doodle Pad-1-icueapps.icuewidget"
        existing.write_bytes(b"old")
        package = self.packages["b-Doodle Pad-1.icuewidget"]
        with mock.patch.object(packager, "build", side_effect=fake_build) as build:
            refused = convert_package(package, out, FAKE_CLI, "5.47", overwrite=False)
        self.assertFalse(refused.ok)
        build.assert_not_called()
        self.assertEqual(existing.read_bytes(), b"old")
        failed_build = packager.BuildResult(False, "failed", "Validation failed", steps=[packager.StepResult(
            "validate", ["icuewidget", "validate"], 1, "", "Error: something the CLI said", 0.1)])
        with mock.patch.object(packager, "build", return_value=failed_build):
            failed = convert_package(package, out, FAKE_CLI, "5.47", overwrite=True)
        self.assertFalse(failed.ok)
        self.assertIn("Error: something the CLI said", failed.log())
        self.assertEqual(existing.read_bytes(), b"old")
        self.assert_packages_untouched()


class MainWindowScanTests(PageTestCase):
    def test_scan_packages_button_is_in_the_top_bar_and_opens_the_dialog(self) -> None:
        w = self.window
        self.assertIs(w.scan_packages_button.parentWidget(), w.top_bar)
        self.assertFalse(w.scan_packages_button.icon().isNull())
        self.assertIn("Ctrl+Shift+K", w.scan_packages_button.toolTip())
        self.assertIn(w.scan_packages_button, w._top_texts)
        dialog = w.open_scan_dialog(settings=QSettings(str(Path(self._tmp.name) / "s.ini"), QSettings.Format.IniFormat))
        self.addCleanup(dialog.close)
        self.assertIsInstance(dialog, ScanDialog)
        self.assertEqual(dialog.open_package, w.open_package)
        self.assertFalse(SHOW_ICUEAPPS_BUILD)


REAL_CLI = packager.find_cli()


@unittest.skipUnless(REAL_CLI, "the real icuewidget CLI is not installed")
class RealConvertTests(TempCase):
    def test_the_converted_doodle_pad_shape_passes_icuewidget_validate(self) -> None:
        cli = packager.probe_cli(packager.find_cli())
        package = zip_files(self.tmp / "dl" / "Doodle Pad-1.icuewidget", doodle_files())
        before = (package.read_bytes(), package.stat().st_mtime_ns)
        converts = temp_dirs(scan_dialog.CONVERT_PREFIX)
        result = convert_package(package, self.tmp / "out", cli, packager.DOCUMENTED_MIN_APP_VERSION)
        self.assertTrue(result.ok, result.log())
        self.assertEqual(result.output.name, "Doodle Pad-1-icueapps.icuewidget")
        self.assertIn("Widget is valid", result.build.steps[0].stdout)
        extracted = self.tmp / "check" / "doodle"
        with zipfile.ZipFile(result.output) as zf:
            zf.extractall(extracted)
        validate = packager.run(cli.command, ["validate", str(extracted)], None, 60)
        self.assertEqual(validate.exit_code, 0, validate.stderr)
        self.assertIn("Widget is valid", validate.stdout)
        self.assertEqual((package.read_bytes(), package.stat().st_mtime_ns), before)
        self.assertEqual(temp_dirs(scan_dialog.CONVERT_PREFIX), converts)


if __name__ == "__main__":
    unittest.main()
