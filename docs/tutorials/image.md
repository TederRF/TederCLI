# Tutorial: image to antenna

TederCLI supports three image-driven planar antenna families:

| Family | Layer Polarity | Typical Behavior | Status |
|---|---|---|---|
| `image-radiator` | **Shape = top copper radiator** (upright, no auto-rotation) | Printed monopole (partial ground default) or patch (`--ground full`) | Experimental (no golden yet) |
| `image-slot` | **Shape = hole cut in bottom ground** (auto-rotated across feed) | Microstrip-fed slot / wide-slot antenna | Golden pass |
| `image-ground-cut` | Rectangular patch on top, **shape = hole in bottom ground** | Defected-ground patch antenna | Golden pass |

## 1. Trace a silhouette, pixel grid, or photo

```bash
# Clean logo or SVG (keeps interior cutouts and slots)
tedercli image trace logo.png --role radiator --backend otsu --fab-class standard --min-iou 0.90 --out outline.json

# Pixelated / binary grid antenna (crisp 90° corners, zero bevels)
tedercli image trace pixel_patch.png --grid 12x12 --preserve-corners --keep all --bridge --fab-class lab --out outline.json

# Messy photo with background/watermark (opt-in CPU ONNX u2netp, ~4.7 MB)
pip install "tedercli[image-seg]"
tedercli image model download u2netp
tedercli image trace photo.jpg --backend onnx --role radiator --fab-class standard --out outline.json
```

Useful tracing flags:

- `--threshold-mode {otsu,manual,adaptive}`, `--threshold 0..255`, `--invert`, `--bg {auto,light,dark}`: handle tricky logos or shadowed photos (`adaptive` uses pure PIL/NumPy local box-mean thresholding).
- `--crop x0,y0,x1,y1` and `--drop-islands 1,2`: crop before tracing and drop unwanted components deterministically.
- `--grid RxC`, `--manhattan`, `--preserve-corners`: snap pixel antennas to exact Manhattan 90° corners with zero bevels.
- `--keep all --bridge`: keep disconnected islands and link them with minimum-spanning-tree copper bridges (`>= min_trace`).
- `--recipe recipe.json`: replay an `EditRecipe` saved by the GUI **Image / Pre-Trace…** dialog.
- `--fab-margin-mm 0.1`: add wet-etch undercut margin on top of `lab` (`1.0 / 1.0 mm`).

The command writes `outline.json` and `outline.preview.png`, and prints `fidelity` (`iou`, `hausdorff_mm`, `area_changed_pct`, `components_raw`/`cleaned`, `holes_raw`/`cleaned`). If cleaning drops fidelity below `--min-iou`, it exits with `IMAGE_FIDELITY_LOW` and reports a `suggested_scale_factor`.

> Note: `vtracer` is **not** bundled; passing `--backend vtracer` fails explicitly with `BACKEND_NOT_IMPLEMENTED`.

## 2. Create and validate a design

```bash
tedercli design new --freq 2.45 --image outline.json --role radiator --family image-radiator --fab-class standard --out design.json
tedercli design validate design.json
tedercli design drc-map design.json
```

`design drc-map` returns spatial bounding boxes, centroids, and region counts for any thin features or narrow gaps.

## 3. Simulate and tune (licensed Windows HFSS)

```bash
tedercli sim submit design.json --farfield --wait
```

Or end-to-end from the image:

```bash
tedercli create --image logo.png --role radiator --family image-radiator --fab-class standard --freq 2.45 --out runs/logo
```

## 4. Review provenance and reports

Review `runs/logo/REPORT.md`, `validation.json`, and the SHA-256 `manifest.json`. The same workflow is available from `antenna-gui` (**Design & Tune** tab → **Image / Pre-Trace…**).

## Limits

- Image families are planar copper shapes with a microstrip feed.
- At `lab` (`1.0 / 1.0 mm`), very small high-frequency boards physically have fewer resolvable cells across the silhouette; scale up or relax `fab_class` when `IMAGE_FIDELITY_LOW` or `OUTLINE_TOO_FINE` fires.
- `image-radiator` is flagged `experimental: true` until a native Windows HFSS golden passes.
- Always check the preview and `design drc-map` before spending HFSS solve time.
