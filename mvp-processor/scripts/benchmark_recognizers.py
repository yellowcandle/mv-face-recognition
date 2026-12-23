#!/usr/bin/env python3
"""Apples-to-apples A/B benchmark for pluggable ONNX face recognition models.

Runs a single shared SCRFD detection + 5-point alignment pass on the reference photos and one or
more target reels so every model receives identical aligned 112x112 BGR crops and identical
ByteTrack boxes. Reference photos are embedded once per model and evaluated across all reels.

Single reel:
    uv run python scripts/benchmark_recognizers.py \
        --video ../source/videos/2-*.mp4 \
        --metadata ../local_output/metadata/2-*_metadata.json \
        --labels ../local_output/labels/2-*_labels.json \
        --photos ../local_output/photo-corpus/tree \
        --out-dir ../local_output/analysis/recognizer_ab \
        --model glintr100=../local_output/analysis/models/glintr100.onnx \
        --model adaface=../local_output/analysis/models/adaface_ir_101.onnx

Multi-reel (e.g., Reels 1-5 on Colab GPU):
    uv run python scripts/benchmark_recognizers.py \
        --reels-json ../local_output/analysis/reels.json \
        --photos ../local_output/photo-corpus/tree \
        --out-dir ../local_output/analysis/recognizer_ab_all \
        --assert-cuda \
        --model glintr100=../local_output/analysis/models/glintr100.onnx \
        --model adaface=../local_output/analysis/models/adaface_ir_101.onnx
"""

from __future__ import annotations

import argparse
from collections import Counter
import copy
import json
import os
from pathlib import Path
import sys
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import band_cutoffs  # noqa: E402
import build_reference_cache as brc  # noqa: E402
from face_detector import create_face_app  # noqa: E402
from recognition_models import OnnxFaceEncoder, align_face_crop  # noqa: E402
import rescore_run  # noqa: E402
from video_processor import VideoProcessor  # noqa: E402

MIN_IOU = 0.5


def _parse_model_arg(spec: str) -> tuple[str, Path]:
    if "=" not in spec:
        raise argparse.ArgumentTypeError(f"Expected name=onnx_path, got {spec!r}")
    name, path = spec.split("=", 1)
    return name.strip(), Path(path.strip())


