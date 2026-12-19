"""移動日誌（JSON Lines）的讀寫與待復原批次計算。"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


class HistoryError(Exception):
    """移動日誌無法讀取或格式錯誤。"""


@dataclass(frozen=True)
class LoggedMove:
    source: Path
    destination: Path
    category: str


@dataclass(frozen=True)
class PendingBatch:
    id: str
    timestamp: str
    moves: tuple[LoggedMove, ...]


def default_log_path(source_dir: Path) -> Path:
    """依來源資料夾產生固定的日誌路徑，存放於本機應用程式資料目錄。"""
    normalized = os.path.normcase(str(Path(source_dir).resolve()))
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state"))
    return base / "downloads-organizer" / "history" / f"{digest}.jsonl"


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _append_event(log_path: Path, event: dict) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")


def append_batch(log_path: Path, source_dir: Path, moves: Sequence[LoggedMove]) -> str | None:
    """記錄一次實際移動；沒有移動任何檔案時不寫入，回傳 None。"""
    if not moves:
        return None
    batch_id = uuid.uuid4().hex
    event = {
        "type": "batch",
        "id": batch_id,
        "timestamp": _now_iso(),
        "source": str(source_dir),
        "moves": [
            {
                "source": str(move.source),
                "destination": str(move.destination),
                "category": move.category,
            }
            for move in moves
        ],
    }
    _append_event(log_path, event)
    return batch_id


def append_undo(
    log_path: Path,
    batch_id: str,
    *,
    restored: Sequence[tuple[Path, Path]],
    missing: Sequence[tuple[Path, Path, str]],
    failed: Sequence[tuple[Path, Path, str]],
) -> None:
    event = {
        "type": "undo",
        "batch_id": batch_id,
        "timestamp": _now_iso(),
        "restored": [
            {"from": str(current), "to": str(restored_to)}
            for current, restored_to in restored
        ],
        "missing": [
            {"from": str(current), "to": str(original), "reason": reason}
            for current, original, reason in missing
        ],
        "failed": [
            {"from": str(current), "to": str(original), "error": error}
            for current, original, error in failed
        ],
    }
    _append_event(log_path, event)


def _read_events(log_path: Path) -> list[dict]:
    if not log_path.exists():
        return []
    try:
        content = log_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise HistoryError(f"無法讀取移動日誌：{exc}") from exc
    events: list[dict] = []
    for number, line in enumerate(content.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise HistoryError(f"移動日誌格式錯誤（第 {number} 行）：{exc}") from exc
        if not isinstance(event, dict):
            raise HistoryError(f"移動日誌格式錯誤（第 {number} 行）：記錄必須是 JSON 物件")
        events.append(event)
    return events


def _path_key(value: str) -> str:
    return os.path.normcase(value)


def _parse_batch(event: dict) -> PendingBatch:
    try:
        batch_id = event["id"]
        timestamp = event["timestamp"]
        raw_moves = event["moves"]
        if (
            not isinstance(batch_id, str)
            or not isinstance(timestamp, str)
            or not isinstance(raw_moves, list)
        ):
            raise TypeError
        moves = tuple(
            LoggedMove(
                source=Path(item["source"]),
                destination=Path(item["destination"]),
                category=str(item.get("category", "")),
            )
            for item in raw_moves
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise HistoryError("移動日誌格式錯誤：批次記錄不完整") from exc
    return PendingBatch(id=batch_id, timestamp=timestamp, moves=moves)


def _undo_done_keys(event: dict) -> set[str]:
    done: set[str] = set()
    for key in ("restored", "missing"):
        items = event.get(key, [])
        if not isinstance(items, list):
            raise HistoryError(f"移動日誌格式錯誤：{key} 必須是陣列")
        for item in items:
            if isinstance(item, dict) and isinstance(item.get("from"), str):
                done.add(_path_key(item["from"]))
    return done


def get_pending_batch(log_path: Path) -> PendingBatch | None:
    """回傳最近一個仍有未復原移動的批次。"""
    batches: dict[str, PendingBatch] = {}
    pending: dict[str, list[LoggedMove]] = {}
    for event in _read_events(log_path):
        event_type = event.get("type")
        if event_type == "batch":
            batch = _parse_batch(event)
            batches[batch.id] = batch
            pending[batch.id] = list(batch.moves)
        elif event_type == "undo":
            batch_id = event.get("batch_id")
            if batch_id not in pending:
                raise HistoryError(f"移動日誌格式錯誤：找不到要復原的批次 {batch_id!r}")
            done = _undo_done_keys(event)
            pending[batch_id] = [
                move
                for move in pending[batch_id]
                if _path_key(str(move.destination)) not in done
            ]
        else:
            raise HistoryError(f"移動日誌格式錯誤：未知的記錄類型 {event_type!r}")
    for batch_id in reversed(list(batches)):
        if pending[batch_id]:
            batch = batches[batch_id]
            return PendingBatch(id=batch.id, timestamp=batch.timestamp, moves=tuple(pending[batch_id]))
    return None
