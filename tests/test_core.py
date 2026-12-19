"""核心整理引擎的單元測試。"""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from downloads_organizer.categories import Category
from downloads_organizer.core import (
    ARCHIVE_FOLDER_NAME,
    OrganizerError,
    OutcomeStatus,
    build_plan,
    default_downloads_dir,
    execute_plan,
    validate_source,
)


class CoreTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.downloads = self.root / "Downloads"
        self.downloads.mkdir()

    def make_file(self, relative: str, content: str = "data") -> Path:
        path = self.downloads / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def relative_destination(self, destination: Path) -> str:
        return destination.relative_to(self.downloads).as_posix()


class BuildPlanTests(CoreTestCase):
    def test_plan_categorizes_files_without_moving_them(self) -> None:
        files = {
            "setup.exe": Category.INSTALLERS,
            "photo.png": Category.IMAGES,
            "report.pdf": Category.DOCUMENTS,
            "archive.zip": Category.ARCHIVES,
            "movie.mp4": Category.MEDIA,
            "script.py": Category.CODE,
            "notes.bin": Category.OTHER,
            "README": Category.OTHER,
        }
        for name in files:
            self.make_file(name, f"content of {name}")

        plan = build_plan(self.downloads)

        self.assertEqual(plan.skipped, [])
        self.assertEqual(len(plan.moves), len(files))
        for move in plan.moves:
            with self.subTest(name=move.source.name):
                self.assertIs(move.category, files[move.source.name])
                self.assertEqual(
                    self.relative_destination(move.destination),
                    f"{move.category.value}/{move.source.name}",
                )
                self.assertFalse(move.archived)
                self.assertTrue(move.source.is_file())
                self.assertFalse(move.destination.exists())

    def test_existing_target_gets_numbered_without_overwrite(self) -> None:
        self.make_file("圖片/photo.jpg", "existing")
        self.make_file("圖片/photo (1).jpg", "existing numbered")
        self.make_file("photo.jpg", "incoming")

        plan = build_plan(self.downloads)
        self.assertEqual(
            self.relative_destination(plan.moves[0].destination),
            "圖片/photo (2).jpg",
        )

        outcomes = execute_plan(plan)
        self.assertEqual(outcomes[0].status, OutcomeStatus.MOVED)
        self.assertEqual(outcomes[0].destination, self.downloads / "圖片" / "photo (2).jpg")
        self.assertEqual((self.downloads / "圖片" / "photo.jpg").read_text(encoding="utf-8"), "existing")
        self.assertEqual(
            (self.downloads / "圖片" / "photo (1).jpg").read_text(encoding="utf-8"),
            "existing numbered",
        )
        self.assertEqual(
            (self.downloads / "圖片" / "photo (2).jpg").read_text(encoding="utf-8"),
            "incoming",
        )

    def test_compound_archive_suffix_is_numbered_as_a_whole(self) -> None:
        self.make_file("壓縮檔/backup.tar.gz", "existing")
        self.make_file("backup.tar.gz", "incoming")

        plan = build_plan(self.downloads)
        self.assertEqual(
            self.relative_destination(plan.moves[0].destination),
            "壓縮檔/backup (1).tar.gz",
        )
        execute_plan(plan)
        self.assertEqual(
            (self.downloads / "壓縮檔" / "backup (1).tar.gz").read_text(encoding="utf-8"),
            "incoming",
        )
        self.assertEqual(
            (self.downloads / "壓縮檔" / "backup.tar.gz").read_text(encoding="utf-8"),
            "existing",
        )

    def test_old_files_are_archived_by_modification_month_and_category(self) -> None:
        now = datetime.now().astimezone()
        old_time = (now - timedelta(days=45)).timestamp()
        recent_time = (now - timedelta(days=5)).timestamp()
        old_pdf = self.make_file("old.pdf", "old")
        new_pdf = self.make_file("new.pdf", "new")
        os.utime(old_pdf, (old_time, old_time))
        os.utime(new_pdf, (recent_time, recent_time))
        expected_month = datetime.fromtimestamp(old_time).strftime("%Y-%m")

        plan = build_plan(self.downloads, older_than_days=30, now=now)
        by_name = {move.source.name: move for move in plan.moves}
        self.assertTrue(by_name["old.pdf"].archived)
        self.assertEqual(
            self.relative_destination(by_name["old.pdf"].destination),
            f"{ARCHIVE_FOLDER_NAME}/{expected_month}/文件/old.pdf",
        )
        self.assertFalse(by_name["new.pdf"].archived)
        self.assertEqual(
            self.relative_destination(by_name["new.pdf"].destination),
            "文件/new.pdf",
        )

        outcomes = execute_plan(plan)
        self.assertTrue(all(outcome.status is OutcomeStatus.MOVED for outcome in outcomes))
        self.assertTrue(
            (self.downloads / ARCHIVE_FOLDER_NAME / expected_month / "文件" / "old.pdf").is_file()
        )
        self.assertTrue((self.downloads / "文件" / "new.pdf").is_file())
        self.assertFalse(old_pdf.exists())
        self.assertFalse(new_pdf.exists())

    def test_archive_boundary_is_strictly_older_than_cutoff(self) -> None:
        now = datetime.now().astimezone()
        cutoff = now.timestamp() - 10 * 86400
        exactly = self.make_file("exactly.pdf")
        older = self.make_file("older.pdf")
        os.utime(exactly, (cutoff, cutoff))
        os.utime(older, (cutoff - 2, cutoff - 2))

        plan = build_plan(self.downloads, older_than_days=10, now=now)
        by_name = {move.source.name: move for move in plan.moves}
        self.assertFalse(by_name["exactly.pdf"].archived)
        self.assertTrue(by_name["older.pdf"].archived)

    def test_negative_older_than_days_is_rejected(self) -> None:
        with self.assertRaises(OrganizerError):
            build_plan(self.downloads, older_than_days=-1)

    def test_older_than_zero_archives_past_but_not_future_files(self) -> None:
        now = datetime.now().astimezone()
        past = self.make_file("past.pdf")
        future = self.make_file("future.pdf")
        past_time = (now - timedelta(hours=1)).timestamp()
        future_time = (now + timedelta(hours=1)).timestamp()
        os.utime(past, (past_time, past_time))
        os.utime(future, (future_time, future_time))

        plan = build_plan(self.downloads, older_than_days=0, now=now)
        by_name = {move.source.name: move for move in plan.moves}
        self.assertTrue(by_name["past.pdf"].archived)
        self.assertFalse(by_name["future.pdf"].archived)

    def test_hidden_system_incomplete_and_directories_are_skipped(self) -> None:
        self.make_file(".hidden.txt")
        self.make_file("desktop.ini")
        self.make_file("Thumbs.db")
        self.make_file("movie.mp4.crdownload")
        self.make_file("download.part")
        self.make_file("scratch.tmp")
        self.make_file("既有資料夾/inside.pdf")

        plan = build_plan(self.downloads)

        self.assertEqual(plan.moves, [])
        skipped = {item.path.name: item.reason for item in plan.skipped}
        self.assertEqual(
            skipped,
            {
                ".hidden.txt": "隱藏或系統檔案",
                "desktop.ini": "隱藏或系統檔案",
                "Thumbs.db": "隱藏或系統檔案",
                "movie.mp4.crdownload": "尚未下載完成或暫存檔",
                "download.part": "尚未下載完成或暫存檔",
                "scratch.tmp": "尚未下載完成或暫存檔",
            },
        )
        self.assertTrue((self.downloads / "既有資料夾" / "inside.pdf").is_file())

    @unittest.skipUnless(os.name == "nt", "Windows 隱藏屬性")
    def test_windows_hidden_attribute_is_skipped(self) -> None:
        import ctypes

        secret = self.make_file("secret.pdf")
        ctypes.windll.kernel32.SetFileAttributesW(str(secret), 0x2)
        plan = build_plan(self.downloads)
        self.assertEqual(plan.moves, [])
        self.assertEqual(
            [(item.path.name, item.reason) for item in plan.skipped],
            [("secret.pdf", "隱藏或系統檔案")],
        )


