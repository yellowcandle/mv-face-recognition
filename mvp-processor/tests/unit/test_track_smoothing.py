"""Track smoothing fills only clear, multi-frame track identities."""

from __future__ import annotations

import numpy as np
import importlib.util
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "track_smoothing",
    Path(__file__).resolve().parents[2] / "src" / "track_smoothing.py",
)
assert _SPEC is not None and _SPEC.loader is not None
module = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(module)


def detection(tracker_id: int, contestant_id=None, score=None) -> dict:
    return {
        "tracker_id": tracker_id,
        "contestant_id": contestant_id,
        "contestant_name": "Name" if contestant_id else None,
        "contestant_nickname": "Nick" if contestant_id else None,
        "match_score": score,
    }


def frames(*detections: dict) -> list[dict]:
    return [{"detections": [d]} for d in detections]


def test_fills_an_unmatched_frame_from_a_clear_track() -> None:
    data = frames(
        detection(3, "33", 0.5),
        detection(3, "33", 0.7),
        detection(3),
    )

    stats = module.smooth_track_identities(data)

    filled = data[2]["detections"][0]
    assert filled["contestant_id"] == "33"
    assert filled["match_source"] == "track"
    assert filled["match_score"] == 0.6
    assert stats["filled"] == 1
    assert data[2]["recognitions_count"] == 1


def test_does_not_overwrite_frame_level_matches() -> None:
    data = frames(detection(4, "1", 0.5), detection(4, "2", 0.6), detection(4))

    module.smooth_track_identities(data, dominance=0.5)

    assert data[0]["detections"][0]["contestant_id"] == "1"
    assert data[2]["detections"][0]["contestant_id"] == "1"


def test_requires_two_accepted_frames_and_a_majority() -> None:
    single = frames(detection(1, "33", 0.5), detection(1))
    module.smooth_track_identities(single)
    assert single[1]["detections"][0]["contestant_id"] is None

    split = frames(
        detection(2, "1", 0.5),
        detection(2, "2", 0.5),
        detection(2, "3", 0.5),
        detection(2),
    )
    module.smooth_track_identities(split)
    assert split[3]["detections"][0]["contestant_id"] is None


def test_untracked_detections_are_ignored() -> None:
    data = frames(detection(-1), detection(-1))

    stats = module.smooth_track_identities(data)

    assert stats["filled"] == 0
    assert all(d["detections"][0]["contestant_id"] is None for d in data)


def _norm(vec: list[float]) -> np.ndarray:
    arr = np.asarray(vec, dtype=np.float32)
    return arr / np.linalg.norm(arr)


def test_pool_track_embeddings_recovers_weak_track() -> None:
    # Two frames point symmetrically on opposite sides of [1, 0]; neither clears 0.85 alone,
    # while their pooled average equals [1, 0] exactly (cosine 1.0).
    e0 = _norm([0.8, 0.6, 0.0])
    e1 = _norm([0.8, -0.6, 0.0])
    data = [
        {"frame_number": 0, "detections": [{**detection(5), "det_score": 0.9, "bbox": [0.1, 0.1, 0.3, 0.3]}]},
        {"frame_number": 1, "detections": [{**detection(5), "det_score": 0.9, "bbox": [0.1, 0.1, 0.3, 0.3]}]},
    ]
    embeddings = {
        "frame_number": np.array([0, 1]),
        "detection_index": np.array([0, 0]),
        "embeddings": np.stack([e0, e1]),
    }
    refs = np.stack([_norm([1.0, 0.0, 0.0]), _norm([0.0, 0.0, 1.0])])
    stats = module.pool_track_embeddings(
        data,
        embeddings,
        refs,
        np.array(["7", "9"]),
        pool_threshold=0.85,
        min_frames=2,
        contestant_info={"7": {"name": "Seven", "nickname": "S7"}},
    )
    assert stats["filled"] == 2
    assert stats["tracks_pooled"] == 1
    for frame in data:
        d = frame["detections"][0]
        assert d["contestant_id"] == "7"
        assert d["match_source"] == "track"
        assert d["contestant_nickname"] == "S7"
        assert d["match_score"] > 0.99
        assert frame["recognitions_count"] == 1


