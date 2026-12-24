"""
Metadata Generation Module
Creates structured metadata for processed videos and face recognition results
"""

import json
from typing import Any, Dict, List, Optional
from pathlib import Path
from collections import defaultdict
import logging
from datetime import datetime

from face_detector import FaceRecognition

logger = logging.getLogger(__name__)


class MetadataGenerator:
    """Generates metadata for processed videos"""

    def __init__(self, config: dict):
        self.config = config

    def generate_metadata(
        self,
        video_info: Dict,
        recognitions: List[FaceRecognition],
        frame_data: List[Dict],
        output_name: str,
        thumbnail_paths: List[str],
        segmentation_config: Optional[Dict] = None,
        face_parsing_config: Optional[Dict] = None,
    ) -> Dict:
        """
        Generate comprehensive metadata for a processed video

        Args:
            video_info: Video file information
            recognitions: List of face recognitions
            frame_data: Per-frame processing data
            output_name: Output video name
            thumbnail_paths: List of thumbnail file paths
            segmentation_config: Optional segmentation configuration
            face_parsing_config: Optional face parsing configuration

        Returns:
            Structured metadata dictionary
        """

        # Group recognitions by contestant
        contestant_timeline = self._build_contestant_timeline(recognitions)

        # Generate processing summary
        processing_summary = self._generate_processing_summary(recognitions, frame_data)

        # Create timeline markers
        timeline_markers = self._create_timeline_markers(
            recognitions, video_info["duration"]
        )

        metadata = {
            "video_info": {
                **video_info,
                "processed_name": output_name,
                "processing_date": datetime.now().isoformat(),
            },
            "processing_summary": processing_summary,
            "contestant_timeline": contestant_timeline,
            "timeline_markers": timeline_markers,
            "frame_data": frame_data,
            "thumbnails": thumbnail_paths,
            "recognition_config": {
                "detection_model": self.config["face_detection"]["model"],
                "recognition_model": str(
                    self.config["face_recognition"].get("recognizer", "buffalo_l")
                ),
                # What actually ran, read from config — not a constant copied from elsewhere.
                "acceptance_threshold": self.config["face_recognition"][
                    "acceptance_threshold"
                ],
                "band_cutoffs": dict(self.config["face_recognition"]["band_cutoffs"]),
                "track_pooling_enabled": bool(
                    self.config.get("processing", {}).get("enable_track_pooling", False)
                ),
                # Ground-truth labels (ticket 006) re-derive these; until then they are
                # measured guesses and the metadata says so.
                "provisional": True,
            },
        }

        if segmentation_config:
            metadata["segmentation_config"] = {
                "enabled": segmentation_config.get("enable_person_gating", False),
                "interval": segmentation_config.get("interval", 15),
                "min_person_area": segmentation_config.get("min_person_area", 5000),
                "expand_ratio": segmentation_config.get("expand_ratio", 1.2),
                "max_rois_per_frame": segmentation_config.get("max_rois_per_frame", 20),
            }

        if face_parsing_config:
            metadata["face_parsing_config"] = {
                "enabled": face_parsing_config.get("enable_on_low_conf", False),
                "low_conf_threshold": face_parsing_config.get(
                    "low_conf_threshold", 0.5
                ),
                "min_skin_ratio": face_parsing_config.get("min_skin_ratio", 0.3),
            }

        return metadata

    def _build_contestant_timeline(self, recognitions: List[FaceRecognition]) -> Dict:
        """Build timeline of contestant appearances"""
        timeline: Dict[str, Dict[str, Any]] = defaultdict(
            lambda: {
                "appearances": [],
                "total_appearances": 0,
                "average_match_score": 0.0,
                "first_appearance": None,
                "last_appearance": None,
                "contestant_info": {},
            }
        )

        for recognition in recognitions:
            contestant_id = recognition.contestant_id

            # Add appearance with optional segmentation fields
            appearance = {
                "timestamp": float(recognition.detection.timestamp),
                "frame_number": int(recognition.detection.frame_number),
                "match_score": float(recognition.match_score),
                "bbox": [float(v) for v in recognition.detection.bbox],
            }

            # Optional per-detection fields set only by the segmentation/parsing passes;
            # getattr because pyright cannot narrow through hasattr.
            if hasattr(recognition.detection, "roi_gated"):
                appearance["roi_gated"] = getattr(recognition.detection, "roi_gated")

            if hasattr(recognition.detection, "parsing_validated"):
                appearance["parsing_validated"] = getattr(
                    recognition.detection, "parsing_validated"
                )

            if hasattr(recognition.detection, "skin_ratio"):
                appearance["skin_ratio"] = float(
                    getattr(recognition.detection, "skin_ratio")
                )

            timeline[contestant_id]["appearances"].append(appearance)

            # Update contestant info
            timeline[contestant_id]["contestant_info"] = {
                "id": recognition.contestant_id,
                "name": recognition.contestant_name,
                "nickname": recognition.contestant_nickname,
            }

        # Calculate summary statistics for each contestant
        for contestant_id, data in timeline.items():
            appearances = data["appearances"]
            data["total_appearances"] = len(appearances)

            if appearances:
                scores = [a["match_score"] for a in appearances]
                data["average_match_score"] = sum(scores) / len(scores)

                timestamps = [a["timestamp"] for a in appearances]
                data["first_appearance"] = min(timestamps)
                data["last_appearance"] = max(timestamps)

                # Sort appearances by timestamp
                data["appearances"].sort(key=lambda x: x["timestamp"])

        return dict(timeline)

    def _generate_processing_summary(
        self, recognitions: List[FaceRecognition], frame_data: List[Dict]
    ) -> Dict:
        """Generate processing statistics"""
        total_faces_detected = sum(frame["detections_count"] for frame in frame_data)
        total_recognitions = len(recognitions)
        unique_contestants = len(set(r.contestant_id for r in recognitions))

        # Calculate match-score distribution (raw cosines)
        if recognitions:
            match_scores = [r.match_score for r in recognitions]
            avg_match_score = sum(match_scores) / len(match_scores)
            min_match_score = min(match_scores)
            max_match_score = max(match_scores)
        else:
            avg_match_score = min_match_score = max_match_score = 0.0

        # Recognition rate
        recognition_rate = (
            total_recognitions / total_faces_detected if total_faces_detected > 0 else 0
        )

        return {
            "frames_processed": len(frame_data),
            "total_faces_detected": total_faces_detected,
            "total_recognitions": total_recognitions,
            "unique_contestants": unique_contestants,
            "recognition_rate": recognition_rate,
            "match_score_stats": {
                "average": avg_match_score,
                "minimum": min_match_score,
                "maximum": max_match_score,
            },
            "processing_timestamp": datetime.now().isoformat(),
        }

    def _create_timeline_markers(
        self, recognitions: List[FaceRecognition], video_duration: float
    ) -> List[Dict]:
        """Create timeline markers for visualization"""
        markers = []

        # Group recognitions by 5-second intervals
        interval_size = 5.0  # seconds
        intervals = defaultdict(list)

        for recognition in recognitions:
            interval = int(recognition.detection.timestamp // interval_size)
            intervals[interval].append(recognition)

        # Create markers for each interval
        for interval, interval_recognitions in intervals.items():
            start_time = interval * interval_size
            end_time = min(start_time + interval_size, video_duration)

            # Count unique contestants in this interval
            contestants = list(set(r.contestant_id for r in interval_recognitions))

            marker = {
                "start_time": start_time,
                "end_time": end_time,
                "contestants": contestants,
                "recognition_count": len(interval_recognitions),
                "average_match_score": sum(r.match_score for r in interval_recognitions)
                / len(interval_recognitions),
            }
            markers.append(marker)

        return sorted(markers, key=lambda x: x["start_time"])

    def generate_face_galleries(
        self, recognitions: List[FaceRecognition], output_name: str
    ) -> Dict:
        """
        Generate face gallery data for web display

        Args:
            recognitions: List of face recognitions
            output_name: Output video name

        Returns:
            Gallery data structure
        """
        galleries: Dict[str, Dict[str, Any]] = defaultdict(
            lambda: {"contestant_info": {}, "face_samples": [], "statistics": {}}
        )

        # Group by contestant
        for recognition in recognitions:
            contestant_id = recognition.contestant_id

            # Store contestant info
            galleries[contestant_id]["contestant_info"] = {
                "id": recognition.contestant_id,
                "name": recognition.contestant_name,
                "nickname": recognition.contestant_nickname,
            }

            # Add face sample (limit to avoid too many samples)
            if len(galleries[contestant_id]["face_samples"]) < 10:
                face_sample = {
                    "timestamp": float(recognition.detection.timestamp),
                    "match_score": float(recognition.match_score),
                    "bbox": [float(v) for v in recognition.detection.bbox],
                    "frame_number": int(recognition.detection.frame_number),
                }
                galleries[contestant_id]["face_samples"].append(face_sample)

        # Calculate statistics for each contestant
        for contestant_id, gallery in galleries.items():
            contestant_recognitions = [
                r for r in recognitions if r.contestant_id == contestant_id
            ]

            match_scores = [r.match_score for r in contestant_recognitions]
            timestamps = [r.detection.timestamp for r in contestant_recognitions]

            gallery["statistics"] = {
                "total_appearances": len(contestant_recognitions),
                "average_match_score": sum(match_scores) / len(match_scores),
                "max_match_score": max(match_scores),
                "min_match_score": min(match_scores),
                "first_appearance": min(timestamps),
                "last_appearance": max(timestamps),
                "screen_time_percentage": self._calculate_screen_time_percentage(
                    timestamps,
                    (
                        recognitions[0].detection.timestamp if recognitions else 0
                    ),  # Total duration proxy
                ),
            }

            # Sort face samples by match score (best first)
            gallery["face_samples"].sort(key=lambda x: x["match_score"], reverse=True)

        gallery_metadata = {
            "video_name": output_name,
            "total_contestants": len(galleries),
            "galleries": dict(galleries),
            "generation_timestamp": datetime.now().isoformat(),
        }

        return gallery_metadata

    def _calculate_screen_time_percentage(
        self, timestamps: List[float], total_duration: float
    ) -> float:
        """Calculate approximate screen time percentage"""
        if not timestamps or total_duration <= 0:
            return 0.0

        # Estimate screen time as number of unique 1-second intervals
        unique_seconds = len(set(int(t) for t in timestamps))
        return (unique_seconds / total_duration) * 100 if total_duration > 0 else 0.0

    def export_web_metadata(self, metadata: Dict, output_dir: str) -> None:
        """Export metadata optimized for web consumption"""
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)

        # Basic metadata (for API)
        basic_metadata = {
            "video_info": metadata["video_info"],
            "processing_summary": metadata["processing_summary"],
            "timeline_markers": metadata["timeline_markers"],
        }

        exports = {
            "basic_metadata.json": basic_metadata,
            "contestant_timeline.json": metadata[
                "contestant_timeline"
            ],  # detailed analysis
            "frame_data.json": metadata["frame_data"],  # dense, for debugging
        }
        for name, payload in exports.items():
            try:
                with open(output_path / name, "w", encoding="utf-8") as f:
                    json.dump(payload, f, indent=2, ensure_ascii=False)
            except OSError:
                logger.exception("Failed to write %s", output_path / name)
                raise

        logger.info(f"Exported web metadata to {output_path}")

    def create_summary_report(self, metadata: Dict) -> str:
        """Create human-readable summary report"""
        video_info = metadata["video_info"]
        summary = metadata["processing_summary"]
        timeline = metadata["contestant_timeline"]

        report = f"""
# Video Processing Report

## Video Information
- File: {video_info["filename"]}
- Duration: {video_info["duration"]:.1f} seconds
- Resolution: {video_info["width"]}x{video_info["height"]}
- FPS: {video_info["fps"]:.1f}

## Processing Results
- Frames processed: {summary["frames_processed"]}
- Total faces detected: {summary["total_faces_detected"]}
- Total recognitions: {summary["total_recognitions"]}
- Recognition rate: {summary["recognition_rate"]:.1%}
- Unique contestants identified: {summary["unique_contestants"]}

## Confidence Statistics
- Average match score: {summary["match_score_stats"]["average"]:.3f}
- Range: {summary["match_score_stats"]["minimum"]:.3f} - {summary["match_score_stats"]["maximum"]:.3f}

## Top Contestants (by appearances)
"""

        # Sort contestants by appearance count
        sorted_contestants = sorted(
            timeline.items(), key=lambda x: x[1]["total_appearances"], reverse=True
        )

        for contestant_id, data in sorted_contestants[:10]:  # Top 10
            info = data["contestant_info"]
            report += f"- {info['nickname']} ({info['name']}): {data['total_appearances']} appearances "
            report += f"(avg match score: {data['average_match_score']:.3f})\\n"

        return report
