"""核心整理引擎：掃描、分類、移動與復原；不刪除任何檔案。"""

from __future__ import annotations

import ctypes
import os
import stat
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path

from .categories import Category, category_for, split_name
from .history import LoggedMove, append_undo, get_pending_batch

ARCHIVE_FOLDER_NAME = "舊檔案"
INCOMPLETE_SUFFIXES = frozenset(
    {".crdownload", ".part", ".partial", ".download", ".opdownload", ".tmp"}
)
_DOWNLOADS_FOLDER_ID = "374DE290-123F-4565-9164-39C4925E467B"

if os.name == "nt":
    from ctypes import wintypes

    _DELETE_ACCESS = 0x00010000
    _OPEN_EXISTING = 3
    _FILE_ATTRIBUTE_NORMAL = 0x80
    _ERROR_SHARING_VIOLATION = 32
    _ERROR_LOCK_VIOLATION = 33
    _INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _CreateFileW = _kernel32.CreateFileW
    _CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    _CreateFileW.restype = wintypes.HANDLE
    _CloseHandle = _kernel32.CloseHandle
    _CloseHandle.argtypes = [wintypes.HANDLE]
    _CloseHandle.restype = wintypes.BOOL

_HIDDEN_OR_SYSTEM = getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0x2) | getattr(
    stat, "FILE_ATTRIBUTE_SYSTEM", 0x4
)


class OrganizerError(Exception):
    """來源資料夾或參數不合法。"""


class OutcomeStatus(str, Enum):
    MOVED = "moved"
    SKIPPED = "skipped"
    FAILED = "failed"


class UndoStatus(str, Enum):
    RESTORED = "restored"
    MISSING = "missing"
    FAILED = "failed"


@dataclass(frozen=True)
class SkippedItem:
    path: Path
    reason: str


@dataclass(frozen=True)
class PlannedMove:
    source: Path
    destination: Path
    category: Category
    size: int
    archived: bool = False


@dataclass
class OrganizationPlan:
    source_dir: Path
    moves: list[PlannedMove] = field(default_factory=list)
    skipped: list[SkippedItem] = field(default_factory=list)


@dataclass(frozen=True)
class MoveOutcome:
    source: Path
    destination: Path | None
    category: Category
    status: OutcomeStatus
    message: str = ""


@dataclass(frozen=True)
class UndoAction:
    current_path: Path
    original_path: Path
    restore_to: Path | None
    category: str
    status: UndoStatus
    message: str = ""


@dataclass(frozen=True)
class UndoReport:
    batch_id: str
    batch_timestamp: str
    dry_run: bool
    actions: list[UndoAction]


def _windows_known_downloads_dir() -> Path | None:
    class _Guid(ctypes.Structure):
        _fields_ = [
            ("data1", wintypes.DWORD),
            ("data2", wintypes.WORD),
            ("data3", wintypes.WORD),
            ("data4", ctypes.c_ubyte * 8),
        ]

    folder_id = _Guid.from_buffer_copy(uuid.UUID(_DOWNLOADS_FOLDER_ID).bytes_le)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    ole32 = ctypes.WinDLL("ole32", use_last_error=True)
    get_path = shell32.SHGetKnownFolderPath
    get_path.argtypes = [
        ctypes.POINTER(_Guid),
        wintypes.DWORD,
        wintypes.HANDLE,
        ctypes.POINTER(ctypes.c_wchar_p),
    ]
    get_path.restype = ctypes.c_long
    free_memory = ole32.CoTaskMemFree
    free_memory.argtypes = [ctypes.c_void_p]
    free_memory.restype = None

    path_ptr = ctypes.c_wchar_p()
    result = get_path(ctypes.byref(folder_id), 0, None, ctypes.byref(path_ptr))
    if result != 0:
        return None
    try:
        return Path(path_ptr.value) if path_ptr.value else None
    finally:
        free_memory(path_ptr)


def default_downloads_dir() -> Path:
    """取得 Windows 實際的 Downloads 已知資料夾；失敗時退回 ~/Downloads。"""
    if os.name == "nt":
        try:
            known = _windows_known_downloads_dir()
        except OSError:
            known = None
        if known is not None:
            return known
    return Path.home() / "Downloads"


