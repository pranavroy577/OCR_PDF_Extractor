"""CustomTkinter desktop GUI: file selection with drag & drop, template/output
picker, live preview, progress, log, and background-thread processing.

The background worker thread never touches Tkinter widgets directly — it
pushes GuiEvent messages onto a queue, and the main thread polls that queue
via root.after() and applies the UI updates. Standard pattern for combining
Tkinter with background threads.
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, List, Optional

import customtkinter as ctk

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    DND_AVAILABLE = True
except ImportError:
    DND_AVAILABLE = False

from extraction_engine import BatchResult, ExtractionEngine
from utils import (
    APP_NAME,
    DocumentType,
    ExtractionRecord,
    OUTPUT_DIR,
    RawTextRecord,
    is_supported_file,
)

ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")


@dataclass
class GuiEvent:
    kind: str      # "progress" | "log" | "preview" | "done" | "error"
    payload: Any


if DND_AVAILABLE:

    class _DnDRoot(ctk.CTk, TkinterDnD.DnDWrapper):
        """CustomTkinter root window with drag & drop support."""

        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            self.TkdndVersion = TkinterDnD._require(self)

else:

    class _DnDRoot(ctk.CTk):  # type: ignore[no-redef]
        """Fallback root window when tkinterdnd2 isn't installed."""


