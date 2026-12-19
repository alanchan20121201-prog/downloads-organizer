"""Typer CLI 的端到端測試。"""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from typer.testing import CliRunner

from downloads_organizer import __version__
from downloads_organizer.cli import app

runner = CliRunner()


class CliTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.downloads = self.root / "Downloads"
        self.downloads.mkdir()
        self.log_path = self.root / "state" / "history.jsonl"

    def make_file(self, name: str, content: str = "data", mtime: float | None = None) -> Path:
        path = self.downloads / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    def invoke(self, *args: str):
        return runner.invoke(app, list(args))

    def test_help_and_version(self) -> None:
        help_result = self.invoke("--help")
        self.assertEqual(help_result.exit_code, 0, help_result.output)
        for option in ("--dry-run", "--undo", "--older-than", "--log-file"):
            self.assertIn(option, help_result.output)

        version_result = self.invoke("--version")
        self.assertEqual(version_result.exit_code, 0, version_result.output)
        self.assertIn(__version__, version_result.output)

    def test_dry_run_previews_without_moving_or_logging(self) -> None:
        self.make_file("setup.exe")
        self.make_file("photo.jpg")
        self.make_file("notes.xyz")
        self.make_file(".hidden.txt")

        result = self.invoke(str(self.downloads), "--dry-run", "--log-file", str(self.log_path))

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("[預覽] setup.exe -> 安裝包\\setup.exe", result.output)
        self.assertIn("[預覽] photo.jpg -> 圖片\\photo.jpg", result.output)
        self.assertIn("[預覽] notes.xyz -> 其他\\notes.xyz", result.output)
        self.assertIn("[略過] .hidden.txt（隱藏或系統檔案）", result.output)
        self.assertIn("模式：預覽（--dry-run）", result.output)
        self.assertIn("預計移動 3 個檔案；略過 1 個。", result.output)
        self.assertTrue((self.downloads / "setup.exe").is_file())
        self.assertFalse((self.downloads / "安裝包").exists())
        self.assertFalse(self.log_path.exists())

    def test_organize_then_undo(self) -> None:
        self.make_file("setup.exe", "installer")
        self.make_file("photo.jpg", "image")

        organize_result = self.invoke(
            str(self.downloads), "--log-file", str(self.log_path)
        )
        self.assertEqual(organize_result.exit_code, 0, organize_result.output)
        self.assertIn("[移動] setup.exe -> 安裝包\\setup.exe", organize_result.output)
        self.assertIn("已移動 2 個檔案；略過 0 個；失敗 0 個。", organize_result.output)
        self.assertTrue((self.downloads / "安裝包" / "setup.exe").is_file())
        self.assertTrue((self.downloads / "圖片" / "photo.jpg").is_file())
        self.assertTrue(self.log_path.is_file())

        undo_result = self.invoke(str(self.downloads), "--undo", "--log-file", str(self.log_path))
        self.assertEqual(undo_result.exit_code, 0, undo_result.output)
        self.assertIn("[復原]", undo_result.output)
        self.assertIn("已復原 2 個檔案；略過 0 個；失敗 0 個。", undo_result.output)
        self.assertEqual((self.downloads / "setup.exe").read_text(encoding="utf-8"), "installer")
        self.assertEqual((self.downloads / "photo.jpg").read_text(encoding="utf-8"), "image")
        self.assertFalse((self.downloads / "安裝包" / "setup.exe").exists())

        again_result = self.invoke(str(self.downloads), "--undo", "--log-file", str(self.log_path))
        self.assertEqual(again_result.exit_code, 0, again_result.output)
        self.assertIn("沒有可復原的整理記錄。", again_result.output)

    def test_undo_dry_run_previews_without_changing_state(self) -> None:
        self.make_file("photo.jpg")
        organize_result = self.invoke(str(self.downloads), "--log-file", str(self.log_path))
        self.assertEqual(organize_result.exit_code, 0, organize_result.output)
        log_before = self.log_path.read_text(encoding="utf-8")

        result = self.invoke(
            str(self.downloads), "--undo", "--dry-run", "--log-file", str(self.log_path)
        )

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("[預覽] 復原", result.output)
        self.assertIn("預計復原 1 個檔案；略過 0 個；失敗 0 個。", result.output)
        self.assertTrue((self.downloads / "圖片" / "photo.jpg").is_file())
        self.assertFalse((self.downloads / "photo.jpg").exists())
        self.assertEqual(self.log_path.read_text(encoding="utf-8"), log_before)

    def test_older_than_archives_old_files(self) -> None:
        now = datetime.now().astimezone()
        old_time = (now - timedelta(days=40)).timestamp()
        recent_time = (now - timedelta(days=2)).timestamp()
        self.make_file("old.pdf", "old", mtime=old_time)
        self.make_file("new.pdf", "new", mtime=recent_time)
        expected_month = datetime.fromtimestamp(old_time).strftime("%Y-%m")

        result = self.invoke(
            str(self.downloads),
            "--older-than",
            "30",
            "--log-file",
            str(self.log_path),
        )

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("舊檔歸檔：修改時間超過 30 天", result.output)
        self.assertTrue(
            (self.downloads / "舊檔案" / expected_month / "文件" / "old.pdf").is_file()
        )
        self.assertTrue((self.downloads / "文件" / "new.pdf").is_file())
        self.assertIn("已移動 2 個檔案", result.output)

    def test_invalid_arguments_and_missing_source_fail_loudly(self) -> None:
        combination = self.invoke(
            str(self.downloads), "--undo", "--older-than", "30", "--log-file", str(self.log_path)
        )
        self.assertNotEqual(combination.exit_code, 0)
        self.assertIn("--older-than", combination.output)

        negative = self.invoke(str(self.downloads), "--older-than", "-1")
        self.assertNotEqual(negative.exit_code, 0)
        self.assertIn("--older-than", negative.output)

        missing = self.invoke(str(self.root / "missing"), "--dry-run")
        self.assertEqual(missing.exit_code, 1)
        self.assertIn("來源資料夾不存在", missing.output)

    def test_empty_folder_reports_nothing_to_do(self) -> None:
        result = self.invoke(str(self.downloads), "--dry-run")
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("沒有需要整理的檔案。", result.output)

    def test_corrupt_log_fails_loudly(self) -> None:
        self.log_path.parent.mkdir(parents=True)
        self.log_path.write_text("{broken\n", encoding="utf-8")

        result = self.invoke(str(self.downloads), "--undo", "--log-file", str(self.log_path))

        self.assertEqual(result.exit_code, 1)
        self.assertIn("錯誤：復原失敗", result.output)
        self.assertIn("移動日誌格式錯誤", result.output)

    @unittest.skipUnless(os.name == "nt", "Windows 檔案鎖偵測")
    def test_locked_file_is_skipped_and_run_still_succeeds(self) -> None:
        locked = self.make_file("locked.pdf")
        self.make_file("free.txt")

        with open(locked, "r+b"):
            result = self.invoke(str(self.downloads), "--log-file", str(self.log_path))

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("[略過] locked.pdf（檔案正在使用中）", result.output)
        self.assertIn("[移動] free.txt -> 文件\\free.txt", result.output)
        self.assertIn("已移動 1 個檔案；略過 1 個；失敗 0 個。", result.output)
        self.assertTrue(locked.is_file())
        self.assertFalse((self.downloads / "文件" / "locked.pdf").exists())
        self.assertTrue((self.downloads / "文件" / "free.txt").is_file())

    @unittest.skipUnless(os.name == "nt", "Windows 檔案鎖偵測")
    def test_failed_undo_exits_nonzero_and_can_be_retried(self) -> None:
        self.make_file("locked.pdf", "locked")
        organize_result = self.invoke(str(self.downloads), "--log-file", str(self.log_path))
        self.assertEqual(organize_result.exit_code, 0, organize_result.output)
        moved = self.downloads / "文件" / "locked.pdf"

        with open(moved, "r+b"):
            failed_result = self.invoke(
                str(self.downloads), "--undo", "--log-file", str(self.log_path)
            )

        self.assertEqual(failed_result.exit_code, 1, failed_result.output)
        self.assertIn("[失敗]", failed_result.output)
        self.assertIn("已復原 0 個檔案；略過 0 個；失敗 1 個。", failed_result.output)
        self.assertTrue(moved.is_file())
        self.assertFalse((self.downloads / "locked.pdf").exists())

        retry_result = self.invoke(
            str(self.downloads), "--undo", "--log-file", str(self.log_path)
        )
        self.assertEqual(retry_result.exit_code, 0, retry_result.output)
        self.assertIn("已復原 1 個檔案；略過 0 個；失敗 0 個。", retry_result.output)
        self.assertEqual((self.downloads / "locked.pdf").read_text(encoding="utf-8"), "locked")
        self.assertFalse(moved.exists())

    def test_default_downloads_dir_is_used_when_source_omitted(self) -> None:
        self.make_file("photo.jpg")
        with mock.patch(
            "downloads_organizer.cli.default_downloads_dir", return_value=self.downloads
        ):
            result = self.invoke("--dry-run")
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("來源目錄：", result.output)
        self.assertIn("[預覽] photo.jpg -> 圖片\\photo.jpg", result.output)


if __name__ == "__main__":
    unittest.main()
