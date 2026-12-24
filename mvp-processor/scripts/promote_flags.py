#!/usr/bin/env python3
"""
Promote accepted face flags into reference vectors.

An accepted **flag** is a human assertion that one detection in a reel is contestant N
(`CONTEXT.md`, "Flag"). It is the only identity evidence this project gains after the reference
photos were taken, so it is worth feeding back into matching — but the reference cache is built
from aligned faces, and a flag's tray thumbnail is not one: two of three accepted flags have no
detectable face in their crop at all.

The detection's embedding, however, was already computed and stored in
`<reel>_embeddings.npz` (`frame_number`, `detection_index`, `embeddings`). That vector is aligned,
and a human has vouched for whose it is. So a flag is resolved to that vector:

    uv run python scripts/promote_flags.py [--flags FILE] [--labels DIR] [--out DIR] [--dry-run]

Labels (`local_output/labels/<reel>_labels.json`) are the same idea one level up: a **label** is a
human verdict on a whole track, so every detection in a track the reviewer called `contestant` is
identity-confirmed. Each such track contributes its best-scoring detection's embedding — one vector
per track, never one per frame, so a track that runs for ten seconds does not outweigh ten people.

Writes, under `--out` (default `../source/photo/contestants/flagged/`):

    contestant_<id>/flag_<flag_id>.npy   one 512-d vector per accepted flag
    manifest.json                        flag id, reel, timestamp, frame, detection, IoU, sha256

`build_reference_cache.py --promoted <dir>` is what makes them count. Delete the directory and
rebuild to undo the promotion.

A flag whose detection cannot be located in the stored metadata is refused rather than guessed:
the box and the timestamp both have to agree with a detection that the run actually produced.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import yaml

DEFAULT_FLAGS = Path("../local_output/flagged_faces.json")
DEFAULT_METADATA = Path("../local_output/metadata")
DEFAULT_OUT = Path("../source/photo/contestants/flagged")
DEFAULT_LABELS = Path("../local_output/labels")
DEFAULT_VIDEOS = Path("../source/videos")
DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "config" / "processing_config.yaml"
DEFAULT_FPS = 6
DEFAULT_RESIZE_WIDTH = 1920

# Near-duplicate crops from the same face are not new evidence.
DUPLICATE_COSINE = 0.95

# How closely a flag has to match a stored detection. The box is what the reviewer clicked, and
# the timestamp is the frame it was filed against; both are checked.
MIN_IOU = 0.5
MAX_SECONDS_APART = 0.5


def load_accepted(flags_path: Path) -> list[dict]:
    if not flags_path.is_file():
        raise SystemExit(f"no flag store at {flags_path}")
    records = json.loads(flags_path.read_text())
    if isinstance(records, dict):
        records = records.get("flags", [])
    accepted = [record for record in records if record.get("status") == "accepted"]
    if not accepted:
        raise SystemExit(f"{flags_path} holds no accepted flags")
    return accepted


def iou(left: list[float], right: list[float]) -> float:
    x1, y1 = max(left[0], right[0]), max(left[1], right[1])
    x2, y2 = min(left[2], right[2]), min(left[3], right[3])
    intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    left_area = (left[2] - left[0]) * (left[3] - left[1])
    right_area = (right[2] - right[0]) * (right[3] - right[1])
    union = left_area + right_area - intersection
    return intersection / union if union > 0 else 0.0


def load_recognizer_from_config(config_path: Path | None = None) -> tuple[str, Path | None]:
    """Load recognizer name and optional ONNX path from processing_config.yaml."""
    path = config_path if config_path is not None else DEFAULT_CONFIG
    cfg = yaml.safe_load(path.read_text()) or {}
    fr = cfg.get("face_recognition") or {}
    recognizer = str(fr.get("recognizer", "buffalo_l"))
    raw_onnx = fr.get("recognizer_onnx")
    if recognizer == "adaface" and os.environ.get("ADAFACE_ONNX_PATH"):
        raw_onnx = os.environ["ADAFACE_ONNX_PATH"]
    onnx_path = Path(raw_onnx).expanduser() if raw_onnx else None
    return recognizer, onnx_path


def _clamp_pixel_bbox(
    bbox_frac: Sequence[float], width: int, height: int
) -> tuple[float, float, float, float]:
    """Convert normalized [x1, y1, x2, y2] bbox to clamped pixel coordinates."""
    x1 = max(0.0, min(float(width - 1), float(bbox_frac[0]) * width))
    y1 = max(0.0, min(float(height - 1), float(bbox_frac[1]) * height))
    x2 = max(x1 + 1.0, min(float(width), float(bbox_frac[2]) * width))
    y2 = max(y1 + 1.0, min(float(height), float(bbox_frac[3]) * height))
    return (x1, y1, x2, y2)


def _match_scrfd_kps(
    faces: Sequence[Any], pixel_bbox: tuple[float, float, float, float]
) -> np.ndarray | None:
    """Return 5-point landmarks from the best-overlapping SCRFD face at IoU >= MIN_IOU."""
    best_face = None
    best_iou = 0.0
    target = list(pixel_bbox)
    for face in faces:
        overlap = iou(target, [float(v) for v in face.bbox])
        if overlap > best_iou:
            best_face = face
            best_iou = overlap
    if best_face is None or best_iou < MIN_IOU:
        return None
    kps = getattr(best_face, "kps", None)
    return np.asarray(kps, dtype=np.float32) if kps is not None else None


def encode_reel_items(
    video_path: Path,
    items: Sequence[tuple[int, Sequence[float]]],
    app: Any,
    encoder: Any,
    *,
    fps: int = DEFAULT_FPS,
    resize_width: int = DEFAULT_RESIZE_WIDTH,
) -> list[np.ndarray | None]:
    """Encode `(frame_number, bbox_frac)` items from one video, opening it only once."""
    import cv2

    if not video_path.is_file():
        raise FileNotFoundError(f"missing video: {video_path}")
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        cap.release()
        raise RuntimeError(f"failed to open video: {video_path}")
    try:
        video_fps = float(cap.get(cv2.CAP_PROP_FPS))
        frame_interval = max(1, int(video_fps / fps)) if video_fps > 0 else 1
        frame_cache: dict[int, tuple[np.ndarray, list[Any]] | None] = {}
        vectors: list[np.ndarray | None] = []
        for frame_number, bbox_frac in items:
            if frame_number not in frame_cache:
                cap.set(cv2.CAP_PROP_POS_FRAMES, frame_number * frame_interval)
                ok, frame = cap.read()
                if not ok or frame is None:
                    frame_cache[frame_number] = None
                else:
                    if frame.shape[1] != resize_width:
                        height = int(frame.shape[0] * resize_width / frame.shape[1])
                        frame = cv2.resize(frame, (resize_width, height))
                    frame_cache[frame_number] = (frame, list(app.get(frame)))
            cached = frame_cache[frame_number]
            if cached is None:
                vectors.append(None)
                continue
            frame, faces = cached
            pixel_bbox = _clamp_pixel_bbox(bbox_frac, frame.shape[1], frame.shape[0])
            kps = _match_scrfd_kps(faces, pixel_bbox)
            emb, _norm = encoder.encode_face(frame, kps, bbox=pixel_bbox)
            vec = np.asarray(emb, dtype=np.float32).reshape(-1)
            vectors.append(vec if float(np.linalg.norm(vec)) > 0 else None)
        return vectors
    finally:
        cap.release()


def locate(
    flag: dict,
    frames: list[dict],
    embeddings: dict[tuple[int, int], np.ndarray] | None = None,
) -> tuple[int, int, float, float, float]:
    """The stored detection a flag names: (frame_number, detection_index, iou, seconds_apart, det_score)."""
    timestamp = float(flag["timestamp"])
    nearest = min(frames, key=lambda frame: abs(float(frame["timestamp"]) - timestamp))
    seconds_apart = abs(float(nearest["timestamp"]) - timestamp)
    if seconds_apart > MAX_SECONDS_APART:
        raise SystemExit(
            f"flag {flag['id']}: nearest stored frame is {seconds_apart:.2f}s away "
            f"(limit {MAX_SECONDS_APART}s) — the run that produced this reel is not the one flagged"
        )

    best_index, best_iou = -1, 0.0
    for index, detection in enumerate(nearest["detections"]):
        overlap = iou(flag["bbox"], detection["bbox"])
        if overlap > best_iou:
            best_index, best_iou = index, overlap
    if best_index < 0 or best_iou < MIN_IOU:
        raise SystemExit(
            f"flag {flag['id']}: no detection at frame {nearest['frame_number']} matches the box "
            f"(best IoU {best_iou:.2f}, need {MIN_IOU})"
        )

    key = (int(nearest["frame_number"]), best_index)
    if embeddings is not None and key not in embeddings:
        raise SystemExit(f"flag {flag['id']}: frame {key[0]} detection {key[1]} has no stored embedding")
    detection_score = float(nearest["detections"][best_index].get("det_score", 0.0))
    return key[0], key[1], best_iou, seconds_apart, detection_score


def load_reel(
    reel_id: str, metadata_dir: Path, *, require_embeddings: bool = True
) -> tuple[list[dict], dict[tuple[int, int], np.ndarray] | None]:
    metadata_path = metadata_dir / f"{reel_id}_metadata.json"
    if not metadata_path.is_file():
        raise SystemExit(
            f"missing {metadata_path}: cannot resolve a flag against a reel that was not processed here"
        )
    frames = json.loads(metadata_path.read_text())["frame_data"]
    if not require_embeddings:
        return frames, None
    embeddings_path = metadata_dir / f"{reel_id}_embeddings.npz"
    if not embeddings_path.is_file():
        raise SystemExit(
            f"missing {embeddings_path}: cannot resolve a flag against a reel that was not processed here"
        )
    with np.load(embeddings_path, allow_pickle=False) as store:
        index = {
            (int(frame), int(detection)): np.asarray(vector, dtype=np.float32)
            for frame, detection, vector in zip(
                store["frame_number"], store["detection_index"], store["embeddings"]
            )
        }
    return frames, index


def load_labels(labels_dir: Path) -> list[tuple[str, dict]]:
    """(reel id, label) for every label set that names a contestant for a whole track."""
    if not labels_dir.is_dir():
        raise SystemExit(f"no label directory at {labels_dir}")
    labelled: list[tuple[str, dict]] = []
    for path in sorted(labels_dir.glob("*_labels.json")):
        reel = path.name[: -len("_labels.json")]
        payload = json.loads(path.read_text())
        labels = payload.get("labels", payload) if isinstance(payload, dict) else payload
        if isinstance(labels, dict):
            labels = list(labels.values())
        for label in labels:
            if label.get("verdict") == "contestant" and label.get("contestant_id"):
                labelled.append((reel, label))
    if not labelled:
        raise SystemExit(f"{labels_dir} holds no `contestant` verdicts")
    return labelled


def track_detections(frames: list[dict], tracker_id: int) -> list[tuple[int, int, dict]]:
    """Every (frame_number, detection_index, detection) the tracker produced."""
    found = []
    for frame in frames:
        for index, detection in enumerate(frame["detections"]):
            tid = detection.get("tracker_id")
            if tid is not None and int(tid) == int(tracker_id):
                found.append((int(frame["frame_number"]), index, detection))
    return found


def _build_flag_entry(
    flag: dict,
    reel: str,
    frame_number: int,
    detection_index: int,
    overlap: float,
    apart: float,
    det_score: float,
    vector: np.ndarray,
    out_dir: Path,
    dry_run: bool,
) -> dict:
    contestant = str(flag["contestant_id"])
    target = out_dir / f"contestant_{contestant}" / f"flag_{flag['id']}.npy"
    vec32 = vector.astype(np.float32)
    if not dry_run:
        target.parent.mkdir(parents=True, exist_ok=True)
        np.save(target, vec32)
    print(
        f"  contestant {contestant:>2}  frame {frame_number} det {detection_index} "
        f"IoU {overlap:.2f} Δt {apart:.2f}s  -> {target.name}"
    )
    return {
        "flag_id": flag["id"],
        "contestant_id": contestant,
        "video_id": reel,
        "timestamp": round(float(flag["timestamp"]), 3),
        "frame_number": frame_number,
        "detection_index": detection_index,
        "iou": round(overlap, 3),
        "seconds_apart": round(apart, 3),
        "det_score": round(det_score, 3),
        "path": str(target.relative_to(out_dir)),
        "sha256": hashlib.sha256(vec32.tobytes()).hexdigest(),
    }


def _find_frame_detection(
    frames: list[dict], frame_number: int, detection_index: int
) -> dict[str, Any]:
    for frame in frames:
        if int(frame["frame_number"]) == frame_number:
            detection: dict[str, Any] = frame["detections"][detection_index]
            return detection
    raise KeyError(f"frame {frame_number} detection {detection_index} not found")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--flags", type=Path, default=DEFAULT_FLAGS)
    parser.add_argument("--labels", type=Path, default=None, help="label directory to promote tracks from")
    parser.add_argument("--metadata", type=Path, default=DEFAULT_METADATA)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--videos-dir", type=Path, default=DEFAULT_VIDEOS)
    parser.add_argument(
        "--recognizer",
        choices=("buffalo_l", "glintr100", "adaface"),
        default="buffalo_l",
        help="recognition backbone name (stamped into manifest.json)",
    )
    parser.add_argument(
        "--recognizer-onnx",
        type=Path,
        default=None,
        help="optional ONNX recognition checkpoint; re-encodes detections from source videos",
    )
    parser.add_argument(
        "--from-config",
        action="store_true",
        help="load recognizer and recognizer_onnx from config/processing_config.yaml when --recognizer-onnx is omitted",
    )
    parser.add_argument("--fps", type=int, default=DEFAULT_FPS)
    parser.add_argument("--resize-width", type=int, default=DEFAULT_RESIZE_WIDTH)
    parser.add_argument("--dry-run", action="store_true", help="report what would be written")
    args = parser.parse_args(argv)

    recognizer: str = args.recognizer
    recognizer_onnx: Path | None = (
        args.recognizer_onnx.expanduser() if args.recognizer_onnx is not None else None
    )
    if args.from_config and recognizer_onnx is None:
        recognizer, recognizer_onnx = load_recognizer_from_config()

    reencode = recognizer_onnx is not None
    accepted = load_accepted(args.flags)
    print(f"{len(accepted)} accepted flags")

    reels: dict[str, tuple[list[dict], dict[tuple[int, int], np.ndarray] | None]] = {}
    entries: list[dict] = []
    refused: list[tuple[str, str]] = []
    pending_flags: list[tuple[dict, str, int, int, float, float, float, list[float]]] = []

    for flag in accepted:
        reel = str(flag["video_id"])
        if reel not in reels:
            reels[reel] = load_reel(reel, args.metadata, require_embeddings=not reencode)
        frames, embeddings = reels[reel]
        try:
            frame_number, detection_index, overlap, apart, det_score = locate(
                flag, frames, embeddings
            )
        except SystemExit as error:
            refused.append((flag["id"], str(error)))
            print(f"  REFUSED {flag['id']}: {error}")
            continue

        if reencode:
            det_bbox = _find_frame_detection(frames, frame_number, detection_index)["bbox"]
            pending_flags.append(
                (flag, reel, frame_number, detection_index, overlap, apart, det_score, det_bbox)
            )
        else:
            assert embeddings is not None
            vector = embeddings[(frame_number, detection_index)]
            entries.append(
                _build_flag_entry(
                    flag,
                    reel,
                    frame_number,
                    detection_index,
                    overlap,
                    apart,
                    det_score,
                    vector,
                    args.out,
                    args.dry_run,
                )
            )

    pending_tracks: list[tuple[str, dict, int, int, dict]] = []
    track_entries: list[dict] = []
    if args.labels is not None:
        labelled = load_labels(args.labels)
        print(f"{len(labelled)} labels name a contestant for a whole track")
        for reel, label in labelled:
            if reel not in reels:
                try:
                    reels[reel] = load_reel(reel, args.metadata, require_embeddings=not reencode)
                except SystemExit as error:
                    print(f"  skipped {reel[:12]}…: {error}")
                    continue
            frames, embeddings = reels[reel]
            detections = track_detections(frames, label["tracker_id"])
            if not detections:
                continue
            # One vector per track: its clearest detection.
            frame_number, detection_index, detection = max(
                detections, key=lambda item: float(item[2].get("det_score", 0.0))
            )
            key = (frame_number, detection_index)
            if embeddings is not None and key not in embeddings:
                continue
            pending_tracks.append((reel, label, frame_number, detection_index, detection))

    if reencode:
        assert recognizer_onnx is not None
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
        from face_detector import create_face_app
        from recognition_models import OnnxFaceEncoder

        providers = os.environ.get(
            "INSIGHTFACE_PROVIDERS", "CoreMLExecutionProvider,CPUExecutionProvider"
        ).split(",")
        encoder = OnnxFaceEncoder(recognizer_onnx, spec=recognizer, providers=providers)
        app = create_face_app(providers, allowed_modules=["detection"])

        reel_items: dict[str, list[tuple[str, int, int, Sequence[float]]]] = {}
        for idx, (_flag, reel, frame_number, _det_idx, _ov, _ap, _ds, det_bbox) in enumerate(
            pending_flags
        ):
            reel_items.setdefault(reel, []).append(("flag", idx, frame_number, det_bbox))
        for idx, (reel, _label, frame_number, _det_idx, detection) in enumerate(pending_tracks):
            reel_items.setdefault(reel, []).append(("track", idx, frame_number, detection["bbox"]))

        flag_vectors: dict[int, np.ndarray | None] = {}
        track_vectors: dict[int, np.ndarray | None] = {}
        for reel, group in reel_items.items():
            video_path = args.videos_dir / f"{reel}.mp4"
            queries = [(frame_number, bbox) for _kind, _idx, frame_number, bbox in group]
            try:
                encoded = encode_reel_items(
                    video_path,
                    queries,
                    app,
                    encoder,
                    fps=args.fps,
                    resize_width=args.resize_width,
                )
            except (FileNotFoundError, RuntimeError) as error:
                print(f"  skipped video {reel[:12]}…: {error}")
                for kind, idx, _frame_number, _bbox in group:
                    if kind == "flag":
                        flag = pending_flags[idx][0]
                        refused.append((flag["id"], str(error)))
                        print(f"  REFUSED {flag['id']}: {error}")
                continue
            for (kind, idx, _frame_number, _bbox), vec in zip(group, encoded):
                if kind == "flag":
                    flag_vectors[idx] = vec
                else:
                    track_vectors[idx] = vec

        for idx, (flag, reel, frame_number, detection_index, overlap, apart, det_score, _bbox) in enumerate(
            pending_flags
        ):
            vec = flag_vectors.get(idx)
            if vec is None:
                if not any(fid == flag["id"] for fid, _ in refused):
                    reason = f"could not encode frame {frame_number} detection {detection_index}"
                    refused.append((flag["id"], reason))
                    print(f"  REFUSED {flag['id']}: {reason}")
                continue
            entries.append(
                _build_flag_entry(
                    flag,
                    reel,
                    frame_number,
                    detection_index,
                    overlap,
                    apart,
                    det_score,
                    vec,
                    args.out,
                    args.dry_run,
                )
            )

        if args.labels is not None:
            by_contestant_vecs: dict[str, list[np.ndarray]] = {}
            for idx, (reel, label, frame_number, detection_index, detection) in enumerate(
                pending_tracks
            ):
                vec = track_vectors.get(idx)
                if vec is None:
                    continue
                contestant = str(label["contestant_id"])
                existing = by_contestant_vecs.setdefault(contestant, [])
                if existing and max(float(vec @ other) for other in existing) >= DUPLICATE_COSINE:
                    continue
                existing.append(vec)

                path = args.out / f"contestant_{contestant}" / f"track_{reel[:12]}_{int(label['tracker_id'])}.npy"
                track_entries.append(
                    {
                        "video_id": reel,
                        "tracker_id": int(label["tracker_id"]),
                        "contestant_id": contestant,
                        "frame_number": frame_number,
                        "detection_index": detection_index,
                        "det_score": round(float(detection.get("det_score", 0.0)), 3),
                        "path": str(path.relative_to(args.out)),
                        "sha256": hashlib.sha256(vec.tobytes()).hexdigest(),
                    }
                )
                if not args.dry_run:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    np.save(path, vec)
            print(
                f"  promoted {len(track_entries)} track vectors across {len(by_contestant_vecs)} contestants"
            )
    elif args.labels is not None:
        by_contestant_vecs = {}
        for reel, label, frame_number, detection_index, detection in pending_tracks:
            embeddings = reels[reel][1]
            assert embeddings is not None
            vector = embeddings[(frame_number, detection_index)].astype(np.float32)
            contestant = str(label["contestant_id"])
            existing = by_contestant_vecs.setdefault(contestant, [])
            if existing and max(float(vector @ other) for other in existing) >= DUPLICATE_COSINE:
                continue
            existing.append(vector)

            path = args.out / f"contestant_{contestant}" / f"track_{reel[:12]}_{int(label['tracker_id'])}.npy"
            track_entries.append(
                {
                    "video_id": reel,
                    "tracker_id": int(label["tracker_id"]),
                    "contestant_id": contestant,
                    "frame_number": frame_number,
                    "detection_index": detection_index,
                    "det_score": round(float(detection.get("det_score", 0.0)), 3),
                    "path": str(path.relative_to(args.out)),
                    "sha256": hashlib.sha256(vector.tobytes()).hexdigest(),
                }
            )
            if not args.dry_run:
                path.parent.mkdir(parents=True, exist_ok=True)
                np.save(path, vector)
        print(
            f"  promoted {len(track_entries)} track vectors across {len(by_contestant_vecs)} contestants"
        )

    if not entries and not track_entries:
        raise SystemExit("nothing could be resolved; nothing written")

    by_contestant: dict[str, int] = {}
    for entry in [*entries, *track_entries]:
        by_contestant[entry["contestant_id"]] = by_contestant.get(entry["contestant_id"], 0) + 1
    print("contestants gaining a reference:", ", ".join(
        f"{cid}×{count}" for cid, count in sorted(by_contestant.items(), key=lambda kv: int(kv[0]))
    ))
    if refused:
        print(f"{len(refused)} refused: {', '.join(flag_id for flag_id, _ in refused)}")

    if not args.dry_run:
        manifest = {
            "note": "Derived from human verdicts — accepted flags and labelled tracks — as the "
            "per-detection embeddings the matcher already computed. Regenerate with "
            "scripts/promote_flags.py; delete this directory and rebuild the cache to undo.",
            "recognizer": recognizer,
            "source_flags": str(args.flags),
            "vectors": entries,
            "refused": [{"flag_id": flag_id, "reason": reason} for flag_id, reason in refused],
            "tracks": track_entries,
        }
        (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        print(f"wrote {len(entries)} vectors + manifest.json to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