class ExtractorApp(_DnDRoot):
    POLL_INTERVAL_MS = 80
    _PREVIEW_HEADER = (
        "Page | Serial | ID/EPIC | Name | Relation | House No | Age | Gender | Additional Details\n"
        + "-" * 100 + "\n"
    )

    def __init__(self) -> None:
        super().__init__()

        self.title(APP_NAME)
        self.geometry("1080x760")
        self.minsize(920, 640)

        self.selected_files: List[str] = []
        self.output_folder: str = str(OUTPUT_DIR)
        self.event_queue: "queue.Queue[GuiEvent]" = queue.Queue()
        self.cancel_event: Optional[threading.Event] = None
        self.worker_thread: Optional[threading.Thread] = None
        self.preview_row_count = 0
        self.MAX_PREVIEW_ROWS = 300

        self._build_layout()
        self._poll_queue()

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        self._build_header()
        self._build_file_panel()
        self._build_options_panel()
        self._build_preview_panel()
        self._build_log_panel()
        self._build_footer()

    def _build_header(self) -> None:
        header = ctk.CTkFrame(self, corner_radius=0)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header, text="PDF / Image to Excel Extractor",
            font=ctk.CTkFont(size=22, weight="bold"),
        ).grid(row=0, column=0, padx=20, pady=(16, 2), sticky="w")

        ctk.CTkLabel(
            header,
            text="Extract structured data from PDFs and images into a clean Excel spreadsheet.",
            font=ctk.CTkFont(size=13),
            text_color=("gray30", "gray70"),
        ).grid(row=1, column=0, padx=20, pady=(0, 14), sticky="w")

    def _build_file_panel(self) -> None:
        panel = ctk.CTkFrame(self)
        panel.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 8))
        panel.grid_columnconfigure(0, weight=1)

        drop_hint = "Drag & drop PDF or image files here, or use Browse Files"
        if not DND_AVAILABLE:
            drop_hint = "Use Browse Files to add PDF or image files (drag & drop unavailable)"

        self.drop_label = ctk.CTkLabel(
            panel, text=drop_hint, height=70,
            fg_color=("gray90", "gray20"), corner_radius=10, font=ctk.CTkFont(size=13),
        )
        self.drop_label.grid(row=0, column=0, columnspan=3, sticky="ew", padx=12, pady=12)

        if DND_AVAILABLE:
            self.drop_label.drop_target_register(DND_FILES)
            self.drop_label.dnd_bind("<<Drop>>", self._on_drop_files)

        self.file_listbox = ctk.CTkTextbox(panel, height=90, activate_scrollbars=True)
        self.file_listbox.grid(row=1, column=0, columnspan=3, sticky="ew", padx=12, pady=(0, 12))
        self.file_listbox.configure(state="disabled")

        ctk.CTkButton(panel, text="Browse Files", command=self._on_browse_files).grid(
            row=2, column=0, padx=(12, 6), pady=(0, 12), sticky="w"
        )
        ctk.CTkButton(
            panel, text="Clear Selection", fg_color="transparent", border_width=1,
            command=self._on_clear_files,
        ).grid(row=2, column=1, padx=6, pady=(0, 12), sticky="w")

        self.file_count_label = ctk.CTkLabel(panel, text="0 file(s) selected")
        self.file_count_label.grid(row=2, column=2, padx=12, pady=(0, 12), sticky="e")
        panel.grid_columnconfigure(2, weight=1)

    def _build_options_panel(self) -> None:
        panel = ctk.CTkFrame(self)
        panel.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 8))
        panel.grid_columnconfigure((1, 3), weight=1)

        ctk.CTkLabel(panel, text="Extraction Template:").grid(row=0, column=0, padx=(12, 6), pady=12, sticky="w")

        self.template_var = ctk.StringVar(value=DocumentType.AUTO_DETECT.value)
        self.template_menu = ctk.CTkOptionMenu(
            panel, values=DocumentType.values(), variable=self.template_var, width=200,
        )
        self.template_menu.grid(row=0, column=1, padx=6, pady=12, sticky="w")

        ctk.CTkLabel(panel, text="Output Folder:").grid(row=0, column=2, padx=(20, 6), pady=12, sticky="w")

        self.output_folder_var = ctk.StringVar(value=self.output_folder)
        ctk.CTkEntry(panel, textvariable=self.output_folder_var, width=280).grid(
            row=0, column=3, padx=6, pady=12, sticky="ew"
        )

        ctk.CTkButton(panel, text="Choose...", width=90, command=self._on_choose_output_folder).grid(
            row=0, column=4, padx=(6, 12), pady=12, sticky="e"
        )

    def _build_preview_panel(self) -> None:
        panel = ctk.CTkFrame(self)
        panel.grid(row=3, column=0, sticky="nsew", padx=16, pady=(0, 8))
        panel.grid_columnconfigure(0, weight=1)
        panel.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(panel, text="Preview: Extracted Records", font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=0, padx=12, pady=(10, 4), sticky="w"
        )

        self.preview_box = ctk.CTkTextbox(panel, wrap="none", font=ctk.CTkFont(family="Consolas", size=12))
        self.preview_box.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self.preview_box.insert("end", self._PREVIEW_HEADER)
        self.preview_box.configure(state="disabled")

    def _build_log_panel(self) -> None:
        panel = ctk.CTkFrame(self)
        panel.grid(row=4, column=0, sticky="ew", padx=16, pady=(0, 8))
        panel.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(panel, text="Processing Log", font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=0, padx=12, pady=(10, 4), sticky="w"
        )

        self.log_box = ctk.CTkTextbox(panel, height=140, font=ctk.CTkFont(family="Consolas", size=11))
        self.log_box.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 12))
        self.log_box.configure(state="disabled")

    def _build_footer(self) -> None:
        panel = ctk.CTkFrame(self, corner_radius=0)
        panel.grid(row=5, column=0, sticky="ew")
        panel.grid_columnconfigure(0, weight=1)

        self.progress_bar = ctk.CTkProgressBar(panel)
        self.progress_bar.set(0)
        self.progress_bar.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 4))

        self.status_label = ctk.CTkLabel(panel, text="Ready.", anchor="w")
        self.status_label.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 10))

        btn_frame = ctk.CTkFrame(panel, fg_color="transparent")
        btn_frame.grid(row=0, column=1, rowspan=2, padx=16, pady=8, sticky="e")

        self.convert_btn = ctk.CTkButton(
            btn_frame, text="Convert to Excel", width=160, height=38,
            font=ctk.CTkFont(weight="bold"), command=self._on_convert_clicked,
        )
        self.convert_btn.grid(row=0, column=0, padx=(0, 8))

        self.cancel_btn = ctk.CTkButton(
            btn_frame, text="Cancel", width=100, height=38, fg_color="#B3261E",
            hover_color="#8C1D18", command=self._on_cancel_clicked, state="disabled",
        )
        self.cancel_btn.grid(row=0, column=1)

    def _on_browse_files(self) -> None:
        paths = filedialog.askopenfilenames(
            title="Select PDF or Image files",
            filetypes=[
                ("Supported files", "*.pdf *.jpg *.jpeg *.png *.tiff *.tif *.bmp"),
                ("PDF files", "*.pdf"),
                ("Image files", "*.jpg *.jpeg *.png *.tiff *.tif *.bmp"),
                ("All files", "*.*"),
            ],
        )
        if paths:
            self._add_files(list(paths))

    def _on_drop_files(self, event) -> None:  # noqa: ANN001
        self._add_files(self._parse_dnd_paths(event.data))

    @staticmethod
    def _parse_dnd_paths(raw: str) -> List[str]:
        """Parse tkinterdnd2's raw drop string into a clean path list
        (paths with spaces come wrapped in braces)."""
        paths: List[str] = []
        current = ""
        in_braces = False
        for ch in raw:
            if ch == "{":
                in_braces = True
                current = ""
            elif ch == "}":
                in_braces = False
                paths.append(current)
                current = ""
            elif ch == " " and not in_braces:
                if current:
                    paths.append(current)
                    current = ""
            else:
                current += ch
        if current:
            paths.append(current)
        return paths

    def _add_files(self, paths: List[str]) -> None:
        added, skipped = 0, 0
        for path in paths:
            if not is_supported_file(path):
                skipped += 1
                continue
            if path in self.selected_files:
                continue
            self.selected_files.append(path)
            added += 1

        self._refresh_file_list_display()
        if skipped:
            self._log("warning", f"Skipped {skipped} unsupported file(s).")
        if added:
            self._log("info", f"Added {added} file(s) to the batch.")

    def _on_clear_files(self) -> None:
        self.selected_files.clear()
        self._refresh_file_list_display()
        self._log("info", "File selection cleared.")

    def _refresh_file_list_display(self) -> None:
        self.file_listbox.configure(state="normal")
        self.file_listbox.delete("1.0", "end")
        for path in self.selected_files:
            self.file_listbox.insert("end", f"{Path(path).name}\n")
        self.file_listbox.configure(state="disabled")
        self.file_count_label.configure(text=f"{len(self.selected_files)} file(s) selected")

    def _on_choose_output_folder(self) -> None:
        folder = filedialog.askdirectory(title="Choose output folder", initialdir=self.output_folder)
        if folder:
            self.output_folder = folder
            self.output_folder_var.set(folder)

    def _on_convert_clicked(self) -> None:
        if not self.selected_files:
            messagebox.showwarning(APP_NAME, "Please select at least one PDF or image file first.")
            return

        if self.worker_thread and self.worker_thread.is_alive():
            messagebox.showinfo(APP_NAME, "A batch is already being processed.")
            return

        output_folder = self.output_folder_var.get().strip() or str(OUTPUT_DIR)
        Path(output_folder).mkdir(parents=True, exist_ok=True)
        template = DocumentType(self.template_var.get())

        self._reset_run_state()
        self.convert_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.status_label.configure(text="Starting extraction...")

        self.cancel_event = threading.Event()
        self.worker_thread = threading.Thread(
            target=self._run_extraction,
            args=(list(self.selected_files), output_folder, template, self.cancel_event),
            daemon=True,
        )
        self.worker_thread.start()

    def _on_cancel_clicked(self) -> None:
        if self.cancel_event:
            self.cancel_event.set()
            self.cancel_btn.configure(state="disabled")
            self.status_label.configure(text="Cancelling... finishing current page.")

    def _reset_run_state(self) -> None:
        self.progress_bar.set(0)
        self.preview_row_count = 0
        self.preview_box.configure(state="normal")
        self.preview_box.delete("1.0", "end")
        self.preview_box.insert("end", self._PREVIEW_HEADER)
        self.preview_box.configure(state="disabled")
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    def _run_extraction(
        self,
        file_paths: List[str],
        output_folder: str,
        template: DocumentType,
        cancel_event: threading.Event,
    ) -> None:
        """Runs on the background thread — no widget access, queue only."""
        engine = ExtractionEngine(template=template)

        def on_progress(current: int, total_files: int, message: str) -> None:
            self.event_queue.put(GuiEvent("progress", (current, total_files, message)))

        def on_log(level: str, message: str) -> None:
            self.event_queue.put(GuiEvent("log", (level, message)))

        def on_preview(records) -> None:  # noqa: ANN001
            self.event_queue.put(GuiEvent("preview", records))

        try:
            result = engine.process_batch(
                file_paths=file_paths,
                output_dir=output_folder,
                cancel_event=cancel_event,
                on_progress=on_progress,
                on_log=on_log,
                on_preview=on_preview,
            )
            self.event_queue.put(GuiEvent("done", result))
        except Exception as exc:  # noqa: BLE001
            self.event_queue.put(GuiEvent("error", str(exc)))

    def _poll_queue(self) -> None:
        try:
            while True:
                self._handle_event(self.event_queue.get_nowait())
        except queue.Empty:
            pass
        finally:
            self.after(self.POLL_INTERVAL_MS, self._poll_queue)

    def _handle_event(self, event: GuiEvent) -> None:
        if event.kind == "progress":
            current, total, message = event.payload
            self.progress_bar.set(min(max((current / total) if total else 0, 0), 1))
            self.status_label.configure(text=message)
        elif event.kind == "log":
            level, message = event.payload
            self._log(level, message)
        elif event.kind == "preview":
            self._append_preview(event.payload)
        elif event.kind == "done":
            self._on_batch_done(event.payload)
        elif event.kind == "error":
            self._on_batch_error(event.payload)

    def _log(self, level: str, message: str) -> None:
        prefix = {"info": "[INFO] ", "warning": "[WARN] ", "error": "[ERROR] ", "debug": "[DEBUG] "}.get(level, "")
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"{prefix}{message}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _append_preview(self, records: List) -> None:
        if self.preview_row_count >= self.MAX_PREVIEW_ROWS:
            return

        self.preview_box.configure(state="normal")
        for record in records:
            if self.preview_row_count >= self.MAX_PREVIEW_ROWS:
                self.preview_box.insert("end", "... preview truncated, see Excel file for full data ...\n")
                break
            self.preview_box.insert("end", self._format_preview_row(record) + "\n")
            self.preview_row_count += 1
        self.preview_box.see("end")
        self.preview_box.configure(state="disabled")

    @staticmethod
    def _format_preview_row(record) -> str:  # noqa: ANN001
        if isinstance(record, ExtractionRecord):
            extra_str = "; ".join(f"{k.replace('_', ' ').title()}: {v}" for k, v in record.extra.items() if v)
            return (
                f"{record.page} | {record.serial_number} | "
                f"{record.id_number} | {record.name} | {record.relation_name} | "
                f"{record.house_number} | {record.age} | {record.gender} | {extra_str}"
            )
        if isinstance(record, RawTextRecord):
            snippet = record.extracted_text.replace("\n", " ")[:80]
            return f"{record.page} | {snippet}"
        return str(record)

    def _on_batch_done(self, result: BatchResult) -> None:
        self.convert_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        self.progress_bar.set(1.0)

        if result.cancelled:
            self.status_label.configure(text="Cancelled. Partial results saved.")
        else:
            self.status_label.configure(
                text=f"Done: {result.files_processed} file(s), {result.total_records} record(s) extracted."
            )

        summary = (
            f"Files processed: {result.files_processed}\n"
            f"Files failed: {result.files_failed}\n"
            f"Pages processed: {result.pages_processed}\n"
            f"Total records: {result.total_records}\n"
            f"Output: {result.output_path}"
        )
        if result.errors:
            summary += "\n\nErrors:\n" + "\n".join(result.errors[:10])

        messagebox.showinfo("Cancelled" if result.cancelled else "Extraction Complete", summary)

    def _on_batch_error(self, message: str) -> None:
        self.convert_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        self.status_label.configure(text="An error occurred.")
        self._log("error", message)
        messagebox.showerror(APP_NAME, f"Processing failed:\n{message}")


def launch_app() -> None:
    ExtractorApp().mainloop()
