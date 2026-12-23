"""Opt-in CPU ONNX foreground segmentation for messy photos with busy backgrounds.

Models are NEVER downloaded automatically on import or `pip install`. Callers must either:
- run `tedercli image model download u2netp`,
- confirm the interactive prompt on first `--backend onnx` run,
- pass `--download-model`, or
- supply a pre-downloaded local file via `--model-path` (for offline/air-gapped labs).
"""

from __future__ import annotations

import hashlib
import os
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from ..errors import AntennaError, ExitCode, invalid

MODELS: dict[str, dict[str, Any]] = {
    "u2netp": {
        "name": "u2netp",
        "filename": "u2netp.onnx",
        "approx_mb": 4.7,
        "input_size": 320,
        "license": "Apache-2.0",
        "url": "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx",
        "description": "Lightweight U2-Net portrait/object foreground mask model for CPU.",
    }
}


def default_model_dir() -> Path:
    """Return the local cache folder for optional segmentation models."""
    home = os.environ.get("TEDERCLI_HOME") or os.environ.get("ANTENNA_HOME")
    base = Path(home) if home else (Path.home() / ".tedercli")
    return base / "models"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def model_path_for(name: str = "u2netp", dest: Path | None = None) -> Path:
    if name not in MODELS:
        raise invalid(
            f"unknown segmentation model {name!r}; known: {sorted(MODELS)}",
            "UNKNOWN_MODEL",
        )
    folder = dest if dest is not None else default_model_dir()
    return folder / str(MODELS[name]["filename"])


def model_status(name: str = "u2netp", dest: Path | None = None) -> dict[str, Any]:
    path = model_path_for(name, dest)
    meta = MODELS[name]
    exists = path.is_file()
    info: dict[str, Any] = {
        "model": name,
        "path": str(path),
        "installed": exists,
        "approx_mb": meta["approx_mb"],
        "license": meta["license"],
        "url": meta["url"],
        "description": meta["description"],
    }
    if exists:
        info["size_bytes"] = path.stat().st_size
        sidecar = path.with_suffix(path.suffix + ".sha256")
        info["sha256"] = (
            sidecar.read_text(encoding="utf-8").strip().split()[0]
            if sidecar.is_file()
            else sha256_file(path)
        )
    return info


