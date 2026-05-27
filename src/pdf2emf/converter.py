from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

from .emf_writer import write_rgb_bitmap_emf


Mode = Literal["auto", "vector", "raster"]
LogCallback = Callable[[str], None]
ProgressCallback = Callable[[int, int], None]
DEFAULT_INKSCAPE_PATH = Path(r"D:\Inkscape\bin\inkscape.exe")


class ConversionError(Exception):
    """Base class for conversion failures."""


class MissingDependencyError(ConversionError):
    """Raised when a required local dependency is missing."""


class ConversionCancelled(ConversionError):
    """Raised when the user cancels a running conversion."""


@dataclass(frozen=True)
class ConversionOptions:
    pdf_files: tuple[Path, ...]
    output_dir: Path
    mode: Mode = "auto"
    dpi: int = 220
    page_spec: str = ""
    inkscape_path: Path | None = None


@dataclass(frozen=True)
class PageTask:
    pdf_file: Path
    page_number: int
    output_file: Path
    page_count: int


@dataclass(frozen=True)
class ConversionResult:
    converted: int
    failed: int
    output_dir: Path


def require_fitz():
    try:
        import fitz  # type: ignore[import-not-found]
    except ImportError as exc:
        raise MissingDependencyError(
            "缺少 PyMuPDF。请先运行：python -m pip install -r requirements.txt"
        ) from exc
    return fitz


def parse_page_range(page_spec: str, page_count: int) -> list[int]:
    if page_count <= 0:
        raise ValueError("PDF has no pages.")

    spec = page_spec.strip().lower()
    if spec in {"", "*", "all", "全部"}:
        return list(range(1, page_count + 1))

    normalized = (
        spec.replace("，", ",")
        .replace("；", ";")
        .replace("－", "-")
        .replace("–", "-")
        .replace("—", "-")
    )
    pieces = [piece for piece in re.split(r"[,;\s]+", normalized) if piece]
    pages: list[int] = []
    seen: set[int] = set()

    for piece in pieces:
        if "-" in piece:
            if piece.count("-") != 1:
                raise ValueError(f"页码范围无效：{piece}")
            start_text, end_text = piece.split("-", 1)
            start = int(start_text) if start_text else 1
            end = int(end_text) if end_text else page_count
            if start > end:
                raise ValueError(f"页码范围起点大于终点：{piece}")
            candidates = range(start, end + 1)
        else:
            candidates = [int(piece)]

        for page in candidates:
            if page < 1 or page > page_count:
                raise ValueError(f"页码 {page} 超出范围，当前 PDF 共 {page_count} 页。")
            if page not in seen:
                seen.add(page)
                pages.append(page)

    if not pages:
        raise ValueError("没有可转换的页码。")
    return pages


