# 下載整理器（Downloads Organizer）

一個為 Windows 11 設計的安全下載資料夾整理工具：掃描 Downloads 最上層的檔案，依類型放入子資料夾，並可把舊檔案依修改月份歸檔。提供 Typer 命令列介面與 PySide6 桌面介面。

## 功能

- 依副檔名分成 7 類：安裝包、圖片、文件、壓縮檔、音視頻、代碼、其他
- `--dry-run` 預覽，不移動檔案也不寫日誌
- `--undo` 復原最近一次整理（可搭配 `--dry-run` 預覽）
- `--older-than N` 把修改時間超過 N 天的檔案歸檔到 `舊檔案\YYYY-MM\<分類>\`
- **不刪除、不覆蓋任何檔案**：只做同磁碟 rename；重名自動加序號
- 略過使用中的檔案、隱藏／系統檔案、符號連結、未完成下載與暫存檔
- 每次實際移動寫入 JSON Lines 日誌，可搭配 `--log-file` 自訂位置
- PySide6 桌面介面：預覽、開始整理（需確認）、復原上次整理

## 分類規則

| 子資料夾 | 常見副檔名（節錄） |
| --- | --- |
| `安裝包` | `.exe` `.msi` `.msix` `.appx` `.msp` `.msu` `.iso` `.img` `.apk` `.dmg` `.pkg` `.deb` `.rpm` |
| `圖片` | `.jpg` `.jpeg` `.png` `.gif` `.bmp` `.webp` `.svg` `.ico` `.tif` `.heic` `.avif` `.psd` |
| `文件` | `.pdf` `.doc` `.docx` `.xls` `.xlsx` `.ppt` `.pptx` `.txt` `.rtf` `.md` `.csv` `.epub` |
| `壓縮檔` | `.zip` `.rar` `.7z` `.tar` `.gz` `.bz2` `.xz` `.tgz` `.zst` `.cab` `.jar` `.whl` |
| `音視頻` | `.mp3` `.wav` `.flac` `.aac` `.ogg` `.m4a` `.mp4` `.mkv` `.avi` `.mov` `.wmv` `.webm` |
| `代碼` | `.py` `.ipynb` `.js` `.ts` `.java` `.c` `.cpp` `.cs` `.go` `.rs` `.html` `.css` `.json` `.yaml` `.xml` `.ps1` |
| `其他` | 以上未列出、沒有副檔名，或無法辨識的檔案 |

完整副檔名清單見 [`src/downloads_organizer/categories.py`](src/downloads_organizer/categories.py)。副檔名比對不分大小寫。

## 安裝

需求：Windows 11、Python 3.12。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[gui]"
```

- 只使用 CLI：把最後一行改成 `python -m pip install -e .`
- 桌面介面需要 `gui` extra（PySide6）
- 若 PowerShell 不允許啟用虛擬環境，可改用 `.\.venv\Scripts\python.exe -m pip install -e ".[gui]"`，之後以 `.\.venv\Scripts\python.exe` 執行

## 命令列用法

```powershell
# 預覽預設 Downloads 資料夾（不移動任何檔案）
downloads-organizer --dry-run

# 實際整理
downloads-organizer

# 預覽舊檔歸檔：修改時間超過 30 天的檔案
downloads-organizer --older-than 30 --dry-run

# 實際整理並歸檔舊檔
downloads-organizer --older-than 30

# 預覽復原（不移動、不寫日誌）
downloads-organizer --undo --dry-run

# 復原最近一次整理
downloads-organizer --undo

# 指定其他資料夾與自訂日誌檔
downloads-organizer "D:\Downloads" --dry-run
downloads-organizer "D:\Downloads" --undo --log-file "D:\logs\downloads-history.jsonl"
```

| 參數／選項 | 說明 |
| --- | --- |
| `SOURCE`（可省略） | 要整理的資料夾；省略時使用 Windows 的 Downloads 已知資料夾（`SHGetKnownFolderPath`），失敗才退回 `~/Downloads` |
| `--dry-run`、`-n` | 只預覽結果，不移動檔案、不建立資料夾、不寫入日誌 |
| `--undo` | 復原最近一個仍有待復原移動的批次；可搭配 `--dry-run` |
| `--older-than N`、`-o N` | 把修改時間超過 N 天的檔案歸檔；N 必須 ≥ 0，不可與 `--undo` 同時使用 |
| `--log-file PATH` | 自訂移動日誌檔位置 |
| `--version` | 顯示版本 |

結束碼：`0` 表示正常完成（包含略過使用中檔案或沒有檔案可整理）；`1` 表示來源錯誤、復原失敗、移動失敗或日誌寫入失敗；`2` 表示命令列參數錯誤。

