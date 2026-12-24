#!/usr/bin/env python3
"""Diagnose recognition failure modes using pose, face size, blur, and embedding norm.

Runs InsightFace ``buffalo_l`` with ``landmark_3d_68`` enabled over the sampled frames of a
finished reel, pairs each detection against the stored metadata (IoU >= 0.5), and breaks down
match rate and (when ``--labels`` is supplied) labelled outcomes by head yaw, pixel size,
Laplacian blur score, and raw embedding norm.

    uv run python scripts/diagnose_pose.py \
        --video ../source/videos/2-*.mp4 \
        --metadata ../local_output/metadata/2-*_metadata.json \
        --labels ../local_output/labels/2-*_labels.json \
        --out ../local_output/analysis/pose_diagnostics_reel2.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import cv2
import numpy as np

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC_DIR))
from face_detector import create_face_app  # noqa: E402
from video_processor import VideoProcessor  # noqa: E402

MIN_IOU = 0.5
YAW_BUCKETS = ("0-15", "15-30", "30-45", "45+")
SIZE_BUCKETS = ("<40", "40-80", "80-160", "160+")


def box_iou(a: list[float] | tuple[float, ...], b: list[float] | tuple[float, ...]) -> float:
    """Intersection over union of two [x1, y1, x2, y2] boxes."""
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = w * h
    union = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1]) + max(0.0, b[2] - b[0]) * max(
        0.0, b[3] - b[1]
    ) - inter
    return inter / union if union > 0 else 0.0


def compute_blur_score(frame_bgr: np.ndarray, bbox_px: tuple[float, float, float, float]) -> float:
    """Variance of the Laplacian on the grayscale face crop (higher = sharper)."""
    h, w = frame_bgr.shape[:2]
    x1 = int(max(0, min(w, bbox_px[0])))
    y1 = int(max(0, min(h, bbox_px[1])))
    x2 = int(max(0, min(w, bbox_px[2])))
    y2 = int(max(0, min(h, bbox_px[3])))
    if x2 <= x1 or y2 <= y1:
        return 0.0
    crop = frame_bgr[y1:y2, x1:x2]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    if gray.size < 4:
        return 0.0
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def yaw_bucket(abs_yaw: float | None) -> str:
    if abs_yaw is None or not np.isfinite(abs_yaw):
        return "unknown"
    if abs_yaw < 15.0:
        return "0-15"
    if abs_yaw < 30.0:
        return "15-30"
    if abs_yaw < 45.0:
        return "30-45"
    return "45+"


def size_bucket(min_side_px: float) -> str:
    if min_side_px < 40.0:
        return "<40"
    if min_side_px < 80.0:
        return "40-80"
    if min_side_px < 160.0:
        return "80-160"
    return "160+"


def quartile_edges(values: list[float]) -> tuple[float, float, float] | None:
    finite = [v for v in values if np.isfinite(v)]
    if len(finite) < 4:
        return None
    q25, q50, q75 = np.percentile(finite, [25, 50, 75])
    return (float(q25), float(q50), float(q75))


def quartile_bucket(val: float | None, edges: tuple[float, float, float] | None) -> str:
    if val is None or not np.isfinite(val) or edges is None:
        return "unknown"
    q25, q50, q75 = edges
    if val <= q25:
        return "Q1 (low)"
    if val <= q50:
        return "Q2"
    if val <= q75:
        return "Q3"
    return "Q4 (high)"


def classify_outcome(det: dict[str, Any], label_by_track: dict[int, dict[str, Any]]) -> str:
    """Classify a single detection's recognition outcome."""
    tid = det.get("tracker_id")
    cid = det.get("contestant_id")
    label = label_by_track.get(tid) if isinstance(tid, int) and tid >= 0 else None
    if label is None:
        return "unlabelled"
    verdict = label.get("verdict")
    if verdict == "contestant":
        truth = str(label.get("contestant_id"))
        if cid is None:
            return "missed"
        if str(cid) == truth:
            return "right"
        return "misnamed"
    if verdict == "not_a_contestant":
        return "stranger_rejected" if cid is None else "stranger_impostor"
    return "unlabelled"


