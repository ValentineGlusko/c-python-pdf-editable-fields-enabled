from __future__ import annotations

import queue
import threading
import tkinter as tk
import os
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .processor import AppearanceSettings, PdfFormUnlockerError, ProcessFailure, ProcessReport, process_path


class PdfFormUnlockerApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("PDF Form Unlocker")
        self.geometry("820x560")
        self.minsize(760, 500)

        self.mode = tk.StringVar(value="file")
        self.input_path = tk.StringVar()
        self.output_path = tk.StringVar()
        self.password = tk.StringVar()
        self.suffix = tk.StringVar(value="_editable")
        self.suffix_label = tk.StringVar(value="PDF suffix")
        self.font_name = tk.StringVar(value="CourierStd-Bold")
        self.font_size = tk.StringVar(value="10")
        self.status = tk.StringVar(value="Ready")
        self._auto_output = True
        self._messages: queue.Queue[tuple[str, object]] = queue.Queue()

        self._build_ui()
        self.suffix.trace_add("write", self._suffix_changed)
        self._mode_changed(clear_paths=False)
        self.after(100, self._poll_messages)

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        main = ttk.Frame(self, padding=16)
        main.grid(row=0, column=0, sticky="ew")
        main.columnconfigure(1, weight=1)

        mode_frame = ttk.LabelFrame(main, text="Input type", padding=10)
        mode_frame.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        ttk.Radiobutton(mode_frame, text="Single PDF", value="file", variable=self.mode, command=self._mode_changed).grid(
            row=0, column=0, padx=(0, 18)
        )
        ttk.Radiobutton(mode_frame, text="Folder", value="folder", variable=self.mode, command=self._mode_changed).grid(
            row=0, column=1
        )

        ttk.Label(main, text="Input").grid(row=1, column=0, sticky="w", pady=5)
        ttk.Entry(main, textvariable=self.input_path).grid(row=1, column=1, sticky="ew", padx=8, pady=5)
        ttk.Button(main, text="Browse", command=self._browse_input).grid(row=1, column=2, pady=5)

        ttk.Label(main, text="Export").grid(row=2, column=0, sticky="w", pady=5)
        ttk.Entry(main, textvariable=self.output_path).grid(row=2, column=1, sticky="ew", padx=8, pady=5)
        ttk.Button(main, text="Browse", command=self._browse_output).grid(row=2, column=2, pady=5)

        options = ttk.Frame(main)
        options.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        options.columnconfigure(1, weight=1)
        options.columnconfigure(3, weight=1)

        ttk.Label(options, text="Password").grid(row=0, column=0, sticky="w")
        ttk.Entry(options, textvariable=self.password, show="*").grid(row=0, column=1, sticky="ew", padx=(8, 20))
        ttk.Label(options, textvariable=self.suffix_label).grid(row=0, column=2, sticky="w")
        ttk.Entry(options, textvariable=self.suffix, width=18).grid(row=0, column=3, sticky="w", padx=(8, 0))

        appearance = ttk.Frame(main)
        appearance.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        appearance.columnconfigure(1, weight=1)

        ttk.Label(appearance, text="Font").grid(row=0, column=0, sticky="w")
        ttk.Entry(appearance, textvariable=self.font_name).grid(row=0, column=1, sticky="ew", padx=(8, 20))
        ttk.Label(appearance, text="Text size").grid(row=0, column=2, sticky="w")
        ttk.Spinbox(appearance, from_=1, to=72, increment=0.5, textvariable=self.font_size, width=8).grid(
            row=0, column=3, sticky="w", padx=(8, 0)
        )

        actions = ttk.Frame(self, padding=(16, 0, 16, 12))
        actions.grid(row=1, column=0, sticky="ew")
        actions.columnconfigure(0, weight=1)
        ttk.Label(actions, textvariable=self.status).grid(row=0, column=0, sticky="w")
        self.run_button = ttk.Button(actions, text="Export", command=self._run)
        self.run_button.grid(row=0, column=1, sticky="e")

        log_frame = ttk.LabelFrame(self, text="Log", padding=10)
        log_frame.grid(row=2, column=0, sticky="nsew", padx=16, pady=(0, 16))
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)

        self.log = tk.Text(log_frame, wrap="word", height=16)
        self.log.grid(row=0, column=0, sticky="nsew")
        self.log.tag_configure("error", foreground="#b00020")
        self.log.tag_configure("info", foreground="#0057b8")
        scrollbar = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=scrollbar.set)

    def _mode_changed(self, clear_paths: bool = True) -> None:
        if self.mode.get() == "folder":
            self.suffix_label.set("Folder suffix")
        else:
            self.suffix_label.set("PDF suffix")
        if clear_paths:
            self.input_path.set("")
            self.output_path.set("")
            self._auto_output = True

    def _browse_input(self) -> None:
        if self.mode.get() == "file":
            selected = filedialog.askopenfilename(
                title="Select PDF",
                filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")],
            )
        else:
            selected = filedialog.askdirectory(title="Select input folder")
        if selected:
            self.input_path.set(selected)
            if self._auto_output:
                self._suggest_output(Path(selected))

    def _browse_output(self) -> None:
        if self.mode.get() == "file":
            selected = filedialog.asksaveasfilename(
                title="Export PDF",
                defaultextension=".pdf",
                filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")],
            )
        else:
            selected = filedialog.askdirectory(title="Select export folder")
        if selected:
            self.output_path.set(_display_folder_path(Path(selected)) if self.mode.get() == "folder" else selected)
            self._auto_output = False

    def _suggest_output(self, selected: Path) -> None:
        suffix = self.suffix.get() or "_editable"
        if self.mode.get() == "file":
            self.output_path.set(str(selected.with_name(f"{selected.stem}{suffix}{selected.suffix}")))
        else:
            self.output_path.set(_display_folder_path(selected / suffix.strip("\\/")))
        self._auto_output = True

    def _suffix_changed(self, *_args: object) -> None:
        input_value = self.input_path.get().strip()
        if input_value and self._auto_output:
            self._suggest_output(Path(input_value))

    def _run(self) -> None:
        input_value = self.input_path.get().strip()
        output_value = self.output_path.get().strip()
        if not input_value or not output_value:
            messagebox.showwarning("Missing paths", "Select both input and export paths.")
            return
        try:
            font_size = float(self.font_size.get())
        except ValueError:
            messagebox.showwarning("Invalid size", "Text size must be a number.")
            return
        if font_size <= 0:
            messagebox.showwarning("Invalid size", "Text size must be greater than zero.")
            return

        self.run_button.configure(state="disabled")
        self.status.set("Processing...")
        self._append_log("Starting export...\n")

        thread = threading.Thread(
            target=self._worker,
            args=(
                Path(input_value),
                Path(output_value),
                self.password.get(),
                self.suffix.get() or "_editable",
                self.font_name.get() or "CourierStd-Bold",
                font_size,
                self.mode.get(),
            ),
            daemon=True,
        )
        thread.start()

    def _worker(
        self,
        input_path: Path,
        output_path: Path,
        password: str,
        suffix: str,
        font_name: str,
        font_size: float,
        mode: str,
    ) -> None:
        try:
            reports = process_path(
                input_path,
                output_path,
                password=password,
                suffix=suffix if mode == "file" else "",
                appearance=AppearanceSettings(font_name=font_name, font_size=font_size),
            )
        except PdfFormUnlockerError as exc:
            self._messages.put(("error", str(exc)))
        except Exception as exc:
            self._messages.put(("error", f"Unexpected error: {exc}"))
        else:
            self._messages.put(("done", reports))

    def _poll_messages(self) -> None:
        try:
            kind, payload = self._messages.get_nowait()
        except queue.Empty:
            self.after(100, self._poll_messages)
            return

        if kind == "error":
            self.status.set("Failed")
            self._append_log(f"Error: {payload}\n", error=True)
            messagebox.showerror("Export failed", str(payload))
        else:
            reports = payload
            failures = 0
            for report in reports:
                if isinstance(report, ProcessFailure):
                    failures += 1
                    self._append_log(_format_failure(report), error=True)
                else:
                    self._append_log(_format_report(report))
                    if report.overwritten_output:
                        self._append_log(
                            f"  - File overwritten: {report.output_path.name}\n",
                            info=True,
                        )
                    for message in report.messages:
                        self._append_log(
                            f"  - {message}\n",
                            error=_is_error_message(message),
                        )
            self.status.set("Done with errors" if failures else "Done")
            message = f"Processed {len(reports) - failures} PDF file(s)."
            if failures:
                message += f" Failed: {failures}. See red log entries."
            messagebox.showinfo("Export complete", message)

        self.run_button.configure(state="normal")
        self.after(100, self._poll_messages)

    def _append_log(self, text: str, *, error: bool = False, info: bool = False) -> None:
        tag = "error" if error else "info" if info else ()
        self.log.insert("end", text, tag)
        self.log.see("end")


