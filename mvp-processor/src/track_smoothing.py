"""Fill unmatched detections from the identity their track already established.

A tracker links the same face across frames. When most accepted frames of a track agree on a
contestant, an unmatched detection on that track is much more likely that contestant than an
unknown stranger. This pass is deliberately conservative: it never overwrites a frame-level
match, requires at least two accepted frames, and requires a clear majority. Filled detections
carry ``match_source = "track"`` so they stay distinguishable from frame-level recognition.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping
import math
from statistics import median
from typing import Any

import numpy as np

MATCH_SOURCE_FRAME = "frame"
MATCH_SOURCE_TRACK = "track"

POOL_WEIGHT_MODES = ("uniform", "det_score", "det_area", "quality")


def refresh_summary(doc: dict[str, Any]) -> None:
    """Recompute the frame-derived summary fields after track filling."""
    frames = doc.get("frame_data") or []
    detections = [d for f in frames for d in (f.get("detections") or [])]
    matched = sum(1 for d in detections if d.get("contestant_id"))
    summary = doc.setdefault("processing_summary", {})
    summary["frames_processed"] = len(frames)
    summary["total_faces_detected"] = len(detections)
    summary["total_recognitions"] = matched
    summary["unique_contestants"] = len(doc.get("contestant_timeline") or {})
    summary["recognition_rate"] = round(matched / len(detections), 4) if detections else 0.0


def rebuild_timeline(frames: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Derive ``contestant_timeline`` from frame_data, including track-filled detections.

    Mirrors scripts/publish/build_read_model.py::build_timeline so stored metadata and the
    published payload agree on what a detection contributes.
    """
    per: dict[str, dict[str, Any]] = {}
    for frame in frames:
        for det in frame.get("detections") or []:
            cid = det.get("contestant_id")
            score = det.get("match_score")
            if cid is None or score is None:
                continue
            entry = per.setdefault(
                str(cid),
                {
                    "contestant_info": {
                        "id": str(cid),
                        "name": det.get("contestant_name"),
                        "nickname": det.get("contestant_nickname"),
                    },
                    "appearances": [],
                },
            )
            entry["appearances"].append(
                {
                    "timestamp": float(frame["timestamp"]),
                    "frame_number": int(frame["frame_number"]),
                    "match_score": float(score),
                    "bbox": det["bbox"],
                }
            )

    timeline: dict[str, dict[str, Any]] = {}
    for cid, entry in per.items():
        apps = entry["appearances"]
        scores = [a["match_score"] for a in apps]
        timeline[cid] = {
            "contestant_info": entry["contestant_info"],
            "appearances": apps,
            "total_appearances": len(apps),
            "average_match_score": round(sum(scores) / len(scores), 4),
            "max_match_score": round(max(scores), 4),
            "first_appearance": apps[0]["timestamp"],
            "last_appearance": apps[-1]["timestamp"],
        }
    return timeline


def smooth_track_identities(
    frames: list[dict[str, Any]],
    *,
    min_accepted: int = 2,
    dominance: float = 0.75,
) -> dict[str, int]:
    """Fill unmatched detections from their track's dominant identity, in place.

    Args:
        frames: ``frame_data`` entries; each detection may carry ``tracker_id``.
        min_accepted: accepted frames required before a track may fill anything.
        dominance: share of accepted frames that must agree on the contestant.

    Returns:
        Counts: ``filled``, ``tracks_filled``, ``tracks_considered``.
    """
    by_track: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for frame in frames:
        for detection in frame.get("detections") or []:
            tracker_id = detection.get("tracker_id")
            if isinstance(tracker_id, int) and tracker_id >= 0:
                by_track[tracker_id].append(detection)

    filled = 0
    tracks_filled = 0
    for detections in by_track.values():
        accepted = [d for d in detections if d.get("contestant_id")]
        counts = Counter(str(d["contestant_id"]) for d in accepted)
        if len(accepted) < min_accepted or not counts:
            continue
        contestant_id, votes = counts.most_common(1)[0]
        if votes / len(accepted) < dominance:
            continue

        exemplar = next(
            d for d in accepted if str(d["contestant_id"]) == contestant_id
        )
        scores = [
            float(d["match_score"])
            for d in accepted
            if str(d["contestant_id"]) == contestant_id
            and d.get("match_score") is not None
        ]
        track_score = median(scores) if scores else None

        filled_here = 0
        for detection in detections:
            if detection.get("contestant_id"):
                detection.setdefault("match_source", MATCH_SOURCE_FRAME)
                continue
            detection["contestant_id"] = contestant_id
            detection["contestant_name"] = exemplar.get("contestant_name")
            detection["contestant_nickname"] = exemplar.get("contestant_nickname")
            detection["match_score"] = track_score
            detection["match_source"] = MATCH_SOURCE_TRACK
            filled_here += 1
        if filled_here:
            filled += filled_here
            tracks_filled += 1

    for frame in frames:
        detections = frame.get("detections") or []
        if detections:
            frame["recognitions_count"] = sum(
                1 for d in detections if d.get("contestant_id")
            )

    return {
        "filled": filled,
        "tracks_filled": tracks_filled,
        "tracks_considered": len(by_track),
    }


