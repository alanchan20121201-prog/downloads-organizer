"""檔案分類與檔名拆解。"""

from __future__ import annotations

from enum import Enum
from pathlib import Path


class Category(str, Enum):
    INSTALLERS = "安裝包"
    IMAGES = "圖片"
    DOCUMENTS = "文件"
    ARCHIVES = "壓縮檔"
    MEDIA = "音視頻"
    CODE = "代碼"
    OTHER = "其他"


_EXTENSIONS: dict[Category, frozenset[str]] = {
    Category.INSTALLERS: frozenset(
        {
            ".exe", ".msi", ".msix", ".msixbundle", ".msixupload",
            ".appx", ".appxbundle", ".appxupload", ".msp", ".msu",
            ".iso", ".img", ".apk", ".apks", ".xapk",
            ".dmg", ".pkg", ".deb", ".rpm", ".appimage",
        }
    ),
    Category.IMAGES: frozenset(
        {
            ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg",
            ".ico", ".tif", ".tiff", ".heic", ".heif", ".avif", ".psd",
            ".raw", ".cr2", ".nef", ".arw",
        }
    ),
    Category.DOCUMENTS: frozenset(
        {
            ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
            ".txt", ".rtf", ".md", ".csv", ".tsv", ".odt", ".ods", ".odp",
            ".epub", ".mobi", ".pages", ".numbers", ".key", ".wps", ".et",
            ".dps", ".chm",
        }
    ),
    Category.ARCHIVES: frozenset(
        {
            ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".tgz",
            ".tbz2", ".txz", ".zst", ".cab", ".lz", ".lzma", ".arj",
            ".jar", ".whl",
        }
    ),
    Category.MEDIA: frozenset(
        {
            ".mp3", ".wav", ".flac", ".aac", ".ogg", ".oga", ".m4a", ".wma",
            ".opus", ".aiff", ".mid", ".midi",
            ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v",
            ".mpg", ".mpeg", ".3gp", ".m2ts", ".vob", ".rmvb",
        }
    ),
    Category.CODE: frozenset(
        {
            ".py", ".pyw", ".pyi", ".ipynb", ".js", ".jsx", ".ts", ".tsx",
            ".mjs", ".cjs", ".java", ".c", ".h", ".cpp", ".hpp", ".cc",
            ".cxx", ".cs", ".go", ".rs", ".rb", ".php", ".swift", ".kt",
            ".kts", ".scala", ".lua", ".r", ".sql", ".sh", ".bash", ".zsh",
            ".fish", ".ps1", ".psm1", ".psd1", ".bat", ".cmd", ".html",
            ".htm", ".css", ".scss", ".sass", ".less", ".vue", ".svelte",
            ".json", ".jsonc", ".yaml", ".yml", ".toml", ".xml", ".xsd",
            ".xsl", ".ini", ".cfg", ".conf", ".gradle", ".dart", ".ex",
            ".exs", ".erl", ".hrl", ".hs", ".clj", ".cljs", ".pl", ".pm",
            ".m", ".mm", ".asm", ".s", ".csproj", ".sln", ".fsproj",
            ".vbproj",
        }
    ),
}

_EXTENSION_TO_CATEGORY: dict[str, Category] = {
    extension: category
    for category, extensions in _EXTENSIONS.items()
    for extension in extensions
}

_COMPOUND_SUFFIXES = (
    ".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst", ".tar.lz", ".tar.lzma",
)


def category_for(path: str | Path) -> Category:
    """依副檔名（不分大小寫）判斷分類；未知或沒有副檔名時歸為「其他」。"""
    suffix = Path(path).suffix.lower()
    return _EXTENSION_TO_CATEGORY.get(suffix, Category.OTHER)


def split_name(filename: str) -> tuple[str, str]:
    """拆出主檔名與副檔名，並把 .tar.gz 等複合副檔名視為一個整體。"""
    lower = filename.lower()
    for compound in _COMPOUND_SUFFIXES:
        if lower.endswith(compound) and len(filename) > len(compound):
            return filename[: -len(compound)], filename[-len(compound):]
    path = Path(filename)
    return path.stem, path.suffix
