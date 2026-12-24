"""Unit tests for the AdaFace vs buffalo_l spot-check contact-sheet helpers."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import spotcheck_adaface as sc  # noqa: E402


def test_context_and_tight_crops_clamp_at_frame_edges() -> None:
    frame = np.full((100, 160, 3), 120, dtype=np.uint8)
    edge_box = [0.0, 0.0, 0.1, 0.15]
    ctx = sc.make_context_crop(frame, edge_box, expand=3.0, out_size=120)
    tight = sc.make_tight_crop(frame, edge_box, pad=0.2, out_size=64)
    assert ctx.shape == (120, 120, 3)
    assert tight.shape == (64, 64, 3)


def test_select_spotcheck_cards_dedups_tracks_and_stratifies() -> None:
    cands = []
    for bucket in ("<40", "40-80", "80+"):
        for t in range(5):
            # Duplicate frame for track t — keep only the higher-scoring one.
            for frame, score in ((1, 0.45), (2, 0.55)):
                cands.append(
                    {
                        "category": "adaface_only",
                        "reel": "1",
                        "tracker_id": hash((bucket, t)) % 10000,
                        "frame_number": frame,
                        "det_index": 0,
                        "size_bucket": bucket,
                        "adaface_score": score,
                    }
                )
    for t in range(4):
        cands.append(
            {
                "category": "disagreement",
                "reel": "2",
                "tracker_id": 50000 + t,
                "frame_number": t,
                "det_index": 0,
                "size_bucket": "80+",
                "adaface_score": 0.6 + t * 0.01,
            }
        )

    cards = sc.select_spotcheck_cards(cands, n_extra=9, n_disagree=2, seed=7)
    extras = [c for c in cards if c["category"] == "adaface_only"]
    dis = [c for c in cards if c["category"] == "disagreement"]
    assert len(extras) == 9
    assert len(dis) == 2
    assert all(c["adaface_score"] == 0.55 for c in extras)
    assert {c["size_bucket"] for c in extras} == {"<40", "40-80", "80+"}
    assert sum(1 for c in extras if c["size_bucket"] == "<40") == 3


def test_render_html_embeds_cards_and_copy_button() -> None:
    card = {
        "card_id": 1,
        "category": "adaface_only",
        "reel": "4",
        "timecode": "01:12.5",
        "width_px": 50,
        "height_px": 64,
        "size_bucket": "40-80",
        "det_score": 0.88,
        "adaface_id": "1",
        "adaface_name": "蘇雅琳",
        "adaface_nickname": "Ivy So",
        "adaface_score": 0.451,
        "adaface_margin": 0.082,
        "adaface_norm": 21.3,
        "buffalo_id": "2",
        "buffalo_name": "黃雅慧",
        "buffalo_nickname": "咖喱",
        "buffalo_score": 0.362,
        "context_b64": "AA==",
        "face_b64": "AA==",
        "adaface_ref_b64": "AA==",
        "buffalo_ref_b64": "",
    }
    doc = sc.render_html(
        [card],
        adaface_threshold=0.4098,
        buffalo_threshold=0.412,
        summary_stats={"extra_count": 1, "disagree_count": 0},
    )
    assert "AdaFace vs buffalo_l" in doc
    assert "Copy Tally JSON" in doc
    assert "Ivy So" in doc
    assert "data:image/jpeg;base64,AA==" in doc
