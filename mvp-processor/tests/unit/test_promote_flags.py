"""Unit tests for scripts/promote_flags.py video re-encoding and manifest stamping."""

from __future__ import annotations

import hashlib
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
_SPEC = importlib.util.spec_from_file_location("promote_flags", _SCRIPTS / "promote_flags.py")
assert _SPEC is not None and _SPEC.loader is not None
module = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(module)


def _write_tiny_encoder_onnx(path: Path, out_dim: int = 512) -> Path:
    rng = np.random.RandomState(42)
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


class _FakeCapture:
    def __init__(self, frames: dict[int, np.ndarray], video_fps: float = 30.0) -> None:
        self._frames = frames
        self._fps = video_fps
        self._pos = 0
        self.seeks: list[int] = []
        self.released = False

    def isOpened(self) -> bool:
        return True

    def get(self, prop: int) -> float:
        if prop == cv2.CAP_PROP_FPS:
            return self._fps
        return 0.0

    def set(self, prop: int, value: float) -> bool:
        if prop == cv2.CAP_PROP_POS_FRAMES:
            self._pos = int(value)
            self.seeks.append(self._pos)
        return True

    def read(self) -> tuple[bool, np.ndarray | None]:
        frame = self._frames.get(self._pos)
        return (frame is not None, frame)

    def release(self) -> None:
        self.released = True


def test_reencode_from_video_without_npz_opens_once_and_stamps_recognizer(tmp_path: Path) -> None:
    reel = "reel_abc123"
    metadata_dir = tmp_path / "metadata"
    metadata_dir.mkdir()
    # Intentionally NO <reel>_embeddings.npz file.
    (metadata_dir / f"{reel}_metadata.json").write_text(
        json.dumps(
            {
                "frame_data": [
                    {
                        "frame_number": 2,
                        "timestamp": 1.0,
                        "detections": [
                            {
                                "bbox": [0.1, 0.1, 0.4, 0.5],
                                "det_score": 0.91,
                                "tracker_id": 7,
                            }
                        ],
                    },
                    {
                        "frame_number": 4,
                        "timestamp": 2.0,
                        "detections": [
                            {
                                "bbox": [0.5, 0.2, 0.8, 0.6],
                                "det_score": 0.87,
                                "tracker_id": 9,
                            }
                        ],
                    },
                ]
            }
        )
    )

    flags_path = tmp_path / "flags.json"
    flags_path.write_text(
        json.dumps(
            [
                {
                    "id": "f1",
                    "status": "accepted",
                    "video_id": reel,
                    "contestant_id": "3",
                    "timestamp": 1.05,
                    "bbox": [0.1, 0.1, 0.4, 0.5],
                },
                {
                    "id": "f2",
                    "status": "accepted",
                    "video_id": reel,
                    "contestant_id": "4",
                    "timestamp": 2.02,
                    "bbox": [0.5, 0.2, 0.8, 0.6],
                },
            ]
        )
    )

    labels_dir = tmp_path / "labels"
    labels_dir.mkdir()
    (labels_dir / f"{reel}_labels.json").write_text(
        json.dumps(
            {
                "labels": [
                    {"tracker_id": 7, "verdict": "contestant", "contestant_id": "3"},
                    {"tracker_id": 9, "verdict": "contestant", "contestant_id": "4"},
                ]
            }
        )
    )

    videos_dir = tmp_path / "videos"
    videos_dir.mkdir()
    (videos_dir / f"{reel}.mp4").write_bytes(b"placeholder")

    out_dir = tmp_path / "flagged"
    onnx_path = _write_tiny_encoder_onnx(tmp_path / "ada.onnx")

    # Distinct solid frames at raw frame indices 2*5=10 and 4*5=20 (30fps / 6fps = interval 5).
    frame_10 = np.full((360, 640, 3), 60, dtype=np.uint8)
    frame_20 = np.full((360, 640, 3), 220, dtype=np.uint8)
    fake_cap = _FakeCapture({10: frame_10, 20: frame_20}, video_fps=30.0)
    open_calls: list[str] = []

    def _open_cap(path: str) -> _FakeCapture:
        open_calls.append(path)
        return fake_cap

    class _FakeFace:
        # Matches detection at frame 2 after resize to width 320 (height 180): [32, 18, 128, 90].
        bbox = np.array([32.0, 18.0, 128.0, 90.0], dtype=np.float32)
        kps = np.array(
            [[50, 35], [100, 35], [75, 55], [55, 72], [95, 72]], dtype=np.float32
        )

    class _FakeApp:
        def __init__(self) -> None:
            self.calls = 0

        def get(self, img: np.ndarray) -> list[_FakeFace]:
            self.calls += 1
            assert img.shape[1] == 320
            # Return SCRFD face only for frame 2 (pixel value 60); frame 4 falls back to bbox crop.
            if int(img[0, 0, 0]) == 60:
                return [_FakeFace()]
            return []

    fake_app = _FakeApp()
    kps_seen: list[bool] = []
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
    from recognition_models import OnnxFaceEncoder

    orig_encode_face = OnnxFaceEncoder.encode_face

    def _spy_encode_face(self, frame_bgr, kps, bbox=None):
        kps_seen.append(kps is not None)
        return orig_encode_face(self, frame_bgr, kps, bbox=bbox)

    with (
        patch("cv2.VideoCapture", side_effect=_open_cap),
        patch("face_detector.create_face_app", return_value=fake_app) as mock_create,
        patch.object(OnnxFaceEncoder, "encode_face", _spy_encode_face),
    ):
        rc = module.main(
            [
                "--flags",
                str(flags_path),
                "--labels",
                str(labels_dir),
                "--metadata",
                str(metadata_dir),
                "--videos-dir",
                str(videos_dir),
                "--out",
                str(out_dir),
                "--recognizer",
                "adaface",
                "--recognizer-onnx",
                str(onnx_path),
                "--fps",
                "6",
                "--resize-width",
                "320",
            ]
        )

    assert rc == 0
    assert len(open_calls) == 1, "each source .mp4 must be opened only once per run"
    assert fake_cap.released
    assert fake_cap.seeks == [10, 20]
    assert mock_create.call_args.kwargs["allowed_modules"] == ["detection"]
    # Frame 2 (flag + track) used matched kps; frame 4 (flag + track) fell back to bbox crop (kps=None).
    assert kps_seen == [True, False, True, False]

    manifest = json.loads((out_dir / "manifest.json").read_text())
    assert manifest["recognizer"] == "adaface"
    assert len(manifest["vectors"]) == 2
    assert len(manifest["tracks"]) == 2
    for entry in manifest["vectors"]:
        saved = np.load(out_dir / entry["path"])
        assert saved.shape == (512,)
        assert hashlib.sha256(saved.astype(np.float32).tobytes()).hexdigest() == entry["sha256"]


