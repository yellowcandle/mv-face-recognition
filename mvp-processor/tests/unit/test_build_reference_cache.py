"""Curation and configuration of the reference cache."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import onnx
import pytest
from onnx import TensorProto, helper, numpy_helper

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
_SPEC = importlib.util.spec_from_file_location(
    "build_reference_cache", _SCRIPTS / "build_reference_cache.py"
)
assert _SPEC is not None and _SPEC.loader is not None
module = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(module)


def _write_tiny_encoder_onnx(path: Path, out_dim: int = 512) -> Path:
    rng = np.random.RandomState(0)
    weights = rng.randn(3, out_dim).astype(np.float32) * 3.0
    w_init = numpy_helper.from_array(weights, name="W")
    gap = helper.make_node("GlobalAveragePool", ["input"], ["pooled"])
    flat = helper.make_node("Flatten", ["pooled"], ["flat"], axis=1)
    mm = helper.make_node("MatMul", ["flat", "W"], ["output"])
    graph = helper.make_graph(
        [gap, flat, mm],
        "tiny-face-encoder",
        [helper.make_tensor_value_info("input", TensorProto.FLOAT, ["N", 3, 112, 112])],
        [helper.make_tensor_value_info("output", TensorProto.FLOAT, ["N", out_dim])],
        initializer=[w_init],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 8
    onnx.save(model, str(path))
    return path


def _make_photo_tree(root: Path) -> Path:
    photos = root / "photos"
    c1 = photos / "contestant_1"
    c1.mkdir(parents=True)
    cv2.imwrite(str(c1 / "a.jpg"), np.full((64, 64, 3), 180, dtype=np.uint8))
    return photos


def test_drops_a_reference_that_matches_another_contestant_better() -> None:
    embeddings = np.array(
        [
            [1.0, 0.0, 0.0],  # contestant 1: identical to contestant 2's photo
            [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0],
            [1.0, 0.0, 0.0],  # contestant 2
        ],
        dtype=np.float32,
    )
    ids = np.array(["1", "1", "1", "2"])

    keep = module.curate_references(embeddings, ids)

    assert not keep[0], "the cross-contestant duplicate must be dropped"
    assert keep[1] and keep[2], "the floor keeps two references for contestant 1"
    assert keep[3], "a thin roster entry is never erased"


def test_keeps_every_contestant_with_at_most_two_photos() -> None:
    embeddings = np.array([[1.0, 0.0], [1.0, 0.0], [0.0, 1.0]], dtype=np.float32)
    ids = np.array(["1", "1", "2"])

    keep = module.curate_references(embeddings, ids)

    assert keep.all()


def test_build_accepts_single_path_and_batches_encoder(tmp_path: Path) -> None:
    photos = _make_photo_tree(tmp_path)
    out = tmp_path / "out"
    onnx_path = _write_tiny_encoder_onnx(tmp_path / "ada.onnx")

    class _FakeFace:
        bbox = np.array([10.0, 10.0, 50.0, 50.0], dtype=np.float32)
        det_score = 0.95
        kps = None

    class _FakeApp:
        def get(self, _img: np.ndarray) -> list[_FakeFace]:
            return [_FakeFace()]

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
    from recognition_models import OnnxFaceEncoder

    with (
        patch("face_detector.create_face_app", return_value=_FakeApp()),
        patch.object(
            OnnxFaceEncoder, "encode_crops", wraps=OnnxFaceEncoder(onnx_path, spec="adaface").encode_crops
        ) as mock_batch,
    ):
        manifest = module.build(
            photos,
            out,
            recognizer="adaface",
            recognizer_onnx=onnx_path,
        )

    assert manifest["recognizer"] == "adaface"
    assert manifest["reference_count"] == 1
    assert manifest["photo_trees"] == [str(photos)]
    assert mock_batch.call_count == 1
    assert mock_batch.call_args.kwargs["batch_size"] == 64


def test_build_from_config_and_env_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_path = tmp_path / "processing_config.yaml"
    cfg_onnx = tmp_path / "cfg_ada.onnx"
    env_onnx = tmp_path / "env_ada.onnx"
    _write_tiny_encoder_onnx(cfg_onnx)
    _write_tiny_encoder_onnx(env_onnx)
    cfg_path.write_text(
        f"face_recognition:\n  recognizer: adaface\n  recognizer_onnx: {cfg_onnx}\n"
    )
    monkeypatch.setattr(module, "DEFAULT_CONFIG", cfg_path)
    monkeypatch.delenv("ADAFACE_ONNX_PATH", raising=False)

    rec, path = module.load_recognizer_from_config()
    assert rec == "adaface"
    assert path == cfg_onnx

    monkeypatch.setenv("ADAFACE_ONNX_PATH", str(env_onnx))
    rec_env, path_env = module.load_recognizer_from_config()
    assert rec_env == "adaface"
    assert path_env == env_onnx

    photos = _make_photo_tree(tmp_path)
    out = tmp_path / "out"

    class _FakeFace:
        bbox = np.array([5.0, 5.0, 55.0, 55.0], dtype=np.float32)
        det_score = 0.9
        kps = None

    class _FakeApp:
        def get(self, _img: np.ndarray) -> list[_FakeFace]:
            return [_FakeFace()]

    with patch("face_detector.create_face_app", return_value=_FakeApp()) as mock_create:
        manifest = module.build(photos, out, from_config=True)

    assert manifest["recognizer"] == "adaface"
    assert mock_create.call_args.kwargs["allowed_modules"] == ["detection"]


def test_load_promoted_refuses_cross_recognizer_manifest(tmp_path: Path) -> None:
    promoted = tmp_path / "flagged"
    cdir = promoted / "contestant_1"
    cdir.mkdir(parents=True)
    vec = np.zeros(512, dtype=np.float32)
    vec[0] = 1.0
    np.save(cdir / "flag_1.npy", vec)
    (promoted / "manifest.json").write_text(
        json.dumps(
            {
                "recognizer": "buffalo_l",
                "vectors": [{"path": "contestant_1/flag_1.npy", "det_score": 0.9}],
            }
        )
    )

    with pytest.raises(SystemExit, match="refusing cross-space promoted vectors"):
        module.load_promoted(promoted, expected_recognizer="adaface")

    vectors, cids, _paths, scores = module.load_promoted(promoted, expected_recognizer="buffalo_l")
    assert len(vectors) == 1
    assert cids == ["1"]
    assert scores == [0.9]

    # Legacy manifests without "recognizer" remain accepted.
    (promoted / "manifest.json").write_text(
        json.dumps({"vectors": [{"path": "contestant_1/flag_1.npy", "det_score": 0.8}]})
    )
    vectors_legacy, _, _, scores_legacy = module.load_promoted(
        promoted, expected_recognizer="adaface"
    )
    assert len(vectors_legacy) == 1
    assert scores_legacy == [0.8]
