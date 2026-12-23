"""Tkinter desktop application. Long work runs in a worker thread; the UI polls a queue.

The GUI is a thin adapter over `service`, exactly like the CLI and MCP server. It never
launches AEDT on the UI thread.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from PIL import Image, ImageTk

from .. import service
from ..store import Store
from .model import FormState, format_validation, substrate_ids, supported_family_ids

PAD = 8
ACCENT = "#1f5f8b"


def open_path(path: Path) -> None:
    """Open a file or folder in the OS file manager / default application."""
    try:
        if sys.platform == "win32":
            os.startfile(path)  # noqa: S606 - user-chosen local path
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])  # noqa: S603,S607 - fixed argv
        else:
            subprocess.Popen(["xdg-open", str(path)])  # noqa: S603,S607 - fixed argv
    except OSError as exc:
        messagebox.showerror("Antenna Studio", f"Could not open {path}: {exc}")


class AntennaApp(tk.Tk):
    def __init__(self, store: Store | None = None) -> None:
        super().__init__()
        self.title("Antenna Studio")
        self.geometry("1180x780")
        self.minsize(980, 640)
        self.store = store or Store()
        self.work = self.store.home / "gui"
        self.work.mkdir(parents=True, exist_ok=True)
        self.events: queue.Queue[tuple[str, Any, Any]] = queue.Queue()
        self.busy = False
        self.current_design: Path | None = None
        self.image_path: Path | None = None
        self.image_recipe: Any = None
        self._preview_image: ImageTk.PhotoImage | None = None
        self._build_style()
        self._build_ui()
        self.refresh_runs()
        self.after(100, self._drain_events)
        self.protocol("WM_DELETE_WINDOW", self.destroy)

    # -- UI construction ----------------------------------------------------------------
    def _build_style(self) -> None:
        style = ttk.Style(self)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("Title.TLabel", font=("Segoe UI", 16, "bold"), foreground=ACCENT)
        style.configure("Section.TLabelframe.Label", font=("Segoe UI", 10, "bold"))
        style.configure("Accent.TButton", font=("Segoe UI", 10, "bold"))
        style.configure("Treeview", rowheight=24)

    def _build_ui(self) -> None:
        top = ttk.Frame(self, padding=PAD)
        top.pack(fill="both", expand=True)
        ttk.Label(top, text="Antenna Studio", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            top,
            text=f"State folder: {self.store.home}   |   HFSS is used only when you choose it",
        ).pack(anchor="w", pady=(0, PAD))
        self.tabs: Any = ttk.Notebook(top)
        self.tabs.pack(fill="both", expand=True)
        self._build_design_tab()
        self._build_project_tab()
        self._build_runs_tab()
        self._build_log_tab()
        self._build_menu()

    def _build_design_tab(self) -> None:
        tab = ttk.Frame(self.tabs, padding=PAD)
        self.tabs.add(tab, text="Design && Tune")
        form = ttk.LabelFrame(tab, text="Requirement", style="Section.TLabelframe", padding=PAD)
        form.pack(side="left", fill="y", padx=(0, PAD))
        self.vars: dict[str, Any] = {
            "freq": tk.StringVar(value="2.45"),
            "bw": tk.StringVar(value="100"),
            "width": tk.StringVar(value="50"),
            "height": tk.StringVar(value="50"),
            "substrate": tk.StringVar(value="fr4"),
            "family": tk.StringVar(value="auto"),
            "engine": tk.StringVar(value="hfss"),
            "tol": tk.StringVar(value="1.0"),
            "farfield": tk.BooleanVar(value=False),
        }
        rows = [
            ("Target frequency (GHz)", "freq"),
            ("Bandwidth (MHz)", "bw"),
            ("Board width (mm)", "width"),
            ("Board height (mm)", "height"),
            ("f0 tolerance (%)", "tol"),
        ]
        for r, (label, key) in enumerate(rows):
            ttk.Label(form, text=label).grid(row=r, column=0, sticky="w", pady=3)
            ttk.Entry(form, textvariable=self.vars[key], width=14).grid(
                row=r, column=1, sticky="ew", pady=3
            )
        r = len(rows)
        for label, key, values in (
            ("Substrate", "substrate", ["auto", *substrate_ids()]),
            ("Family", "family", ["auto", *supported_family_ids()]),
        ):
            ttk.Label(form, text=label).grid(row=r, column=0, sticky="w", pady=3)
            ttk.Combobox(
                form, textvariable=self.vars[key], values=values, state="readonly", width=18
            ).grid(row=r, column=1, sticky="ew", pady=3)
            r += 1
        ttk.Checkbutton(
            form, text="Far-field (gain/efficiency)", variable=self.vars["farfield"]
        ).grid(row=r, column=0, columnspan=2, sticky="w", pady=3)
        form.columnconfigure(1, weight=1)
        buttons = ttk.Frame(form)
        buttons.grid(row=r + 1, column=0, columnspan=2, pady=(PAD, 0))
        ttk.Button(buttons, text="Recommend", command=self.recommend).pack(fill="x", pady=2)
        ttk.Button(buttons, text="Image / Pre-Trace...", command=self.open_pretrace).pack(
            fill="x", pady=2
        )
        ttk.Button(buttons, text="Design && Preview", command=self.design_preview).pack(
            fill="x", pady=2
        )
        self.run_button = ttk.Button(
            buttons, text="Run / Tune", style="Accent.TButton", command=self.run_design
        )
        self.run_button.pack(fill="x", pady=2)
        self.cancel_button = ttk.Button(
            buttons, text="Cancel solve", command=self.cancel_solve, state="disabled"
        )
        self.cancel_button.pack(fill="x", pady=2)
        ttk.Button(buttons, text="Open work folder", command=self.open_work).pack(fill="x", pady=2)
        ttk.Button(buttons, text="Doctor", command=self.doctor).pack(fill="x", pady=2)
        right = ttk.Frame(tab)
        right.pack(side="left", fill="both", expand=True)
        self.preview_label = ttk.Label(right, text="Design preview appears here", anchor="center")
        self.preview_label.pack(fill="both", expand=True)
        self.status = tk.Text(right, height=9, wrap="word", state="disabled", bg="#f5f5f5")
        self.status.pack(fill="x", pady=(PAD, 0))

    def _build_project_tab(self) -> None:
        tab = ttk.Frame(self.tabs, padding=PAD)
        self.tabs.add(tab, text="Project")
        box = ttk.LabelFrame(tab, text="antenna.yaml project", padding=PAD)
        box.pack(fill="x")
        self.project_path = tk.StringVar(value=str(Path.cwd() / "antenna.yaml"))
        self.project_name = tk.StringVar(value="antenna")
        ttk.Label(box, text="Project file").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Entry(box, textvariable=self.project_path, width=70).grid(
            row=0, column=1, sticky="ew", pady=3
        )
        ttk.Button(box, text="Browse", command=self.open_project).grid(row=0, column=2, padx=4)
        ttk.Label(box, text="Project name").grid(row=1, column=0, sticky="w", pady=3)
        ttk.Entry(box, textvariable=self.project_name, width=30).grid(
            row=1, column=1, sticky="w", pady=3
        )
        box.columnconfigure(1, weight=1)
        buttons = ttk.Frame(tab)
        buttons.pack(fill="x", pady=PAD)
        ttk.Button(buttons, text="Create project from form", command=self.new_project).pack(
            side="left", padx=(0, 4)
        )
        ttk.Button(
            buttons, text="Run project", style="Accent.TButton", command=self.run_project
        ).pack(side="left", padx=(0, 4))
        self.project_detail = tk.Text(tab, wrap="word", bg="#f5f5f5")
        self.project_detail.pack(fill="both", expand=True)
        self.project_detail.insert(
            "1.0",
            "Create an antenna.yaml from the Design tab, or open an existing one.\n"
            "Run project executes design -> tune -> validate -> report.",
        )
        self.project_detail.configure(state="disabled")

    def _build_menu(self) -> None:
        menu = tk.Menu(self)
        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(label="Open work folder", command=self.open_work)
        file_menu.add_command(label="Open run folder", command=self.open_selected)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.destroy)
        tools = tk.Menu(menu, tearoff=False)
        tools.add_command(label="Doctor", command=self.doctor)
        tools.add_command(label="Refresh runs", command=self.refresh_runs)
        help_menu = tk.Menu(menu, tearoff=False)
        help_menu.add_command(label="About", command=self.about)
        menu.add_cascade(label="File", menu=file_menu)
        menu.add_cascade(label="Tools", menu=tools)
        menu.add_cascade(label="Help", menu=help_menu)
        self.configure(menu=menu)

    def _build_runs_tab(self) -> None:
        tab = ttk.Frame(self.tabs, padding=PAD)
        self.tabs.add(tab, text="Runs && Evidence")
        columns = ("id", "family", "engine", "f0", "s11", "passed")
        self.tree: Any = ttk.Treeview(tab, columns=columns, show="headings", height=12)
        headings = {
            "id": "Run",
            "family": "Family",
            "engine": "Engine",
            "f0": "f0 (GHz)",
            "s11": "S11 (dB)",
            "passed": "Spec",
        }
        widths = {"id": 190, "family": 150, "engine": 70, "f0": 90, "s11": 90, "passed": 70}
        for col in columns:
            self.tree.heading(col, text=headings[col])
            self.tree.column(col, width=widths[col], anchor="w")
        self.tree.pack(fill="x")
        self.tree.bind("<Double-1>", lambda _e: self.validate_selected())
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=PAD)
        for label, cmd in (
            ("Refresh", self.refresh_runs),
            ("Validate", self.validate_selected),
            ("Write report", self.report_selected),
            ("Export evidence", self.export_selected),
            ("Open run folder", self.open_selected),
        ):
            ttk.Button(bar, text=label, command=cmd).pack(side="left", padx=(0, 4))
        self.detail = tk.Text(tab, wrap="word", bg="#f5f5f5")
        self.detail.pack(fill="both", expand=True)

    def _build_log_tab(self) -> None:
        tab = ttk.Frame(self.tabs, padding=PAD)
        self.tabs.add(tab, text="Log")
        self.log_text = tk.Text(tab, wrap="word", bg="#101820", fg="#d7e3ee")
        self.log_text.pack(fill="both", expand=True)
        self.log_text.configure(state="disabled")

    # -- form and threading ------------------------------------------------------------
    def form_state(self) -> FormState:
        return FormState(
            freq_ghz=float(self.vars["freq"].get()),
            bandwidth_mhz=float(self.vars["bw"].get()),
            width_mm=float(self.vars["width"].get()),
            height_mm=float(self.vars["height"].get()),
            substrate=str(self.vars["substrate"].get()),
            family=str(self.vars["family"].get()),
            engine=str(self.vars["engine"].get()),
            f0_tol_pct=float(self.vars["tol"].get()),
            farfield=bool(self.vars["farfield"].get()),
        )

    def _spec_or_error(self) -> Any:
        try:
            return self.form_state().to_spec()
        except Exception as exc:  # pydantic/ValueError
            messagebox.showerror("Invalid requirement", str(exc))
            return None

    def run_async(self, label: str, work: Callable[[], Any]) -> None:
        if self.busy:
            messagebox.showinfo("Antenna Studio", "A task is already running.")
            return
        self.busy = True
        self.run_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.log(f"{label}...")
        threading.Thread(target=self._worker, args=(label, work), daemon=True).start()

    def _worker(self, label: str, work: Callable[[], Any]) -> None:
        try:
            result = work()
            self.events.put(("done", label, result))
        except Exception as exc:  # surfaced in the UI, never swallowed
            self.events.put(("error", label, f"{type(exc).__name__}: {exc}"))

    def _drain_events(self) -> None:
        try:
            while True:
                kind, label, payload = self.events.get_nowait()
                if kind == "log":
                    self.log(str(label))
                elif kind == "error":
                    self.busy = False
                    self.run_button.configure(state="normal")
                    self.cancel_button.configure(state="disabled")
                    self.log(f"{label} failed: {payload}")
                    messagebox.showerror(label, str(payload))
                else:
                    self.busy = False
                    self.run_button.configure(state="normal")
                    self.cancel_button.configure(state="disabled")
                    self.log(f"{label} done")
                    self._handle_result(label, payload)
        except queue.Empty:
            pass
        self.after(100, self._drain_events)

    def _handle_result(self, label: str, payload: Any) -> None:
        if label == "Recommend":
            self.log(json.dumps(payload.get("candidates", [])[:3], indent=2, default=str))
        elif label == "Design":
            self.current_design = Path(payload["design_file"])
            self.show_preview(Path(payload["preview"]))
            self.log(
                f"{payload['family']} on {payload['substrate']}: board {payload['board_mm']} mm; "
                f"DRC ok={payload['drc_ok']}"
            )
        elif label == "Run":
            out = Path(payload["out"])
            self.show_preview(out / "design_final.png")
            self.log(
                json.dumps(payload.get("validation", payload.get("tune")), indent=2, default=str)
            )
            self.refresh_runs()
            self.tabs.select(2)
        elif label == "Project file":
            self.project_path.set(payload["path"])
            self.log(f"project written to {payload['path']}")
        elif label == "Project":
            self.project_detail.configure(state="normal")
            self.project_detail.delete("1.0", "end")
            self.project_detail.insert("end", format_validation(payload.get("validation", {})))
            self.project_detail.configure(state="disabled")
            self.refresh_runs()
            self.log(f"project run {payload.get('run_id', '?')} finished")
        elif label == "Validate":
            self.detail.delete("1.0", "end")
            self.detail.insert("end", format_validation(payload["validation"]))
            self.log(
                f"run {payload['run_id']}: {payload['validation']['overall']} "
                f"(manifest ok={payload['manifest']['ok']})"
            )
        elif label == "Doctor":
            self.detail.delete("1.0", "end")
            self.detail.insert("end", json.dumps(payload, indent=2, default=str))
        elif label == "Report":
            self.log(f"report written to {payload['out']}")
            open_path(Path(payload["out"]))
        elif label == "Export":
            self.log(f"exported {len(payload['files'])} files to {payload['out']}")
            open_path(Path(payload["out"]))
        else:
            self.log(json.dumps(payload, indent=2, default=str))

    # -- actions -----------------------------------------------------------------------
    def recommend(self) -> None:
        spec = self._spec_or_error()
        if spec is None:
            return
        self.run_async("Recommend", lambda: service.recommend_for(spec))

    def design_preview(self) -> None:
        spec = self._spec_or_error()
        if spec is None:
            return
        family = str(self.vars["family"].get())
        out = self.work / f"design_{int(time.time())}"
        self.run_async(
            "Design",
            lambda: service.design_new(
                spec, family=None if family == "auto" else family, out=out / "design.json"
            ),
        )

    def open_pretrace(self) -> None:
        from .pretrace import open_pretrace_dialog

        picked = filedialog.askopenfilename(
            filetypes=[("Images", "*.png *.jpg *.jpeg *.svg"), ("All files", "*.*")]
        )
        if not picked:
            return
        img_path = Path(picked)
        recipe = open_pretrace_dialog(self, img_path)
        if recipe is not None:
            self.image_path = img_path
            self.image_recipe = recipe
            self.log(f"pre-trace recipe ready for {img_path.name} (route={recipe.route})")

    def run_design(self) -> None:
        spec = self._spec_or_error()
        if spec is None:
            return
        family = str(self.vars["family"].get())
        engine = str(self.vars["engine"].get())
        farfield = bool(self.vars["farfield"].get())
        out = self.work / f"run_{int(time.time())}"
        selected_image = self.image_path
        selected_recipe = self.image_recipe

        def work() -> Any:
            return service.create(
                self.store,
                spec,
                image=selected_image,
                image_recipe=selected_recipe,
                engine=engine,
                out=out,
                family=None if family == "auto" else family,
                max_iter=8,
                wall_time_s=3600,
                farfield=farfield,
                progress=lambda m: self.events.put(("log", m, None)),
            )

        if farfield:
            self.log("far-field requested: final verification will include gain/efficiency")
        self.run_async("Run", work)

    def cancel_solve(self) -> None:
        jobs = [
            *self.store.list_jobs("queued", limit=10),
            *self.store.list_jobs("running", limit=10),
        ]
        for job in jobs:
            self.store.request_cancel(job["id"])
        self.log(f"cancel requested for {len(jobs)} queued/running job(s)")

    def open_work(self) -> None:
        open_path(self.work)

    def doctor(self) -> None:
        self.run_async("Doctor", service.doctor)

    # -- project actions ----------------------------------------------------------------
    def open_project(self) -> None:
        path = filedialog.askopenfilename(
            title="Open antenna.yaml",
            filetypes=[("Antenna project", "*.yaml *.yml"), ("All files", "*.*")],
        )
        if path:
            self.project_path.set(path)

    def new_project(self) -> None:
        spec = self._spec_or_error()
        if spec is None:
            return
        path = Path(self.project_path.get())
        family = str(self.vars["family"].get())
        self.run_async(
            "Project file",
            lambda: service.project_init(
                path,
                spec,
                name=self.project_name.get() or "antenna",
                family=family,
                substrate=spec.substrate,
            ),
        )

    def run_project(self) -> None:
        path = Path(self.project_path.get())
        if not path.is_file():
            messagebox.showerror("Project", f"Project file not found: {path}")
            return
        engine = str(self.vars["engine"].get())
        farfield = bool(self.vars["farfield"].get())

        def work() -> Any:
            return service.project_run(
                self.store,
                path,
                engine=engine,
                farfield=farfield,
                progress=lambda m: self.events.put(("log", m, None)),
            )

        self.run_async("Project", work)

    def about(self) -> None:
        messagebox.showinfo(
            "About Antenna Studio",
            "Antenna Studio 0.1\n\n"
            "Design, simulate, tune and validate planar antennas with Ansys HFSS.\n"
            "Results include validation gates, artifact hashes and an evidence level.\n"
            "Simulation evidence supports engineering review; it is not certification.",
        )

    # -- runs --------------------------------------------------------------------------
    def refresh_runs(self) -> None:
        for row in self.tree.get_children():
            self.tree.delete(row)
        try:
            runs = service.runs_list(self.store, limit=100)["runs"]
        except Exception as exc:  # store not ready
            self.log(f"runs unavailable: {exc}")
            return
        for r in runs:
            self.tree.insert(
                "",
                "end",
                values=(
                    r["id"],
                    r["family"],
                    r["engine"],
                    f"{r['f0_ghz']:.4f}" if r.get("f0_ghz") is not None else "",
                    f"{r['s11_at_f0_db']:.1f}" if r.get("s11_at_f0_db") is not None else "",
                    "PASS" if r["passed"] else "FAIL",
                ),
            )

    def selected_run(self) -> str | None:
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo("Antenna Studio", "Select a run first.")
            return None
        return str(self.tree.item(selection[0], "values")[0])

    def validate_selected(self) -> None:
        run_id = self.selected_run()
        if run_id:
            self.run_async("Validate", lambda: service.validate_run(self.store, run_id))

    def report_selected(self) -> None:
        run_id = self.selected_run()
        if not run_id:
            return
        out = filedialog.asksaveasfilename(
            defaultextension=".md", initialfile=f"{run_id}-report.md", title="Save report"
        )
        if out:
            self.run_async("Report", lambda: service.report_for_run(self.store, run_id, Path(out)))

    def export_selected(self) -> None:
        run_id = self.selected_run()
        if not run_id:
            return
        out = filedialog.askdirectory(title="Export run evidence")
        if out:
            self.run_async("Export", lambda: service.runs_export(self.store, run_id, Path(out)))

    def open_selected(self) -> None:
        run_id = self.selected_run()
        if run_id:
            open_path(self.store.run_dir_for(run_id))

    # -- helpers -----------------------------------------------------------------------
    def show_preview(self, path: Path) -> None:
        if not path.is_file():
            return
        try:
            image = Image.open(path)
            image.thumbnail((900, 480))
            self._preview_image = ImageTk.PhotoImage(image)
            self.preview_label.configure(image=self._preview_image, text="")
        except OSError as exc:
            self.log(f"preview unavailable: {exc}")

    def log(self, message: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        for widget in (self.status, self.log_text):
            widget.configure(state="normal")
            widget.insert("end", f"{stamp}  {message}\n")
            widget.see("end")
            widget.configure(state="disabled")


def run() -> None:
    app = AntennaApp()
    app.mainloop()


if __name__ == "__main__":
    run()
