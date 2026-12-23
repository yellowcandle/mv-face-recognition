"""Unit tests for pose/quality diagnostic bucketing and scoring helpers."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import diagnose_pose  # noqa: E402


def test_blur_score_distinguishes_sharp_from_flat() -> None:
    flat = np.full((64, 64, 3), 128, dtype=np.uint8)
    checker = np.zeros((64, 64, 3), dtype=np.uint8)
    checker[::2, ::2] = 255
    checker[1::2, 1::2] = 255

    flat_score = diagnose_pose.compute_blur_score(flat, (0, 0, 64, 64))
    sharp_score = diagnose_pose.compute_blur_score(checker, (0, 0, 64, 64))
    assert flat_score == 0.0
    assert sharp_score > 1000.0


def test_classify_outcome_covers_all_label_cases() -> None:
    labels = {
        1: {"verdict": "contestant", "contestant_id": "10"},
        2: {"verdict": "not_a_contestant"},
    }
    assert diagnose_pose.classify_outcome({"tracker_id": 1, "contestant_id": "10"}, labels) == "right"
    assert diagnose_pose.classify_outcome({"tracker_id": 1, "contestant_id": "11"}, labels) == "misnamed"
    assert diagnose_pose.classify_outcome({"tracker_id": 1, "contestant_id": None}, labels) == "missed"
    assert diagnose_pose.classify_outcome({"tracker_id": 2, "contestant_id": None}, labels) == "stranger_rejected"
    assert diagnose_pose.classify_outcome({"tracker_id": 2, "contestant_id": "10"}, labels) == "stranger_impostor"
    assert diagnose_pose.classify_outcome({"tracker_id": -1, "contestant_id": "10"}, labels) == "unlabelled"


def test_build_report_buckets_yaw_size_blur_and_norm() -> None:
    records = [
        {"matched": True, "outcome": "right", "abs_yaw": 5.0, "min_side_px": 180.0, "blur_score": 400.0, "embedding_norm": 28.0},
        {"matched": True, "outcome": "right", "abs_yaw": 20.0, "min_side_px": 100.0, "blur_score": 200.0, "embedding_norm": 24.0},
        {"matched": False, "outcome": "missed", "abs_yaw": 35.0, "min_side_px": 55.0, "blur_score": 80.0, "embedding_norm": 18.0},
        {"matched": False, "outcome": "misnamed", "abs_yaw": 60.0, "min_side_px": 28.0, "blur_score": 20.0, "embedding_norm": 12.0},
    ]
    report = diagnose_pose.build_report(records, {"video_info": {"filename": "reel.mp4"}})
    assert report["detections_analysed"] == 4
    by_yaw = {r["bucket"]: r for r in report["by_yaw"]}
    assert by_yaw["0-15"]["match_rate"] == 1.0
    assert by_yaw["45+"]["match_rate"] == 0.0
    assert by_yaw["45+"]["misnamed"] == 1
    by_size = {r["bucket"]: r for r in report["by_size"]}
    assert by_size["<40"]["total"] == 1
    assert by_size["160+"]["total"] == 1
    assert report["blur_quartiles"] is not None
    assert report["embedding_norm_quartiles"] is not None