def _format_report(report: ProcessReport) -> str:
    return (
        f"\n{report.input_path} -> {report.output_path}\n"
        f"  fields={report.fields_seen}, widgets={report.widgets_seen}, "
        f"unlocked={report.fields_unlocked + report.widgets_unlocked}, "
        f"state_to_text={report.state_fields_converted}, "
        f"checkbox_cross={report.checkbox_styles_changed}, "
        f"comb={report.comb_fields_enabled}, "
        f"doc_permissions_removed={report.document_permissions_removed}, "
        f"xfa_removed={report.xfa_removed}, "
        f"flattened_fields={report.field_tree_flattened}, "
        f"barcode_ignored={report.barcode_fields_ignored}\n"
    )


def _format_failure(report: ProcessFailure) -> str:
    destination = (
        f"\n  copied to: {report.not_processed_path}" if report.not_processed_path is not None else ""
    )
    return f"\nERROR: {report.input_path}\n  {report.error}{destination}\n"


def _is_error_message(message: str) -> bool:
    lowered = message.lower()
    return any(token in lowered for token in ("error", "failed", "cannot", "not found"))


def _display_folder_path(path: Path) -> str:
    text = str(path)
    return text if text.endswith(("/", "\\")) else text + os.sep


def main() -> None:
    app = PdfFormUnlockerApp()
    app.mainloop()


if __name__ == "__main__":
    main()
