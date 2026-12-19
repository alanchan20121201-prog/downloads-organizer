"""移動日誌與復原功能的單元測試。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from downloads_organizer.core import (
    OutcomeStatus,
    UndoStatus,
    build_plan,
    execute_plan,
    undo_last,
)
from downloads_organizer.history import (
    HistoryError,
    LoggedMove,
    append_batch,
    default_log_path,
    get_pending_batch,
)


class UndoTestBase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.downloads = self.root / "Downloads"
        self.downloads.mkdir()
        self.log_path = self.root / "state" / "history.jsonl"

    def make_file(self, name: str, content: str = "data") -> Path:
        path = self.downloads / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def organize(self, *names: str) -> list[Path]:
        for name in names:
            self.make_file(name, f"content of {name}")
        plan = build_plan(self.downloads)
        outcomes = execute_plan(plan)
        self.assertTrue(all(outcome.status is OutcomeStatus.MOVED for outcome in outcomes))
        moves = [
            LoggedMove(
                source=outcome.source,
                destination=outcome.destination,
                category=outcome.category.value,
            )
            for outcome in outcomes
            if outcome.destination is not None
        ]
        self.assertIsNotNone(append_batch(self.log_path, plan.source_dir, moves))
        return [move.destination for move in moves]


class UndoTestCase(UndoTestBase):
    def test_undo_restores_files_and_clears_pending_batch(self) -> None:
        self.organize("photo.jpg", "report.pdf")
        moved = self.downloads / "圖片" / "photo.jpg"
        self.assertTrue(moved.is_file())
        self.assertTrue((self.downloads / "文件" / "report.pdf").is_file())
        self.assertIsNotNone(get_pending_batch(self.log_path))

        report = undo_last(self.log_path)

        self.assertIsNotNone(report)
        assert report is not None
        self.assertFalse(report.dry_run)
        self.assertEqual([action.status for action in report.actions], [UndoStatus.RESTORED, UndoStatus.RESTORED])
        restored_names = {action.restore_to.name for action in report.actions if action.restore_to}
        self.assertEqual(restored_names, {"photo.jpg", "report.pdf"})
        self.assertTrue((self.downloads / "photo.jpg").is_file())
        self.assertTrue((self.downloads / "report.pdf").is_file())
        self.assertFalse(moved.exists())
        self.assertEqual(
            (self.downloads / "photo.jpg").read_text(encoding="utf-8"),
            "content of photo.jpg",
        )
        self.assertIsNone(get_pending_batch(self.log_path))
        self.assertIsNone(undo_last(self.log_path))

    def test_undo_numbers_restored_file_when_original_name_is_occupied(self) -> None:
        self.organize("photo.jpg")
        replacement = self.make_file("photo.jpg", "replacement")

        report = undo_last(self.log_path)

        assert report is not None
        action = report.actions[0]
        self.assertEqual(action.status, UndoStatus.RESTORED)
        self.assertEqual(action.restore_to, self.downloads / "photo (1).jpg")
        self.assertEqual(replacement.read_text(encoding="utf-8"), "replacement")
        self.assertEqual(
            (self.downloads / "photo (1).jpg").read_text(encoding="utf-8"),
            "content of photo.jpg",
        )

    def test_undo_dry_run_does_not_move_or_append_log(self) -> None:
        self.organize("photo.jpg")
        log_before = self.log_path.read_text(encoding="utf-8")

        report = undo_last(self.log_path, dry_run=True)

        assert report is not None
        self.assertTrue(report.dry_run)
        self.assertEqual(report.actions[0].status, UndoStatus.RESTORED)
        self.assertEqual(report.actions[0].restore_to, self.downloads / "photo.jpg")
        self.assertTrue((self.downloads / "圖片" / "photo.jpg").is_file())
        self.assertFalse((self.downloads / "photo.jpg").exists())
        self.assertEqual(self.log_path.read_text(encoding="utf-8"), log_before)

    def test_missing_file_closes_batch_and_allows_undoing_previous_batch(self) -> None:
        self.organize("first.pdf")
        self.organize("second.pdf")
        (self.downloads / "文件" / "second.pdf").unlink()

        second_report = undo_last(self.log_path)

        assert second_report is not None
        self.assertEqual(second_report.actions[0].status, UndoStatus.MISSING)
        self.assertFalse((self.downloads / "first.pdf").exists())

        first_report = undo_last(self.log_path)
        assert first_report is not None
        self.assertEqual(first_report.actions[0].status, UndoStatus.RESTORED)
        self.assertTrue((self.downloads / "first.pdf").is_file())
        self.assertIsNone(undo_last(self.log_path))

    @unittest.skipUnless(os.name == "nt", "Windows 檔案鎖偵測")
    def test_locked_file_fails_undo_and_can_be_retried(self) -> None:
        self.organize("locked.pdf")
        moved = self.downloads / "文件" / "locked.pdf"

        with open(moved, "r+b"):
            failed_report = undo_last(self.log_path)

        assert failed_report is not None
        self.assertEqual(failed_report.actions[0].status, UndoStatus.FAILED)
        self.assertTrue(moved.is_file())
        self.assertFalse((self.downloads / "locked.pdf").exists())
        self.assertIsNotNone(get_pending_batch(self.log_path))

        retry_report = undo_last(self.log_path)
        assert retry_report is not None
        self.assertEqual(retry_report.actions[0].status, UndoStatus.RESTORED)
        self.assertTrue((self.downloads / "locked.pdf").is_file())
        self.assertFalse(moved.exists())
        self.assertIsNone(get_pending_batch(self.log_path))


class HistoryTests(UndoTestBase):
    def test_append_batch_with_no_moves_writes_nothing(self) -> None:
        self.assertIsNone(append_batch(self.log_path, self.downloads, []))
        self.assertFalse(self.log_path.exists())

    def test_log_is_json_lines_and_keeps_batch_and_undo_events(self) -> None:
        self.organize("note.txt")
        undo_last(self.log_path)
        events = [
            json.loads(line)
            for line in self.log_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual([event["type"] for event in events], ["batch", "undo"])
        self.assertEqual(events[0]["moves"][0]["category"], "文件")
        self.assertEqual(len(events[1]["restored"]), 1)

    def test_corrupt_log_raises_history_error(self) -> None:
        self.log_path.parent.mkdir(parents=True)
        self.log_path.write_text("{not valid json}\n", encoding="utf-8")
        with self.assertRaises(HistoryError):
            get_pending_batch(self.log_path)

    def test_unknown_record_type_raises_history_error(self) -> None:
        self.log_path.parent.mkdir(parents=True)
        self.log_path.write_text('{"type": "mystery"}\n', encoding="utf-8")
        with self.assertRaises(HistoryError):
            get_pending_batch(self.log_path)

    def test_undo_record_for_unknown_batch_raises_history_error(self) -> None:
        self.log_path.parent.mkdir(parents=True)
        self.log_path.write_text(
            json.dumps({"type": "undo", "batch_id": "missing"}) + "\n",
            encoding="utf-8",
        )
        with self.assertRaises(HistoryError):
            get_pending_batch(self.log_path)

    def test_default_log_path_is_stable_and_per_source(self) -> None:
        other = self.root / "OtherDownloads"
        other.mkdir()
        first = default_log_path(self.downloads)
        self.assertEqual(first, default_log_path(self.downloads))
        self.assertNotEqual(first, default_log_path(other))
        self.assertEqual(first.suffix, ".jsonl")
        self.assertIn("downloads-organizer", first.parts)


if __name__ == "__main__":
    unittest.main()
