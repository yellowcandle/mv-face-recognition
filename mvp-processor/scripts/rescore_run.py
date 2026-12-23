"""Re-score a finished run against another reference set, without touching the video.

A run's `<stem>_embeddings.npz` holds every detection's embedding, so a new reference set only
needs the pipeline's matching rule applied again: max cosine over references, accepted above the
threshold, then track smoothing. Boxes and tracks stay the run's own.

With --labels, each labelled track is scored through the metadata its labels are tied to: a box
in that run maps to the new run's box in the same frame at IoU >= 0.5.

    python scripts/rescore_run.py --run DIR --references reference_embeddings.npz \
        [--labels DIR --labelled-metadata DIR]
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping
from pathlib import Path

import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from track_smoothing import (  # noqa: E402
    MATCH_SOURCE_FRAME,
    POOL_WEIGHT_MODES,
    pool_track_embeddings,
    smooth_track_identities,
)

MIN_BOX_IOU = 0.5


def run_source(doc: dict) -> dict:
    """A run's identity. Same as `_metadata_source` in local_api.py and the Worker's label check."""
    return {
        "processing_date": doc["video_info"]["processing_date"],
        "detections": sum(len(f["detections"]) for f in doc["frame_data"]),
    }


def is_tracked(tracker_id: object) -> bool:
    """False for -1 and None, which both mean the tracker gave this box no track."""
    return isinstance(tracker_id, int) and tracker_id >= 0


def rescore(
    doc: dict,
    embeddings: Mapping,
    ref_embeddings: np.ndarray,
    ref_ids: np.ndarray,
    threshold: float,
    *,
    pool_tracks: bool = False,
    pool_threshold: float | None = None,
    pool_min_frames: int = 2,
    pool_min_margin: float = 0.0,
    pool_weight_mode: str = "det_score",
    reconcile_outliers: bool = False,
) -> dict[str, int]:
    """Replace every detection's identity in `doc`, in place, using the pipeline's rule.

    Sets ids and match scores only. Names are cleared, so this result is for measuring, not for
    writing back as metadata.
    """
    rows = {
        (int(frame), int(index)): row
        for row, (frame, index) in enumerate(
            zip(embeddings["frame_number"], embeddings["detection_index"])
        )
    }
    detections = sum(len(f["detections"]) for f in doc["frame_data"])
    if len(rows) != detections:
        raise SystemExit(f"Embedding file has {len(rows)} rows for {detections} detections")
    match_scores = np.asarray(embeddings["embeddings"]) @ np.asarray(ref_embeddings).T
    best = match_scores.argmax(axis=1) if len(match_scores) else np.array([], dtype=int)

    for frame in doc["frame_data"]:
        for i, det in enumerate(frame["detections"]):
            row = rows[(int(frame["frame_number"]), i)]
            match_score = float(match_scores[row, best[row]])
            accepted = match_score > threshold
            det["contestant_id"] = str(ref_ids[best[row]]) if accepted else None
            det["contestant_name"] = det["contestant_nickname"] = None
            det["match_score"] = match_score if accepted else None
            det["match_source"] = MATCH_SOURCE_FRAME if accepted else None
    smooth_track_identities(doc["frame_data"])
    if pool_tracks:
        return pool_track_embeddings(
            doc["frame_data"],
            embeddings,
            ref_embeddings,
            ref_ids,
            pool_threshold=threshold if pool_threshold is None else pool_threshold,
            min_frames=pool_min_frames,
            min_margin=pool_min_margin,
            weight_mode=pool_weight_mode,
            reconcile_outliers=reconcile_outliers,
        )
    return {"filled": 0, "reconciled": 0, "tracks_pooled": 0, "tracks_considered": 0}


def track_claims(frames: list[dict]) -> dict[int, str]:
    """Each track's most common contestant, which is the name a viewer sees on it."""
    votes: dict[int, Counter] = defaultdict(Counter)
    for frame in frames:
        for det in frame["detections"]:
            if det["contestant_id"] is not None and is_tracked(det["tracker_id"]):
                votes[det["tracker_id"]][det["contestant_id"]] += 1
    return {track: c.most_common(1)[0][0] for track, c in votes.items()}


def iou(a: list[float], b: list[float]) -> float:
    """Intersection over union of two [x1, y1, x2, y2] boxes."""
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = w * h
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def pair_boxes(old_frames: list[dict], new_frames: list[dict]) -> Iterator[tuple[dict, dict]]:
    """Yield (old detection, new detection) for boxes in the same frame at IoU >= MIN_BOX_IOU."""
    new_by_frame = {f["frame_number"]: f["detections"] for f in new_frames}
    for frame in old_frames:
        for det in frame["detections"]:
            options = new_by_frame.get(frame["frame_number"], [])
            paired = max(options, key=lambda o: iou(det["bbox"], o["bbox"]), default=None)
            if paired is not None and iou(det["bbox"], paired["bbox"]) >= MIN_BOX_IOU:
                yield det, paired


