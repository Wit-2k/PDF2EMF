from __future__ import annotations

import queue
import sys
import threading
from pathlib import Path
from tkinter import END, HORIZONTAL, LEFT, RIGHT, BOTH, X, Y, filedialog, messagebox
import tkinter as tk
from tkinter import ttk

from .converter import (
    ConversionCancelled,
    ConversionOptions,
    DEFAULT_INKSCAPE_PATH,
    convert_batch,
    find_inkscape,
)


MODE_LABELS = {
    "自动（推荐）": "auto",
    "高质量矢量（Inkscape）": "vector",
    "快速位图（内置）": "raster",
}


class Pdf2EmfApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("PDF 转 EMF")
        self.root.minsize(760, 560)

        self.pdf_files: list[Path] = []
        self.output_dir = tk.StringVar(value=str(Path.cwd() / "emf-output"))
        self.mode_label = tk.StringVar(value="自动（推荐）")
        self.dpi = tk.IntVar(value=220)
        self.page_spec = tk.StringVar()
        self.inkscape_path = tk.StringVar(value=str(find_inkscape() or DEFAULT_INKSCAPE_PATH))
        self.status = tk.StringVar(value="请选择 PDF 文件。")

        self._queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._worker: threading.Thread | None = None
        self._cancel_event = threading.Event()
        self._log_lines: list[str] = []
        self._current_output_dir: Path | None = None

        self._build_ui()
        self._poll_queue()

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        outer = ttk.Frame(self.root, padding=14)
        outer.grid(row=0, column=0, sticky="nsew")
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(1, weight=1)

        input_bar = ttk.Frame(outer)
        input_bar.grid(row=0, column=0, sticky="ew")
        input_bar.columnconfigure(0, weight=1)

        ttk.Label(input_bar, text="PDF 文件").grid(row=0, column=0, sticky="w")
        buttons = ttk.Frame(input_bar)
        buttons.grid(row=0, column=1, sticky="e")
        ttk.Button(buttons, text="添加 PDF", command=self.add_files).pack(side=LEFT, padx=(0, 6))
        ttk.Button(buttons, text="添加文件夹", command=self.add_folder).pack(side=LEFT, padx=(0, 6))
        ttk.Button(buttons, text="清空", command=self.clear_files).pack(side=LEFT)

        list_frame = ttk.Frame(outer)
        list_frame.grid(row=1, column=0, sticky="nsew", pady=(8, 14))
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)
        self.file_list = tk.Listbox(list_frame, activestyle="none", selectmode=tk.EXTENDED)
        self.file_list.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.file_list.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.file_list.configure(yscrollcommand=scrollbar.set)

        form = ttk.Frame(outer)
        form.grid(row=2, column=0, sticky="ew")
        form.columnconfigure(1, weight=1)

        ttk.Label(form, text="输出目录").grid(row=0, column=0, sticky="w", pady=5)
        ttk.Entry(form, textvariable=self.output_dir).grid(row=0, column=1, sticky="ew", padx=(10, 8))
        ttk.Button(form, text="浏览", command=self.choose_output_dir).grid(row=0, column=2, sticky="e")

        ttk.Label(form, text="转换模式").grid(row=1, column=0, sticky="w", pady=5)
        mode_combo = ttk.Combobox(
            form,
            textvariable=self.mode_label,
            values=list(MODE_LABELS),
            state="readonly",
            width=24,
        )
        mode_combo.grid(row=1, column=1, sticky="w", padx=(10, 8))

        ttk.Label(form, text="DPI（位图）").grid(row=2, column=0, sticky="w", pady=5)
        dpi_frame = ttk.Frame(form)
        dpi_frame.grid(row=2, column=1, sticky="w", padx=(10, 8))
        ttk.Spinbox(dpi_frame, from_=72, to=1200, increment=10, textvariable=self.dpi, width=8).pack(
            side=LEFT
        )
        ttk.Label(dpi_frame, text="常用：150 快，220 均衡，300 清晰").pack(side=LEFT, padx=(10, 0))

        ttk.Label(form, text="页码范围").grid(row=3, column=0, sticky="w", pady=5)
        ttk.Entry(form, textvariable=self.page_spec).grid(row=3, column=1, sticky="ew", padx=(10, 8))
        ttk.Label(form, text="留空为全部，如 1,3-5").grid(row=3, column=2, sticky="w")

        ttk.Label(form, text="Inkscape").grid(row=4, column=0, sticky="w", pady=5)
        ttk.Entry(form, textvariable=self.inkscape_path).grid(row=4, column=1, sticky="ew", padx=(10, 8))
        ttk.Button(form, text="选择", command=self.choose_inkscape).grid(row=4, column=2, sticky="e")

        action_bar = ttk.Frame(outer)
        action_bar.grid(row=3, column=0, sticky="ew", pady=(14, 8))
        action_bar.columnconfigure(0, weight=1)
        self.progress = ttk.Progressbar(action_bar, orient=HORIZONTAL, mode="determinate")
        self.progress.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self.start_button = ttk.Button(action_bar, text="开始转换", command=self.start_conversion)
        self.start_button.grid(row=0, column=1, padx=(0, 6))
        self.cancel_button = ttk.Button(action_bar, text="取消", command=self.cancel_conversion, state="disabled")
        self.cancel_button.grid(row=0, column=2)

        ttk.Label(outer, textvariable=self.status).grid(row=4, column=0, sticky="w")

        log_frame = ttk.Frame(outer)
        log_frame.grid(row=5, column=0, sticky="nsew", pady=(8, 0))
        outer.rowconfigure(5, weight=1)
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log_text = tk.Text(log_frame, height=9, wrap="word", state="disabled")
        self.log_text.grid(row=0, column=0, sticky="nsew")
        log_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        log_scroll.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=log_scroll.set)

    def add_files(self) -> None:
        selected = filedialog.askopenfilenames(
            title="选择 PDF 文件",
            filetypes=[("PDF 文件", "*.pdf"), ("所有文件", "*.*")],
        )
        self._add_paths(Path(path) for path in selected)

    def add_folder(self) -> None:
        folder = filedialog.askdirectory(title="选择包含 PDF 的文件夹")
        if not folder:
            return
        self._add_paths(sorted(Path(folder).glob("*.pdf")))

    def clear_files(self) -> None:
        self.pdf_files.clear()
        self.file_list.delete(0, END)
        self.status.set("请选择 PDF 文件。")

    def choose_output_dir(self) -> None:
        folder = filedialog.askdirectory(title="选择输出目录")
        if folder:
            self.output_dir.set(folder)

    def choose_inkscape(self) -> None:
        path = filedialog.askopenfilename(
            title="选择 inkscape.exe",
            filetypes=[("Inkscape", "inkscape.exe"), ("EXE 文件", "*.exe"), ("所有文件", "*.*")],
        )
        if path:
            self.inkscape_path.set(path)

    def start_conversion(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        if not self.pdf_files:
            messagebox.showwarning("缺少输入", "请先添加 PDF 文件。")
            return

        try:
            dpi = int(self.dpi.get())
        except (tk.TclError, ValueError):
            messagebox.showwarning("DPI 无效", "DPI 必须是数字。")
            return

        inkscape_text = self.inkscape_path.get().strip()
        options = ConversionOptions(
            pdf_files=tuple(self.pdf_files),
            output_dir=Path(self.output_dir.get()).expanduser(),
            mode=MODE_LABELS[self.mode_label.get()],
            dpi=dpi,
            page_spec=self.page_spec.get(),
            inkscape_path=Path(inkscape_text).expanduser() if inkscape_text else None,
        )

        self._cancel_event.clear()
        self._current_output_dir = options.output_dir
        self._log_lines.clear()
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", END)
        self.log_text.configure(state="disabled")
        self._set_running(True)
        self._log("开始转换。")
        self._worker = threading.Thread(target=self._run_worker, args=(options,), daemon=True)
        self._worker.start()

    def cancel_conversion(self) -> None:
        self._cancel_event.set()
        self.status.set("正在取消，请稍候。")
        self._log("已请求取消。")

    def _run_worker(self, options: ConversionOptions) -> None:
        try:
            result = convert_batch(
                options,
                on_log=lambda message: self._queue.put(("log", message)),
                on_progress=lambda done, total: self._queue.put(("progress", (done, total))),
                cancel_event=self._cancel_event,
            )
        except ConversionCancelled as exc:
            self._queue.put(("cancelled", str(exc)))
        except Exception as exc:  # noqa: BLE001 - show friendly GUI error.
            self._queue.put(("error", str(exc)))
        else:
            self._queue.put(("done", result))

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "log":
                    self._log(str(payload))
                elif kind == "progress":
                    done, total = payload  # type: ignore[misc]
                    self.progress.configure(maximum=total, value=done)
                    self.status.set(f"进度：{done}/{total}")
                elif kind == "done":
                    result = payload
                    self._set_running(False)
                    self.status.set(
                        f"完成：成功 {result.converted} 页，失败 {result.failed} 页。"
                    )
                    self._save_log_file(result.output_dir)
                    messagebox.showinfo("转换完成", f"成功 {result.converted} 页，失败 {result.failed} 页。")
                elif kind == "cancelled":
                    self._set_running(False)
                    self.status.set("已取消。")
                    self._save_log_file(self._current_output_dir)
                elif kind == "error":
                    self._set_running(False)
                    self.status.set("转换失败。")
                    self._save_log_file(self._current_output_dir)
                    messagebox.showerror("转换失败", str(payload))
        except queue.Empty:
            pass
        self.root.after(100, self._poll_queue)

    def _add_paths(self, paths) -> None:
        existing = {path.resolve() for path in self.pdf_files}
        added = 0
        for path in paths:
            pdf_path = Path(path)
            if pdf_path.suffix.lower() != ".pdf" or not pdf_path.is_file():
                continue
            resolved = pdf_path.resolve()
            if resolved in existing:
                continue
            self.pdf_files.append(pdf_path)
            existing.add(resolved)
            self.file_list.insert(END, str(pdf_path))
            added += 1

        if added:
            first_parent = self.pdf_files[0].parent / "emf-output"
            if self.output_dir.get() == str(Path.cwd() / "emf-output"):
                self.output_dir.set(str(first_parent))
        self.status.set(f"已选择 {len(self.pdf_files)} 个 PDF。")

    def _set_running(self, running: bool) -> None:
        self.start_button.configure(state="disabled" if running else "normal")
        self.cancel_button.configure(state="normal" if running else "disabled")

    def _log(self, message: str) -> None:
        self._log_lines.append(message)
        self.log_text.configure(state="normal")
        self.log_text.insert(END, message + "\n")
        self.log_text.see(END)
        self.log_text.configure(state="disabled")

    def _save_log_file(self, output_dir: Path | None) -> None:
        if not output_dir or not self._log_lines:
            return
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
            log_file = output_dir / "pdf2emf-last.log"
            log_file.write_text("\n".join(self._log_lines) + "\n", encoding="utf-8")
            self._log(f"日志已保存：{log_file}")
        except OSError as exc:
            self._log(f"日志保存失败：{exc}")


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("PDF2EMF 仅支持 Windows 平台。")
    root = tk.Tk()
    try:
        root.call("tk", "scaling", 1.2)
    except tk.TclError:
        pass
    app = Pdf2EmfApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
