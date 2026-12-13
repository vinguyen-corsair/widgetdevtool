r"""Scan Packages: check many `.icuewidget` files at once for iCUE Apps (the rules of `legacy.analyze`), without opening them in the tool.

Every package is read with `package_import.read_package`, extracted into its own temporary folder (`%TEMP%\wdt_scan_*`, removed right
after), and analysed there. The scanned files are only read; nothing is extracted into the widgets folder or next to the package. The
`icuewidget` CLI is NOT run: a scan stays fast and works offline.
"""
from __future__ import annotations

import json
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import legacy
from .package_import import PackageError, extract_files, read_package

SCAN_PREFIX = "wdt_scan_"
STATUS_OK, STATUS_FIXABLE, STATUS_BLOCKED, STATUS_UNREADABLE = "ok", "fixable", "blocked", "unreadable"
STATUSES = (STATUS_OK, STATUS_FIXABLE, STATUS_BLOCKED, STATUS_UNREADABLE)
STATUS_TONES = {STATUS_OK: "success", STATUS_FIXABLE: "info", STATUS_BLOCKED: "error", STATUS_UNREADABLE: "error"}
COLUMNS = ("File", "Name", "Version", "Author", "Status", "Issues")


@dataclass
class ScanResult:
    path: Path
    status: str
    type_id: str = ""
    name: str = ""
    version: str = ""
    author: str = ""
    issues: list[legacy.Issue] = field(default_factory=list)
    error: str = ""     # why the package is unreadable

    @property
    def convertible(self) -> bool:
        return self.status in (STATUS_OK, STATUS_FIXABLE)


def status_of(issues: list[legacy.Issue]) -> str:
    if not issues:
        return STATUS_OK
    return STATUS_FIXABLE if all(i.fixable for i in issues) else STATUS_BLOCKED


def list_packages(folder: str | Path, recursive: bool = False) -> list[Path]:
    """Every `*.icuewidget` file of the folder (and its subfolders when `recursive`), sorted by file name."""
    folder = Path(folder)
    found = folder.rglob("*.icuewidget") if recursive else folder.glob("*.icuewidget")
    return sorted((p for p in found if p.is_file()), key=lambda p: (p.name.lower(), str(p).lower()))


def scan_package(path: str | Path) -> ScanResult:
    """Read, extract into a temporary folder, analyse, and always remove the temporary folder. The package itself is only read."""
    path = Path(path)
    try:
        info = read_package(path)
    except PackageError as exc:
        return ScanResult(path, STATUS_UNREADABLE, error=str(exc))
    result = ScanResult(path, STATUS_UNREADABLE, info.type_id, info.name, info.version)
    temp_dir = Path(tempfile.mkdtemp(prefix=SCAN_PREFIX))
    try:
        root = extract_files(info, temp_dir / "package")
        try:
            manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8-sig"))
            result.author = str(manifest.get("author") or "").strip() if isinstance(manifest, dict) else ""
            result.issues = legacy.analyze(root)
        except (OSError, ValueError) as exc:
            result.error = f"cannot be analysed: {exc}"
            return result
        result.status = status_of(result.issues)
        return result
    except (PackageError, OSError) as exc:
        result.error = f"cannot be extracted: {exc}"
        return result
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def scan_folder(folder: str | Path, recursive: bool = False, progress: Callable[[int, int, Path], None] | None = None,
                cancelled: Callable[[], bool] | None = None) -> list[ScanResult]:
    """`scan_package` for every package of `list_packages`. `progress(done, total, path)` after each package; `cancelled()` True stops
    before the next package (the results so far are returned)."""
    return scan_paths(list_packages(folder, recursive), progress, cancelled)


def scan_paths(paths: list[Path], progress: Callable[[int, int, Path], None] | None = None,
               cancelled: Callable[[], bool] | None = None) -> list[ScanResult]:
    """`scan_package` for each of `paths` (packages the user picked one by one), with the same progress / cancel as `scan_folder`."""
    paths = [Path(p) for p in paths]
    results = []
    for index, path in enumerate(paths, 1):
        if cancelled is not None and cancelled():
            break
        results.append(scan_package(path))
        if progress is not None:
            progress(index, len(paths), path)
    return results


def short_issue(issue: legacy.Issue) -> str:
    """`void-elements (7, 10, 11)`: the rule id, with the lines when known."""
    return f"{issue.rule} ({', '.join(map(str, issue.lines))})" if issue.lines else issue.rule


def issues_text(result: ScanResult) -> str:
    if result.status == STATUS_UNREADABLE:
        return result.error
    return ", ".join(short_issue(i) for i in result.issues)


def row(result: ScanResult) -> tuple[str, ...]:
    """The cells of one result, in COLUMNS order."""
    return (result.path.name, result.name, result.version, result.author, result.status, issues_text(result))


def totals(results: list[ScanResult]) -> str:
    """`37 packages: 5 ok, 30 fixable, 2 blocked` (unreadable added only when there is one)."""
    counts = {s: sum(r.status == s for r in results) for s in STATUSES}
    parts = [f"{counts[s]} {s}" for s in (STATUS_OK, STATUS_FIXABLE, STATUS_BLOCKED)]
    if counts[STATUS_UNREADABLE]:
        parts.append(f"{counts[STATUS_UNREADABLE]} {STATUS_UNREADABLE}")
    return f"{len(results)} package{'' if len(results) == 1 else 's'}: " + ", ".join(parts)


def _cell(text: str) -> str:
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def to_markdown(results: list[ScanResult]) -> str:
    """A Markdown table, one row per package, then the totals line."""
    lines = ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    lines += ["| " + " | ".join(_cell(c) for c in row(r)) + " |" for r in results]
    return "\n".join(lines + ["", totals(results)]) + "\n"


def details(result: ScanResult) -> str:
    """The full issue list of one package, in the format of the iCUE tab check."""
    head = f"{result.path}\n{result.name or '?'} {result.version}  [{result.type_id or '?'}]  status: {result.status}"
    if result.status == STATUS_UNREADABLE:
        return f"{head}\n\n{result.error}"
    if not result.issues:
        return f"{head}\n\nno known issue (icuewidget validate decides)"
    return head + "\n\n" + "\n".join(legacy.format_issue(i) for i in result.issues)