def score_labels(labels: list[dict], labelled_frames: list[dict], frames: list[dict]) -> Counter:
    """Outcome counts for labelled tracks. `unsure` labels have no truth and are left out."""
    mapped: dict[int, list[dict]] = defaultdict(list)
    for old_det, new_det in pair_boxes(labelled_frames, frames):
        mapped[old_det["tracker_id"]].append(new_det)

    claims = track_claims(frames)
    out: Counter = Counter()
    for label in labels:
        if label.get("verdict") not in ("contestant", "not_a_contestant"):
            continue
        dets = mapped.get(label["tracker_id"], [])
        if not dets:
            out["unmapped"] += 1
            continue
        track = Counter(d["tracker_id"] for d in dets).most_common(1)[0][0]
        claim = claims.get(track)
        if label["verdict"] == "contestant":
            truth = str(label["contestant_id"])
            out["right" if claim == truth else "missed" if claim is None else "misnamed"] += 1
            out["boxes_right"] += sum(d["contestant_id"] == truth for d in dets)
            out["boxes_wrong"] += sum(d["contestant_id"] not in (None, truth) for d in dets)
            out["boxes_none"] += sum(d["contestant_id"] is None for d in dets)
        else:
            out["impostor" if claim is not None else "rejected"] += 1
            out["stranger_boxes_named"] += sum(d["contestant_id"] is not None for d in dets)
            out["stranger_boxes_none"] += sum(d["contestant_id"] is None for d in dets)
    return out


def _load_runs(
    run_dir: Path,
    labels_dir: Path | None,
    labelled_metadata_dir: Path | None,
) -> list[tuple[str, dict, dict, list[dict] | None, list[dict] | None]]:
    """Load metadata, embeddings, and optional labels for every reel under `run_dir`."""
    loaded = []
    for path in sorted(run_dir.rglob("*_metadata.json")):
        stem = path.name.removesuffix("_metadata.json")
        emb_path = path.with_name(f"{stem}_embeddings.npz")
        if not emb_path.is_file():
            print(f"skipping {stem}: no embeddings file at {emb_path}")
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        with np.load(emb_path) as data:
            emb = {key: data[key] for key in data.files}
        labels = None
        old_frames = None
        if labels_dir and labelled_metadata_dir:
            label_path = labels_dir / f"{stem}_labels.json"
            old_path = labelled_metadata_dir / f"{stem}_metadata.json"
            if not label_path.is_file():
                print(f"note: skipping label scoring for {stem} (no {label_path.name})")
            elif not old_path.is_file():
                print(f"note: skipping label scoring for {stem} (no {old_path.name})")
            else:
                label_doc = json.loads(label_path.read_text(encoding="utf-8"))
                old_doc = json.loads(old_path.read_text(encoding="utf-8"))
                if label_doc["source"] != run_source(old_doc):
                    raise SystemExit(f"{stem}: labels are not tied to --labelled-metadata")
                labels = label_doc["labels"]
                old_frames = old_doc["frame_data"]
        loaded.append((stem, doc, emb, labels, old_frames))
    return loaded