def assert_cuda_provider() -> None:
    """Verify ONNX Runtime actually activates CUDAExecutionProvider (fail loudly on CPU fallback)."""
    from onnx import TensorProto, helper
    import onnxruntime as ort

    graph = helper.make_graph(
        [helper.make_node("Identity", ["x"], ["y"])],
        "gpu-check",
        [helper.make_tensor_value_info("x", TensorProto.FLOAT, [1])],
        [helper.make_tensor_value_info("y", TensorProto.FLOAT, [1])],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 10
    if hasattr(ort, "preload_dlls"):
        try:
            ort.preload_dlls()
        except Exception as exc:
            print(f"preload_dlls() skipped: {exc}", flush=True)
    available = ort.get_available_providers()
    print(f"onnxruntime providers available: {available}", flush=True)
    session = ort.InferenceSession(model.SerializeToString(), providers=["CUDAExecutionProvider"])
    active = session.get_providers()
    print(f"onnxruntime active providers: {active}", flush=True)
    if "CUDAExecutionProvider" not in active:
        raise SystemExit(f"CUDAExecutionProvider unavailable; ONNX Runtime chose {active}")


def _resolve_reels(args: argparse.Namespace) -> list[dict[str, Any]]:
    """Resolve reel specs from --reels-json or repeated --video/--metadata/--labels flags."""
    if args.reels_json is not None:
        raw = json.loads(args.reels_json.read_text(encoding="utf-8"))
        reels = []
        for item in raw:
            reels.append(
                {
                    "name": item.get("name") or Path(item["video"]).stem.split("-")[0],
                    "video": Path(item["video"]),
                    "metadata": Path(item["metadata"]),
                    "labels": Path(item["labels"]) if item.get("labels") else None,
                }
            )
        return reels

    if not args.video or not args.metadata:
        raise SystemExit("Provide either --reels-json or both --video and --metadata")
    if len(args.video) != len(args.metadata):
        raise SystemExit("--video and --metadata must be provided the same number of times")
    labels_list: list[Path | None] = list(args.labels) if args.labels else []
    if labels_list and len(labels_list) != len(args.video):
        raise SystemExit("If --labels is given, supply one per --video (or use --reels-json)")
    while len(labels_list) < len(args.video):
        labels_list.append(None)

    return [
        {
            "name": v.stem.split("-")[0],
            "video": v,
            "metadata": m,
            "labels": lbl,
        }
        for v, m, lbl in zip(args.video, args.metadata, labels_list)
    ]


def _collect_reference_crops(
    app: Any, photos_dir: Path, input_size: int = 112
) -> tuple[list[np.ndarray], list[str], list[np.ndarray]]:
    """Detect and align single-face reference photos once for all candidate models."""
    crops: list[np.ndarray] = []
    cids: list[str] = []
    buffalo_embs: list[np.ndarray] = []
    for cid, path in brc.iter_contestant_photos(photos_dir):
        img = cv2.imread(str(path))
        if img is None:
            continue
        faces = app.get(img)
        if len(faces) != 1:
            continue
        face = faces[0]
        crops.append(
            align_face_crop(
                img,
                getattr(face, "kps", None),
                bbox_px=tuple(float(v) for v in face.bbox),
                input_size=input_size,
            )
        )
        cids.append(cid)
        buffalo_embs.append(np.asarray(face.normed_embedding, dtype=np.float32))
    return crops, cids, buffalo_embs


def _collect_video_crops(
    app: Any,
    video_path: Path,
    meta: dict[str, Any],
    fps: int = 6,
    resize_width: int = 1920,
) -> tuple[list[np.ndarray], list[int], list[int], list[np.ndarray], list[float]]:
    """Detect video frames once and align every detection matching stored metadata."""
    meta_by_frame = {
        int(f["frame_number"]): f.get("detections") or [] for f in meta.get("frame_data") or []
    }
    vp = VideoProcessor(
        {"video": {"fps_sample_rate": fps, "max_frames": 0, "resize_width": resize_width}}
    )
    crops: list[np.ndarray] = []
    frame_numbers: list[int] = []
    det_indices: list[int] = []
    buffalo_embs: list[np.ndarray] = []
    buffalo_norms: list[float] = []

    for frame_idx, (frame, _ts) in enumerate(vp.extract_frames(str(video_path))):
        meta_dets = meta_by_frame.get(frame_idx)
        if not meta_dets:
            continue
        h, w = frame.shape[:2]
        faces = app.get(frame)
        if not faces:
            continue
        used: set[int] = set()
        for det_idx, mdet in enumerate(meta_dets):
            mbox = mdet["bbox"]
            best_i = -1
            best_iou = 0.0
            for i, face in enumerate(faces):
                if i in used:
                    continue
                x1, y1, x2, y2 = face.bbox.astype(float)
                fbox = (
                    min(max(x1 / w, 0.0), 1.0),
                    min(max(y1 / h, 0.0), 1.0),
                    min(max(x2 / w, 0.0), 1.0),
                    min(max(y2 / h, 0.0), 1.0),
                )
                score = rescore_run.iou(mbox, list(fbox))
                if score > best_iou:
                    best_iou = score
                    best_i = i
            if best_i < 0 or best_iou < MIN_IOU:
                continue
            used.add(best_i)
            face = faces[best_i]
            crops.append(
                align_face_crop(
                    frame,
                    getattr(face, "kps", None),
                    bbox_px=tuple(float(v) for v in face.bbox),
                    input_size=112,
                )
            )
            frame_numbers.append(frame_idx)
            det_indices.append(det_idx)
            buffalo_embs.append(np.asarray(face.normed_embedding, dtype=np.float32))
            raw = getattr(face, "embedding", None)
            buffalo_norms.append(float(np.linalg.norm(raw)) if raw is not None else float("nan"))
    return crops, frame_numbers, det_indices, buffalo_embs, buffalo_norms


def _subset_metadata(
    meta: dict[str, Any], frame_numbers: list[int], det_indices: list[int]
) -> tuple[dict[str, Any], list[int], list[int]]:
    """Build a metadata copy containing only detections matched in the shared detection pass."""
    kept: dict[int, list[int]] = {}
    for fnum, didx in zip(frame_numbers, det_indices):
        kept.setdefault(fnum, []).append(didx)
    out = copy.deepcopy(meta)
    new_frames = []
    new_fnums = []
    new_didxs = []
    for frame in meta.get("frame_data") or []:
        fnum = int(frame["frame_number"])
        idxs = kept.get(fnum)
        if not idxs:
            continue
        new_dets = [copy.deepcopy(frame["detections"][i]) for i in idxs]
        new_frames.append({**frame, "detections": new_dets, "detections_count": len(new_dets)})
        for pos in range(len(new_dets)):
            new_fnums.append(fnum)
            new_didxs.append(pos)
    out["frame_data"] = new_frames
    return out, new_fnums, new_didxs


def _evaluate_model_across_reels(
    name: str,
    ref_embs: np.ndarray,
    ref_cids: np.ndarray,
    reel_items: list[dict[str, Any]],
    reel_embeddings: dict[str, tuple[np.ndarray, np.ndarray]],
    out_dir: Path,
    *,
    pool_min_margin: float = 0.05,
    pool_weight_mode: str = "det_score",
) -> dict[str, Any]:
    """Curate refs once, compute 1% FMR cutoff, and evaluate smooth, pooled, and reconciled."""
    curated = brc.curate_references(ref_embs, ref_cids)
    kept_embs = ref_embs[curated]
    kept_cids = ref_cids[curated]
    impostor, genuine = band_cutoffs.score_distributions(kept_embs, kept_cids)
    fmr_1pct = band_cutoffs.cutoff_at(impostor, 0.01)

    model_dir = out_dir / name
    model_dir.mkdir(parents=True, exist_ok=True)
    np.savez(
        model_dir / "reference_embeddings.npz",
        embeddings=kept_embs,
        contestant_ids=kept_cids,
    )

    smooth_tot: Counter[str] = Counter()
    pooled_tot: Counter[str] = Counter()
    reconciled_tot: Counter[str] = Counter()
    per_reel: dict[str, Any] = {}
    rec_smooth = rec_pooled = rec_reconciled = 0

    for item in reel_items:
        rname = item["name"]
        vid_embs, vid_norms = reel_embeddings[rname]
        emb_payload = {
            "frame_number": np.asarray(item["sub_fnums"], dtype=np.int32),
            "detection_index": np.asarray(item["sub_didxs"], dtype=np.int32),
            "embeddings": vid_embs,
            "embedding_norm": vid_norms,
        }
        np.savez(model_dir / f"{rname}_video_embeddings.npz", **emb_payload)

        def _score_variant(pool_tracks: bool, reconcile_outliers: bool) -> tuple[int, Counter[str]]:
            doc = copy.deepcopy(item["sub_meta"])
            rescore_run.rescore(
                doc,
                emb_payload,
                kept_embs,
                kept_cids,
                fmr_1pct,
                pool_tracks=pool_tracks,
                pool_threshold=fmr_1pct,
                pool_min_margin=pool_min_margin,
                pool_weight_mode=pool_weight_mode,
                reconcile_outliers=reconcile_outliers,
            )
            n_rec = sum(
                1
                for f in doc["frame_data"]
                for d in f["detections"]
                if d["contestant_id"] is not None
            )
            scores: Counter[str] = Counter()
            if item["labels"] is not None:
                scores = rescore_run.score_labels(
                    item["labels"], item["orig_frames"], doc["frame_data"]
                )
            return n_rec, scores

        n_s, sc_s = _score_variant(pool_tracks=False, reconcile_outliers=False)
        n_p, sc_p = _score_variant(pool_tracks=True, reconcile_outliers=False)
        n_r, sc_r = _score_variant(pool_tracks=True, reconcile_outliers=True)
        rec_smooth += n_s
        rec_pooled += n_p
        rec_reconciled += n_r
        smooth_tot += sc_s
        pooled_tot += sc_p
        reconciled_tot += sc_r
        per_reel[rname] = {
            "recognitions_smooth": n_s,
            "recognitions_pooled": n_p,
            "recognitions_reconciled": n_r,
            "smooth": dict(sorted(sc_s.items())),
            "pooled": dict(sorted(sc_p.items())),
            "reconciled": dict(sorted(sc_r.items())),
        }

    return {
        "model": name,
        "references_kept": int(len(kept_embs)),
        "references_dropped_outlier": int((~curated).sum()),
        "genuine_mean": round(float(genuine.mean()), 4),
        "genuine_p05": round(float(np.percentile(genuine, 5)), 4),
        "impostor_p99_threshold": round(float(fmr_1pct), 4),
        "impostor_max": round(float(impostor.max()), 4),
        "recognitions_smooth": rec_smooth,
        "recognitions_pooled": rec_pooled,
        "recognitions_reconciled": rec_reconciled,
        "smooth": dict(sorted(smooth_tot.items())),
        "pooled": dict(sorted(pooled_tot.items())),
        "reconciled": dict(sorted(reconciled_tot.items())),
        "per_reel": per_reel,
    }


def _print_summary(results: list[dict[str, Any]]) -> None:
    header = (
        f"{'model':<12} {'mode':<10} {'refs':>5} {'t@1%':>6} {'gen_m':>6} {'recog':>6} "
        f"{'right':>5} {'mis':>4} {'miss':>4} {'imp':>4} {'rej':>4} {'bx_ok':>6} {'bx_wr':>6} {'str_n':>6}"
    )
    print("\n" + header)
    print("-" * len(header))
    for r in results:
        for mode, rec_key in (
            ("smooth", "recognitions_smooth"),
            ("pooled", "recognitions_pooled"),
            ("reconciled", "recognitions_reconciled"),
        ):
            sc = r.get(mode, {})
            print(
                f"{r['model']:<12} {mode:<10} {r['references_kept']:>5} "
                f"{r['impostor_p99_threshold']:>6.3f} {r['genuine_mean']:>6.3f} "
                f"{r[rec_key]:>6} {sc.get('right', 0):>5} {sc.get('misnamed', 0):>4} "
                f"{sc.get('missed', 0):>4} {sc.get('impostor', 0):>4} {sc.get('rejected', 0):>4} "
                f"{sc.get('boxes_right', 0):>6} {sc.get('boxes_wrong', 0):>6} "
                f"{sc.get('stranger_boxes_named', 0):>6}"
            )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--reels-json", type=Path, default=None)
    ap.add_argument("--video", type=Path, action="append", default=[])
    ap.add_argument("--metadata", type=Path, action="append", default=[])
    ap.add_argument("--labels", type=Path, action="append", default=[])
    ap.add_argument("--photos", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--fps", type=int, default=6)
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--assert-cuda", action="store_true")
    ap.add_argument(
        "--model",
        type=_parse_model_arg,
        action="append",
        default=[],
        help="candidate model as name=onnx_path (repeatable); buffalo_l is always included",
    )
    args = ap.parse_args()

    if args.assert_cuda:
        assert_cuda_provider()

    reels = _resolve_reels(args)
    providers = os.environ.get("INSIGHTFACE_PROVIDERS", "CPUExecutionProvider").split(",")
    app = create_face_app(providers)

    print(f"Collecting aligned reference crops from {args.photos} ...", flush=True)
    ref_crops, ref_cids_list, ref_buffalo = _collect_reference_crops(app, args.photos)
    ref_cids = np.asarray(ref_cids_list)
    print(
        f"  {len(ref_crops)} single-face reference crops across {len(set(ref_cids_list))} contestants",
        flush=True,
    )

    reel_items: list[dict[str, Any]] = []
    buffalo_reel_embs: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for reel in reels:
        meta = json.loads(reel["metadata"].read_text(encoding="utf-8"))
        labels = None
        if reel["labels"] is not None and reel["labels"].is_file():
            labels = json.loads(reel["labels"].read_text(encoding="utf-8"))["labels"]
        print(f"Collecting aligned video crops for reel {reel['name']} ({reel['video']}) ...", flush=True)
        vid_crops, fnums, didxs, vid_buffalo, vid_norms = _collect_video_crops(
            app, reel["video"], meta, fps=args.fps
        )
        print(f"  {len(vid_crops)} paired video detections", flush=True)
        sub_meta, sub_fnums, sub_didxs = _subset_metadata(meta, fnums, didxs)
        reel_items.append(
            {
                "name": reel["name"],
                "crops": vid_crops,
                "sub_meta": sub_meta,
                "sub_fnums": sub_fnums,
                "sub_didxs": sub_didxs,
                "orig_frames": meta["frame_data"],
                "labels": labels,
            }
        )
        buffalo_reel_embs[reel["name"]] = (
            np.stack(vid_buffalo).astype(np.float32),
            np.asarray(vid_norms, dtype=np.float32),
        )

    args.out_dir.mkdir(parents=True, exist_ok=True)
    results = [
        _evaluate_model_across_reels(
            "buffalo_l",
            np.stack(ref_buffalo).astype(np.float32),
            ref_cids,
            reel_items,
            buffalo_reel_embs,
            args.out_dir,
        )
    ]

    for name, onnx_path in args.model:
        print(f"Embedding references + {len(reel_items)} reel(s) with {name} ({onnx_path}) ...", flush=True)
        encoder = OnnxFaceEncoder(onnx_path, spec=name, providers=providers)
        print(f"  supports_batching={encoder.supports_batching}", flush=True)
        r_embs, _r_norms = encoder.encode_crops(ref_crops, batch_size=args.batch_size)
        reel_embs = {
            item["name"]: encoder.encode_crops(item["crops"], batch_size=args.batch_size)
            for item in reel_items
        }
        results.append(
            _evaluate_model_across_reels(
                name,
                r_embs,
                ref_cids,
                reel_items,
                reel_embs,
                args.out_dir,
            )
        )

    _print_summary(results)
    out_json = args.out_dir / "benchmark_results.json"
    out_json.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote {out_json}")


if __name__ == "__main__":
    main()