## 舊檔案歸檔

指定 `--older-than N` 時，修改時間**嚴格早於**「現在 - N 天」的檔案會移到：

```text
<來源資料夾>\舊檔案\YYYY-MM\<分類>\<檔名>
```

`YYYY-MM` 依檔案修改時間的本地時區月份。未指定 `--older-than` 時，所有檔案照常依類型分類。`--older-than 0` 會歸檔所有修改時間早於現在的檔案；修改時間在未來的檔案不會被歸檔。

## 復原與移動日誌

- 日誌採 JSON Lines 追加寫入；預設位置為 `%LOCALAPPDATA%\downloads-organizer\history\<來源路徑雜湊>.jsonl`，不放在 Downloads 裡。每個來源資料夾有獨立日誌，`--log-file` 可覆寫。
- 日誌包含兩種類型的記錄：`batch`（實際移動的來源與目的地）與 `undo`（已復原、已遺失、失敗的項目）。
- `--undo` 依移動的反向順序復原最近一個仍有待復原移動的批次。若原檔名已被占用，會在來源資料夾自動加序號（例如 `photo (1).jpg`），不覆蓋新檔案。
- 要復原的檔案已不存在時，該項目記為「略過」並從待復原清單移除，之後可繼續復原更早的批次。
- 因檔案占用或權限不足而失敗的項目會留在待復原清單，排除問題後再次執行 `--undo` 即可重試。
- 日誌格式損毀時會明確報錯（結束碼 1），不會靜默忽略。

## 安全保證與略過規則

- 只掃描來源資料夾**最上層**的檔案；所有子資料夾（包含既有分類資料夾）都不會被遞迴處理。
- 不刪除、不覆寫：同名時依序使用 `檔名 (1).副檔名`、`檔名 (2).副檔名`…；`.tar.gz`、`.tar.bz2` 等複合副檔名視為一體（例如 `backup (1).tar.gz`）。
- 以下項目會略過並保持原狀：
  - 名稱以 `.` 開頭、`desktop.ini`、`Thumbs.db`，以及 Windows 標記為隱藏或系統的檔案
  - 符號連結
  - 未完成下載或暫存檔：`.crdownload`、`.part`、`.partial`、`.download`、`.opdownload`、`.tmp`
  - 使用中的檔案
- 使用中偵測：Windows 上以 `CreateFileW` 要求 `DELETE` 權限、零共享模式探測，不讀取檔案內容；實際移動時若發生 `PermissionError`（占用或無權限）也會略過並保持原狀。
- 移動只使用 `os.rename`（同磁碟 rename），不會用「複製後刪除」模擬移動。若分類資料夾被改指向其他磁碟而無法 rename，會回報失敗，不會刪除來源檔案。
- 單一檔案失敗不影響其他檔案；有任何檔案失敗時 CLI 結束碼為 1。

## 桌面介面（PySide6）

安裝 `gui` extra 後執行：

```powershell
downloads-organizer-gui
```

或 `.\.venv\Scripts\python.exe -m downloads_organizer.gui`。

1. 選擇或輸入要整理的資料夾（預設為 Windows 的 Downloads）。
2. 可勾選「歸檔舊檔案」並設定天數。
3. 按「預覽」查看預計移動與略過的項目。
4. 按「開始整理」並確認後才會實際移動；完成後列表顯示結果。
5. 按「復原上次整理」並確認後，復原最近一批移動。

桌面介面與 CLI 共用同一套核心邏輯與預設日誌位置。

## 專案結構

```text
downloads-organizer/
├─ src/downloads_organizer/
│  ├─ __init__.py       # 版本
│  ├─ __main__.py       # python -m downloads_organizer
│  ├─ categories.py     # 分類與副檔名對應
│  ├─ core.py           # 掃描、計畫、移動、復原、Windows 檔案鎖探測
│  ├─ history.py        # JSON Lines 日誌與待復原批次
│  ├─ cli.py            # Typer CLI
│  └─ gui.py            # PySide6 桌面介面
├─ tests/
│  ├─ test_categories.py
│  ├─ test_core.py
│  ├─ test_undo.py
│  └─ test_cli.py
├─ pyproject.toml
├─ README.md
├─ LICENSE
└─ .gitignore
```

## 開發與測試

專案使用標準庫 `unittest`，不需要 pytest。先完成 editable 安裝（見「安裝」），再執行：

```powershell
python -m unittest discover -s tests -v
```

未安裝套件時，也可在該次 PowerShell 工作階段暫時指定路徑：

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

部分檔案鎖測試僅適用於 Windows；在其他作業系統會被標記為 skipped。

## 授權

[MIT](LICENSE)
