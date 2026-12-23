"""Lightweight Tkinter pre-trace dialog for cropping, clutter removal, and recipe export."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..image.trace import EditRecipe


def canvas_to_image_xy(
    cx: float, cy: float, *, canvas_w: float, canvas_h: float, img_w: int, img_h: int
) -> tuple[int, int]:
    """Convert canvas coordinates to clamped image pixel coordinates (pure, testable)."""
    if canvas_w <= 0 or canvas_h <= 0:
        return 0, 0
    ix = int(round(cx * img_w / canvas_w))
    iy = int(round(cy * img_h / canvas_h))
    return max(0, min(img_w, ix)), max(0, min(img_h, iy))


def normalize_crop_box(
    x0: int, y0: int, x1: int, y1: int, *, img_w: int, img_h: int
) -> tuple[int, int, int, int]:
    """Sort and clamp a drag-selected crop box to image bounds."""
    lx, rx = sorted((max(0, min(img_w, x0)), max(0, min(img_w, x1))))
    ty, by = sorted((max(0, min(img_h, y0)), max(0, min(img_h, y1))))
    return lx, ty, max(lx + 1, rx), max(ty + 1, by)


def open_pretrace_dialog(
    parent: Any,
    image_path: Path,
    *,
    initial_recipe: EditRecipe | None = None,
    on_save: Any = None,
) -> EditRecipe | None:
    """Open a `tk.Toplevel` crop/route/threshold editor and return an `EditRecipe`."""
    import tkinter as tk
    from tkinter import filedialog, ttk

    from PIL import Image, ImageTk

    recipe = initial_recipe or EditRecipe()
    result: dict[str, EditRecipe | None] = {"recipe": None}

    win = tk.Toplevel(parent)
    win.title(f"Pre-Trace Editor — {image_path.name}")
    win.geometry("760x560")

    with Image.open(image_path) as raw:
        im = raw.convert("RGB")
    img_w, img_h = im.size
    max_disp = 480
    scale_f = min(1.0, max_disp / max(img_w, img_h))
    disp_w, disp_h = max(1, int(img_w * scale_f)), max(1, int(img_h * scale_f))
    photo = ImageTk.PhotoImage(im.resize((disp_w, disp_h), Image.Resampling.NEAREST))

    canvas = tk.Canvas(win, width=disp_w, height=disp_h, bg="#1e1e1e", cursor="crosshair")
    canvas.pack(side="left", padx=10, pady=10)
    canvas.create_image(0, 0, anchor="nw", image=photo)
    canvas.image = photo  # type: ignore[attr-defined]

    panel = ttk.Frame(win, padding=10)
    panel.pack(side="right", fill="y")

    route_var = tk.StringVar(value=recipe.route)
    thresh_mode_var = tk.StringVar(value=recipe.threshold_mode)
    grid_var = tk.StringVar(
        value=f"{recipe.grid_rows}x{recipe.grid_cols}"
        if recipe.grid_rows and recipe.grid_cols
        else ""
    )
    corners_var = tk.BooleanVar(value=recipe.preserve_corners)
    bridge_var = tk.BooleanVar(value=recipe.bridge)
    crop_state: dict[str, tuple[int, int, int, int] | None] = {"box": recipe.crop_xyxy_px}
    drag: dict[str, int] = {"x0": 0, "y0": 0}
    rect_id: dict[str, int | None] = {"id": None}

    ttk.Label(panel, text="Route").pack(anchor="w")
    ttk.Combobox(
        panel, textvariable=route_var, values=["auto", "grid", "vector", "photo"], state="readonly"
    ).pack(fill="x", pady=(0, 8))
    ttk.Label(panel, text="Threshold Mode").pack(anchor="w")
    ttk.Combobox(
        panel,
        textvariable=thresh_mode_var,
        values=["otsu", "adaptive", "manual"],
        state="readonly",
    ).pack(fill="x", pady=(0, 8))
    ttk.Label(panel, text="Grid RxC (optional, e.g. 12x12)").pack(anchor="w")
    ttk.Entry(panel, textvariable=grid_var).pack(fill="x", pady=(0, 8))
    ttk.Checkbutton(panel, text="Preserve exact corners", variable=corners_var).pack(anchor="w")
    ttk.Checkbutton(panel, text="Bridge islands", variable=bridge_var).pack(anchor="w", pady=(0, 8))
    crop_lbl = ttk.Label(panel, text="Crop: full image (drag on canvas)")
    crop_lbl.pack(anchor="w", pady=(0, 12))

    def _on_down(ev: Any) -> None:
        drag["x0"], drag["y0"] = ev.x, ev.y
        if rect_id["id"] is not None:
            canvas.delete(rect_id["id"])
        rect_id["id"] = canvas.create_rectangle(ev.x, ev.y, ev.x, ev.y, outline="#00ff88", width=2)

    def _on_move(ev: Any) -> None:
        if rect_id["id"] is not None:
            canvas.coords(rect_id["id"], drag["x0"], drag["y0"], ev.x, ev.y)

    def _on_up(ev: Any) -> None:
        ix0, iy0 = canvas_to_image_xy(
            drag["x0"], drag["y0"], canvas_w=disp_w, canvas_h=disp_h, img_w=img_w, img_h=img_h
        )
        ix1, iy1 = canvas_to_image_xy(
            ev.x, ev.y, canvas_w=disp_w, canvas_h=disp_h, img_w=img_w, img_h=img_h
        )
        cb = normalize_crop_box(ix0, iy0, ix1, iy1, img_w=img_w, img_h=img_h)
        crop_state["box"] = cb
        crop_lbl.config(text=f"Crop: {cb[0]},{cb[1]},{cb[2]},{cb[3]}")

    canvas.bind("<ButtonPress-1>", _on_down)
    canvas.bind("<B1-Motion>", _on_move)
    canvas.bind("<ButtonRelease-1>", _on_up)

    def _build_recipe() -> EditRecipe:
        gr, gc = None, None
        txt = grid_var.get().strip().lower()
        if "x" in txt:
            parts = txt.split("x", 1)
            if parts[0].strip().isdigit() and parts[1].strip().isdigit():
                gr, gc = int(parts[0].strip()), int(parts[1].strip())
        return EditRecipe(
            route=route_var.get(),
            crop_xyxy_px=crop_state["box"],
            threshold_mode=thresh_mode_var.get(),
            grid_rows=gr,
            grid_cols=gc,
            preserve_corners=bool(corners_var.get()),
            bridge=bool(bridge_var.get()),
        )

    def _save_json() -> None:
        r = _build_recipe()
        out = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("JSON", "*.json")])
        if out:
            Path(out).write_text(r.to_json(), encoding="utf-8")

    def _apply() -> None:
        r = _build_recipe()
        result["recipe"] = r
        if callable(on_save):
            on_save(r)
        win.destroy()

    ttk.Button(panel, text="Save Recipe JSON...", command=_save_json).pack(fill="x", pady=4)
    ttk.Button(panel, text="Apply & Close", command=_apply).pack(fill="x", pady=4)
    win.wait_window()
    return result["recipe"]