def validate_source(source: Path | str) -> Path:
    candidate = Path(source).expanduser()
    if not candidate.exists():
        raise OrganizerError(f"來源資料夾不存在：{candidate}")
    if not candidate.is_dir():
        raise OrganizerError(f"來源路徑不是資料夾：{candidate}")
    return candidate.resolve()


def _path_key(path: Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _is_hidden_or_system(path: Path, file_stat: os.stat_result) -> bool:
    if path.name.startswith("."):
        return True
    if path.name.casefold() in {"desktop.ini", "thumbs.db"}:
        return True
    if os.name == "nt":
        attributes = getattr(file_stat, "st_file_attributes", 0)
        if attributes & _HIDDEN_OR_SYSTEM:
            return True
    return False


def is_file_in_use(path: Path) -> bool:
    """Windows 上以 DELETE 權限、零共享模式探測檔案是否被其他程式鎖定，不會讀取內容。"""
    if os.name != "nt":
        return False
    handle = _CreateFileW(
        str(path),
        _DELETE_ACCESS,
        0,
        None,
        _OPEN_EXISTING,
        _FILE_ATTRIBUTE_NORMAL,
        None,
    )
    if handle == _INVALID_HANDLE_VALUE or handle is None:
        return ctypes.get_last_error() in (_ERROR_SHARING_VIOLATION, _ERROR_LOCK_VIOLATION)
    _CloseHandle(handle)
    return False


def available_destination(
    directory: Path, filename: str, reserved: set[str] | None = None
) -> Path:
    """在 directory 下找出不衝突的檔名；重名時依序加上 (1)、(2)…。"""
    stem, suffix = split_name(filename)
    index = 0
    while True:
        name = filename if index == 0 else f"{stem} ({index}){suffix}"
        candidate = directory / name
        taken = os.path.lexists(candidate)
        if not taken and reserved is not None:
            taken = _path_key(candidate) in reserved
        if not taken:
            return candidate
        index += 1


def _safe_rename(source: Path, target_dir: Path, preferred_name: str | None = None) -> Path:
    """以同磁碟 rename 移動，確保不覆蓋既有檔案；成功時回傳實際目的地。"""
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = preferred_name or source.name
    stem, suffix = split_name(filename)
    index = 0
    while True:
        candidate = target_dir / (filename if index == 0 else f"{stem} ({index}){suffix}")
        if not os.path.lexists(candidate):
            try:
                os.rename(source, candidate)
                return candidate
            except FileExistsError:
                pass
        index += 1


def build_plan(
    source: Path | str,
    *,
    older_than_days: int | None = None,
    now: datetime | None = None,
) -> OrganizationPlan:
    """掃描來源資料夾最上層的檔案，產生移動計畫；不修改任何檔案。"""
    source_dir = validate_source(source)
    if older_than_days is not None and older_than_days < 0:
        raise OrganizerError("older_than_days 不可小於 0")
    reference = now if now is not None else datetime.now().astimezone()
    cutoff = (
        None
        if older_than_days is None
        else reference.timestamp() - older_than_days * 86400
    )
    plan = OrganizationPlan(source_dir=source_dir)
    reserved: set[str] = set()
    try:
        entries = sorted(source_dir.iterdir(), key=lambda item: item.name.casefold())
    except OSError as exc:
        raise OrganizerError(f"無法讀取來源資料夾：{exc}") from exc

    for entry in entries:
        if entry.is_symlink():
            plan.skipped.append(SkippedItem(entry, "符號連結"))
            continue
        try:
            if not entry.is_file():
                continue
            file_stat = entry.stat()
        except OSError as exc:
            plan.skipped.append(SkippedItem(entry, f"無法讀取檔案資訊：{exc}"))
            continue
        if _is_hidden_or_system(entry, file_stat):
            plan.skipped.append(SkippedItem(entry, "隱藏或系統檔案"))
            continue
        if entry.suffix.lower() in INCOMPLETE_SUFFIXES:
            plan.skipped.append(SkippedItem(entry, "尚未下載完成或暫存檔"))
            continue
        if is_file_in_use(entry):
            plan.skipped.append(SkippedItem(entry, "檔案正在使用中"))
            continue

        category = category_for(entry)
        archived = cutoff is not None and file_stat.st_mtime < cutoff
        if archived:
            month = datetime.fromtimestamp(file_stat.st_mtime).strftime("%Y-%m")
            target_dir = source_dir / ARCHIVE_FOLDER_NAME / month / category.value
        else:
            target_dir = source_dir / category.value
        destination = available_destination(target_dir, entry.name, reserved)
        reserved.add(_path_key(destination))
        plan.moves.append(
            PlannedMove(
                source=entry,
                destination=destination,
                category=category,
                size=file_stat.st_size,
                archived=archived,
            )
        )
    return plan


def execute_plan(plan: OrganizationPlan) -> list[MoveOutcome]:
    """執行移動計畫；單一檔案失敗不會中斷其他檔案，也不會刪除或覆蓋檔案。"""
    outcomes: list[MoveOutcome] = []
    for move in plan.moves:
        try:
            actual = _safe_rename(
                move.source, move.destination.parent, preferred_name=move.source.name
            )
        except FileNotFoundError:
            outcomes.append(
                MoveOutcome(move.source, None, move.category, OutcomeStatus.SKIPPED, "檔案已不存在")
            )
        except PermissionError as exc:
            outcomes.append(
                MoveOutcome(
                    move.source,
                    None,
                    move.category,
                    OutcomeStatus.SKIPPED,
                    f"檔案正在使用中或無權限：{exc}",
                )
            )
        except OSError as exc:
            outcomes.append(
                MoveOutcome(move.source, None, move.category, OutcomeStatus.FAILED, str(exc))
            )
        else:
            outcomes.append(MoveOutcome(move.source, actual, move.category, OutcomeStatus.MOVED))
    return outcomes


def _is_existing_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def undo_last(log_path: Path, *, dry_run: bool = False) -> UndoReport | None:
    """復原最近一個仍有待復原移動的批次；dry_run 只預覽，不移動也不寫日誌。"""
    pending = get_pending_batch(log_path)
    if pending is None:
        return None

    actions: list[UndoAction] = []
    restored: list[tuple[Path, Path]] = []
    missing: list[tuple[Path, Path, str]] = []
    failed: list[tuple[Path, Path, str]] = []
    reserved: set[str] = set()

    for move in reversed(pending.moves):
        current = move.destination
        original = move.source
        restore_to: Path | None = None
        if not os.path.lexists(current):
            status, message = UndoStatus.MISSING, "檔案已不存在"
        elif not _is_existing_file(current):
            status, message = UndoStatus.MISSING, "目前路徑不是檔案，無法復原"
        elif dry_run:
            if is_file_in_use(current):
                status, message = UndoStatus.FAILED, "檔案正在使用中"
            else:
                restore_to = available_destination(original.parent, original.name, reserved)
                reserved.add(_path_key(restore_to))
                status, message = UndoStatus.RESTORED, ""
        else:
            try:
                restore_to = _safe_rename(current, original.parent, preferred_name=original.name)
            except FileNotFoundError:
                status, message = UndoStatus.MISSING, "檔案已不存在"
            except PermissionError as exc:
                status, message = UndoStatus.FAILED, f"無法復原（檔案正在使用中或無權限）：{exc}"
            except OSError as exc:
                status, message = UndoStatus.FAILED, f"無法復原：{exc}"
            else:
                status, message = UndoStatus.RESTORED, ""

        actions.append(
            UndoAction(
                current_path=current,
                original_path=original,
                restore_to=restore_to,
                category=move.category,
                status=status,
                message=message,
            )
        )
        if not dry_run:
            if status is UndoStatus.RESTORED and restore_to is not None:
                restored.append((current, restore_to))
            elif status is UndoStatus.MISSING:
                missing.append((current, original, message))
            elif status is UndoStatus.FAILED:
                failed.append((current, original, message))

    if not dry_run:
        append_undo(log_path, pending.id, restored=restored, missing=missing, failed=failed)
    return UndoReport(
        batch_id=pending.id,
        batch_timestamp=pending.timestamp,
        dry_run=dry_run,
        actions=actions,
    )