def find_inkscape(configured_path: Path | None = None) -> Path | None:
    if configured_path:
        candidate = configured_path.expanduser()
        if candidate.is_file():
            return candidate

    if DEFAULT_INKSCAPE_PATH.is_file():
        return DEFAULT_INKSCAPE_PATH

    for env_name in ("INKSCAPE_EXE", "INKSCAPE_PATH"):
        env_path = os.environ.get(env_name)
        if env_path:
            candidate = Path(env_path).expanduser()
            if candidate.is_file():
                return candidate

    from_path = shutil.which("inkscape")
    if from_path:
        return Path(from_path)

    candidates = [
        DEFAULT_INKSCAPE_PATH,
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Inkscape"
        / "bin"
        / "inkscape.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Inkscape"
        / "inkscape.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Inkscape"
        / "bin"
        / "inkscape.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def build_tasks(options: ConversionOptions) -> list[PageTask]:
    fitz = require_fitz()
    output_dir = options.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    tasks: list[PageTask] = []
    reserved_outputs: set[Path] = set()
    for pdf_file in options.pdf_files:
        if not pdf_file.is_file():
            raise FileNotFoundError(f"PDF 不存在：{pdf_file}")
        if pdf_file.suffix.lower() != ".pdf":
            raise ValueError(f"不是 PDF 文件：{pdf_file}")

        with fitz.open(pdf_file) as document:
            page_count = document.page_count
        pages = parse_page_range(options.page_spec, page_count)
        for page in pages:
            output_file = _make_output_path(pdf_file, page, page_count, len(pages), output_dir)
            output_file = _avoid_duplicate_output(output_file, reserved_outputs)
            reserved_outputs.add(output_file)
            tasks.append(PageTask(pdf_file, page, output_file, page_count))

    if not tasks:
        raise ValueError("请选择至少一个 PDF 文件。")
    return tasks


def convert_batch(
    options: ConversionOptions,
    on_log: LogCallback | None = None,
    on_progress: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> ConversionResult:
    if sys.platform != "win32":
        raise ConversionError("本程序只支持 Windows 平台。")
    if options.mode not in {"auto", "vector", "raster"}:
        raise ValueError(f"未知转换模式：{options.mode}")
    if options.dpi < 72 or options.dpi > 1200:
        raise ValueError("DPI 建议设置在 72 到 1200 之间。")

    cancel_event = cancel_event or threading.Event()
    log = on_log or (lambda _message: None)
    progress = on_progress or (lambda _done, _total: None)
    fitz = require_fitz()
    tasks = build_tasks(options)

    inkscape = find_inkscape(options.inkscape_path)
    if options.mode == "vector" and inkscape is None:
        raise MissingDependencyError("未找到 Inkscape，矢量模式无法运行。")

    total = len(tasks)
    progress(0, total)
    converted = 0
    failed = 0
    raster_documents = _RasterDocumentCache(fitz)

    try:
        for index, task in enumerate(tasks, start=1):
            _raise_if_cancelled(cancel_event)
            log(f"[{index}/{total}] {task.pdf_file.name} 第 {task.page_number} 页 -> {task.output_file.name}")
            try:
                _convert_task(task, options, inkscape, raster_documents, log, cancel_event)
                converted += 1
                log(f"完成：{task.output_file}")
            except ConversionCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - keep batch conversion moving.
                failed += 1
                log(f"失败：{task.pdf_file.name} 第 {task.page_number} 页；{exc}")
            finally:
                progress(index, total)
    finally:
        raster_documents.close()

    return ConversionResult(converted=converted, failed=failed, output_dir=options.output_dir)


def _convert_task(
    task: PageTask,
    options: ConversionOptions,
    inkscape: Path | None,
    raster_documents: "_RasterDocumentCache",
    log: LogCallback,
    cancel_event: threading.Event,
) -> None:
    if options.mode == "raster":
        _render_raster_task(task, options.dpi, raster_documents)
        return

    if options.mode == "vector":
        assert inkscape is not None
        _run_inkscape(inkscape, task, cancel_event, log)
        return

    if inkscape is None:
        log("未找到 Inkscape，自动模式改用位图 EMF。")
        _render_raster_task(task, options.dpi, raster_documents)
        return

    try:
        _run_inkscape(inkscape, task, cancel_event, log)
    except ConversionCancelled:
        raise
    except Exception as exc:  # noqa: BLE001 - auto mode intentionally falls back.
        log(f"矢量转换失败，改用位图 EMF：{exc}")
        task.output_file.unlink(missing_ok=True)
        _render_raster_task(task, options.dpi, raster_documents)


def _run_inkscape(
    inkscape: Path,
    task: PageTask,
    cancel_event: threading.Event,
    log: LogCallback | None = None,
) -> None:
    task.output_file.parent.mkdir(parents=True, exist_ok=True)
    cli_path = _inkscape_cli_path(inkscape)
    command = [
        str(cli_path),
        f"--pages={task.page_number}",
        "--pdf-poppler",
        "--export-area-page",
        "--export-type=emf",
        f"--export-filename={task.output_file}",
        str(task.pdf_file),
    ]
    if log:
        log("Inkscape 命令：" + subprocess.list2cmdline(command))

    creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creation_flags,
    )

    while process.poll() is None:
        if cancel_event.is_set():
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
            raise ConversionCancelled("用户取消转换。")
        time.sleep(0.1)

    stdout, stderr = process.communicate()
    if process.returncode != 0:
        raise ConversionError(_format_inkscape_error(process.returncode, stdout, stderr))
    if log and (stderr.strip() or stdout.strip()):
        log(_format_inkscape_output(stdout, stderr))
    if not task.output_file.is_file() or task.output_file.stat().st_size == 0:
        raise ConversionError("Inkscape 没有生成有效的 EMF 文件。")


def _inkscape_cli_path(inkscape: Path) -> Path:
    if inkscape.suffix.lower() == ".exe":
        console_launcher = inkscape.with_suffix(".com")
        if console_launcher.is_file():
            return console_launcher
    return inkscape


def _format_inkscape_error(returncode: int, stdout: str, stderr: str) -> str:
    parts = [f"Inkscape 退出码：{returncode}"]
    parts.extend(_inkscape_output_parts(stdout, stderr))
    if len(parts) == 1:
        parts.append("Inkscape 未返回错误信息。")
    return "\n".join(parts)


def _format_inkscape_output(stdout: str, stderr: str) -> str:
    return "\n".join(["Inkscape 输出：", *_inkscape_output_parts(stdout, stderr)])


def _inkscape_output_parts(stdout: str, stderr: str) -> list[str]:
    parts: list[str] = []
    if stderr.strip():
        parts.append("stderr:")
        parts.append(stderr.strip())
    if stdout.strip():
        parts.append("stdout:")
        parts.append(stdout.strip())
    return parts


def _render_raster_task(task: PageTask, dpi: int, documents: "_RasterDocumentCache") -> None:
    document = documents.get(task.pdf_file)
    page = document.load_page(task.page_number - 1)
    fitz = documents.fitz
    zoom = dpi / 72
    pixmap = page.get_pixmap(
        matrix=fitz.Matrix(zoom, zoom),
        colorspace=fitz.csRGB,
        alpha=False,
        annots=True,
    )
    write_rgb_bitmap_emf(pixmap.width, pixmap.height, pixmap.samples, task.output_file, dpi)


def _make_output_path(
    pdf_file: Path,
    page_number: int,
    page_count: int,
    selected_count: int,
    output_dir: Path,
) -> Path:
    if page_count == 1 and selected_count == 1:
        filename = f"{pdf_file.stem}.emf"
    else:
        filename = f"{pdf_file.stem}_p{page_number:03d}.emf"
    return output_dir / filename


def _avoid_duplicate_output(path: Path, reserved_outputs: set[Path]) -> Path:
    if path not in reserved_outputs:
        return path
    stem = path.stem
    suffix = path.suffix
    parent = path.parent
    counter = 2
    while True:
        candidate = parent / f"{stem}_{counter}{suffix}"
        if candidate not in reserved_outputs:
            return candidate
        counter += 1


def _raise_if_cancelled(cancel_event: threading.Event) -> None:
    if cancel_event.is_set():
        raise ConversionCancelled("用户取消转换。")


class _RasterDocumentCache:
    def __init__(self, fitz_module):
        self.fitz = fitz_module
        self._documents = {}

    def get(self, pdf_file: Path):
        key = str(pdf_file.resolve())
        if key not in self._documents:
            self._documents[key] = self.fitz.open(pdf_file)
        return self._documents[key]

    def close(self) -> None:
        for document in self._documents.values():
            document.close()
        self._documents.clear()