class ExecutePlanTests(CoreTestCase):
    def test_target_created_after_planning_is_not_overwritten(self) -> None:
        source = self.make_file("photo.png", "incoming")
        plan = build_plan(self.downloads)
        self.assertEqual(
            self.relative_destination(plan.moves[0].destination),
            "圖片/photo.png",
        )
        blocker = self.make_file("圖片/photo.png", "blocker")

        outcomes = execute_plan(plan)

        self.assertEqual(outcomes[0].status, OutcomeStatus.MOVED)
        self.assertEqual(outcomes[0].destination, self.downloads / "圖片" / "photo (1).png")
        self.assertFalse(source.exists())
        self.assertEqual(blocker.read_text(encoding="utf-8"), "blocker")
        self.assertEqual(
            (self.downloads / "圖片" / "photo (1).png").read_text(encoding="utf-8"),
            "incoming",
        )

    def test_move_failure_keeps_file_and_continues_with_others(self) -> None:
        broken_source = self.make_file("first.pdf", "first")
        good_source = self.make_file("second.pdf", "second")
        plan = build_plan(self.downloads)
        broken_source.unlink()

        outcomes = execute_plan(plan)

        by_name = {outcome.source.name: outcome for outcome in outcomes}
        self.assertEqual(by_name["first.pdf"].status, OutcomeStatus.SKIPPED)
        self.assertIn("檔案已不存在", by_name["first.pdf"].message)
        self.assertEqual(by_name["second.pdf"].status, OutcomeStatus.MOVED)
        self.assertTrue((self.downloads / "文件" / "second.pdf").is_file())
        self.assertFalse(good_source.exists())

    @unittest.skipUnless(os.name == "nt", "Windows 檔案鎖偵測")
    def test_file_in_use_is_skipped_then_moves_after_unlock(self) -> None:
        locked = self.make_file("locked.pdf", "locked")
        plan = build_plan(self.downloads)

        with open(locked, "r+b"):
            outcomes = execute_plan(plan)

        self.assertEqual(len(outcomes), 1)
        self.assertEqual(outcomes[0].status, OutcomeStatus.SKIPPED)
        self.assertIn("檔案正在使用中", outcomes[0].message)
        self.assertTrue(locked.is_file())
        self.assertFalse((self.downloads / "文件" / "locked.pdf").exists())

        outcomes_after_unlock = execute_plan(plan)
        self.assertEqual(outcomes_after_unlock[0].status, OutcomeStatus.MOVED)
        self.assertEqual(
            (self.downloads / "文件" / "locked.pdf").read_text(encoding="utf-8"),
            "locked",
        )


class SourceTests(CoreTestCase):
    def test_validate_source_rejects_missing_path_and_file(self) -> None:
        with self.assertRaises(OrganizerError):
            validate_source(self.root / "missing")
        not_a_folder = self.make_file("file.txt")
        with self.assertRaises(OrganizerError):
            validate_source(not_a_folder)

    def test_validate_source_resolves_directory(self) -> None:
        self.assertEqual(validate_source(self.downloads), self.downloads)

    def test_default_downloads_dir_is_absolute(self) -> None:
        default = default_downloads_dir()
        self.assertTrue(default.is_absolute())
        self.assertTrue(default.name)


if __name__ == "__main__":
    unittest.main()
