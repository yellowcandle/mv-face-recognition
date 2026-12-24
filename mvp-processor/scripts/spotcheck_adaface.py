#!/usr/bin/env python3
"""Generate an interactive HTML contact sheet to spot-check AdaFace vs buffalo_l.

Builds (or reuses) an AdaFace reference cache on the photo corpus, seeks directly to a stratified
sample of unlabelled frames across Reels 1-5, runs detection-only SCRFD + AdaFace on those frames,
and renders a self-contained HTML contact sheet with base64 thumbnails:
  - Up to ``--n-extra`` AdaFace-only hits (``buffalo_l`` unmatched, ``adaface`` matched),
    balanced across ``<40 px``, ``40-80 px``, and ``80+ px`` face sizes.
  - Up to ``--n-disagree`` disagreements (``buffalo_l`` and ``adaface`` named different people).

    uv run python scripts/spotcheck_adaface.py \
        --videos-dir ../source/videos \
        --metadata-dir ../local_output/metadata \
        --labels-dir ../local_output/labels \
        --photos ../local_output/photo-corpus/tree \
        --info-csv ../source/contestant_info.csv \
        --buffalo-refs ../source/photo/contestants/reference_embeddings.npz \
        --adaface-onnx ../local_output/analysis/models/adaface_ir_101.onnx \
        --ref-cache ../local_output/analysis/adaface_ref_cache \
        --out-html ../local_output/analysis/adaface_spotcheck.html
"""

from __future__ import annotations

import argparse
import base64
from collections import Counter, defaultdict
import html
import json
import os
from pathlib import Path
import random
import statistics
import sys
from typing import Any

import cv2
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import band_cutoffs  # noqa: E402
import build_reference_cache as brc  # noqa: E402
from face_detector import create_face_app  # noqa: E402
from recognition_models import OnnxFaceEncoder, align_face_crop  # noqa: E402
import rescore_run  # noqa: E402

MIN_IOU = 0.5
SIZE_BUCKETS = ("<40", "40-80", "80+")
DEFAULT_BUFFALO_THRESHOLD = 0.412


def size_bucket(min_side_px: float) -> str:
    if min_side_px < 40.0:
        return "<40"
    if min_side_px < 80.0:
        return "40-80"
    return "80+"