def _detection_pool_weight(
    det: dict[str, Any],
    weight_mode: str,
    embedding_norm: float | None = None,
    pose: np.ndarray | None = None,
) -> float:
    """Compute a positive pooling weight for one detection."""
    if weight_mode == "uniform":
        return 1.0
    det_score = max(float(det.get("det_score") or 0.0), 1e-3)
    if weight_mode == "det_score":
        return det_score
    if weight_mode == "det_area":
        bbox = det.get("bbox")
        if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
            w = max(float(bbox[2]) - float(bbox[0]), 0.0)
            h = max(float(bbox[3]) - float(bbox[1]), 0.0)
            area_weight = math.sqrt(max(w * h, 1e-6))
        else:
            area_weight = 1.0
        return det_score * area_weight
    if weight_mode == "quality":
        norm_weight = (
            float(embedding_norm)
            if embedding_norm is not None and math.isfinite(float(embedding_norm)) and float(embedding_norm) > 0.0
            else 1.0
        )
        pose_weight = 1.0
        if pose is not None and len(pose) >= 2:
            pitch = float(pose[0])
            yaw = float(pose[1])
            if math.isfinite(pitch) and math.isfinite(yaw):
                frontal = math.cos(math.radians(yaw)) * math.cos(math.radians(pitch))
                pose_weight = min(max(frontal, 0.1), 1.0)
        return det_score * norm_weight * pose_weight
    raise ValueError(f"Unknown weight_mode {weight_mode!r}; expected one of {POOL_WEIGHT_MODES}")


def _top_two_contestants(
    sims: np.ndarray, ref_ids: np.ndarray
) -> tuple[str, float, float]:
    """Return (best_contestant_id, best_score, second_best_other_contestant_score)."""
    order = np.argsort(sims)[::-1]
    best_idx = int(order[0])
    c1 = str(ref_ids[best_idx])
    s1 = float(sims[best_idx])
    s2 = -1.0
    for idx in order[1:]:
        cid = str(ref_ids[int(idx)])
        if cid != c1:
            s2 = float(sims[int(idx)])
            break
    return c1, s1, s2


