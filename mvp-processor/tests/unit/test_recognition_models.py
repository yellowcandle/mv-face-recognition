"""Unit tests for pluggable ONNX recognition encoders and preprocessing."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.recognition_models import (  # noqa: E402
    OnnxFaceEncoder,
    get_recognizer_spec,
    preprocess_aligned_face,
    resolve_recognizer_config,
)


def _write_tiny_encoder_onnx(
    path: Path, out_dim: int = 512, *, dynamic_output_batch: bool = False
) -> Path:
    """Create a valid ONNX model mapping (N, 3, 112, 112) -> (N or 1, out_dim) deterministically."""
    rng = np.random.RandomState(0)
    # Reduce (N, 3, 112, 112) -> (N, 3) via GlobalAveragePool, flatten to (N, 3), MatMul -> (N, out_dim)
    weights = rng.randn(3, out_dim).astype(np.float32) * 3.0
    w_init = numpy_helper.from_array(weights, name="W")

    gap = helper.make_node("GlobalAveragePool", ["input"], ["pooled"])
    flat = helper.make_node("Flatten", ["pooled"], ["flat"], axis=1)
    mm = helper.make_node("MatMul", ["flat", "W"], ["output"])

    in_batch = "N" if dynamic_output_batch else 1
    out_batch = "N" if dynamic_output_batch else 1
    graph = helper.make_graph(
        [gap, flat, mm],
        "tiny-face-encoder",
        [helper.make_tensor_value_info("input", TensorProto.FLOAT, [in_batch, 3, 112, 112])],
        [helper.make_tensor_value_info("output", TensorProto.FLOAT, [out_batch, out_dim])],
        initializer=[w_init],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 8
    onnx.save(model, str(path))
    return path


def test_preprocess_aligned_face_respects_bgr_vs_rgb_and_scaling() -> None:
    # Solid BGR pixel: B=0, G=127, R=255
    crop_bgr = np.zeros((112, 112, 3), dtype=np.uint8)
    crop_bgr[:, :, 0] = 0
    crop_bgr[:, :, 1] = 127
    crop_bgr[:, :, 2] = 255

    rgb_blob = preprocess_aligned_face(crop_bgr, get_recognizer_spec("buffalo_l"))
    bgr_blob = preprocess_aligned_face(crop_bgr, get_recognizer_spec("adaface"))

    assert rgb_blob.shape == (1, 3, 112, 112)
    assert rgb_blob.dtype == np.float32
    # RGB: channel 0 is R=255 -> +1.0, channel 2 is B=0 -> -1.0
    assert rgb_blob[0, 0, 0, 0] == pytest.approx(1.0, abs=1e-4)
    assert rgb_blob[0, 1, 0, 0] == pytest.approx((127.0 - 127.5) / 127.5, abs=1e-4)
    assert rgb_blob[0, 2, 0, 0] == pytest.approx(-1.0, abs=1e-4)
    # BGR: channel 0 is B=0 -> -1.0, channel 2 is R=255 -> +1.0
    assert bgr_blob[0, 0, 0, 0] == pytest.approx(-1.0, abs=1e-4)
    assert bgr_blob[0, 2, 0, 0] == pytest.approx(1.0, abs=1e-4)


def test_onnx_face_encoder_returns_unit_vector_and_raw_norm(tmp_path: Path) -> None:
    onnx_path = _write_tiny_encoder_onnx(tmp_path / "tiny.onnx", out_dim=512)
    encoder = OnnxFaceEncoder(onnx_path, spec="adaface")
    crop = np.full((112, 112, 3), 200, dtype=np.uint8)

    emb, raw_norm = encoder.encode_crop(crop)

    assert emb.shape == (512,)
    assert emb.dtype == np.float32
    assert float(np.linalg.norm(emb)) == pytest.approx(1.0, abs=1e-5)
    assert raw_norm > 0.0

    # Doubling input signal scale changes raw_norm proportionally while unit vector stays aligned.
    crop_bright = np.full((112, 112, 3), 255, dtype=np.uint8)
    emb_b, raw_norm_b = encoder.encode_crop(crop_bright)
    assert float(np.dot(emb, emb_b)) == pytest.approx(1.0, abs=1e-4)
    assert raw_norm_b > raw_norm


def test_onnx_face_encoder_encode_crops_dynamic_and_static_batch(tmp_path: Path) -> None:
    crops = [
        np.full((112, 112, 3), 180, dtype=np.uint8),
        np.full((112, 112, 3), 210, dtype=np.uint8),
        np.full((112, 112, 3), 240, dtype=np.uint8),
    ]
    static_enc = OnnxFaceEncoder(
        _write_tiny_encoder_onnx(tmp_path / "static.onnx", dynamic_output_batch=False),
        spec="glintr100",
    )
    dynamic_enc = OnnxFaceEncoder(
        _write_tiny_encoder_onnx(tmp_path / "dynamic.onnx", dynamic_output_batch=True),
        spec="adaface",
    )
    assert not static_enc.supports_batching
    assert dynamic_enc.supports_batching

    s_embs, s_norms = static_enc.encode_crops(crops, batch_size=2)
    d_embs, d_norms = dynamic_enc.encode_crops(crops, batch_size=2)
    assert s_embs.shape == (3, 512)
    assert s_norms.shape == (3,)
    assert d_embs.shape == (3, 512)
    assert d_norms.shape == (3,)
    np.testing.assert_allclose(np.linalg.norm(s_embs, axis=1), 1.0, atol=1e-5)
    np.testing.assert_allclose(np.linalg.norm(d_embs, axis=1), 1.0, atol=1e-5)


def test_build_reference_cache_records_recognizer_and_validates_onnx(tmp_path: Path) -> None:
    import cv2

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import build_reference_cache as brc

    photos = tmp_path / "photos"
    c1 = photos / "contestant_1"
    c1.mkdir(parents=True)
    cv2.imwrite(str(c1 / "a.jpg"), np.zeros((64, 64, 3), dtype=np.uint8))

    out = tmp_path / "out"
    onnx_path = _write_tiny_encoder_onnx(tmp_path / "ada.onnx", out_dim=512)

    class _FakeFace:
        bbox = np.array([10.0, 10.0, 50.0, 50.0], dtype=np.float32)
        det_score = 0.95
        kps = None

    class _FakeApp:
        def get(self, _img):
            return [_FakeFace()]

    with patch("face_detector.create_face_app", return_value=_FakeApp()) as mock_create:
        manifest = brc.build(
            [photos],
            out,
            recognizer="adaface",
            recognizer_onnx=onnx_path,
        )

    assert manifest["recognizer"] == "adaface"
    assert manifest["reference_count"] == 1
    assert mock_create.call_args.kwargs["allowed_modules"] == ["detection"]

    with pytest.raises(FileNotFoundError):
        brc.build([photos], out, recognizer="adaface", recognizer_onnx=tmp_path / "missing.onnx")


def test_resolve_recognizer_config_defaults_and_expanduser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("ADAFACE_ONNX_PATH", raising=False)

    assert resolve_recognizer_config({}) == ("buffalo_l", None)
    assert resolve_recognizer_config({"face_recognition": {}}) == ("buffalo_l", None)

    name, path = resolve_recognizer_config(
        {
            "face_recognition": {
                "recognizer": "adaface",
                "recognizer_onnx": "~/models/adaface.onnx",
            }
        }
    )
    assert name == "adaface"
    assert path == tmp_path / "models" / "adaface.onnx"


def test_resolve_recognizer_config_env_override_only_for_adaface(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ADAFACE_ONNX_PATH", "~/env_override/ada.onnx")

    ada_name, ada_path = resolve_recognizer_config(
        {
            "face_recognition": {
                "recognizer": "adaface",
                "recognizer_onnx": "/configured/path.onnx",
            }
        }
    )
    assert ada_name == "adaface"
    assert ada_path == tmp_path / "env_override" / "ada.onnx"

    buf_name, buf_path = resolve_recognizer_config(
        {
            "face_recognition": {
                "recognizer": "buffalo_l",
                "recognizer_onnx": "/configured/buffalo.onnx",
            }
        }
    )
    assert buf_name == "buffalo_l"
    assert buf_path == Path("/configured/buffalo.onnx")


def test_onnx_face_encoder_expands_tilde(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    _write_tiny_encoder_onnx(models_dir / "tiny.onnx", out_dim=512)

    encoder = OnnxFaceEncoder("~/models/tiny.onnx", spec="adaface")
    assert encoder.onnx_path == models_dir / "tiny.onnx"
    emb, raw_norm = encoder.encode_crop(np.full((112, 112, 3), 200, dtype=np.uint8))
    assert emb.shape == (512,)
    assert raw_norm > 0.0