def test_load_recognizer_from_config_honors_env_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = tmp_path / "processing_config.yaml"
    cfg.write_text(
        "face_recognition:\n  recognizer: adaface\n  recognizer_onnx: ~/models/ada.onnx\n"
    )
    monkeypatch.delenv("ADAFACE_ONNX_PATH", raising=False)
    rec, path = module.load_recognizer_from_config(cfg)
    assert rec == "adaface"
    assert path == Path("~/models/ada.onnx").expanduser()

    override = tmp_path / "override.onnx"
    monkeypatch.setenv("ADAFACE_ONNX_PATH", str(override))
    rec_ov, path_ov = module.load_recognizer_from_config(cfg)
    assert rec_ov == "adaface"
    assert path_ov == override


def test_npz_mode_preserved_and_stamps_recognizer(tmp_path: Path) -> None:
    reel = "reel_npz"
    metadata_dir = tmp_path / "metadata"
    metadata_dir.mkdir()
    vec = np.zeros(512, dtype=np.float32)
    vec[2] = 1.0
    (metadata_dir / f"{reel}_metadata.json").write_text(
        json.dumps(
            {
                "frame_data": [
                    {
                        "frame_number": 1,
                        "timestamp": 0.5,
                        "detections": [{"bbox": [0.2, 0.2, 0.5, 0.5], "det_score": 0.88}],
                    }
                ]
            }
        )
    )
    np.savez(
        metadata_dir / f"{reel}_embeddings.npz",
        frame_number=np.array([1]),
        detection_index=np.array([0]),
        embeddings=np.stack([vec]),
    )
    flags_path = tmp_path / "flags.json"
    flags_path.write_text(
        json.dumps(
            [
                {
                    "id": "fn1",
                    "status": "accepted",
                    "video_id": reel,
                    "contestant_id": "1",
                    "timestamp": 0.5,
                    "bbox": [0.2, 0.2, 0.5, 0.5],
                }
            ]
        )
    )
    out_dir = tmp_path / "out"
    rc = module.main(
        [
            "--flags",
            str(flags_path),
            "--metadata",
            str(metadata_dir),
            "--out",
            str(out_dir),
        ]
    )
    assert rc == 0
    manifest = json.loads((out_dir / "manifest.json").read_text())
    assert manifest["recognizer"] == "buffalo_l"
    saved = np.load(out_dir / manifest["vectors"][0]["path"])
    np.testing.assert_allclose(saved, vec)
