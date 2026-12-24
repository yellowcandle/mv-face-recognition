"""Pluggable ONNX face-recognition encoders (buffalo_l / glintr100 / AdaFace).

Keeps the existing InsightFace SCRFD detector and 5-point alignment intact while letting
experiments swap the 512-d recognition backbone. Note the critical preprocessing difference:
InsightFace ArcFace checkpoints (``buffalo_l``, ``glintr100``) expect **RGB**, whereas official
AdaFace checkpoints expect **BGR**. Both take 112x112 aligned crops scaled to ``[-1, 1]``.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Literal, Optional, Sequence, Tuple

import cv2
import numpy as np

ColorOrder = Literal["rgb", "bgr"]


@dataclass(frozen=True)
class RecognitionSpec:
    """Preprocessing specification for one ONNX face recognition backbone."""

    name: str
    input_size: int = 112
    color_order: ColorOrder = "rgb"
    mean: float = 127.5
    std: float = 127.5


RECOGNIZER_SPECS: dict[str, RecognitionSpec] = {
    "buffalo_l": RecognitionSpec(name="buffalo_l", input_size=112, color_order="rgb"),
    "glintr100": RecognitionSpec(name="glintr100", input_size=112, color_order="rgb"),
    "adaface": RecognitionSpec(name="adaface", input_size=112, color_order="bgr"),
}


def get_recognizer_spec(name: str) -> RecognitionSpec:
    """Look up a recognition spec by name, raising a clear error if unknown."""
    key = name.strip().lower()
    if key not in RECOGNIZER_SPECS:
        known = ", ".join(sorted(RECOGNIZER_SPECS))
        raise ValueError(f"Unknown recognizer {name!r}; expected one of: {known}")
    return RECOGNIZER_SPECS[key]


def preprocess_aligned_face(crop_bgr: np.ndarray, spec: RecognitionSpec) -> np.ndarray:
    """Convert an aligned BGR face crop to an ``(1, 3, H, W)`` float32 ONNX input tensor."""
    img = crop_bgr
    target = (spec.input_size, spec.input_size)
    if img.shape[0] != target[1] or img.shape[1] != target[0]:
        img = cv2.resize(img, target, interpolation=cv2.INTER_LINEAR)
    if spec.color_order == "rgb":
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    elif spec.color_order != "bgr":
        raise ValueError(f"Unsupported color_order: {spec.color_order!r}")
    normalized = (img.astype(np.float32) - spec.mean) / spec.std
    chw = np.transpose(normalized, (2, 0, 1))
    return np.expand_dims(chw, axis=0).astype(np.float32)


def align_face_crop(
    frame_bgr: np.ndarray,
    kps: Optional[np.ndarray],
    bbox_px: Optional[Sequence[float]] = None,
    input_size: int = 112,
) -> np.ndarray:
    """Align a face using 5-point landmarks via InsightFace's ``norm_crop``.

    Falls back to a clamped bbox crop resized to ``input_size`` when landmarks are absent.
    """
    if kps is not None:
        arr = np.asarray(kps, dtype=np.float32)
        if arr.shape == (5, 2):
            from insightface.utils import face_align

            return face_align.norm_crop(frame_bgr, landmark=arr, image_size=input_size)
    if bbox_px is None or len(bbox_px) != 4:
        return cv2.resize(frame_bgr, (input_size, input_size))
    h, w = frame_bgr.shape[:2]
    x1 = int(max(0, min(w - 1, bbox_px[0])))
    y1 = int(max(0, min(h - 1, bbox_px[1])))
    x2 = int(max(x1 + 1, min(w, bbox_px[2])))
    y2 = int(max(y1 + 1, min(h, bbox_px[3])))
    crop = frame_bgr[y1:y2, x1:x2]
    return cv2.resize(crop, (input_size, input_size))


def resolve_recognizer_config(config: dict) -> tuple[str, Path | None]:
    """Resolve ``(recognizer_name, expanded_onnx_path_or_None)`` from pipeline config.

    Reads ``face_recognition.recognizer`` (default ``"buffalo_l"``) and
    ``face_recognition.recognizer_onnx``. When ``recognizer == "adaface"``, the
    ``ADAFACE_ONNX_PATH`` environment variable overrides the configured path.
    """
    rec_cfg = config.get("face_recognition") or {}
    name = str(rec_cfg.get("recognizer") or "buffalo_l").strip().lower()
    raw_onnx = rec_cfg.get("recognizer_onnx")
    if name == "adaface":
        env_override = os.environ.get("ADAFACE_ONNX_PATH")
        if env_override:
            raw_onnx = env_override
    if not raw_onnx:
        return name, None
    return name, Path(raw_onnx).expanduser()


class OnnxFaceEncoder:
    """Runs a 512-d face recognition ONNX model via ONNX Runtime."""

    def __init__(
        self,
        onnx_path: str | Path,
        spec: RecognitionSpec | str,
        providers: Optional[Sequence[str]] = None,
    ) -> None:
        import onnxruntime as ort

        self.onnx_path = Path(onnx_path).expanduser()
        if not self.onnx_path.is_file():
            raise FileNotFoundError(f"ONNX recognition model not found: {self.onnx_path}")
        self.spec = get_recognizer_spec(spec) if isinstance(spec, str) else spec
        options = ort.SessionOptions()
        options.intra_op_num_threads = int(os.environ.get("INSIGHTFACE_THREADS", "8"))
        active_providers = list(providers) if providers is not None else ["CPUExecutionProvider"]
        if "CUDAExecutionProvider" in active_providers and hasattr(ort, "preload_dlls"):
            try:
                ort.preload_dlls()
            except Exception:
                pass
        self.session = ort.InferenceSession(
            str(self.onnx_path), sess_options=options, providers=active_providers
        )
        self.input_name = self.session.get_inputs()[0].name
        self.output_name = self.session.get_outputs()[0].name
        in_shape = self.session.get_inputs()[0].shape
        out_shape = self.session.get_outputs()[0].shape
        self.supports_batching = (
            len(in_shape) > 0
            and len(out_shape) > 0
            and not isinstance(in_shape[0], int)
            and not isinstance(out_shape[0], int)
        )

    def align_face(
        self,
        frame_bgr: np.ndarray,
        kps: Optional[np.ndarray],
        bbox: Optional[Sequence[float]] = None,
    ) -> np.ndarray:
        """Align a face crop from a BGR frame to this encoder's input size."""
        return align_face_crop(frame_bgr, kps, bbox_px=bbox, input_size=self.spec.input_size)

    def encode_crop(self, crop_bgr: np.ndarray) -> Tuple[np.ndarray, float]:
        """Return ``(unit_normed_embedding, raw_l2_norm)`` for a single aligned BGR crop."""
        blob = preprocess_aligned_face(crop_bgr, self.spec)
        outputs = self.session.run([self.output_name], {self.input_name: blob})
        raw = np.asarray(outputs[0], dtype=np.float32).reshape(-1)
        norm = float(np.linalg.norm(raw))
        if norm == 0.0 or not np.isfinite(norm):
            return np.zeros_like(raw, dtype=np.float32), 0.0
        return (raw / norm).astype(np.float32), norm

    def encode_crops(
        self, crops_bgr: Sequence[np.ndarray], batch_size: int = 64
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Encode many aligned BGR crops, batching when the ONNX graph has dynamic batch dim 0.

        Models with a static output batch size (such as ``glintr100.onnx`` with output ``[1, 512]``)
        automatically fall back to batch size 1.
        """
        if not crops_bgr:
            return np.empty((0, 512), dtype=np.float32), np.empty((0,), dtype=np.float32)
        if not self.supports_batching or batch_size <= 1:
            pairs = [self.encode_crop(c) for c in crops_bgr]
            return (
                np.stack([p[0] for p in pairs]).astype(np.float32),
                np.asarray([p[1] for p in pairs], dtype=np.float32),
            )
        emb_chunks: list[np.ndarray] = []
        norm_chunks: list[np.ndarray] = []
        for start in range(0, len(crops_bgr), batch_size):
            batch_crops = crops_bgr[start : start + batch_size]
            blob = np.concatenate(
                [preprocess_aligned_face(c, self.spec) for c in batch_crops], axis=0
            )
            outputs = self.session.run([self.output_name], {self.input_name: blob})
            raw = np.asarray(outputs[0], dtype=np.float32).reshape(len(batch_crops), -1)
            norms = np.linalg.norm(raw, axis=1)
            safe = np.where((norms > 0.0) & np.isfinite(norms), norms, 1.0)
            normed = np.where(
                ((norms > 0.0) & np.isfinite(norms))[:, None],
                raw / safe[:, None],
                0.0,
            ).astype(np.float32)
            emb_chunks.append(normed)
            norm_chunks.append(np.where(np.isfinite(norms), norms, 0.0).astype(np.float32))
        return np.concatenate(emb_chunks, axis=0), np.concatenate(norm_chunks, axis=0)

    def encode_face(
        self,
        frame_bgr: np.ndarray,
        kps: Optional[np.ndarray],
        bbox: Optional[Sequence[float]] = None,
    ) -> Tuple[np.ndarray, float]:
        """Align and encode a face directly from a BGR frame."""
        crop = self.align_face(frame_bgr, kps, bbox=bbox)
        return self.encode_crop(crop)
