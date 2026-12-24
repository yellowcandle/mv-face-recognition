"""
Unit tests for InsightFace-based face detection pipeline.
All InsightFace model calls are mocked so tests run without the 300MB model.
"""

import sys
import json
import pytest
import numpy as np
from unittest.mock import ANY, patch, MagicMock

sys.path.insert(0, "mvp-processor")

from src.face_detector import (
    FaceDetector,
    FaceRecognizer,
    ContestantDatabase,
    FaceDetection,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class MockFace:
    """Mimics an InsightFace face object returned by app.get()."""

    def __init__(self, bbox, det_score, normed_embedding):
        self.bbox = np.array(bbox, dtype=np.float32)  # [x1, y1, x2, y2]
        self.det_score = det_score
        self.normed_embedding = normed_embedding  # 512-dim, L2-normalized


def _normalized_vec(dim=512, seed=None):
    """Return a random L2-normalized vector."""
    rng = np.random.RandomState(seed)
    vec = rng.randn(dim).astype(np.float32)
    return vec / np.linalg.norm(vec)


def _similar_vec(base, noise_scale=0.02, seed=None):
    """Return a vector close to *base* (small cosine distance)."""
    rng = np.random.RandomState(seed)
    noisy = base + rng.randn(*base.shape).astype(np.float32) * noise_scale
    return noisy / np.linalg.norm(noisy)


def _write_reference_cache(
    photo_dir, contestant_ids, embeddings, reference_count=None, recognizer=None
):
    """Write a synthetic reference_embeddings.npz + reference_manifest.json pair.

    *reference_count* defaults to the true row count; pass a different value to fake a
    stale manifest.
    """
    photo_dir.mkdir(parents=True, exist_ok=True)
    embeddings = np.asarray(embeddings, dtype=np.float32)
    n = len(contestant_ids)
    np.savez(
        photo_dir / "reference_embeddings.npz",
        embeddings=embeddings,
        contestant_ids=np.array(contestant_ids, dtype="U8"),
        photo_paths=np.array([f"contestant_{c}/photo_{i}.jpg" for i, c in enumerate(contestant_ids)]),
        n_faces=np.ones(n, dtype=np.int32),
        det_scores=np.full(n, 0.9, dtype=np.float32),
    )
    manifest = {
        "generated_at": "2026-09-08T00:00:00+00:00",
        "photo_count": n,
        "reference_count": len(embeddings) if reference_count is None else reference_count,
        "contestant_count": len(set(contestant_ids)),
        "photo_list_sha256": "0" * 64,
        "dropped": {},
        "references_per_contestant": {c: contestant_ids.count(c) for c in set(contestant_ids)},
    }
    if recognizer is not None:
        manifest["recognizer"] = recognizer
    (photo_dir / "reference_manifest.json").write_text(json.dumps(manifest))


def _cache_config(sample_config, photo_dir, tmp_path):
    """sample_config with contestants.photo_dir pointed at a synthetic cache directory."""
    config = dict(sample_config)
    config["contestants"] = {
        "photo_dir": str(photo_dir),
        "embeddings_cache": str(tmp_path / "cache.pkl"),
        "info_csv": str(tmp_path / "info.csv"),
    }
    return config


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_config():
    return {
        "face_detection": {
            "model": "insightface",
            "min_face_size": 20,
        },
        "face_recognition": {
            # A cosine, not a distance: 0.6 is the old tolerance 0.4 read the other way up.
            "acceptance_threshold": 0.6,
        },
        "contestants": {
            "photo_dir": "/tmp/test_contestants",
            "embeddings_cache": "/tmp/test_cache.pkl",
            "info_csv": "/tmp/test_info.csv",
        },
    }


@pytest.fixture
def mock_app():
    """A mock InsightFace FaceAnalysis instance."""
    app = MagicMock()
    app.get.return_value = []
    return app


@pytest.fixture
def base_embedding():
    """A deterministic 512-dim normalized vector used as a reference."""
    return _normalized_vec(seed=42)


# ---------------------------------------------------------------------------
# ① – ③  Singleton tests
# ---------------------------------------------------------------------------

@pytest.mark.unit
class TestSingleton:

    def test_singleton_returns_same_instance(self):
        """① _get_insightface_app() returns the same object on repeated calls."""
        import src.face_detector as fd

        fake_app = MagicMock()
        mock_fa = MagicMock(return_value=fake_app)

        # Reset singleton
        fd._insightface_app = None

        with patch.dict("sys.modules", {"insightface": MagicMock(), "insightface.app": MagicMock()}):
            with patch("src.face_detector.FaceAnalysis", mock_fa, create=True):
                # Patch the import inside the function
                with patch("builtins.__import__", side_effect=lambda name, *a, **kw: (
                    type("mod", (), {"FaceAnalysis": mock_fa})() if name == "insightface.app" else __builtins__.__import__(name, *a, **kw)
                )):
                    # Simpler approach: directly set the singleton and verify
                    fd._insightface_app = fake_app
                    first = fd._get_insightface_app()
                    second = fd._get_insightface_app()
                    assert first is second
                    # Cleanup
                    fd._insightface_app = None

    def test_singleton_handles_provider_fallback(self):
        """② FaceAnalysis is called with CoreML+CPU providers."""
        import src.face_detector as fd

        fd._insightface_app = None
        mock_fa_cls = MagicMock()
        mock_fa_instance = MagicMock()
        mock_fa_cls.return_value = mock_fa_instance

        mock_module = MagicMock()
        mock_module.FaceAnalysis = mock_fa_cls

        with patch.dict("sys.modules", {"insightface": MagicMock(), "insightface.app": mock_module}):
            fd._get_insightface_app()

            mock_fa_cls.assert_called_once_with(
                name="buffalo_l",
                providers=["CoreMLExecutionProvider", "CPUExecutionProvider"],
                allowed_modules=["detection", "recognition"],
                sess_options=ANY,
            )
        # Cleanup
        fd._insightface_app = None

    def test_singleton_initializes_with_correct_params(self):
        """③ prepare() is called with ctx_id=0 and det_size=(640, 640)."""
        import src.face_detector as fd

        fd._insightface_app = None
        mock_fa_cls = MagicMock()
        mock_fa_instance = MagicMock()
        mock_fa_cls.return_value = mock_fa_instance

        mock_module = MagicMock()
        mock_module.FaceAnalysis = mock_fa_cls

        with patch.dict("sys.modules", {"insightface": MagicMock(), "insightface.app": mock_module}):
            fd._get_insightface_app()

            mock_fa_instance.prepare.assert_called_once_with(
                ctx_id=0, det_size=(640, 640)
            )
        # Cleanup
        fd._insightface_app = None


# ---------------------------------------------------------------------------
# ④ – ⑦  FaceDetector tests
# ---------------------------------------------------------------------------

@pytest.mark.unit
class TestFaceDetector:

    def test_detect_faces_returns_512dim_encoding(self, sample_config, mock_app, base_embedding):
        """④ FaceDetection.encoding has shape (512,)."""
        face = MockFace(bbox=[100, 50, 200, 180], det_score=0.9, normed_embedding=base_embedding)
        mock_app.get.return_value = [face]

        with patch("src.face_detector._get_insightface_app", return_value=mock_app):
            detector = FaceDetector(sample_config)
            frame = np.zeros((480, 640, 3), dtype=np.uint8)
            detections = detector.detect_faces(frame, timestamp=1.0, frame_number=30)

        assert len(detections) == 1
        assert detections[0].encoding.shape == (512,)

    def test_detect_faces_bbox_is_frame_fractions(self, sample_config, mock_app, base_embedding):
        """⑤ InsightFace [x1,y1,x2,y2] in pixels becomes frame fractions, same order."""
        x1, y1, x2, y2 = 100, 50, 200, 180
        face = MockFace(bbox=[x1, y1, x2, y2], det_score=0.9, normed_embedding=base_embedding)
        mock_app.get.return_value = [face]

        with patch("src.face_detector._get_insightface_app", return_value=mock_app):
            detector = FaceDetector(sample_config)
            frame = np.zeros((480, 640, 3), dtype=np.uint8)  # height 480, width 640
            detections = detector.detect_faces(frame, timestamp=0.0, frame_number=0)

        assert detections[0].bbox == pytest.approx((x1 / 640, y1 / 480, x2 / 640, y2 / 480))
        # ...and a fraction is a fraction: the same box against a differently sized frame is
        # what makes it correct against the 1080p and 720p renditions too.
        assert all(0.0 <= v <= 1.0 for v in detections[0].bbox)

    def test_detect_faces_min_size_filter(self, sample_config, mock_app, base_embedding):
        """⑥ Faces smaller than min_face_size are filtered out."""
        # 10x10 face, min_face_size is 20
        tiny_face = MockFace(bbox=[50, 50, 60, 60], det_score=0.95, normed_embedding=base_embedding)
        mock_app.get.return_value = [tiny_face]

        with patch("src.face_detector._get_insightface_app", return_value=mock_app):
            detector = FaceDetector(sample_config)
            frame = np.zeros((480, 640, 3), dtype=np.uint8)
            detections = detector.detect_faces(frame, timestamp=0.0, frame_number=0)

        assert len(detections) == 0

    def test_detect_faces_uses_real_det_score(self, sample_config, mock_app, base_embedding):
        """⑦ FaceDetection.det_score equals the InsightFace det_score."""
        face = MockFace(bbox=[100, 50, 200, 180], det_score=0.85, normed_embedding=base_embedding)
        mock_app.get.return_value = [face]

        with patch("src.face_detector._get_insightface_app", return_value=mock_app):
            detector = FaceDetector(sample_config)
            frame = np.zeros((480, 640, 3), dtype=np.uint8)
            detections = detector.detect_faces(frame, timestamp=0.0, frame_number=0)

        assert detections[0].det_score == pytest.approx(0.85)


# ---------------------------------------------------------------------------
# ⑧ – ⑩  FaceRecognizer tests
# ---------------------------------------------------------------------------

@pytest.mark.unit
class TestFaceRecognizer:

    def _make_db(self, sample_config, encodings_dict, info_dict=None):
        """Build a ContestantDatabase with a preset reference set.

        *encodings_dict* maps contestant_id -> (K, 512) reference block. Flattening goes
        through the real flatten_references() so the flat lists the recognizer reads are
        built exactly as production builds them.
        """
        db = ContestantDatabase(sample_config)
        db.face_encodings = {cid: np.atleast_2d(v) for cid, v in encodings_dict.items()}
        db.contestant_names = list(db.face_encodings)
        db.flatten_references()
        if info_dict:
            db.contestants_info = info_dict
        return db

    def test_recognize_known_face(self, sample_config, base_embedding):
        """⑧ A detection close to a known encoding is matched."""
        known = {"1": base_embedding}
        info = {"1": {"name": "Alice", "nickname": "A", "age": "20"}}
        db = self._make_db(sample_config, known, info)

        recognizer = FaceRecognizer(sample_config, db)

        similar = _similar_vec(base_embedding, noise_scale=0.01, seed=99)
        det = FaceDetection(
            bbox=(0.078, 0.104, 0.312, 0.375),
            encoding=similar,
            timestamp=1.0,
            frame_number=30,
            det_score=0.9,
        )

        results = recognizer.recognize_faces([det])
        assert len(results) == 1
        assert results[0].contestant_id == "1"
        assert results[0].contestant_name == "Alice"

    def test_reject_unknown_face(self, sample_config, base_embedding):
        """⑨ A detection far from all known encodings returns no recognition."""
        known = {"1": base_embedding}
        db = self._make_db(sample_config, known)

        recognizer = FaceRecognizer(sample_config, db)

        distant = _normalized_vec(seed=999)  # independent random vector
        det = FaceDetection(
            bbox=(0.078, 0.104, 0.312, 0.375),
            encoding=distant,
            timestamp=2.0,
            frame_number=60,
            det_score=0.9,
        )

        results = recognizer.recognize_faces([det])
        assert len(results) == 0

    def test_recognize_empty_encodings(self, sample_config, base_embedding):
        """⑩ Empty contestant_db.face_encodings yields empty result list."""
        db = self._make_db(sample_config, {})
        recognizer = FaceRecognizer(sample_config, db)

        det = FaceDetection(
            bbox=(0.078, 0.104, 0.312, 0.375),
            encoding=base_embedding,
            timestamp=0.0,
            frame_number=0,
            det_score=0.9,
        )

        results = recognizer.recognize_faces([det])
        assert results == []

    def test_matches_nearest_reference_photo_not_the_average(self, sample_config):
        """A contestant with 3 reference photos matches on ANY ONE of them.

        This is the whole point of the reference-set migration: the query is close to the
        third reference and far from the other two, which is exactly the case a single
        averaged vector per contestant gets wrong.
        """
        refs = np.stack([_normalized_vec(seed=s) for s in (1, 2, 3)])
        known = {
            "7": refs,
            "8": np.atleast_2d(_normalized_vec(seed=400)),
        }
        info = {
            "7": {"name": "Multi", "nickname": "M", "age": "21"},
            "8": {"name": "Other", "nickname": "O", "age": "23"},
        }
        db = self._make_db(sample_config, known, info)
        recognizer = FaceRecognizer(sample_config, db)

        query = _similar_vec(refs[2], noise_scale=0.01, seed=555)
        # Below the acceptance threshold against the other two references of the same
        # contestant, so only a per-photo max can match it.
        threshold = sample_config["face_recognition"]["acceptance_threshold"]
        assert np.dot(query, refs[0]) < threshold
        assert np.dot(query, refs[1]) < threshold
        # And the old averaged-vector representation would have rejected it outright.
        averaged = refs.mean(axis=0)
        averaged /= np.linalg.norm(averaged)
        assert np.dot(query, averaged) < threshold

        det = FaceDetection(
            bbox=(0.078, 0.104, 0.312, 0.375),
            encoding=query,
            timestamp=3.0,
            frame_number=90,
            det_score=0.9,
        )

        results = recognizer.recognize_faces([det])
        assert len(results) == 1
        assert results[0].contestant_id == "7"
        assert results[0].contestant_name == "Multi"


# ---------------------------------------------------------------------------
# ⑪ – ⑫  Batch recognition tests
# ---------------------------------------------------------------------------

@pytest.mark.unit
class TestBatchRecognition:

    def test_batch_matches_single_path(self, sample_config, base_embedding):
        """⑪ recognize_faces_batch() produces the same match as recognize_faces()."""
        info = {"1": {"name": "Bob", "nickname": "B", "age": "25"}}
        db = ContestantDatabase(sample_config)
        db.face_encodings = {"1": np.atleast_2d(base_embedding)}
        db.contestant_names = ["1"]
        db.contestants_info = info
        db.flatten_references()

        recognizer = FaceRecognizer(sample_config, db)

        similar = _similar_vec(base_embedding, noise_scale=0.01, seed=77)
        det = FaceDetection(
            bbox=(0.078, 0.104, 0.312, 0.375),
            encoding=similar,
            timestamp=1.0,
            frame_number=30,
            det_score=0.9,
        )

        single_results = recognizer.recognize_faces([det])
        batch_results = recognizer.recognize_faces_batch([[det]])

        assert len(batch_results) == 1
        assert len(batch_results[0]) == len(single_results)
        if single_results:
            assert batch_results[0][0].contestant_id == single_results[0].contestant_id

    def test_batch_uses_cosine_distance(self, sample_config, base_embedding):
        """⑫ Batch path computes cosine distances (not L2)."""
        info = {"1": {"name": "Carol", "nickname": "C", "age": "22"}}
        db = ContestantDatabase(sample_config)
        db.face_encodings = {"1": np.atleast_2d(base_embedding)}
        db.contestant_names = ["1"]
        db.contestants_info = info
        db.flatten_references()

        recognizer = FaceRecognizer(sample_config, db)

        similar = _similar_vec(base_embedding, noise_scale=0.01, seed=88)
        det = FaceDetection(
            bbox=(0.078, 0.104, 0.312, 0.375),
            encoding=similar,
            timestamp=1.0,
            frame_number=30,
            det_score=0.9,
        )

        results = recognizer.recognize_faces_batch([[det]])
        assert len(results[0]) == 1

        # The stored score IS the cosine — never a value rescaled by the threshold, which
        # would mean the same face scored differently whenever the threshold moved.
        expected_match_score = np.dot(similar, base_embedding)

        assert results[0][0].match_score == pytest.approx(expected_match_score, abs=1e-4)


# ---------------------------------------------------------------------------
# ⑬ – ⑭  ContestantDatabase tests
# ---------------------------------------------------------------------------

@pytest.mark.unit
class TestContestantDatabase:

    def test_load_reference_cache(self, sample_config, tmp_path):
        """⑬ The consolidated .npz cache loads as a per-contestant reference set."""
        photo_dir = tmp_path / "contestants"
        ids = ["1", "1", "1", "2", "42"]
        embeddings = np.stack([_normalized_vec(seed=s) for s in range(len(ids))])
        _write_reference_cache(photo_dir, ids, embeddings)

        db = ContestantDatabase(_cache_config(sample_config, photo_dir, tmp_path))
        db.contestants_info = {
            c: {"id": c, "name": f"Name{c}", "nickname": f"Nick{c}", "age": "20"}
            for c in ("1", "2", "42")
        }

        db.build_face_encodings()

        assert set(db.face_encodings) == {"1", "2", "42"}
        assert db.face_encodings["1"].shape == (3, 512)
        assert db.face_encodings["2"].shape == (1, 512)
        assert db.face_encodings["42"].shape == (1, 512)
        np.testing.assert_allclose(db.face_encodings["1"], embeddings[:3], atol=1e-6)
        assert sorted(db.contestant_names) == ["1", "2", "42"]

    def test_reference_set_is_not_flattened(self, sample_config, tmp_path):
        """⑭ An (N, 512) block stays N separate references — not 1, and not one 1536-vector.

        Regression guard for the trap in ADR 0001: the old loader flattened before checking
        the dimension, so a 3-photo contestant became a (1536,) vector, failed the `== 512`
        check, and was silently dropped.
        """
        photo_dir = tmp_path / "contestants"
        ids = ["1", "1", "1"]
        embeddings = np.stack([_normalized_vec(seed=s) for s in (10, 11, 12)])
        _write_reference_cache(photo_dir, ids, embeddings)

        db = ContestantDatabase(_cache_config(sample_config, photo_dir, tmp_path))
        db.build_face_encodings()

        assert len(db.reference_encodings) == 3
        assert db.reference_ids == ["1", "1", "1"]
        assert all(ref.shape == (512,) for ref in db.reference_encodings)
        np.testing.assert_allclose(np.asarray(db.reference_encodings), embeddings, atol=1e-6)

    def test_stale_manifest_raises(self, sample_config, tmp_path):
        """A manifest whose reference_count disagrees with the .npz is a loud failure."""
        photo_dir = tmp_path / "contestants"
        ids = ["1", "2"]
        embeddings = np.stack([_normalized_vec(seed=s) for s in (20, 21)])
        _write_reference_cache(photo_dir, ids, embeddings, reference_count=663)

        db = ContestantDatabase(_cache_config(sample_config, photo_dir, tmp_path))

        with pytest.raises(ValueError, match="Stale reference cache"):
            db.build_face_encodings()


# ---------------------------------------------------------------------------
# ⑮  Reference cache validation — a bad cache raises, it never loads empty
# ---------------------------------------------------------------------------

@pytest.mark.unit
class TestEmbeddingValidation:

    def test_missing_cache_raises(self, sample_config, tmp_path):
        """⑮ No cache file at all raises instead of quietly recognising nobody."""
        photo_dir = tmp_path / "contestants"
        photo_dir.mkdir()

        db = ContestantDatabase(_cache_config(sample_config, photo_dir, tmp_path))

        with pytest.raises(FileNotFoundError, match="Reference embedding cache not found"):
            db.build_face_encodings()

    def test_wrong_dimension_cache_raises(self, sample_config, tmp_path):
        """A cache with the wrong embedding width raises rather than loading garbage."""
        photo_dir = tmp_path / "contestants"
        _write_reference_cache(photo_dir, ["1", "2"], np.zeros((2, 128), dtype=np.float32))

        db = ContestantDatabase(_cache_config(sample_config, photo_dir, tmp_path))

        with pytest.raises(ValueError, match=r"expected \(N, 512\)"):
            db.build_face_encodings()

    def test_empty_cache_raises(self, sample_config, tmp_path):
        """A well-formed but empty cache raises — recognition would match nobody."""
        photo_dir = tmp_path / "contestants"
        _write_reference_cache(photo_dir, [], np.zeros((0, 512), dtype=np.float32))

        db = ContestantDatabase(_cache_config(sample_config, photo_dir, tmp_path))

        with pytest.raises(ValueError, match="zero reference embeddings"):
            db.build_face_encodings()


class TestCreateFaceApp:
    def test_limits_threads_and_loads_only_the_models_we_read(self, monkeypatch):
        import src.face_detector as fd

        monkeypatch.delenv("INSIGHTFACE_THREADS", raising=False)
        with patch("insightface.app.FaceAnalysis") as analysis:
            fd.create_face_app(["CPUExecutionProvider"])

        kwargs = analysis.call_args.kwargs
        assert kwargs["sess_options"].intra_op_num_threads == 8
        assert kwargs["allowed_modules"] == ["detection", "recognition"]
        analysis.return_value.prepare.assert_called_once_with(
            ctx_id=0, det_size=(640, 640)
        )

    def test_thread_count_can_be_overridden(self, monkeypatch):
        import src.face_detector as fd

        monkeypatch.setenv("INSIGHTFACE_THREADS", "4")
        with patch("insightface.app.FaceAnalysis") as analysis:
            fd.create_face_app(["CPUExecutionProvider"])

        assert analysis.call_args.kwargs["sess_options"].intra_op_num_threads == 4

    def test_enable_pose_adds_landmark_3d_68_module(self):
        import src.face_detector as fd

        with patch("insightface.app.FaceAnalysis") as analysis:
            fd.create_face_app(["CPUExecutionProvider"], enable_pose=True)

        assert analysis.call_args.kwargs["allowed_modules"] == [
            "detection",
            "recognition",
            "landmark_3d_68",
        ]

    def test_detect_faces_captures_optional_pose_and_embedding_norm(
        self, sample_config, mock_app, base_embedding
    ):
        face_plain = MockFace(bbox=[100, 50, 200, 180], det_score=0.9, normed_embedding=base_embedding)
        face_rich = MockFace(bbox=[250, 50, 350, 180], det_score=0.95, normed_embedding=base_embedding)
        face_rich.pose = np.array([1.5, -22.0, 3.0], dtype=np.float32)
        face_rich.embedding = base_embedding * 24.5
        mock_app.get.return_value = [face_plain, face_rich]

        with patch("src.face_detector._get_insightface_app", return_value=mock_app):
            detector = FaceDetector(sample_config)
            frame = np.zeros((480, 640, 3), dtype=np.uint8)
            detections = detector.detect_faces(frame, timestamp=1.0, frame_number=0)

        assert len(detections) == 2
        assert detections[0].pose is None
        assert detections[0].embedding_norm is None
        assert detections[1].pose == pytest.approx((1.5, -22.0, 3.0))
        assert detections[1].embedding_norm == pytest.approx(24.5, rel=1e-4)


def _write_tiny_onnx_model(path, out_dim=512):
    import onnx
    from onnx import TensorProto, helper, numpy_helper

    rng = np.random.RandomState(0)
    weights = rng.randn(3, out_dim).astype(np.float32) * 3.0
    w_init = numpy_helper.from_array(weights, name="W")
    graph = helper.make_graph(
        [
            helper.make_node("GlobalAveragePool", ["input"], ["pooled"]),
            helper.make_node("Flatten", ["pooled"], ["flat"], axis=1),
            helper.make_node("MatMul", ["flat", "W"], ["output"]),
        ],
        "tiny-face-encoder",
        [helper.make_tensor_value_info("input", TensorProto.FLOAT, [1, 3, 112, 112])],
        [helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, out_dim])],
        initializer=[w_init],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 8
    onnx.save(model, str(path))
    return path


