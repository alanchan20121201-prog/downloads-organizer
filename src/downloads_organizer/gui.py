"""PySide6 桌面介面。"""

from __future__ import annotations

import sys
from contextlib import contextmanager
from collections.abc import Iterator
from pathlib import Path

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QAbstractItemView,
        QApplication,
        QCheckBox,
        QFileDialog,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QPushButton,
        QSpinBox,
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover - 取決於是否安裝 GUI 額外相依
    raise SystemExit('找不到 PySide6。請先執行：pip install -e ".[gui]"') from exc

from . import __version__
from .core import (
    OrganizerError,
    OrganizationPlan,
    OutcomeStatus,
    UndoReport,
    UndoStatus,
    build_plan,
    default_downloads_dir,
    execute_plan,
    undo_last,
    validate_source,
)
from .history import HistoryError, LoggedMove, append_batch, default_log_path, get_pending_batch


@contextmanager
def _wait_cursor() -> Iterator[None]:
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        yield
    finally:
        QApplication.restoreOverrideCursor()


def _relative_text(path: Path, base: Path) -> str:
    try:
        return str(path.relative_to(base))
    except ValueError:
        return str(path)


class OrganizerWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"下載整理器 {__version__}")
        self.resize(1040, 640)

        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        source_row = QHBoxLayout()
        source_row.addWidget(QLabel("Downloads 資料夾："))
        self.source_edit = QLineEdit(str(default_downloads_dir()), self)
        self.source_edit.setObjectName("sourceEdit")
        self.source_edit.setPlaceholderText("選擇或輸入要整理的資料夾路徑")
        self.browse_button = QPushButton("選擇資料夾…", self)
        self.browse_button.setObjectName("browseButton")
        self.browse_button.clicked.connect(self._choose_source)
        source_row.addWidget(self.source_edit, 1)
        source_row.addWidget(self.browse_button)
        layout.addLayout(source_row)

        options_row = QHBoxLayout()
        self.archive_check = QCheckBox("歸檔舊檔案（修改時間超過", self)
        self.archive_check.setObjectName("archiveCheck")
        self.archive_spin = QSpinBox(self)
        self.archive_spin.setObjectName("archiveSpin")
        self.archive_spin.setRange(1, 3650)
        self.archive_spin.setValue(30)
        self.archive_spin.setSuffix(" 天）")
        self.archive_spin.setEnabled(False)
        self.archive_check.toggled.connect(self.archive_spin.setEnabled)
        self.preview_button = QPushButton("預覽", self)
        self.preview_button.setObjectName("previewButton")
        self.preview_button.clicked.connect(self.preview)
        self.organize_button = QPushButton("開始整理", self)
        self.organize_button.setObjectName("organizeButton")
        self.organize_button.clicked.connect(self.organize)
        self.undo_button = QPushButton("復原上次整理", self)
        self.undo_button.setObjectName("undoButton")
        self.undo_button.clicked.connect(self.undo_last)
        options_row.addWidget(self.archive_check)
        options_row.addWidget(self.archive_spin)
        options_row.addStretch(1)
        options_row.addWidget(self.preview_button)
        options_row.addWidget(self.organize_button)
        options_row.addWidget(self.undo_button)
        layout.addLayout(options_row)

        hint = QLabel(
            "先按「預覽」確認結果；「開始整理」才會實際移動檔案。"
            "不會刪除或覆蓋檔案，重名會自動加序號，使用中的檔案會略過。",
            self,
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.table = QTableWidget(0, 4, self)
        self.table.setObjectName("resultTable")
        self.table.setHorizontalHeaderLabels(["動作", "分類", "檔案", "目的地／原因"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 92)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(1, 80)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(2, 230)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)

        self.setCentralWidget(central)
        self.statusBar().showMessage("請選擇資料夾，先按「預覽」查看整理結果。")

    def _choose_source(self) -> None:
        start = self.source_edit.text().strip().strip('"') or str(Path.home())
        chosen = QFileDialog.getExistingDirectory(
            self,
            "選擇 Downloads 資料夾",
            start,
            QFileDialog.Option.ShowDirsOnly,
        )
        if chosen:
            self.source_edit.setText(chosen)

    def _source(self) -> Path | None:
        raw = self.source_edit.text().strip().strip('"')
        if not raw:
            QMessageBox.warning(self, "路徑錯誤", "請選擇或輸入要整理的資料夾。")
            return None
        try:
            return validate_source(raw)
        except OrganizerError as exc:
            QMessageBox.warning(self, "路徑錯誤", str(exc))
            return None

    def _older_than_days(self) -> int | None:
        if self.archive_check.isChecked():
            return self.archive_spin.value()
        return None

    def _set_rows(self, rows: list[tuple[str, str, str, str]]) -> None:
        self.table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            for column_index, text in enumerate(row):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row_index, column_index, item)

    def _show_plan(self, plan: OrganizationPlan, *, preview: bool = True) -> None:
        rows: list[tuple[str, str, str, str]] = []
        for move in plan.moves:
            rows.append(
                (
                    "預計移動" if preview else "待移動",
                    move.category.value,
                    move.source.name,
                    str(move.destination.relative_to(plan.source_dir)),
                )
            )
        for item in plan.skipped:
            rows.append(("略過", "—", item.path.name, item.reason))
        self._set_rows(rows)
        if not plan.moves and not plan.skipped:
            self.statusBar().showMessage("沒有需要整理的檔案。")
            return
        verb = "預計移動" if preview else "可移動"
        self.statusBar().showMessage(
            f"{verb} {len(plan.moves)} 個檔案；略過 {len(plan.skipped)} 個。"
        )

    def preview(self) -> None:
        source = self._source()
        if source is None:
            return
        try:
            with _wait_cursor():
                plan = build_plan(source, older_than_days=self._older_than_days())
        except (OrganizerError, OSError) as exc:
            QMessageBox.critical(self, "預覽失敗", str(exc))
            return
        self._show_plan(plan, preview=True)

    def organize(self) -> None:
        source = self._source()
        if source is None:
            return
        try:
            with _wait_cursor():
                plan = build_plan(source, older_than_days=self._older_than_days())
        except (OrganizerError, OSError) as exc:
            QMessageBox.critical(self, "掃描失敗", str(exc))
            return
        if not plan.moves:
            self._show_plan(plan, preview=True)
            return
        answer = QMessageBox.question(
            self,
            "確認整理",
            f"要將 {len(plan.moves)} 個檔案移動到分類資料夾嗎？\n\n"
            "不會刪除或覆蓋任何檔案；之後可用「復原上次整理」還原。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            self.statusBar().showMessage("已取消整理。")
            return

        log_path = default_log_path(source)
        with _wait_cursor():
            outcomes = execute_plan(plan)
        moved_moves: list[LoggedMove] = []
        rows: list[tuple[str, str, str, str]] = []
        skipped_count = 0
        failed_count = 0
        for outcome in outcomes:
            if outcome.status is OutcomeStatus.MOVED and outcome.destination is not None:
                moved_moves.append(
                    LoggedMove(
                        source=outcome.source,
                        destination=outcome.destination,
                        category=outcome.category.value,
                    )
                )
                rows.append(
                    (
                        "已移動",
                        outcome.category.value,
                        outcome.source.name,
                        _relative_text(outcome.destination, plan.source_dir),
                    )
                )
            elif outcome.status is OutcomeStatus.SKIPPED:
                skipped_count += 1
                rows.append(("略過", outcome.category.value, outcome.source.name, outcome.message))
            else:
                failed_count += 1
                rows.append(("失敗", outcome.category.value, outcome.source.name, outcome.message))
        for item in plan.skipped:
            skipped_count += 1
            rows.append(("略過", "—", item.path.name, item.reason))
        self._set_rows(rows)

        log_error: OSError | None = None
        if moved_moves:
            try:
                append_batch(log_path, plan.source_dir, moved_moves)
            except OSError as exc:
                log_error = exc
        summary = (
            f"已移動 {len(moved_moves)} 個檔案；略過 {skipped_count} 個；失敗 {failed_count} 個。"
        )
        self.statusBar().showMessage(summary)
        if log_error is not None:
            QMessageBox.critical(
                self,
                "日誌寫入失敗",
                f"檔案已移動，但寫入移動日誌失敗：\n{log_error}\n\n"
                "無法保證可用「復原上次整理」還原。",
            )
        elif failed_count:
            QMessageBox.warning(self, "部分檔案失敗", f"{failed_count} 個檔案移動失敗，詳見列表。")

    def undo_last(self) -> None:
        source = self._source()
        if source is None:
            return
        log_path = default_log_path(source)
        try:
            pending = get_pending_batch(log_path)
        except (HistoryError, OSError) as exc:
            QMessageBox.critical(self, "復原失敗", str(exc))
            return
        if pending is None:
            self._set_rows([])
            self.statusBar().showMessage("沒有可復原的整理記錄。")
            QMessageBox.information(self, "沒有記錄", "找不到可復原的整理記錄。")
            return
        answer = QMessageBox.question(
            self,
            "確認復原",
            f"要復原最近一次整理的 {len(pending.moves)} 個檔案嗎？\n\n"
            "檔案會移回原資料夾；若原檔名已被占用，會自動加上序號。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            self.statusBar().showMessage("已取消復原。")
            return
        try:
            with _wait_cursor():
                report = undo_last(log_path, dry_run=False)
        except (HistoryError, OSError) as exc:
            QMessageBox.critical(self, "復原失敗", str(exc))
            return
        if report is None:
            self.statusBar().showMessage("沒有可復原的整理記錄。")
            return
        self._show_undo_report(report, source)

    def _show_undo_report(self, report: UndoReport, source: Path) -> None:
        rows: list[tuple[str, str, str, str]] = []
        restored = missing = failed = 0
        for action in report.actions:
            if action.status is UndoStatus.RESTORED and action.restore_to is not None:
                restored += 1
                rows.append(
                    (
                        "已復原",
                        action.category or "—",
                        action.current_path.name,
                        _relative_text(action.restore_to, source),
                    )
                )
            elif action.status is UndoStatus.MISSING:
                missing += 1
                rows.append(("略過", action.category or "—", action.current_path.name, action.message))
            else:
                failed += 1
                rows.append(("失敗", action.category or "—", action.current_path.name, action.message))
        self._set_rows(rows)
        summary = f"已復原 {restored} 個檔案；略過 {missing} 個；失敗 {failed} 個。"
        self.statusBar().showMessage(summary)
        if failed:
            QMessageBox.warning(
                self, "部分檔案未復原", f"{failed} 個檔案復原失敗，詳見列表；可關閉占用程式後再試。"
            )


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("下載整理器")
    app.setApplicationVersion(__version__)
    window = OrganizerWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
