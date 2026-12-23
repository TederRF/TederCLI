"""Unit tests for opt-in ONNX segmentation and tedercli package naming."""

from __future__ import annotations

import io
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from PIL import Image, ImageDraw

from antenna_cli.errors import AntennaError
from antenna_cli.image import download_model, model_status, segment_mask


class _FakeResp(io.BytesIO):
    def __enter__(self) -> _FakeResp:
        return self

    def __exit__(self, *_args: Any) -> None:
        self.close()


def _make_photo(path: Path) -> Path:
    im = Image.new("RGB", (64, 64), (180, 190, 200))
    draw = ImageDraw.Draw(im)
    draw.ellipse([16, 16, 48, 48], fill=(25, 25, 25))
    im.save(path)
    return path


def test_pyproject_renamed_to_tedercli() -> None:
    data = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["name"] == "tedercli"
    scripts = data["project"]["scripts"]
    assert scripts["tedercli"] == "antenna_cli.cli:main"
    assert scripts["antenna"] == "antenna_cli.cli:main"


def test_model_status_and_mocked_download(tmp_path: Path) -> None:
    st_before = model_status("u2netp", dest=tmp_path)
    assert st_before["installed"] is False
    assert st_before["license"] == "Apache-2.0"

    payload = b"fake-onnx-model-bytes"
    st_after = download_model(
        "u2netp",
        dest=tmp_path,
        opener=lambda _url, timeout=120: _FakeResp(payload),
    )
    assert st_after["installed"] is True
    assert st_after["size_bytes"] == len(payload)
    assert len(st_after["sha256"]) == 64
    assert (tmp_path / "u2netp.onnx.sha256").is_file()


def test_segment_mask_prompts_and_never_downloads_silently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    photo = _make_photo(tmp_path / "photo.png")

    class _FakeSession:
        def __init__(self, _path: str, providers: list[str] | None = None) -> None:
            self.providers = providers

        def get_inputs(self) -> list[Any]:
            return [SimpleNamespace(name="input")]

        def run(self, _out: Any, _feed: dict[str, Any]) -> list[np.ndarray]:
            arr = np.zeros((1, 1, 32, 32), dtype=np.float32)
            arr[0, 0, 8:24, 8:24] = 1.0
            return [arr]

    fake_ort = SimpleNamespace(InferenceSession=_FakeSession, __version__="1.20.0")
    monkeypatch.setitem(__import__("sys").modules, "onnxruntime", fake_ort)

    # Non-interactive with missing model must fail loudly (zero silent download).
    missing_model = tmp_path / "missing" / "u2netp.onnx"
    with pytest.raises(AntennaError) as exc:
        segment_mask(photo, model_path=missing_model)
    assert exc.value.subcode == "MODEL_NOT_DOWNLOADED"

    # Interactive prompt declined must also refuse download.
    asked: list[str] = []

    def _decline(msg: str) -> bool:
        asked.append(msg)
        return False

    with pytest.raises(AntennaError) as exc2:
        segment_mask(photo, model_path=missing_model, confirm_download=_decline)
    assert exc2.value.subcode == "MODEL_NOT_DOWNLOADED"
    assert len(asked) == 1

    # When local model file exists, runs CPU inference and records SHA-256.
    missing_model.parent.mkdir(parents=True, exist_ok=True)
    missing_model.write_bytes(b"mock-onnx")
    mask, info = segment_mask(photo, model_path=missing_model)
    assert mask.any()
    assert info["mask_source"] == "onnx"
    assert info["provider"] == "CPUExecutionProvider"
    assert len(info["model_sha256"]) == 64