@pytest.mark.unit
class TestRecognizerMigration:

    def test_manifest_recognizer_mismatch_raises(self, sample_config, tmp_path):
        photo_dir = tmp_path / "contestants"
        ids = ["1", "2"]
        embeddings = np.stack([_normalized_vec(seed=s) for s in (30, 31)])
        _write_reference_cache(photo_dir, ids, embeddings, recognizer="buffalo_l")

        cfg = _cache_config(sample_config, photo_dir, tmp_path)
        cfg["face_recognition"] = {**cfg["face_recognition"], "recognizer": "adaface"}
        db = ContestantDatabase(cfg)

        with pytest.raises(
            ValueError,
            match="Reference cache recognizer mismatch: manifest has 'buffalo_l', config expects 'adaface'",
        ):
            db.build_face_encodings()

    def test_manifest_without_recognizer_stays_compatible(self, sample_config, tmp_path):
        photo_dir = tmp_path / "contestants"
        ids = ["1", "2"]
        embeddings = np.stack([_normalized_vec(seed=s) for s in (40, 41)])
        _write_reference_cache(photo_dir, ids, embeddings)

        cfg = _cache_config(sample_config, photo_dir, tmp_path)
        cfg["face_recognition"] = {**cfg["face_recognition"], "recognizer": "adaface"}
        db = ContestantDatabase(cfg)
        db.build_face_encodings()

        assert len(db.reference_encodings) == 2

    def test_face_detector_custom_onnx_lazy_init_and_encode(
        self, sample_config, tmp_path, monkeypatch
    ):
        monkeypatch.delenv("ADAFACE_ONNX_PATH", raising=False)
        # Missing weights must NOT fail during __init__ (lazy initialization).
        missing_cfg = dict(sample_config)
        missing_cfg["face_recognition"] = {
            **sample_config["face_recognition"],
            "recognizer": "adaface",
            "recognizer_onnx": str(tmp_path / "does_not_exist.onnx"),
        }
        lazy_detector = FaceDetector(missing_cfg)
        assert lazy_detector.recognizer_name == "adaface"
        assert lazy_detector._custom_encoder is None

        onnx_path = _write_tiny_onnx_model(tmp_path / "ada_tiny.onnx", out_dim=512)
        cfg = dict(sample_config)
        cfg["face_recognition"] = {
            **sample_config["face_recognition"],
            "recognizer": "adaface",
            "recognizer_onnx": str(onnx_path),
        }

        class _DetOnlyFace:
            bbox = np.array([40.0, 40.0, 180.0, 180.0], dtype=np.float32)
            det_score = 0.92
            kps = None

        fake_app = MagicMock()
        fake_app.get.return_value = [_DetOnlyFace()]

        with patch("src.face_detector.create_face_app", return_value=fake_app) as mock_create:
            detector = FaceDetector(cfg)
            frame = np.full((320, 320, 3), 200, dtype=np.uint8)
            detections = detector.detect_faces(frame, timestamp=0.5, frame_number=15)

        mock_create.assert_called_once()
        assert mock_create.call_args.kwargs["allowed_modules"] == ["detection"]
        assert len(detections) == 1
        assert detections[0].encoding.shape == (512,)
        assert float(np.linalg.norm(detections[0].encoding)) == pytest.approx(1.0, abs=1e-5)
        assert detections[0].embedding_norm is not None and detections[0].embedding_norm > 0.0

    def test_min_margin_rejects_ambiguous_ties_single_and_batch(self, sample_config):
        # Construct orthogonal unit vectors e0, e1, e2 so cosines are exact.
        e0 = np.zeros(512, dtype=np.float32)
        e0[0] = 1.0
        e1 = np.zeros(512, dtype=np.float32)
        e1[1] = 1.0
        e2 = np.zeros(512, dtype=np.float32)
        e2[2] = 1.0

        cfg = dict(sample_config)
        cfg["face_recognition"] = {
            "acceptance_threshold": 0.4,
            "min_margin": 0.05,
        }

        db = ContestantDatabase(cfg)
        db.face_encodings = {"1": np.atleast_2d(e0), "2": np.atleast_2d(e1)}
        db.contestant_names = ["1", "2"]
        db.contestants_info = {
            "1": {"name": "Alice", "nickname": "A"},
            "2": {"name": "Bob", "nickname": "B"},
        }
        db.flatten_references()

        recognizer = FaceRecognizer(cfg, db)

        # s1=0.71, s2=0.70 -> margin=0.01 < 0.05 => rejected
        ambiguous = 0.71 * e0 + 0.70 * e1
        ambiguous /= np.linalg.norm(ambiguous)
        det_amb = FaceDetection(
            bbox=(0.1, 0.1, 0.3, 0.3),
            encoding=ambiguous,
            timestamp=1.0,
            frame_number=10,
            det_score=0.9,
        )
        assert recognizer.recognize_faces([det_amb]) == []
        assert recognizer.recognize_faces_batch([[det_amb]]) == [[]]

        # Default min_margin=0.0 accepts the exact same detection.
        default_cfg = dict(sample_config)
        default_cfg["face_recognition"] = {"acceptance_threshold": 0.4}
        default_rec = FaceRecognizer(default_cfg, db)
        assert len(default_rec.recognize_faces([det_amb])) == 1
        assert len(default_rec.recognize_faces_batch([[det_amb]])[0]) == 1

        # Clear winner: s1=0.80, s2=0.60 -> margin=0.20 >= 0.05 => accepted
        clear = 0.80 * e0 + 0.60 * e1
        det_clear = FaceDetection(
            bbox=(0.1, 0.1, 0.3, 0.3),
            encoding=clear,
            timestamp=2.0,
            frame_number=20,
            det_score=0.9,
        )
        single = recognizer.recognize_faces([det_clear])
        batch = recognizer.recognize_faces_batch([[det_clear]])[0]
        assert len(single) == 1 and single[0].contestant_id == "1"
        assert len(batch) == 1 and batch[0].contestant_id == "1"

        # Multiple refs for same contestant must NOT self-tie.
        db_multi = ContestantDatabase(cfg)
        db_multi.face_encodings = {"1": np.stack([e0, e0]), "2": np.atleast_2d(e2)}
        db_multi.contestant_names = ["1", "2"]
        db_multi.contestants_info = db.contestants_info
        db_multi.flatten_references()
        rec_multi = FaceRecognizer(cfg, db_multi)
        det_same = FaceDetection(
            bbox=(0.1, 0.1, 0.3, 0.3),
            encoding=e0,
            timestamp=3.0,
            frame_number=30,
            det_score=0.9,
        )
        assert len(rec_multi.recognize_faces([det_same])) == 1
        assert len(rec_multi.recognize_faces_batch([[det_same]])[0]) == 1

        # Single contestant in DB uses s2=-1.0 fallback => accepted.
        db_one = ContestantDatabase(cfg)
        db_one.face_encodings = {"1": np.atleast_2d(e0)}
        db_one.contestant_names = ["1"]
        db_one.contestants_info = {"1": {"name": "Alice", "nickname": "A"}}
        db_one.flatten_references()
        rec_one = FaceRecognizer(cfg, db_one)
        assert len(rec_one.recognize_faces([det_same])) == 1
        assert len(rec_one.recognize_faces_batch([[det_same]])[0]) == 1

    def test_metadata_generator_emits_recognition_model_and_track_pooling(self):
        from src.metadata_generator import MetadataGenerator

        video_info = {"duration": 10.0, "width": 1280, "height": 720, "fps": 30.0}
        cfg = {
            "face_detection": {"model": "insightface"},
            "face_recognition": {
                "recognizer": "adaface",
                "acceptance_threshold": 0.412,
                "band_cutoffs": {"high": 0.445, "medium": 0.412},
            },
            "processing": {"enable_track_pooling": True},
        }
        meta = MetadataGenerator(cfg).generate_metadata(
            video_info=video_info,
            recognitions=[],
            frame_data=[],
            output_name="out",
            thumbnail_paths=[],
        )
        assert meta["recognition_config"]["recognition_model"] == "adaface"
        assert meta["recognition_config"]["track_pooling_enabled"] is True

        default_cfg = {
            "face_detection": {"model": "insightface"},
            "face_recognition": {
                "acceptance_threshold": 0.412,
                "band_cutoffs": {"high": 0.445, "medium": 0.412},
            },
        }
        default_meta = MetadataGenerator(default_cfg).generate_metadata(
            video_info=video_info,
            recognitions=[],
            frame_data=[],
            output_name="out",
            thumbnail_paths=[],
        )
        assert default_meta["recognition_config"]["recognition_model"] == "buffalo_l"
        assert default_meta["recognition_config"]["track_pooling_enabled"] is False