def pool_track_embeddings(
    frames: list[dict[str, Any]],
    embeddings: Mapping[str, Any],
    ref_embeddings: np.ndarray,
    ref_ids: np.ndarray,
    *,
    pool_threshold: float,
    min_frames: int = 2,
    min_margin: float = 0.0,
    weight_mode: str = "det_score",
    reconcile_outliers: bool = False,
    reconcile_threshold: float | None = None,
    contestant_info: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, int]:
    """Pool normalized embeddings within each track and fill/reconcile from the pooled match.

    Uses ``match_source = "track"`` to stay within the published read-model contract
    (``null | "frame" | "track"``). Only detections that are unmatched — or conflicting outliers
    when ``reconcile_outliers=True`` — are updated.
    """
    if weight_mode not in POOL_WEIGHT_MODES:
        raise ValueError(f"Unknown weight_mode {weight_mode!r}; expected one of {POOL_WEIGHT_MODES}")
    ref_mat = np.asarray(ref_embeddings, dtype=np.float32)
    ref_id_arr = np.asarray(ref_ids).astype(str)
    if ref_mat.size == 0 or len(ref_id_arr) == 0:
        return {"filled": 0, "reconciled": 0, "tracks_pooled": 0, "tracks_considered": 0}

    emb_mat = np.asarray(embeddings["embeddings"], dtype=np.float32)
    row_by_key = {
        (int(frame_num), int(det_idx)): row
        for row, (frame_num, det_idx) in enumerate(
            zip(embeddings["frame_number"], embeddings["detection_index"])
        )
    }
    norm_arr = (
        np.asarray(embeddings["embedding_norm"], dtype=np.float32)
        if "embedding_norm" in embeddings
        else None
    )
    pose_arr = (
        np.asarray(embeddings["pose"], dtype=np.float32)
        if "pose" in embeddings
        else None
    )

    by_track: dict[int, list[tuple[dict[str, Any], dict[str, Any], int]]] = defaultdict(list)
    for frame in frames:
        frame_num = int(frame["frame_number"])
        for det_idx, det in enumerate(frame.get("detections") or []):
            tid = det.get("tracker_id")
            if isinstance(tid, int) and tid >= 0:
                row = row_by_key.get((frame_num, det_idx))
                if row is not None:
                    by_track[tid].append((frame, det, row))

    filled = 0
    reconciled = 0
    tracks_pooled = 0
    modified_frames: set[int] = set()
    rec_thresh = pool_threshold if reconcile_threshold is None else reconcile_threshold

    for items in by_track.values():
        if len(items) < min_frames:
            continue

        weighted_sum = np.zeros(emb_mat.shape[1], dtype=np.float32)
        for _frame, det, row in items:
            norm_val = float(norm_arr[row]) if norm_arr is not None else None
            pose_val = pose_arr[row] if pose_arr is not None else None
            w = _detection_pool_weight(det, weight_mode, embedding_norm=norm_val, pose=pose_val)
            weighted_sum += w * emb_mat[row]

        norm = float(np.linalg.norm(weighted_sum))
        if norm == 0.0 or not math.isfinite(norm):
            continue
        pooled = weighted_sum / norm
        sims = pooled @ ref_mat.T
        c1, s1, s2 = _top_two_contestants(sims, ref_id_arr)
        margin = s1 - s2
        if s1 <= pool_threshold or margin < min_margin:
            continue

        exemplar = next(
            (det for _f, det, _r in items if str(det.get("contestant_id")) == c1),
            None,
        )
        info = contestant_info.get(c1, {}) if contestant_info is not None else {}
        name = info.get("name") if info else (exemplar.get("contestant_name") if exemplar else None)
        nickname = (
            info.get("nickname")
            if info
            else (exemplar.get("contestant_nickname") if exemplar else None)
        )

        changed_here = False
        for frame, det, _row in items:
            current_cid = det.get("contestant_id")
            if current_cid is None:
                det["contestant_id"] = c1
                det["contestant_name"] = name
                det["contestant_nickname"] = nickname
                det["match_score"] = s1
                det["match_source"] = MATCH_SOURCE_TRACK
                filled += 1
                changed_here = True
                modified_frames.add(int(frame["frame_number"]))
            elif (
                reconcile_outliers
                and str(current_cid) != c1
                and s1 >= rec_thresh
                and float(det.get("match_score") or 0.0) < s1
            ):
                det["contestant_id"] = c1
                det["contestant_name"] = name
                det["contestant_nickname"] = nickname
                det["match_score"] = s1
                det["match_source"] = MATCH_SOURCE_TRACK
                reconciled += 1
                changed_here = True
                modified_frames.add(int(frame["frame_number"]))

        if changed_here:
            tracks_pooled += 1

    if modified_frames:
        for frame in frames:
            if int(frame["frame_number"]) in modified_frames:
                detections = frame.get("detections") or []
                frame["recognitions_count"] = sum(
                    1 for d in detections if d.get("contestant_id")
                )

    return {
        "filled": filled,
        "reconciled": reconciled,
        "tracks_pooled": tracks_pooled,
        "tracks_considered": len(by_track),
    }
