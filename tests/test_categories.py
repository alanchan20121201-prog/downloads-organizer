"""分類規則與檔名拆解的單元測試。"""

from __future__ import annotations

import unittest

from downloads_organizer.categories import Category, category_for, split_name


class CategoryTests(unittest.TestCase):
    def test_category_names_and_order(self) -> None:
        self.assertEqual(
            [category.value for category in Category],
            ["安裝包", "圖片", "文件", "壓縮檔", "音視頻", "代碼", "其他"],
        )

    def test_common_extensions_are_classified(self) -> None:
        samples = {
            "setup.exe": Category.INSTALLERS,
            "APP.MSI": Category.INSTALLERS,
            "photo.JPG": Category.IMAGES,
            "screenshot.png": Category.IMAGES,
            "report.pdf": Category.DOCUMENTS,
            "sheet.xlsx": Category.DOCUMENTS,
            "archive.7z": Category.ARCHIVES,
            "backup.tar.gz": Category.ARCHIVES,
            "song.mp3": Category.MEDIA,
            "movie.MKV": Category.MEDIA,
            "script.py": Category.CODE,
            "Main.java": Category.CODE,
            "package.json": Category.CODE,
            "README": Category.OTHER,
            "unknown.xyz": Category.OTHER,
        }
        for filename, expected in samples.items():
            with self.subTest(filename=filename):
                self.assertIs(category_for(filename), expected)
                self.assertIs(category_for(f"C:/Downloads/{filename}"), expected)

    def test_split_name_keeps_compound_archive_suffix(self) -> None:
        self.assertEqual(split_name("backup.tar.gz"), ("backup", ".tar.gz"))
        self.assertEqual(split_name("BACKUP.TAR.GZ"), ("BACKUP", ".TAR.GZ"))
        self.assertEqual(split_name("data.tar.bz2"), ("data", ".tar.bz2"))
        self.assertEqual(split_name("photo.jpg"), ("photo", ".jpg"))
        self.assertEqual(split_name("a.b.c.zip"), ("a.b.c", ".zip"))
        self.assertEqual(split_name("README"), ("README", ""))


if __name__ == "__main__":
    unittest.main()