def summarize_by_bucket(records: list[dict[str, Any]], key: str, order: list[str]) -> list[dict[str, Any]]:
    """Aggregate detection counts and outcomes per bucket."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        grouped[str(rec[key])].append(rec)
    rows: list[dict[str, Any]] = []
    seen = list(order) + sorted(k for k in grouped if k not in order)
    for bucket in seen:
        items = grouped.get(bucket)
        if not items:
            continue
        matched = sum(1 for r in items if r["matched"])
        outcomes = Counter(r["outcome"] for r in items)
        rows.append(
            {
                "bucket": bucket,
                "total": len(items),
                "matched": matched,
                "unmatched": len(items) - matched,
                "match_rate": round(matched / len(items), 4),
                "right": outcomes["right"],
                "misnamed": outcomes["misnamed"],
                "missed": outcomes["missed"],
                "stranger_rejected": outcomes["stranger_rejected"],
                "stranger_impostor": outcomes["stranger_impostor"],
            }
        )
    return rows


def build_report(records: list[dict[str, Any]], meta: dict[str, Any]) -> dict[str, Any]:
    """Compute bucketed summary tables from per-detection diagnostic records."""
    blur_vals = [float(r["blur_score"]) for r in records]
    norm_vals = [float(r["embedding_norm"]) for r in records if r["embedding_norm"] is not None]
    blur_edges = quartile_edges(blur_vals)
    norm_edges = quartile_edges(norm_vals)

    for rec in records:
        rec["yaw_bucket"] = yaw_bucket(rec.get("abs_yaw"))
        rec["size_bucket"] = size_bucket(float(rec["min_side_px"]))
        rec["blur_bucket"] = quartile_bucket(rec.get("blur_score"), blur_edges)
        rec["norm_bucket"] = quartile_bucket(rec.get("embedding_norm"), norm_edges)

    q_order = ["Q1 (low)", "Q2", "Q3", "Q4 (high)", "unknown"]
    return {
        "video": meta.get("video_info", {}).get("filename"),
        "detections_analysed": len(records),
        "blur_quartiles": list(blur_edges) if blur_edges else None,
        "embedding_norm_quartiles": list(norm_edges) if norm_edges else None,
        "by_yaw": summarize_by_bucket(records, "yaw_bucket", list(YAW_BUCKETS) + ["unknown"]),
        "by_size": summarize_by_bucket(records, "size_bucket", list(SIZE_BUCKETS)),
        "by_blur": summarize_by_bucket(records, "blur_bucket", q_order),
        "by_embedding_norm": summarize_by_bucket(records, "norm_bucket", q_order),
        "records": records,
    }


def _print_table(title: str, rows: list[dict[str, Any]]) -> None:
    print(f"\n{title}")
    header = (
        f"{'bucket':<12} {'total':>6} {'match':>6} {'unm':>6} {'rate':>7} "
        f"{'right':>6} {'mis':>5} {'miss':>5} {'s_rej':>6} {'s_imp':>6}"
    )
    print(header)
    print("-" * len(header))
    for r in rows:
        print(
            f"{r['bucket']:<12} {r['total']:>6} {r['matched']:>6} {r['unmatched']:>6} "
            f"{r['match_rate']:>6.1%} {r['right']:>6} {r['misnamed']:>5} {r['missed']:>5} "
            f"{r['stranger_rejected']:>6} {r['stranger_impostor']:>6}"
        )


def run_diagnostics(
    video_path: Path,
    metadata_path: Path,
    labels_path: Path | None = None,
    fps: int = 6,
    resize_width: int = 1920,
    max_frames: int = 0,
) -> dict[str, Any]:
    meta = json.loads(metadata_path.read_text(encoding="utf-8"))
    meta_by_frame: dict[int, list[dict[str, Any]]] = {
        int(f["frame_number"]): f.get("detections") or [] for f in meta.get("frame_data") or []
    }
    label_by_track: dict[int, dict[str, Any]] = {}
    if labels_path and labels_path.is_file():
        label_doc = json.loads(labels_path.read_text(encoding="utf-8"))
        for entry in label_doc.get("labels") or []:
            tid = entry.get("tracker_id")
            if isinstance(tid, int) and tid >= 0:
                label_by_track[tid] = entry

    providers = os.environ.get("INSIGHTFACE_PROVIDERS", "CPUExecutionProvider").split(",")
    app = create_face_app(providers, enable_pose=True)
    vp = VideoProcessor(
        {"video": {"fps_sample_rate": fps, "max_frames": max_frames, "resize_width": resize_width}}
    )

    records: list[dict[str, Any]] = []
    for frame_idx, (frame, timestamp) in enumerate(vp.extract_frames(str(video_path))):
        meta_dets = meta_by_frame.get(frame_idx)
        if not meta_dets:
            continue
        frame_h, frame_w = frame.shape[:2]
        faces = app.get(frame)
        if not faces:
            continue
        used: set[int] = set()
        for mdet in meta_dets:
            mbox = mdet["bbox"]
            best_i = -1
            best_iou = 0.0
            for i, face in enumerate(faces):
                if i in used:
                    continue
                x1, y1, x2, y2 = face.bbox.astype(float)
                fbox = (
                    min(max(x1 / frame_w, 0.0), 1.0),
                    min(max(y1 / frame_h, 0.0), 1.0),
                    min(max(x2 / frame_w, 0.0), 1.0),
                    min(max(y2 / frame_h, 0.0), 1.0),
                )
                score = box_iou(mbox, fbox)
                if score > best_iou:
                    best_iou = score
                    best_i = i
            if best_i < 0 or best_iou < MIN_IOU:
                continue
            used.add(best_i)
            face = faces[best_i]
            px1, py1, px2, py2 = [float(v) for v in face.bbox]
            raw_pose = getattr(face, "pose", None)
            pitch = yaw = roll = abs_yaw = abs_pitch = None
            if raw_pose is not None and len(raw_pose) == 3:
                pitch, yaw, roll = float(raw_pose[0]), float(raw_pose[1]), float(raw_pose[2])
                abs_pitch = abs(pitch)
                abs_yaw = abs(yaw)
            raw_emb = getattr(face, "embedding", None)
            emb_norm = float(np.linalg.norm(raw_emb)) if raw_emb is not None else None
            records.append(
                {
                    "frame_number": frame_idx,
                    "timestamp": round(float(timestamp), 3),
                    "tracker_id": mdet.get("tracker_id"),
                    "matched": mdet.get("contestant_id") is not None,
                    "contestant_id": mdet.get("contestant_id"),
                    "match_score": mdet.get("match_score"),
                    "match_source": mdet.get("match_source"),
                    "outcome": classify_outcome(mdet, label_by_track),
                    "det_score": float(face.det_score),
                    "min_side_px": round(min(px2 - px1, py2 - py1), 2),
                    "blur_score": round(compute_blur_score(frame, (px1, py1, px2, py2)), 2),
                    "embedding_norm": round(emb_norm, 3) if emb_norm is not None else None,
                    "pitch": round(pitch, 2) if pitch is not None else None,
                    "yaw": round(yaw, 2) if yaw is not None else None,
                    "roll": round(roll, 2) if roll is not None else None,
                    "abs_pitch": round(abs_pitch, 2) if abs_pitch is not None else None,
                    "abs_yaw": round(abs_yaw, 2) if abs_yaw is not None else None,
                }
            )

    return build_report(records, meta)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--video", type=Path, required=True)
    ap.add_argument("--metadata", type=Path, required=True)
    ap.add_argument("--labels", type=Path, default=None)
    ap.add_argument("--fps", type=int, default=6)
    ap.add_argument("--resize-width", type=int, default=1920)
    ap.add_argument("--max-frames", type=int, default=0)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    report = run_diagnostics(
        args.video,
        args.metadata,
        labels_path=args.labels,
        fps=args.fps,
        resize_width=args.resize_width,
        max_frames=args.max_frames,
    )
    print(f"Video: {report['video']} ({report['detections_analysed']} paired detections)")
    if report["blur_quartiles"]:
        print(f"Blur quartiles (Laplacian var): {[round(v, 1) for v in report['blur_quartiles']]}")
    if report["embedding_norm_quartiles"]:
        print(
            "Embedding norm quartiles: "
            f"{[round(v, 2) for v in report['embedding_norm_quartiles']]}"
        )
    _print_table("By |yaw| (degrees)", report["by_yaw"])
    _print_table("By min(width, height) px (detection space)", report["by_size"])
    _print_table("By blur score (Laplacian variance)", report["by_blur"])
    _print_table("By embedding norm", report["by_embedding_norm"])

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nWrote {args.out}")


if __name__ == "__main__":
    main()
