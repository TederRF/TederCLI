# Tutorial: image to antenna

TederCLI supports three image-driven planar antenna families:

| Family | Layer Polarity | Typical Behavior |
|---|---|---|
| `image-radiator` | **Shape = top copper radiator** (upright, no auto-rotation) | Printed monopole (partial ground default) or patch (`--ground full`) |
| `image-slot` | **Shape = hole cut in bottom ground** (auto-rotated across feed) | Microstrip-fed slot / wide-slot antenna |
| `image-ground-cut` | Rectangular patch on top, **shape = hole in bottom ground** | Defected-ground patch antenna |

## 1. Trace a silhouette and inspect fidelity

Use a high-contrast PNG/JPG or a filled SVG:

```powershell
antenna image trace logo.png --role radiator --fab-class lab --min-iou 0.85 --out outline.json
```

Useful tracing flags:

- `--invert`, `--bg {auto,light,dark}`, `--threshold 0..255`: control binarization for tricky logos.
- `--keep all --bridge`: keep disconnected islands and link them with minimum-spanning-tree copper bridges (`>= min_trace`).
- `--fab-margin-mm 0.1`: add wet-etch undercut margin on top of `lab` (`1.0 / 1.0 mm`).
- `--backend {auto,otsu,vtracer,onnx}`: optional extras `pip install antenna-cli[image]` (`vtracer`, `pyclipr`) or `pip install antenna-cli[image-seg]` (`onnxruntime` for CPU quantized segmentation with pinned model SHA-256).

The command writes `outline.json` and `outline.preview.png`, and prints `fidelity` (`iou`, `hausdorff_mm`, `area_changed_pct`, `components_raw`/`cleaned`, `holes_raw`/`cleaned`). If cleaning at `lab` (`1.0 mm`) drops fidelity below `--min-iou`, it exits with `IMAGE_FIDELITY_LOW` and reports a `suggested_scale_factor`.

## 2. Create and validate a design

```powershell
antenna design new --freq 2.45 --image outline.json --role radiator --family image-radiator --fab-class lab --out design.json
antenna design validate design.json
antenna design drc-map design.json
```

`design drc-map` returns spatial bounding boxes and centroids for any thin features or narrow gaps (`< 1.0 mm` for `lab`).

## 3. Simulate and tune

```powershell
antenna create --image logo.png --role radiator --family image-radiator --fab-class lab --freq 2.45 --out runs/logo
```

Or for slot-in-ground:

```powershell
antenna create --image logo.png --role slot --family image-slot --freq 2.45 --out runs/logo-slot
```

## 4. Review provenance and reports

Review `runs/logo/REPORT.md`, `validation.json`, and the run manifest. The same workflow is available from the GUI's **Design & Tune** tab.

## Limits

- Image families are planar copper shapes with a microstrip feed.
- At `lab` (`1.0 / 1.0 mm`), very small high-frequency boards (e.g., 5.8 GHz FR-4) physically have fewer resolvable cells across the silhouette; scale up or relax `fab_class` when `IMAGE_FIDELITY_LOW` or `OUTLINE_TOO_FINE` fires.
- `image-radiator` is enabled for design, DRC, and HFSS submission; a native Windows HFSS golden fixture is still recommended before treating a specific silhouette as publication-verified.
- Check the preview and `design drc-map` before spending HFSS solve time.
