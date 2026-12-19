"""Typer 命令列介面。"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer

from . import __version__
from .core import (
    ARCHIVE_FOLDER_NAME,
    MoveOutcome,
    OrganizerError,
    OutcomeStatus,
    UndoReport,
    UndoStatus,
    build_plan,
    default_downloads_dir,
    execute_plan,
    undo_last,
    validate_source,
)
from .history import HistoryError, LoggedMove, append_batch, default_log_path

app = typer.Typer(
    add_completion=False,
    rich_markup_mode=None,
    help="掃描 Windows 的 Downloads 資料夾，依檔案類型與修改時間整理檔案；不刪除任何檔案。",
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"downloads-organizer {__version__}")
        raise typer.Exit()


def _fail(message: str) -> None:
    typer.echo(f"錯誤：{message}", err=True)


def _print_undo_report(report: UndoReport) -> None:
    typer.echo(f"復原批次：{report.batch_timestamp}（{len(report.actions)} 個檔案）")
    if report.dry_run:
        typer.echo("模式：預覽（--dry-run），不會移動任何檔案。")
    counts = {"restored": 0, "missing": 0, "failed": 0}
    for action in report.actions:
        counts[action.status.value] += 1
        if action.status is UndoStatus.RESTORED:
            prefix = "[預覽] 復原" if report.dry_run else "[復原]"
            typer.echo(f"{prefix} {action.current_path} -> {action.restore_to}")
        elif action.status is UndoStatus.MISSING:
            typer.echo(f"[略過] {action.current_path}（{action.message}）")
        else:
            typer.echo(f"[失敗] {action.current_path}（{action.message}）")
    verb = "預計復原" if report.dry_run else "已復原"
    typer.echo(
        f"{verb} {counts['restored']} 個檔案；略過 {counts['missing']} 個；失敗 {counts['failed']} 個。"
    )


@app.command()
def main(
    source: Annotated[
        Optional[Path],
        typer.Argument(help="要整理的資料夾；省略時使用 Windows 的 Downloads 資料夾。"),
    ] = None,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", "-n", help="只預覽結果，不移動檔案、不寫入日誌。"),
    ] = False,
    undo: Annotated[
        bool,
        typer.Option("--undo", help="復原最近一次可撤銷的整理；可搭配 --dry-run 預覽。"),
    ] = False,
    older_than: Annotated[
        Optional[int],
        typer.Option(
            "--older-than",
            "-o",
            min=0,
            help="把修改時間超過 N 天的檔案歸檔到「舊檔案/YYYY-MM/分類」。",
        ),
    ] = None,
    log_file: Annotated[
        Optional[Path],
        typer.Option("--log-file", help="自訂移動日誌檔路徑。"),
    ] = None,
    version: Annotated[
        Optional[bool],
        typer.Option("--version", callback=_version_callback, is_eager=True, help="顯示版本並結束。"),
    ] = None,
) -> None:
    """整理下載資料夾。"""
    if undo and older_than is not None:
        raise typer.BadParameter("--older-than 不可與 --undo 同時使用。", param_hint="--older-than")

    try:
        source_dir = validate_source(source if source is not None else default_downloads_dir())
    except OrganizerError as exc:
        _fail(str(exc))
        raise typer.Exit(code=1) from exc

    log_path = (
        log_file.expanduser().resolve()
        if log_file is not None
        else default_log_path(source_dir)
    )

    if undo:
        _run_undo(source_dir, log_path, dry_run)
        return
    _run_organize(source_dir, log_path, dry_run=dry_run, older_than=older_than)


def _run_undo(source_dir: Path, log_path: Path, dry_run: bool) -> None:
    typer.echo(f"來源目錄：{source_dir}")
    typer.echo(f"日誌檔：{log_path}")
    try:
        report = undo_last(log_path, dry_run=dry_run)
    except (HistoryError, OSError) as exc:
        _fail(f"復原失敗：{exc}")
        raise typer.Exit(code=1) from exc
    if report is None:
        typer.echo("沒有可復原的整理記錄。")
        return
    _print_undo_report(report)
    if not report.dry_run and any(action.status is UndoStatus.FAILED for action in report.actions):
        raise typer.Exit(code=1)


def _run_organize(
    source_dir: Path, log_path: Path, *, dry_run: bool, older_than: int | None
) -> None:
    try:
        plan = build_plan(source_dir, older_than_days=older_than)
    except (OrganizerError, OSError) as exc:
        _fail(str(exc))
        raise typer.Exit(code=1) from exc

    typer.echo(f"來源目錄：{plan.source_dir}")
    if older_than is not None:
        typer.echo(
            f"舊檔歸檔：修改時間超過 {older_than} 天 -> "
            f"{ARCHIVE_FOLDER_NAME}\\YYYY-MM\\<分類>"
        )

    outcomes: list[MoveOutcome]
    if dry_run:
        typer.echo("模式：預覽（--dry-run），不會移動任何檔案。")
        for move in plan.moves:
            relative = move.destination.relative_to(plan.source_dir)
            typer.echo(f"[預覽] {move.source.name} -> {relative}")
        for item in plan.skipped:
            typer.echo(f"[略過] {item.path.name}（{item.reason}）")
        if not plan.moves and not plan.skipped:
            typer.echo("沒有需要整理的檔案。")
            return
        typer.echo(f"預計移動 {len(plan.moves)} 個檔案；略過 {len(plan.skipped)} 個。")
        return

    outcomes = execute_plan(plan)
    moved_moves: list[LoggedMove] = []
    skipped_by_execute = 0
    failed_count = 0
    for outcome in outcomes:
        if outcome.status is OutcomeStatus.MOVED and outcome.destination is not None:
            relative = outcome.destination.relative_to(plan.source_dir)
            typer.echo(f"[移動] {outcome.source.name} -> {relative}")
            moved_moves.append(
                LoggedMove(
                    source=outcome.source,
                    destination=outcome.destination,
                    category=outcome.category.value,
                )
            )
        elif outcome.status is OutcomeStatus.SKIPPED:
            skipped_by_execute += 1
            typer.echo(f"[略過] {outcome.source.name}（{outcome.message}）")
        else:
            failed_count += 1
            typer.echo(f"[失敗] {outcome.source.name}（{outcome.message}）")
    for item in plan.skipped:
        typer.echo(f"[略過] {item.path.name}（{item.reason}）")

    skipped_count = len(plan.skipped) + skipped_by_execute
    if not moved_moves and skipped_count == 0 and failed_count == 0:
        typer.echo("沒有需要整理的檔案。")
        return
    typer.echo(
        f"已移動 {len(moved_moves)} 個檔案；略過 {skipped_count} 個；失敗 {failed_count} 個。"
    )

    log_error: OSError | None = None
    if moved_moves:
        try:
            append_batch(log_path, plan.source_dir, moved_moves)
        except OSError as exc:
            log_error = exc
        else:
            typer.echo(f"日誌：{log_path}")
    if log_error is not None:
        _fail(f"檔案已移動，但寫入移動日誌失敗：{log_error}")
        raise typer.Exit(code=1)
    if failed_count:
        raise typer.Exit(code=1)