def test_pool_track_embeddings_quality_weight_downweights_extreme_pose() -> None:
    e_frontal = _norm([1.0, 0.0, 0.0])
    e_profile = _norm([0.0, 1.0, 0.0])
    data = [
        {"frame_number": 0, "detections": [{**detection(2), "det_score": 0.9, "bbox": [0.1, 0.1, 0.3, 0.3]}]},
        {"frame_number": 1, "detections": [{**detection(2), "det_score": 0.9, "bbox": [0.1, 0.1, 0.3, 0.3]}]},
    ]
    embeddings = {
        "frame_number": np.array([0, 1]),
        "detection_index": np.array([0, 0]),
        "embeddings": np.stack([e_frontal, e_profile]),
        "embedding_norm": np.array([25.0, 10.0], dtype=np.float32),
        "pose": np.array([[0.0, 5.0, 0.0], [0.0, 75.0, 0.0]], dtype=np.float32),
    }
    refs = np.stack([_norm([1.0, 0.0, 0.0]), _norm([0.0, 1.0, 0.0])])
    stats = module.pool_track_embeddings(
        data,
        embeddings,
        refs,
        np.array(["1", "2"]),
        pool_threshold=0.7,
        weight_mode="quality",
    )
    assert stats["filled"] == 2
    assert data[0]["detections"][0]["contestant_id"] == "1"


def test_pool_track_embeddings_rejects_ambiguous_margin() -> None:
    e = _norm([1.0, 1.0, 0.0])
    data = [
        {"frame_number": 0, "detections": [{**detection(4), "det_score": 0.9}]},
        {"frame_number": 1, "detections": [{**detection(4), "det_score": 0.9}]},
    ]
    embeddings = {
        "frame_number": np.array([0, 1]),
        "detection_index": np.array([0, 0]),
        "embeddings": np.stack([e, e]),
    }
    refs = np.stack([_norm([1.0, 0.99, 0.0]), _norm([0.99, 1.0, 0.0])])
    stats = module.pool_track_embeddings(
        data,
        embeddings,
        refs,
        np.array(["1", "2"]),
        pool_threshold=0.5,
        min_margin=0.05,
    )
    assert stats["filled"] == 0
    assert data[0]["detections"][0]["contestant_id"] is None


def test_pool_track_embeddings_reconcile_outliers_flag() -> None:
    e_good = _norm([1.0, 0.0, 0.0])
    data = [
        {"frame_number": 0, "detections": [{**detection(9, "1", 0.9), "det_score": 0.9}]},
        {"frame_number": 1, "detections": [{**detection(9, "2", 0.42), "det_score": 0.9}]},
    ]
    embeddings = {
        "frame_number": np.array([0, 1]),
        "detection_index": np.array([0, 0]),
        "embeddings": np.stack([e_good, e_good]),
    }
    refs = np.stack([_norm([1.0, 0.0, 0.0]), _norm([0.0, 1.0, 0.0])])

    no_rec = module.pool_track_embeddings(
        data, embeddings, refs, np.array(["1", "2"]), pool_threshold=0.8, reconcile_outliers=False
    )
    assert no_rec["reconciled"] == 0
    assert data[1]["detections"][0]["contestant_id"] == "2"

    with_rec = module.pool_track_embeddings(
        data, embeddings, refs, np.array(["1", "2"]), pool_threshold=0.8, reconcile_outliers=True
    )
    assert with_rec["reconciled"] == 1
    assert data[1]["detections"][0]["contestant_id"] == "1"
    assert data[1]["detections"][0]["match_source"] == "track"