def download_model(
    name: str = "u2netp",
    *,
    dest: Path | None = None,
    opener: Callable[..., Any] | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Download an optional ONNX model atomically and write a SHA-256 sidecar."""
    target = model_path_for(name, dest)
    meta = MODELS[name]
    url = str(meta["url"])
    if not url.startswith("https://"):
        raise invalid(f"refusing non-HTTPS model URL: {url}", "INVALID_MODEL_URL")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    say = progress or (lambda _m: None)
    say(f"Downloading {name} (~{meta['approx_mb']} MB) to {target} ...")
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(url, timeout=120) as resp, tmp.open("wb") as out:  # noqa: S310 - HTTPS URL pinned above
            while True:
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                out.write(chunk)
        tmp.replace(target)
    except Exception as exc:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise AntennaError(
            f"failed to download model {name!r}: {exc}",
            code=ExitCode.SOLVER_ERROR,
            subcode="MODEL_DOWNLOAD_FAILED",
            details={"model": name, "url": url},
            hint="Check your internet connection or pass --model-path with a local ONNX file.",
        ) from exc
    digest = sha256_file(target)
    target.with_suffix(target.suffix + ".sha256").write_text(
        f"{digest}  {target.name}\n", encoding="utf-8"
    )
    return model_status(name, dest)


def _preprocess(im: Image.Image, input_size: int) -> np.ndarray:
    rgb = im.convert("RGB").resize((input_size, input_size), Image.Resampling.BILINEAR)
    arr = np.asarray(rgb, dtype=np.float32) / 255.0
    # Standard ImageNet normalization used by U2-Net / u2netp.
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    arr = (arr - mean) / std
    return np.transpose(arr, (2, 0, 1))[None, ...]


MAX_SALIENCY_CACHE = 8
_SESSION_CACHE: dict[tuple[str, int], tuple[Any, str]] = {}
_SALIENCY_CACHE: dict[tuple[str, str], tuple[np.ndarray, int, int, int, int]] = {}


def clear_caches() -> None:
    """Clear in-memory ONNX session and saliency caches."""
    _SESSION_CACHE.clear()
    _SALIENCY_CACHE.clear()


def segment_mask(
    image_path: Path,
    *,
    model_name: str = "u2netp",
    model_path: Path | None = None,
    max_side: int = 512,
    threshold: float = 0.5,
    invert: bool = False,
    allow_download: bool = False,
    confirm_download: Callable[[str], bool] | None = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Generate a binary foreground mask on CPU using an opt-in ONNX model."""
    try:
        import onnxruntime as ort
    except ImportError as exc:
        raise invalid(
            "optional package 'onnxruntime' is not installed; install with `pip install tedercli[image-seg]`",
            "MISSING_DEPENDENCY",
        ) from exc

    resolved = model_path if model_path is not None else model_path_for(model_name)
    if not resolved.is_file():
        meta = MODELS.get(model_name, {"approx_mb": 5.0})
        prompt_msg = (
            f"Model '{model_name}' (~{meta['approx_mb']} MB, {meta.get('license', 'open')}) "
            f"is not downloaded yet ({resolved}). Download it now?"
        )
        should_dl = allow_download or (
            confirm_download is not None and bool(confirm_download(prompt_msg))
        )
        if not should_dl:
            raise AntennaError(
                f"segmentation model '{model_name}' is not installed at {resolved}",
                code=ExitCode.INVALID_INPUT,
                subcode="MODEL_NOT_DOWNLOADED",
                details={"model": model_name, "expected_path": str(resolved)},
                hint=(
                    f"Run `tedercli image model download {model_name}` "
                    "or pass --download-model / --model-path."
                ),
            )
        download_model(model_name, dest=resolved.parent)

    meta = MODELS.get(model_name, {"input_size": 320})
    in_size = int(meta["input_size"])
    mtime_ns = resolved.stat().st_mtime_ns
    sess_key = (str(resolved), mtime_ns)
    if sess_key in _SESSION_CACHE:
        sess, model_sha = _SESSION_CACHE[sess_key]
    else:
        sess = ort.InferenceSession(str(resolved), providers=["CPUExecutionProvider"])
        model_sha = sha256_file(resolved)
        _SESSION_CACHE[sess_key] = (sess, model_sha)

    img_sha = sha256_file(image_path)
    sal_key = (img_sha, model_sha)
    if sal_key in _SALIENCY_CACHE:
        norm, orig_w, orig_h, work_w, work_h = _SALIENCY_CACHE[sal_key]
    else:
        with Image.open(image_path) as im:
            im.load()
            orig_w, orig_h = im.size
            scale_f = max(64, max_side) / max(orig_w, orig_h)
            work_w = max(1, round(orig_w * scale_f)) if scale_f < 1 else orig_w
            work_h = max(1, round(orig_h * scale_f)) if scale_f < 1 else orig_h
            tensor = _preprocess(im, in_size)
        input_name = sess.get_inputs()[0].name
        outputs = sess.run(None, {input_name: tensor})
        pred = np.squeeze(np.asarray(outputs[0], dtype=np.float32))
        if pred.ndim > 2:
            pred = pred[0]
        pmin, pmax = float(pred.min()), float(pred.max())
        norm = (pred - pmin) / (pmax - pmin + 1e-8)
        if len(_SALIENCY_CACHE) >= MAX_SALIENCY_CACHE:
            _SALIENCY_CACHE.pop(next(iter(_SALIENCY_CACHE)))
        _SALIENCY_CACHE[sal_key] = (norm, orig_w, orig_h, work_w, work_h)
    sal_im = Image.fromarray((norm * 255.0).astype(np.uint8), mode="L").resize(
        (work_w, work_h), Image.Resampling.BILINEAR
    )
    mask = (np.asarray(sal_im, dtype=np.float32) / 255.0) >= float(threshold)
    if invert:
        mask = ~mask
    info: dict[str, Any] = {
        "source_size_px": [orig_w, orig_h],
        "mask_source": "onnx",
        "model": model_name,
        "model_path": str(resolved),
        "model_sha256": model_sha,
        "input_size": in_size,
        "threshold": float(threshold),
        "provider": "CPUExecutionProvider",
        "onnxruntime_version": str(getattr(ort, "__version__", "unknown")),
    }
    if invert:
        info["inverted"] = True
    return mask, info