def _run_sweep(
    loaded: list[tuple[str, dict, dict, list[dict] | None, list[dict] | None]],
    ref_embeddings: np.ndarray,
    ref_ids: np.ndarray,
    threshold: float,
) -> None:
    """Compare baseline against track-pooling hyperparameter combinations."""
    configs: list[tuple[str, dict]] = [("baseline", {"pool_tracks": False})]
    mode_labels = {"uniform": "unif", "det_score": "detS", "det_area": "detA", "quality": "qual"}
    for mode in ("uniform", "det_score", "det_area"):
        for p_thresh in (threshold, 0.445, 0.48):
            for margin in (0.0, 0.05):
                name = f"{mode_labels[mode]} t={p_thresh:.3f} m={margin:.2f}"
                configs.append(
                    (
                        name,
                        {
                            "pool_tracks": True,
                            "pool_threshold": p_thresh,
                            "pool_min_frames": 2,
                            "pool_min_margin": margin,
                            "pool_weight_mode": mode,
                            "reconcile_outliers": False,
                        },
                    )
                )
    for p_thresh in (threshold, 0.445):
        configs.append(
            (
                f"detS rec t={p_thresh:.3f} m=0.05",
                {
                    "pool_tracks": True,
                    "pool_threshold": p_thresh,
                    "pool_min_frames": 2,
                    "pool_min_margin": 0.05,
                    "pool_weight_mode": "det_score",
                    "reconcile_outliers": True,
                },
            )
        )

    header = (
        f"{'config':<26} {'right':>5} {'mis':>4} {'miss':>4} {'imp':>4} {'rej':>4} "
        f"{'bx_ok':>6} {'bx_wr':>6} {'bx_no':>6} {'str_n':>6} {'recog':>6} {'filled':>6} {'recon':>5}"
    )
    print(header)
    print("-" * len(header))
    for name, kwargs in configs:
        total: Counter = Counter()
        for _stem, base_doc, emb, labels, old_frames in loaded:
            doc = copy.deepcopy(base_doc)
            stats = rescore(doc, emb, ref_embeddings, ref_ids, threshold, **kwargs)
            after = [d["contestant_id"] for f in doc["frame_data"] for d in f["detections"]]
            total["recognitions"] += sum(a is not None for a in after)
            total["filled"] += stats["filled"]
            total["reconciled"] += stats["reconciled"]
            if labels is not None and old_frames is not None:
                total += score_labels(labels, old_frames, doc["frame_data"])
        print(
            f"{name:<26} {total['right']:>5} {total['misnamed']:>4} {total['missed']:>4} "
            f"{total['impostor']:>4} {total['rejected']:>4} {total['boxes_right']:>6} "
            f"{total['boxes_wrong']:>6} {total['boxes_none']:>6} {total['stranger_boxes_named']:>6} "
            f"{total['recognitions']:>6} {total['filled']:>6} {total['reconciled']:>5}"
        )


def main() -> None:
    """Re-score every run under --run and print a row per reel."""
    root = Path(__file__).resolve().parents[1]
    default = yaml.safe_load((root / "config/processing_config.yaml").read_text())
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", type=Path, required=True, help="searched for *_metadata.json")
    ap.add_argument("--references", type=Path, required=True)
    ap.add_argument(
        "--threshold", type=float, default=default["face_recognition"]["acceptance_threshold"]
    )
    ap.add_argument("--labels", type=Path)
    ap.add_argument("--labelled-metadata", type=Path)
    ap.add_argument("--pool-tracks", action="store_true")
    ap.add_argument("--pool-threshold", type=float, default=None)
    ap.add_argument("--pool-min-frames", type=int, default=2)
    ap.add_argument("--pool-min-margin", type=float, default=0.0)
    ap.add_argument(
        "--pool-weight-mode", choices=POOL_WEIGHT_MODES, default="det_score"
    )
    ap.add_argument("--reconcile-outliers", action="store_true")
    ap.add_argument("--sweep-pooling", action="store_true")
    args = ap.parse_args()
    if bool(args.labels) != bool(args.labelled_metadata):
        ap.error("--labels and --labelled-metadata go together")

    refs = np.load(args.references)
    print(f"{len(refs['embeddings'])} references, threshold {args.threshold}")
    loaded = _load_runs(args.run, args.labels, args.labelled_metadata)

    if args.sweep_pooling:
        if not loaded:
            raise SystemExit(
                f"No *_metadata.json + *_embeddings.npz runs found under --run {args.run}"
            )
        labelled = [item for item in loaded if item[3] is not None]
        if not labelled:
            print(
                "note: no labelled reels found; sweeping all loaded runs "
                "(label columns will be zero)"
            )
            labelled = loaded
        _run_sweep(labelled, refs["embeddings"], refs["contestant_ids"], args.threshold)
        return

    total: Counter = Counter()
    for stem, base_doc, emb, labels, old_frames in loaded:
        doc = copy.deepcopy(base_doc)
        before = [d["contestant_id"] for f in doc["frame_data"] for d in f["detections"]]
        stats = rescore(
            doc,
            emb,
            refs["embeddings"],
            refs["contestant_ids"],
            args.threshold,
            pool_tracks=args.pool_tracks,
            pool_threshold=args.pool_threshold,
            pool_min_frames=args.pool_min_frames,
            pool_min_margin=args.pool_min_margin,
            pool_weight_mode=args.pool_weight_mode,
            reconcile_outliers=args.reconcile_outliers,
        )
        after = [d["contestant_id"] for f in doc["frame_data"] for d in f["detections"]]
        row = Counter(
            recognitions=sum(a is not None for a in after),
            changed=sum(a != b for a, b in zip(after, before)),
            tracks_named=len(track_claims(doc["frame_data"])),
        )
        if args.pool_tracks:
            row["pool_filled"] = stats["filled"]
            row["pool_reconciled"] = stats["reconciled"]
        if labels is not None and old_frames is not None:
            row += score_labels(labels, old_frames, doc["frame_data"])
        print(stem.split("-")[0], dict(sorted(row.items())))
        total += row
    print("all", dict(sorted(total.items())))


if __name__ == "__main__":
    main()
