import { useMemo, useCallback } from 'react';
import { useQuery } from '@tanstack/react-query';
import { frameAt, sampleGap } from '../lib/frameAt';
import type { FaceDetection, FrameData, VideoMetadata } from '../types';

export function useViewerMetadata(apiBase: string, videoId: string | null) {
  const query = useQuery<VideoMetadata>({
    queryKey: apiBase ? ['dense-metadata', videoId, apiBase] : ['dense-metadata', videoId],
    enabled: !!videoId,
    staleTime: 5 * 60 * 1000,
    queryFn: async ({ signal }) => {
      const res = await fetch(
        `${apiBase}/api/videos/metadata/dense/${encodeURIComponent(videoId!)}`,
        { signal },
      );
      if (!res.ok) throw new Error(`Failed to load metadata: ${res.status}`);
      return (await res.json()) as VideoMetadata;
    },
  });

  const metadata = videoId ? (query.data ?? null) : null;
  const loading = Boolean(videoId) && query.isLoading;
  const error =
    videoId && query.error
      ? query.error instanceof Error
        ? query.error.message
        : String(query.error)
      : null;

  // Sort frame_data by timestamp for binary search
  const sortedFrames = useMemo(() => {
    if (!metadata?.frame_data) return [];
    return [...metadata.frame_data].sort((a, b) => a.timestamp - b.timestamp);
  }, [metadata]);

  const gap = useMemo(() => sampleGap(sortedFrames), [sortedFrames]);

  const getFrameAtTime = useCallback(
    (time: number): FrameData | null => frameAt(sortedFrames, time, gap),
    [sortedFrames, gap],
  );

  // Stored detections already carry the served shape: frame-fraction bbox, raw cosine
  // match_score (null when unmatched), det_score, ids. Pass them through — no reorder,
  // no rescale, no duplication of one score under three names.
  const getFacesAtTime = useCallback(
    (time: number): FaceDetection[] => {
      const frame = getFrameAtTime(time);
      if (!frame?.detections) return [];

      return frame.detections.map((d) => ({
        bbox: d.bbox,
        tracker_id: d.tracker_id,
        match_source: d.match_source,
        match_score: d.match_score,
        det_score: d.det_score,
        contestant_id: d.contestant_id,
        contestant_name: d.contestant_name,
        contestant_nickname: d.contestant_nickname,
        matched: d.contestant_id != null,
      }));
    },
    [getFrameAtTime],
  );

  // Stable identity so consumers can safely use the result in effect deps
  return useMemo(
    () => ({ metadata, loading, error, getFrameAtTime, getFacesAtTime }),
    [metadata, loading, error, getFrameAtTime, getFacesAtTime],
  );
}