def format_timestamp(seconds: float) -> str:
    mins = int(seconds // 60)
    secs = seconds - mins * 60
    return f"{mins:02d}:{secs:04.1f}"


def encode_jpeg_b64(img_bgr: np.ndarray, quality: int = 85) -> str:
    ok, buf = cv2.imencode(".jpg", img_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise RuntimeError("Failed to encode JPEG thumbnail")
    return base64.b64encode(buf.tobytes()).decode("ascii")


def make_context_crop(
    frame_bgr: np.ndarray,
    bbox_frac: list[float] | tuple[float, ...],
    *,
    expand: float = 3.0,
    out_size: int = 200,
) -> np.ndarray:
    """Crop an expanded region around ``bbox_frac`` and draw a green box on the target face."""
    fh, fw = frame_bgr.shape[:2]
    x1 = max(0.0, min(float(fw), float(bbox_frac[0]) * fw))
    y1 = max(0.0, min(float(fh), float(bbox_frac[1]) * fh))
    x2 = max(x1 + 1.0, min(float(fw), float(bbox_frac[2]) * fw))
    y2 = max(y1 + 1.0, min(float(fh), float(bbox_frac[3]) * fh))
    bw = x2 - x1
    bh = y2 - y1
    cx = (x1 + x2) / 2.0
    cy = (y1 + y2) / 2.0
    side = max(bw, bh) * expand
    rx1 = int(max(0, round(cx - side / 2.0)))
    ry1 = int(max(0, round(cy - side / 2.0)))
    rx2 = int(min(fw, round(cx + side / 2.0)))
    ry2 = int(min(fh, round(cy + side / 2.0)))
    if rx2 <= rx1 or ry2 <= ry1:
        return np.zeros((out_size, out_size, 3), dtype=np.uint8)
    crop = frame_bgr[ry1:ry2, rx1:rx2].copy()
    cv2.rectangle(
        crop,
        (int(round(x1 - rx1)), int(round(y1 - ry1))),
        (int(round(x2 - rx1)), int(round(y2 - ry1))),
        (46, 204, 113),
        max(2, int(round(crop.shape[1] / 120))),
    )
    return cv2.resize(crop, (out_size, out_size), interpolation=cv2.INTER_AREA)


def make_tight_crop(
    frame_bgr: np.ndarray,
    bbox_frac: list[float] | tuple[float, ...],
    *,
    pad: float = 0.2,
    out_size: int = 128,
) -> np.ndarray:
    """Crop tightly around ``bbox_frac`` with small padding and resize to a square."""
    fh, fw = frame_bgr.shape[:2]
    x1 = float(bbox_frac[0]) * fw
    y1 = float(bbox_frac[1]) * fh
    x2 = float(bbox_frac[2]) * fw
    y2 = float(bbox_frac[3]) * fh
    bw = max(1.0, x2 - x1)
    bh = max(1.0, y2 - y1)
    side = max(bw, bh) * (1.0 + pad * 2.0)
    cx = (x1 + x2) / 2.0
    cy = (y1 + y2) / 2.0
    rx1 = int(max(0, round(cx - side / 2.0)))
    ry1 = int(max(0, round(cy - side / 2.0)))
    rx2 = int(min(fw, round(cx + side / 2.0)))
    ry2 = int(min(fh, round(cy + side / 2.0)))
    if rx2 <= rx1 or ry2 <= ry1:
        return np.zeros((out_size, out_size, 3), dtype=np.uint8)
    crop = frame_bgr[ry1:ry2, rx1:rx2]
    interp = cv2.INTER_CUBIC if min(crop.shape[:2]) < out_size else cv2.INTER_AREA
    return cv2.resize(crop, (out_size, out_size), interpolation=interp)


def make_ref_thumb(photo_path: Path, out_size: int = 128) -> str:
    """Center-crop and resize a reference photo to a compact base64 JPEG thumbnail."""
    img = cv2.imread(str(photo_path))
    if img is None:
        return ""
    h, w = img.shape[:2]
    side = min(h, w)
    y1 = max(0, (h - side) // 4)
    if y1 + side > h:
        y1 = max(0, (h - side) // 2)
    x1 = max(0, (w - side) // 2)
    crop = img[y1 : y1 + side, x1 : x1 + side]
    thumb = cv2.resize(crop, (out_size, out_size), interpolation=cv2.INTER_AREA)
    return encode_jpeg_b64(thumb, quality=82)


def top_two_match(sims: np.ndarray, ref_ids: np.ndarray) -> tuple[str, float, int, float]:
    """Return (best_id, best_score, best_idx, second_best_other_id_score)."""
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
    return c1, s1, best_idx, s2


def select_spotcheck_cards(
    candidates: list[dict[str, Any]],
    *,
    n_extra: int = 30,
    n_disagree: int = 10,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Deduplicate by track and sample stratified ``adaface_only`` + ``disagreement`` cards."""
    best_by_key: dict[tuple[str, str, Any], dict[str, Any]] = {}
    for cand in candidates:
        tid = cand.get("tracker_id")
        track_key: Any = (
            ("t", int(tid))
            if isinstance(tid, int) and tid >= 0
            else ("f", int(cand["frame_number"]), int(cand["det_index"]))
        )
        key = (str(cand["category"]), str(cand["reel"]), track_key)
        prev = best_by_key.get(key)
        if prev is None or float(cand["adaface_score"]) > float(prev["adaface_score"]):
            best_by_key[key] = cand

    rng = random.Random(seed)
    extras_by_bucket: dict[str, list[dict[str, Any]]] = defaultdict(list)
    disagreements: list[dict[str, Any]] = []
    for cand in best_by_key.values():
        if cand["category"] == "adaface_only":
            extras_by_bucket[str(cand["size_bucket"])].append(cand)
        elif cand["category"] == "disagreement":
            disagreements.append(cand)

    for bucket in extras_by_bucket.values():
        rng.shuffle(bucket)
    rng.shuffle(disagreements)

    selected_extra: list[dict[str, Any]] = []
    base_quota = n_extra // len(SIZE_BUCKETS) if n_extra > 0 else 0
    leftover: list[dict[str, Any]] = []
    for bucket in SIZE_BUCKETS:
        pool = extras_by_bucket.get(bucket, [])
        take = min(len(pool), base_quota)
        selected_extra.extend(pool[:take])
        leftover.extend(pool[take:])
    if len(selected_extra) < n_extra and leftover:
        rng.shuffle(leftover)
        selected_extra.extend(leftover[: n_extra - len(selected_extra)])

    selected_disagree = disagreements[:n_disagree]
    selected = sorted(
        selected_extra,
        key=lambda c: (SIZE_BUCKETS.index(str(c["size_bucket"])), -float(c["adaface_score"])),
    ) + sorted(selected_disagree, key=lambda c: -float(c["adaface_score"]))
    for idx, card in enumerate(selected, start=1):
        card["card_id"] = idx
    return selected


def load_or_build_adaface_cache(
    cache_dir: Path,
    photos_dir: Path,
    adaface_onnx: Path,
    det_app: Any,
    providers: list[str],
    batch_size: int = 64,
) -> tuple[np.ndarray, np.ndarray, list[str], float]:
    """Load cached curated AdaFace reference embeddings or build and save them."""
    npz_path = cache_dir / "reference_embeddings.npz"
    if npz_path.is_file():
        with np.load(npz_path, allow_pickle=False) as data:
            embs = np.asarray(data["embeddings"], dtype=np.float32)
            cids = np.asarray(data["contestant_ids"]).astype(str)
            paths = [str(p) for p in data["photo_paths"].tolist()]
            fmr = float(data["fmr_1pct"])
        print(
            f"Loaded cached AdaFace references from {npz_path} "
            f"({len(embs)} refs, 1% FMR cutoff={fmr:.4f})",
            flush=True,
        )
        return embs, cids, paths, fmr

    print(f"Building AdaFace reference cache from {photos_dir} ...", flush=True)
    encoder = OnnxFaceEncoder(adaface_onnx, spec="adaface", providers=providers)
    crops: list[np.ndarray] = []
    raw_cids: list[str] = []
    raw_paths: list[str] = []
    entries = list(brc.iter_contestant_photos(photos_dir))
    for i, (cid, path) in enumerate(entries, start=1):
        img = cv2.imread(str(path))
        if img is None:
            continue
        faces = det_app.get(img)
        if len(faces) != 1:
            continue
        face = faces[0]
        crops.append(
            align_face_crop(
                img,
                getattr(face, "kps", None),
                bbox_px=tuple(float(v) for v in face.bbox),
                input_size=112,
            )
        )
        raw_cids.append(cid)
        raw_paths.append(str(path))
        if i % 200 == 0:
            print(f"  detected {i}/{len(entries)} reference photos ({len(crops)} single-face)", flush=True)

    print(f"  embedding {len(crops)} single-face reference crops with AdaFace ...", flush=True)
    embs, _norms = encoder.encode_crops(crops, batch_size=batch_size)
    cids = np.asarray(raw_cids)
    curated = brc.curate_references(embs, cids)
    kept_embs = embs[curated]
    kept_cids = cids[curated]
    kept_paths = [p for p, keep in zip(raw_paths, curated.tolist()) if keep]
    impostor, genuine = band_cutoffs.score_distributions(kept_embs, kept_cids)
    fmr = band_cutoffs.cutoff_at(impostor, 0.01)

    cache_dir.mkdir(parents=True, exist_ok=True)
    np.savez(
        npz_path,
        embeddings=kept_embs,
        contestant_ids=kept_cids,
        photo_paths=np.asarray(kept_paths),
        fmr_1pct=np.asarray(fmr, dtype=np.float32),
    )
    print(
        f"Saved AdaFace cache: {len(kept_embs)} curated refs "
        f"(dropped {int((~curated).sum())} outliers), genuine_mean={genuine.mean():.4f}, "
        f"1% FMR cutoff={fmr:.4f}",
        flush=True,
    )
    return kept_embs, kept_cids, kept_paths, float(fmr)


def load_contestant_info(info_csv: Path) -> dict[str, dict[str, str]]:
    df = pd.read_csv(info_csv)
    info: dict[str, dict[str, str]] = {}
    for _, row in df.iterrows():
        cid = str(row["編號"])
        info[cid] = {"name": str(row["姓名"]), "nickname": str(row["暱稱"])}
    return info


def pick_frames_to_seek(
    meta: dict[str, Any],
    labelled_tracks: set[int],
    *,
    resize_width: int,
    sample_frames: int,
    seed: int,
) -> list[int]:
    """Select stratified candidate frame numbers containing unlabelled detections."""
    src_w = float(meta["video_info"]["width"])
    src_h = float(meta["video_info"]["height"])
    det_h = int(src_h * resize_width / src_w) if src_w > 0 else 1080
    det_w = resize_width

    by_bucket: dict[str, list[int]] = defaultdict(list)
    matched_frames: list[int] = []
    for frame in meta.get("frame_data") or []:
        fnum = int(frame["frame_number"])
        unm_buckets: set[str] = set()
        has_unlabelled_match = False
        for det in frame.get("detections") or []:
            tid = det.get("tracker_id")
            if isinstance(tid, int) and tid in labelled_tracks:
                continue
            bx = det["bbox"]
            min_side = min((bx[2] - bx[0]) * det_w, (bx[3] - bx[1]) * det_h)
            if det.get("contestant_id") is None:
                unm_buckets.add(size_bucket(min_side))
            else:
                has_unlabelled_match = True
        for b in unm_buckets:
            by_bucket[b].append(fnum)
        if has_unlabelled_match:
            matched_frames.append(fnum)

    rng = random.Random(seed)
    chosen: set[int] = set()
    per_bucket = max(1, sample_frames // 4)
    for b in SIZE_BUCKETS:
        pool = list(by_bucket.get(b, []))
        rng.shuffle(pool)
        chosen.update(pool[:per_bucket])
    rng.shuffle(matched_frames)
    chosen.update(matched_frames[: max(1, sample_frames - len(chosen))])
    if len(chosen) < sample_frames:
        all_unm = sorted({f for pool in by_bucket.values() for f in pool} - chosen)
        rng.shuffle(all_unm)
        chosen.update(all_unm[: sample_frames - len(chosen)])
    return sorted(chosen)[:sample_frames]


def render_html(
    cards: list[dict[str, Any]],
    *,
    adaface_threshold: float,
    buffalo_threshold: float,
    summary_stats: dict[str, Any],
) -> str:
    """Render a self-contained HTML contact sheet with interactive verdict buttons and tally."""
    card_blocks: list[str] = []
    for card in cards:
        cid = int(card["card_id"])
        cat = str(card["category"])
        cat_label = "AdaFace-only" if cat == "adaface_only" else "Disagreement"
        cat_cls = "badge-extra" if cat == "adaface_only" else "badge-disagree"
        ada_name = html.escape(
            f"#{card['adaface_id']} {card['adaface_nickname']} ({card['adaface_name']})"
        )
        buf_name = html.escape(
            f"#{card['buffalo_id']} {card['buffalo_nickname']} ({card['buffalo_name']})"
        )
        ref_img_html = (
            f'<img src="data:image/jpeg;base64,{card["adaface_ref_b64"]}" alt="AdaFace ref" />'
            if card.get("adaface_ref_b64")
            else '<div class="no-img">no ref</div>'
        )
        buf_ref_block = ""
        if cat == "disagreement" and card.get("buffalo_ref_b64"):
            buf_ref_block = (
                f'<div class="thumb"><img src="data:image/jpeg;base64,{card["buffalo_ref_b64"]}" '
                f'alt="Buffalo ref" /><span>buffalo_l ref</span></div>'
            )
        extra_btn = (
            f'<button type="button" data-verdict="buffalo_right" onclick="setVerdict({cid}, \'buffalo_right\')">Buffalo Right</button>'
            if cat == "disagreement"
            else ""
        )
        card_blocks.append(
            f"""
            <article class="card" data-id="{cid}" data-category="{cat}" data-bucket="{html.escape(card['size_bucket'])}">
              <header class="card-head">
                <span class="card-num">#{cid}</span>
                <span class="badge {cat_cls}">{cat_label}</span>
                <span class="badge badge-size">{html.escape(card['size_bucket'])} px</span>
                <span class="meta-line">Reel {html.escape(str(card['reel']))} · {html.escape(card['timecode'])} · {int(card['width_px'])}×{int(card['height_px'])} px · det {card['det_score']:.2f}</span>
              </header>
              <div class="thumbs">
                <div class="thumb">
                  <img src="data:image/jpeg;base64,{card['context_b64']}" alt="Context" />
                  <span>Context (target boxed)</span>
                </div>
                <div class="thumb">
                  <img src="data:image/jpeg;base64,{card['face_b64']}" alt="Face crop" />
                  <span>Face crop</span>
                </div>
                <div class="thumb">
                  {ref_img_html}
                  <span>AdaFace match</span>
                </div>
                {buf_ref_block}
              </div>
              <div class="scores">
                <div><strong>AdaFace:</strong> {ada_name} — cos <code>{card['adaface_score']:.3f}</code> (margin <code>{card['adaface_margin']:.3f}</code>, norm <code>{card['adaface_norm']:.1f}</code>)</div>
                <div><strong>buffalo_l:</strong> {buf_name} — cos <code>{card['buffalo_score']:.3f}</code></div>
              </div>
              <div class="actions">
                <button type="button" data-verdict="adaface_right" onclick="setVerdict({cid}, 'adaface_right')">AdaFace Right</button>
                {extra_btn}
                <button type="button" data-verdict="wrong_contestant" onclick="setVerdict({cid}, 'wrong_contestant')">Wrong Contestant</button>
                <button type="button" data-verdict="stranger" onclick="setVerdict({cid}, 'stranger')">Stranger</button>
                <button type="button" data-verdict="unsure" onclick="setVerdict({cid}, 'unsure')">Unsure</button>
              </div>
            </article>
            """
        )

    payload_json = json.dumps(
        [
            {k: v for k, v in c.items() if not k.endswith("_b64")}
            for c in cards
        ],
        ensure_ascii=False,
    )
    meta_line = html.escape(
        f"AdaFace 1% FMR cutoff: {adaface_threshold:.4f} | "
        f"buffalo_l cutoff: {buffalo_threshold:.4f} | "
        f"Cards: {summary_stats['extra_count']} AdaFace-only + {summary_stats['disagree_count']} disagreements"
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>AdaFace vs buffalo_l Spot-Check</title>
<style>
  :root {{
    color-scheme: light dark;
    --bg: #f6f7f9; --surface: #fff; --ink: #1a1d24; --muted: #5a6270; --border: #dce1ea;
    --ok: #1f7a4c; --bad: #b42318; --warn: #b54708; --info: #175cd3;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{ --bg: #111318; --surface: #1b1f27; --ink: #edf0f5; --muted: #98a2b3; --border: #2c3340; }}
  }}
  body {{ margin: 0; font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--ink); }}
  .bar {{ position: sticky; top: 0; z-index: 10; background: var(--surface); border-bottom: 1px solid var(--border); padding: 12px 20px; display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between; }}
  .bar h1 {{ margin: 0; font-size: 16px; }}
  .sub {{ font-size: 12px; color: var(--muted); }}
  .tally {{ font-size: 13px; font-variant-numeric: tabular-nums; display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }}
  .copy-btn {{ background: var(--info); color: #fff; border: 0; border-radius: 6px; padding: 6px 12px; font-size: 13px; cursor: pointer; }}
  main {{ max-width: 1180px; margin: 16px auto; padding: 0 16px 40px; display: grid; grid-template-columns: repeat(auto-fill, minmax(520px, 1fr)); gap: 14px; }}
  .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 12px; display: flex; flex-direction: column; gap: 10px; }}
  .card-head {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: 12px; }}
  .card-num {{ font-weight: 700; font-size: 14px; }}
  .meta-line {{ color: var(--muted); margin-left: auto; font-variant-numeric: tabular-nums; }}
  .badge {{ padding: 2px 7px; border-radius: 999px; font-weight: 600; font-size: 11px; }}
  .badge-extra {{ background: #e0f2fe; color: #075985; }}
  .badge-disagree {{ background: #fef3c7; color: #92400e; }}
  .badge-size {{ background: #e5e7eb; color: #374151; }}
  .thumbs {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .thumb {{ display: flex; flex-direction: column; align-items: center; gap: 4px; font-size: 11px; color: var(--muted); }}
  .thumb img {{ width: 128px; height: 128px; object-fit: cover; border-radius: 6px; border: 1px solid var(--border); background: #000; }}
  .thumb:first-child img {{ width: 168px; height: 128px; }}
  .no-img {{ width: 128px; height: 128px; border-radius: 6px; border: 1px dashed var(--border); display: grid; place-items: center; font-size: 11px; }}
  .scores {{ font-size: 12.5px; line-height: 1.5; }}
  code {{ font-family: ui-monospace, SFMono-Regular, monospace; font-size: 12px; }}
  .actions {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  .actions button {{ padding: 5px 10px; border-radius: 6px; border: 1px solid var(--border); background: transparent; color: var(--ink); font-size: 12px; cursor: pointer; }}
  .actions button.active[data-verdict="adaface_right"] {{ background: var(--ok); color: #fff; border-color: var(--ok); }}
  .actions button.active[data-verdict="buffalo_right"] {{ background: var(--info); color: #fff; border-color: var(--info); }}
  .actions button.active[data-verdict="wrong_contestant"] {{ background: var(--bad); color: #fff; border-color: var(--bad); }}
  .actions button.active[data-verdict="stranger"] {{ background: var(--warn); color: #fff; border-color: var(--warn); }}
  .actions button.active[data-verdict="unsure"] {{ background: #6b7280; color: #fff; border-color: #6b7280; }}
</style>
</head>
<body>
<div class="bar">
  <div>
    <h1>AdaFace vs buffalo_l — Manual Spot-Check</h1>
    <div class="sub">{meta_line}</div>
  </div>
  <div class="tally">
    <span id="summary">Judged: 0 / {len(cards)}</span>
    <button type="button" class="copy-btn" onclick="copyTally()">Copy Tally JSON</button>
  </div>
</div>
<main>
{''.join(card_blocks)}
</main>
<script>
const CARDS = {payload_json};
const verdicts = {{}};
try {{ Object.assign(verdicts, JSON.parse(localStorage.getItem('adaface_spotcheck_v1') || '{{}}')); }} catch (_e) {{}}

function save() {{
  try {{ localStorage.setItem('adaface_spotcheck_v1', JSON.stringify(verdicts)); }} catch (_e) {{}}
}}

function computeTally() {{
  const byBucket = {{}};
  const byCat = {{}};
  let judged = 0;
  for (const c of CARDS) {{
    const v = verdicts[c.card_id];
    if (!v) continue;
    judged++;
    byCat[c.category] = byCat[c.category] || {{}};
    byCat[c.category][v] = (byCat[c.category][v] || 0) + 1;
    if (c.category === 'adaface_only') {{
      byBucket[c.size_bucket] = byBucket[c.size_bucket] || {{ right: 0, wrong: 0, stranger: 0, unsure: 0 }};
      if (v === 'adaface_right') byBucket[c.size_bucket].right++;
      else if (v === 'wrong_contestant') byBucket[c.size_bucket].wrong++;
      else if (v === 'stranger') byBucket[c.size_bucket].stranger++;
      else byBucket[c.size_bucket].unsure++;
    }}
  }}
  return {{ judged, total: CARDS.length, by_category: byCat, adaface_only_by_bucket: byBucket, verdicts }};
}}

function refreshUI() {{
  for (const btn of document.querySelectorAll('.actions button')) {{
    const id = Number(btn.closest('.card').dataset.id);
    btn.classList.toggle('active', verdicts[id] === btn.dataset.verdict);
  }}
  const t = computeTally();
  const extra = t.by_category.adaface_only || {{}};
  const ok = extra.adaface_right || 0;
  const bad = (extra.wrong_contestant || 0) + (extra.stranger || 0);
  const prec = ok + bad > 0 ? `${{((ok / (ok + bad)) * 100).toFixed(0)}}%` : '—';
  const bParts = Object.entries(t.adaface_only_by_bucket).map(([b, s]) => {{
    const d = s.right + s.wrong + s.stranger;
    return `${{b}}: ${{s.right}}/${{d || 0}}`;
  }}).join(' · ');
  document.getElementById('summary').textContent =
    `Judged: ${{t.judged}}/${{t.total}} | AdaFace-only precision: ${{prec}} (${{ok}} ok, ${{bad}} err) ${{bParts ? '| ' + bParts : ''}}`;
}}

function setVerdict(id, v) {{
  if (verdicts[id] === v) delete verdicts[id];
  else verdicts[id] = v;
  save();
  refreshUI();
}}

async function copyTally() {{
  const text = JSON.stringify(computeTally(), null, 2);
  try {{
    await navigator.clipboard.writeText(text);
    const btn = document.querySelector('.copy-btn');
    btn.textContent = 'Copied!';
    setTimeout(() => btn.textContent = 'Copy Tally JSON', 1500);
  }} catch (_e) {{
    prompt('Copy Tally JSON:', text);
  }}
}}

refreshUI();
</script>
</body>
</html>
"""


def collect_candidates(
    args: argparse.Namespace,
    ada_embs: np.ndarray,
    ada_cids: np.ndarray,
    ada_paths: list[str],
    ada_threshold: float,
    buf_embs: np.ndarray,
    buf_cids: np.ndarray,
    info: dict[str, dict[str, str]],
    det_app: Any,
    encoder: OnnxFaceEncoder,
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    ref_thumb_cache: dict[str, str] = {}
    buf_path_by_cid: dict[str, str] = {}
    for cid, p in zip(ada_cids.tolist(), ada_paths):
        buf_path_by_cid.setdefault(str(cid), p)

    def _ref_b64(path_str: str) -> str:
        if path_str not in ref_thumb_cache:
            ref_thumb_cache[path_str] = make_ref_thumb(Path(path_str))
        return ref_thumb_cache[path_str]

    for reel_num in ("1", "2", "3", "4", "5"):
        v_matches = sorted(args.videos_dir.glob(f"{reel_num}-*.mp4"))
        m_matches = sorted(args.metadata_dir.glob(f"{reel_num}-*_metadata.json"))
        l_matches = sorted(args.labels_dir.glob(f"{reel_num}-*_labels.json"))
        if not v_matches or not m_matches:
            print(f"skipping reel {reel_num}: missing video or metadata", flush=True)
            continue
        video_path = v_matches[0]
        meta_path = m_matches[0]
        stem = meta_path.name.removesuffix("_metadata.json")
        emb_path = args.metadata_dir / f"{stem}_embeddings.npz"
        if not emb_path.is_file():
            print(f"skipping reel {reel_num}: missing {emb_path.name}", flush=True)
            continue

        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        with np.load(emb_path, allow_pickle=False) as eb:
            b_fnums = eb["frame_number"]
            b_didxs = eb["detection_index"]
            b_mat = np.asarray(eb["embeddings"], dtype=np.float32)
        buf_row = {
            (int(fn), int(di)): row for row, (fn, di) in enumerate(zip(b_fnums, b_didxs))
        }
        labelled_tracks: set[int] = set()
        if l_matches:
            ldoc = json.loads(l_matches[0].read_text(encoding="utf-8"))
            labelled_tracks = {
                int(e["tracker_id"])
                for e in ldoc.get("labels") or []
                if isinstance(e.get("tracker_id"), int) and int(e["tracker_id"]) >= 0
            }

        target_frames = pick_frames_to_seek(
            meta,
            labelled_tracks,
            resize_width=args.resize_width,
            sample_frames=args.sample_frames_per_reel,
            seed=args.seed + int(reel_num),
        )
        frame_map = {int(f["frame_number"]): f for f in meta.get("frame_data") or []}
        print(f"Reel {reel_num}: seeking {len(target_frames)} stratified frames ...", flush=True)

        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            print(f"WARNING: cannot open {video_path}", flush=True)
            continue
        vid_fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        frame_interval = max(1, int(vid_fps / args.fps))

        crops_to_encode: list[np.ndarray] = []
        pending_items: list[dict[str, Any]] = []

        for fnum in target_frames:
            frame_entry = frame_map.get(fnum)
            if not frame_entry:
                continue
            cap.set(cv2.CAP_PROP_POS_FRAMES, fnum * frame_interval)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            if frame.shape[1] != args.resize_width:
                new_h = int(frame.shape[0] * args.resize_width / frame.shape[1])
                frame = cv2.resize(frame, (args.resize_width, new_h))
            fh, fw = frame.shape[:2]
            faces = det_app.get(frame)
            if not faces:
                continue

            used: set[int] = set()
            for det_idx, mdet in enumerate(frame_entry.get("detections") or []):
                tid = mdet.get("tracker_id")
                if isinstance(tid, int) and tid in labelled_tracks:
                    continue
                mbox = mdet["bbox"]
                best_i = -1
                best_iou = 0.0
                for i, face in enumerate(faces):
                    if i in used:
                        continue
                    x1, y1, x2, y2 = face.bbox.astype(float)
                    fbox = (
                        min(max(x1 / fw, 0.0), 1.0),
                        min(max(y1 / fh, 0.0), 1.0),
                        min(max(x2 / fw, 0.0), 1.0),
                        min(max(y2 / fh, 0.0), 1.0),
                    )
                    score = rescore_run.iou(mbox, list(fbox))
                    if score > best_iou:
                        best_iou = score
                        best_i = i
                if best_i < 0 or best_iou < MIN_IOU:
                    continue
                used.add(best_i)
                face = faces[best_i]
                row = buf_row.get((fnum, det_idx))
                if row is None:
                    continue

                b_sims = b_mat[row] @ buf_embs.T
                b_cid, b_score, _b_idx, _b_s2 = top_two_match(b_sims, buf_cids)
                b_matched = b_score > args.buffalo_threshold

                crops_to_encode.append(
                    align_face_crop(
                        frame,
                        getattr(face, "kps", None),
                        bbox_px=tuple(float(v) for v in face.bbox),
                        input_size=112,
                    )
                )
                w_px = (mbox[2] - mbox[0]) * fw
                h_px = (mbox[3] - mbox[1]) * fh
                pending_items.append(
                    {
                        "reel": reel_num,
                        "frame_number": fnum,
                        "det_index": det_idx,
                        "tracker_id": tid,
                        "timestamp": float(frame_entry.get("timestamp", 0.0)),
                        "timecode": format_timestamp(float(frame_entry.get("timestamp", 0.0))),
                        "det_score": float(mdet.get("det_score", 0.0)),
                        "bbox": mbox,
                        "width_px": w_px,
                        "height_px": h_px,
                        "min_side_px": min(w_px, h_px),
                        "size_bucket": size_bucket(min(w_px, h_px)),
                        "buffalo_id": b_cid,
                        "buffalo_score": round(b_score, 4),
                        "buffalo_matched": b_matched,
                        "frame_ref": frame,
                    }
                )
        cap.release()

        if not crops_to_encode:
            continue
        a_embs, a_norms = encoder.encode_crops(crops_to_encode, batch_size=args.batch_size)
        a_sim_mat = a_embs @ ada_embs.T

        reel_extra = 0
        reel_dis = 0
        for idx, item in enumerate(pending_items):
            a_cid, a_score, a_ref_idx, a_s2 = top_two_match(a_sim_mat[idx], ada_cids)
            a_matched = a_score > ada_threshold
            category: str | None = None
            if (not item["buffalo_matched"]) and a_matched:
                category = "adaface_only"
                reel_extra += 1
            elif item["buffalo_matched"] and a_matched and item["buffalo_id"] != a_cid:
                category = "disagreement"
                reel_dis += 1
            if category is None:
                continue

            frame_img = item.pop("frame_ref")
            a_info = info.get(a_cid, {"name": "?", "nickname": "?"})
            b_info = info.get(item["buffalo_id"], {"name": "?", "nickname": "?"})
            candidates.append(
                {
                    **item,
                    "category": category,
                    "adaface_id": a_cid,
                    "adaface_name": a_info["name"],
                    "adaface_nickname": a_info["nickname"],
                    "adaface_score": round(a_score, 4),
                    "adaface_margin": round(a_score - a_s2, 4),
                    "adaface_norm": round(float(a_norms[idx]), 2),
                    "buffalo_name": b_info["name"],
                    "buffalo_nickname": b_info["nickname"],
                    "context_b64": encode_jpeg_b64(make_context_crop(frame_img, item["bbox"])),
                    "face_b64": encode_jpeg_b64(make_tight_crop(frame_img, item["bbox"])),
                    "adaface_ref_b64": _ref_b64(ada_paths[a_ref_idx]),
                    "buffalo_ref_b64": (
                        _ref_b64(buf_path_by_cid[item["buffalo_id"]])
                        if category == "disagreement" and item["buffalo_id"] in buf_path_by_cid
                        else ""
                    ),
                }
            )
        print(
            f"  Reel {reel_num}: {len(pending_items)} unlabelled faces checked -> "
            f"{reel_extra} adaface_only, {reel_dis} disagreements",
            flush=True,
        )
    return candidates


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--videos-dir", type=Path, required=True)
    ap.add_argument("--metadata-dir", type=Path, required=True)
    ap.add_argument("--labels-dir", type=Path, required=True)
    ap.add_argument("--photos", type=Path, required=True)
    ap.add_argument("--info-csv", type=Path, required=True)
    ap.add_argument("--buffalo-refs", type=Path, required=True)
    ap.add_argument("--adaface-onnx", type=Path, required=True)
    ap.add_argument("--ref-cache", type=Path, required=True)
    ap.add_argument("--out-html", type=Path, required=True)
    ap.add_argument("--buffalo-threshold", type=float, default=DEFAULT_BUFFALO_THRESHOLD)
    ap.add_argument("--n-extra", type=int, default=30)
    ap.add_argument("--n-disagree", type=int, default=10)
    ap.add_argument("--sample-frames-per-reel", type=int, default=50)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--fps", type=int, default=6)
    ap.add_argument("--resize-width", type=int, default=1920)
    args = ap.parse_args()

    providers = os.environ.get("INSIGHTFACE_PROVIDERS", "CPUExecutionProvider").split(",")
    det_app = create_face_app(providers, allowed_modules=["detection"])
    ada_embs, ada_cids, ada_paths, ada_threshold = load_or_build_adaface_cache(
        args.ref_cache,
        args.photos,
        args.adaface_onnx,
        det_app,
        providers,
        batch_size=args.batch_size,
    )
    with np.load(args.buffalo_refs, allow_pickle=False) as bdata:
        buf_embs = np.asarray(bdata["embeddings"], dtype=np.float32)
        buf_cids = np.asarray(bdata["contestant_ids"]).astype(str)
    info = load_contestant_info(args.info_csv)
    encoder = OnnxFaceEncoder(args.adaface_onnx, spec="adaface", providers=providers)

    candidates = collect_candidates(
        args,
        ada_embs,
        ada_cids,
        ada_paths,
        ada_threshold,
        buf_embs,
        buf_cids,
        info,
        det_app,
        encoder,
    )
    cards = select_spotcheck_cards(
        candidates,
        n_extra=args.n_extra,
        n_disagree=args.n_disagree,
        seed=args.seed,
    )

    extras = [c for c in cards if c["category"] == "adaface_only"]
    disagrees = [c for c in cards if c["category"] == "disagreement"]
    summary = {
        "adaface_fmr_1pct_threshold": round(ada_threshold, 4),
        "buffalo_threshold": args.buffalo_threshold,
        "total_candidates": len(candidates),
        "extra_count": len(extras),
        "disagree_count": len(disagrees),
        "extra_by_bucket": dict(sorted(Counter(c["size_bucket"] for c in extras).items())),
        "extra_by_reel": dict(sorted(Counter(c["reel"] for c in extras).items())),
        "disagree_by_reel": dict(sorted(Counter(c["reel"] for c in disagrees).items())),
        "extra_median_adaface_score": (
            round(statistics.median(c["adaface_score"] for c in extras), 4) if extras else None
        ),
        "extra_median_buffalo_score": (
            round(statistics.median(c["buffalo_score"] for c in extras), 4) if extras else None
        ),
        "cards": [{k: v for k, v in c.items() if not k.endswith("_b64")} for c in cards],
    }

    args.out_html.parent.mkdir(parents=True, exist_ok=True)
    args.out_html.write_text(
        render_html(
            cards,
            adaface_threshold=ada_threshold,
            buffalo_threshold=args.buffalo_threshold,
            summary_stats=summary,
        ),
        encoding="utf-8",
    )
    out_json = args.out_html.with_suffix(".json")
    out_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"\nWrote HTML: {args.out_html} ({args.out_html.stat().st_size / 1e3:.1f} KB)")
    print(f"Wrote JSON: {out_json}")
    print(f"AdaFace-only cards: {summary['extra_count']} (buckets={summary['extra_by_bucket']}, reels={summary['extra_by_reel']})")
    print(f"Disagreement cards: {summary['disagree_count']} (reels={summary['disagree_by_reel']})")
    print(
        f"AdaFace-only median cosine: adaface={summary['extra_median_adaface_score']} "
        f"vs buffalo_l={summary['extra_median_buffalo_score']}"
    )


if __name__ == "__main__":
    main()
