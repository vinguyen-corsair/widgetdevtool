"""Scan Packages dialog: check every `.icuewidget` of a folder for iCUE Apps (package_scan.py), copy the report, open a package in the
tool, and Convert for iCUE Apps: a package iCUE Apps can import, built from a temporary copy with the official CLI (packager.build,
target iCUE Apps, Legacy Compatibility ON). The scanned and the converted original packages are never modified.

This is an entry point of its own: it works while the iCUE Apps target of Build Package is hidden (SHOW_ICUEAPPS_BUILD = False).
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QSettings, QStandardPaths, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import legacy, package_scan, packager, theme
from .package_import import PackageError, extract_files, read_package
from .packager import TARGET_ICUEAPPS
from .ui_kit import button

FOLDER_KEY = "scan/folder"
RECURSIVE_KEY = "scan/recursive"
CONVERT_OUTPUT_KEY = "scan/convertOutputDir"
CONVERT_PREFIX = "wdt_convert_"
STATUS_COLUMN = package_scan.COLUMNS.index("Status")


def default_scan_folder() -> Path:
    downloads = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
    return Path(downloads) if downloads else Path.home() / "Downloads"


def converted_name(package: str | Path) -> str:
    """`Doodle Pad-1.icuewidget` -> `Doodle Pad-1-icueapps.icuewidget`."""
    return f"{Path(package).stem}-icueapps.icuewidget"


@dataclass
class ConvertResult:
    ok: bool
    message: str
    output: Path | None = None
    build: packager.BuildResult | None = None

    def log(self) -> str:
        if self.build is None:
            return self.message
        if not self.ok:  # the build log keeps the CLI's stdout/stderr unchanged
            return f"{self.message}\n\n{self.build.log()}"
        details = self.build.log().split("\n", 1)[1] if "\n" in self.build.log() else ""
        return f"{self.message}\nOutput: {self.output}\nThe original package was not changed.\n{details}"


def convert_package(package: str | Path, output_dir: str | Path, cli: packager.CliInfo | None, min_app_version: str | None = None,
                    overwrite: bool = False, cancel: threading.Event | None = None) -> ConvertResult:
    """Build `<output_dir>/<package stem>-icueapps.icuewidget`: extract into `%TEMP%\\wdt_convert_*`, packager.build for iCUE Apps with
    Legacy Compatibility, then move the result into place. The temporary folder is always removed; the package is only read.
    `min_app_version` is used only when the manifest has none."""
    package = Path(package)
    if cli is None:
        return ConvertResult(False, packager.INSTALL_HINT)
    try:
        info = read_package(package)
    except PackageError as exc:
        return ConvertResult(False, f"Cannot read {package.name}: {exc}")
    destination = Path(output_dir) / converted_name(package)
    temp_dir = Path(tempfile.mkdtemp(prefix=CONVERT_PREFIX))
    try:
        try:
            root = extract_files(info, temp_dir / "source" / info.base_name)
            manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8-sig"))
        except (PackageError, OSError, ValueError) as exc:
            return ConvertResult(False, f"Cannot extract {package.name}: {exc}")
        problem = packager.check_output_folder(output_dir, root)
        if problem:
            return ConvertResult(False, f"Output folder: {problem}")
        if destination.exists() and not overwrite:
            return ConvertResult(False, f"Not overwritten: {destination}")
        result = packager.build(cli, root, temp_dir / "output", manifest, target=TARGET_ICUEAPPS, legacy_mode=True,
                                min_app_version=min_app_version, cancel=cancel)
        if not result.ok or result.output is None:
            return ConvertResult(False, f"Not converted: {result.message.splitlines()[0] if result.message else result.state}", build=result)
        partial = destination.with_name(f".{destination.stem}.{uuid.uuid4().hex[:8]}.partial.icuewidget")
        try:
            shutil.copyfile(result.output, partial)
            os.replace(partial, destination)
        except OSError as exc:
            return ConvertResult(False, f"Cannot write {destination}: {exc}", build=result)
        finally:
            if partial.exists():
                partial.unlink(missing_ok=True)
        return ConvertResult(True, f"Converted: {destination}", destination, result)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


class _ScanWorker(QObject):
    progress = Signal(int, int)
    finished = Signal(list)

    def __init__(self, folder: Path, recursive: bool, cancel: threading.Event, files: list[Path] | None = None) -> None:
        super().__init__()
        self.folder, self.recursive, self.cancel, self.files = folder, recursive, cancel, files

    def work(self) -> None:
        progress = lambda done, total, _p: self.progress.emit(done, total)  # noqa: E731
        if self.files:
            results = package_scan.scan_paths(self.files, progress=progress, cancelled=self.cancel.is_set)
        else:
            results = package_scan.scan_folder(self.folder, self.recursive, progress=progress, cancelled=self.cancel.is_set)
        self.finished.emit(results)


class _ConvertWorker(QObject):
    finished = Signal(object)

    def __init__(self, args: tuple, cancel: threading.Event) -> None:
        super().__init__()
        self.args, self.cancel = args, cancel

    def work(self) -> None:
        self.finished.emit(convert_package(*self.args, cancel=self.cancel))


class ScanDialog(QDialog):
    scanFinished = Signal(list)      # list[ScanResult]
    convertFinished = Signal(object)  # ConvertResult

    def __init__(self, parent=None, settings: QSettings | None = None, open_package: Callable[[Path], object] | None = None,
                 path_env: str | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)
        self.setWindowTitle("Scan Packages")
        self.resize(980, 760)
        self.setMinimumSize(640, 480)
        self.settings = settings if settings is not None else QSettings("WidgetDevTool", "WidgetDevTool")
        self.open_package = open_package
        self.path_env = path_env
        self.results: list[package_scan.ScanResult] = []
        self.convert_result: ConvertResult | None = None
        self.scanned_folder: Path | None = None
        self._thread: QThread | None = None
        self._worker: QObject | None = None
        self._cancel = threading.Event()
        theme.apply()

        title = QLabel("Scan Packages")
        title.setProperty("role", "title")
        subtitle = QLabel("Checks every .icuewidget of a folder for iCUE Apps (the rules of the official icuewidget CLI) without opening "
                          "them. The packages are only read; the CLI is not run during a scan.")
        subtitle.setProperty("role", "subtitle")
        subtitle.setWordWrap(True)
        self.folder_edit = QLineEdit(str(self.settings.value(FOLDER_KEY, "") or default_scan_folder()))
        self.folder_edit.setToolTip("Folder with the .icuewidget files to check (every package in it is scanned)")
        self.folder_edit.textEdited.connect(self._clear_selected_files)
        self.selected_files: list[Path] = []  # packages picked with Choose Packages...; empty = scan the whole folder
        self.choose_files_button = button("Choose Packages...", "folder-open", variant="primary",
                                          tooltip="Pick one or more .icuewidget files and scan them (Ctrl+A in the dialog picks all of a folder)")
        self.choose_files_button.clicked.connect(lambda: self.choose_files())
        self.recursive_check = QCheckBox("Include subfolders")
        self.recursive_check.setChecked(str(self.settings.value(RECURSIVE_KEY, "false")).lower() == "true")
        self.scan_button = button("Scan Again", "refresh", tooltip="Check the chosen packages (or every .icuewidget of the folder) again")
        self.scan_button.setDefault(True)
        self.scan_button.clicked.connect(lambda: self.start_scan())
        self.cancel_button = button("Cancel", "close", tooltip="Stop after the package being checked")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel)
        self.progress_label = QLabel("")
        self.progress_label.setProperty("role", "muted")

        self.table = QTableWidget(0, len(package_scan.COLUMNS))
        self.table.setHorizontalHeaderLabels(list(package_scan.COLUMNS))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        for column in range(len(package_scan.COLUMNS) - 1):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._on_selection)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setProperty("role", "mono")
        self.details.setPlaceholderText("Select a package to see its issues.")
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setProperty("role", "log")
        self.log.setPlaceholderText("Convert for iCUE Apps output (CLI validate / package, changes, output file) appears here.")

        self.copy_button = button("Copy Report", "copy", tooltip="Copy the results as a Markdown table to the clipboard")
        self.copy_button.clicked.connect(lambda: self.copy_report())
        self.open_tool_button = button("Open in Tool", "archive", tooltip="Open the selected package in the tool (Open Package)")
        self.open_tool_button.clicked.connect(lambda: self.open_in_tool())
        self.convert_button = button("Convert for iCUE Apps…", "package",
                                     tooltip="Build <name>-icueapps.icuewidget from a temporary copy of the selected package with the official "
                                             "icuewidget CLI (Legacy Compatibility ON). The original package is not changed.\n"
                                             "Only for packages with status ok or fixable.")
        self.convert_button.clicked.connect(lambda: self.convert())
        self.open_output_button = button("Open Output Folder", "folder-open", tooltip="Open the folder that contains the converted package")
        self.open_output_button.setVisible(False)
        self.open_output_button.clicked.connect(self.open_output)
        self.close_button = button("Close")
        self.close_button.clicked.connect(self.close)

        folder_row = QHBoxLayout()
        folder_row.setSpacing(8)
        folder_row.addWidget(QLabel("Folder"))
        folder_row.addWidget(self.folder_edit, 1)
        folder_row.addWidget(self.choose_files_button)
        scan_row = QHBoxLayout()
        scan_row.setSpacing(8)
        scan_row.addWidget(self.recursive_check)
        scan_row.addStretch(1)
        scan_row.addWidget(self.progress_label)
        scan_row.addWidget(self.cancel_button)
        scan_row.addWidget(self.scan_button)
        lower = QWidget()
        lower_layout = QVBoxLayout(lower)
        lower_layout.setContentsMargins(0, 0, 0, 0)
        lower_layout.addWidget(self.details, 1)
        lower_layout.addWidget(self.log, 1)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.table)
        splitter.addWidget(lower)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        for widget in (self.copy_button, self.open_tool_button, self.convert_button, self.open_output_button):
            buttons.addWidget(widget)
        buttons.addStretch(1)
        buttons.addWidget(self.close_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addLayout(folder_row)
        layout.addLayout(scan_row)
        layout.addWidget(splitter, 1)
        layout.addLayout(buttons)
        self._update_buttons()

    # ---- scan ----
    @property
    def running(self) -> bool:
        return self._thread is not None

    def _clear_selected_files(self, *_args) -> None:
        self.selected_files = []

    def choose_files(self, files: list[str] | None = None) -> bool:
        """Pick .icuewidget files (a file dialog: the packages are visible, unlike the folder dialog) and scan them. `files` skips the
        dialog (tests)."""
        if files is None:
            files, _ = QFileDialog.getOpenFileNames(self, "Choose .icuewidget packages", self.folder_edit.text(),
                                                    "iCUE widget packages (*.icuewidget);;All files (*)")
        if not files:
            return False
        self.selected_files = [Path(f) for f in files]
        self.folder_edit.setText(str(self.selected_files[0].parent))
        return self.start_scan()

    def browse(self, folder: str) -> bool:
        """Scan every .icuewidget of `folder` (no button: typing a folder in the field + Scan Again does the same)."""
        if not folder:
            return False
        self.selected_files = []
        self.folder_edit.setText(folder)
        return self.start_scan()

    def start_scan(self) -> bool:
        if self.running:
            return False
        folder = Path(self.folder_edit.text().strip())
        if not folder.is_dir():
            self.progress_label.setText(f"Not a folder: {folder}")
            theme.set_tone(self.progress_label, "error")
            return False
        self.settings.setValue(FOLDER_KEY, str(folder))
        self.settings.setValue(RECURSIVE_KEY, self.recursive_check.isChecked())
        self.settings.sync()
        self.scanned_folder = folder
        self.results = []
        self.table.setRowCount(0)
        self.details.clear()
        self.progress_label.setText("Listing packages...")
        theme.set_tone(self.progress_label, "info")
        worker = _ScanWorker(folder, self.recursive_check.isChecked(), self._cancel, list(self.selected_files) or None)
        worker.progress.connect(self._on_progress)
        worker.finished.connect(self._scan_finished)
        self._run(worker)
        return True

    def _run(self, worker: QObject) -> None:
        self._cancel.clear()
        self._worker = worker
        self._thread = QThread(self)
        worker.moveToThread(self._thread)
        self._thread.started.connect(worker.work)
        self._thread.start()
        self._update_buttons()

    def _stop_thread(self) -> None:
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(15000)
            self._thread = None
            self._worker = None

    def _on_progress(self, done: int, total: int) -> None:
        self.progress_label.setText(f"{done} / {total}")

    def cancel(self) -> None:
        if self.running:
            self._cancel.set()
            self.progress_label.setText(self.progress_label.text() + "  (cancelling...)")

    def _scan_finished(self, results: list) -> None:
        self._stop_thread()
        self.results = results
        self.table.setRowCount(len(results))
        for r, result in enumerate(results):
            for c, text in enumerate(package_scan.row(result)):
                item = QTableWidgetItem(text)
                item.setToolTip(str(result.path) if c == 0 else text)
                if c == STATUS_COLUMN:
                    item.setForeground(QBrush(QColor(theme.TONES[package_scan.STATUS_TONES[result.status]])))
                self.table.setItem(r, c, item)
        summary = package_scan.totals(results)
        self.progress_label.setText(summary + ("  (cancelled)" if self._cancel.is_set() else "") if results else
                                    ("Cancelled." if self._cancel.is_set() else "No .icuewidget file in this folder."))
        theme.set_tone(self.progress_label, "neutral")
        if results:
            self.table.selectRow(0)
        self._update_buttons()
        self.scanFinished.emit(results)

    # ---- results ----
    def selected_result(self) -> package_scan.ScanResult | None:
        rows = self.table.selectionModel().selectedRows()
        return self.results[rows[0].row()] if rows and rows[0].row() < len(self.results) else None

    def _on_selection(self) -> None:
        result = self.selected_result()
        self.details.setPlainText(package_scan.details(result) if result else "")
        self._update_buttons()

    def _update_buttons(self) -> None:
        result = self.selected_result()
        idle = not self.running
        self.scan_button.setEnabled(idle)
        self.choose_files_button.setEnabled(idle)
        self.cancel_button.setEnabled(not idle)
        self.copy_button.setEnabled(bool(self.results))
        self.open_tool_button.setEnabled(idle and result is not None and result.status != package_scan.STATUS_UNREADABLE
                                         and self.open_package is not None)
        self.convert_button.setEnabled(idle and result is not None and result.convertible)

    def copy_report(self) -> str:
        text = package_scan.to_markdown(self.results)
        QGuiApplication.clipboard().setText(text)
        return text

    def open_in_tool(self):
        result = self.selected_result()
        if result is None or self.open_package is None:
            return None
        return self.open_package(result.path)

    # ---- Convert for iCUE Apps ----
    def detect_cli(self) -> packager.CliInfo | None:
        """The same detection as the Build Package dialog: icuewidget in PATH, then --version / package --help."""
        found = packager.find_cli(self.path_env)
        return packager.probe_cli(found) if found else None

    def convert(self, output_dir: str | Path | None = None, min_app_version: str | None = None, overwrite: bool | None = None) -> bool:
        """Convert the selected package. A None argument is asked for (output folder, min_app_version, overwrite). Runs in a thread;
        convertFinished is emitted with the ConvertResult."""
        result = self.selected_result()
        if self.running or result is None or not result.convertible:
            return False
        if output_dir is None:
            start = str(self.settings.value(CONVERT_OUTPUT_KEY, "") or self.scanned_folder or default_scan_folder())
            output_dir = QFileDialog.getExistingDirectory(self, "Output folder for the iCUE Apps package", start)
            if not output_dir:
                return False
        output_dir = Path(output_dir)
        needs_version = any(i.rule == "min_app_version" for i in result.issues)
        if needs_version and min_app_version is None:
            value, accepted = QInputDialog.getText(self, "min_app_version",
                                                   "manifest.json has no min_app_version. Value for the converted package\n"
                                                   f"(default {packager.DOCUMENTED_MIN_APP_VERSION} = documented minimum):",
                                                   QLineEdit.EchoMode.Normal, packager.DOCUMENTED_MIN_APP_VERSION)
            if not accepted:
                return False
            min_app_version = value
        if needs_version and not legacy.APP_VERSION_RE.match((min_app_version or "").strip()):
            self._show_convert(ConvertResult(False, f"min_app_version {min_app_version!r} is not in iCUE version format (e.g. 5.47)."))
            return False
        cli = self.detect_cli()
        if cli is None:
            self._show_convert(ConvertResult(False, packager.INSTALL_HINT))
            return False
        destination = output_dir / converted_name(result.path)
        if overwrite is None:
            overwrite = destination.exists() and QMessageBox.question(
                self, "Overwrite package?", f"{destination}\nalready exists. Overwrite it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes
        if destination.exists() and not overwrite:
            self._show_convert(ConvertResult(False, f"Not overwritten: {destination}"))
            return False
        self.settings.setValue(CONVERT_OUTPUT_KEY, str(output_dir))
        self.settings.sync()
        self.open_output_button.setVisible(False)
        self.log.setPlainText(f"Converting {result.path.name} for iCUE Apps... (icuewidget validate, then package, on a temporary copy)")
        value = min_app_version.strip() if needs_version and min_app_version else None
        worker = _ConvertWorker((result.path, output_dir, cli, value, bool(overwrite)), self._cancel)
        worker.finished.connect(self._convert_finished)
        self._run(worker)
        return True

    def _convert_finished(self, result: ConvertResult) -> None:
        self._stop_thread()
        self._show_convert(result)
        self._update_buttons()
        self.convertFinished.emit(result)

    def _show_convert(self, result: ConvertResult) -> None:
        self.convert_result = result
        self.log.setPlainText(result.log())
        self.open_output_button.setVisible(result.ok)
        theme.set_tone(self.progress_label, "success" if result.ok else "error")
        self.progress_label.setText(result.message.splitlines()[0])

    def open_output(self) -> None:
        if self.convert_result and self.convert_result.output:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.convert_result.output.parent)))

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        if self.running:
            self._cancel.set()
            self._stop_thread()
        super().closeEvent(event)
